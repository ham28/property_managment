from hashlib import file_digest
from io import BytesIO
from ipaddress import ip_address

from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.timezone import now
from rest_framework.exceptions import PermissionDenied

from organizations.access import owned_property
from properties.inventory import lock_inventory
from ui.workflow import endpoint, form_errors, invalid, success

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .forms import LeaseForm, SignatureForm
from .models import Lease
from .pdf import lease_pdf
from .services import SignatureRejected, add_signature
from .snapshot import capture_contract


def draft_rows(lease):
    return Lease.objects.filter(pk=lease.pk, status=Lease.Status.DRAFT)


def locked():
    return PermissionDenied("Ce bail est verrouillé.")


@endpoint("POST")
def create(request, property_id):
    property = owned_property(request.user, property_id)
    form = LeaseForm(request.data, instance=Lease(property=property, landlord=request.user))
    if not form.is_valid():
        return form_errors(form)
    lease = form.save()
    return success("Brouillon créé.", f"baux/{lease.pk}/relecture")


@endpoint("PUT")
def update(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    form = LeaseForm(request.data, instance=lease)
    if not form.is_valid():
        return form_errors(form)
    with transaction.atomic():
        lock_inventory(lease.property_id)
        if not draft_rows(lease).update(**form.cleaned_data):
            raise locked()
    return success("Brouillon modifié.", f"baux/{lease.pk}/relecture")


@endpoint("POST")
def send(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    if not eligible_tenants(lease.property).filter(pk=lease.tenant_id).exists():
        return invalid({"tenant": "Choisissez un locataire inscrit pour ce bien."})
    if lease.end_date < lease.start_date:
        return invalid({"end_date": "La date de fin ne peut pas précéder la date de début."})
    with transaction.atomic():
        lock_inventory(lease.property_id)
        lease = draft_lease(request.user, lease_id)
        if not draft_rows(lease).update(status=Lease.Status.PENDING_SIGNATURE, contract_snapshot=capture_contract(lease)):
            raise locked()
    return success("Bail envoyé pour signature.", f"baux/{lease.pk}/signature")


def check_signature(lease, role):
    if lease.status != Lease.Status.PENDING_SIGNATURE:
        raise PermissionDenied("Ce bail n’est pas en attente de signature.")
    if lease.leasesignature_set.filter(version=lease.version, role=role).exists():
        raise PermissionDenied("Vous avez déjà signé cette version du bail.")


@endpoint("POST")
def sign(request, lease_id):
    lease = party_lease(request.user, lease_id)
    role = party_role(lease, request.user)
    if lease.leasesignature_set.filter(version=lease.version, role=role).exists():
        return invalid({"signature": "Vous avez déjà signé cette version du bail."})
    if lease.status != Lease.Status.PENDING_SIGNATURE:
        raise PermissionDenied("Ce bail n’est pas en attente de signature.")
    if not eligible_tenants(lease.property).filter(pk=lease.tenant_id).exists():
        return invalid({"signature": "Le locataire n’est plus habilité à signer ce bail."})
    form = SignatureForm(request.data, request.FILES)
    if not form.is_valid():
        return form_errors(form)
    try:
        ip = str(ip_address(request.META.get("REMOTE_ADDR", "")))
    except ValueError:
        ip = None
    try:
        add_signature(lease, request.user, role, form.cleaned_data["signature"], ip)
    except SignatureRejected as error:
        return invalid({"signature": str(error)})
    return success("Signature enregistrée.", f"baux/{lease.pk}")


def current_document(lease):
    if lease.status not in {Lease.Status.ACTIVE, Lease.Status.ENDED}:
        raise Http404("PDF indisponible.")
    return get_object_or_404(lease.leasedocument_set, version=lease.version)


@endpoint("GET")
def pdf(request, lease_id):
    return signed_pdf(party_lease(request.user, lease_id))


def signed_pdf(lease):
    document = current_document(lease)
    try:
        response = FileResponse(document.pdf.open("rb"), content_type="application/pdf",
                                filename=f"contrat-bail-{lease.pk}.pdf")
    except FileNotFoundError as error:
        raise Http404("PDF indisponible.") from error
    response["Cache-Control"] = "private, no-store"
    return response


@endpoint("GET")
def preview(request, lease_id):
    lease = party_leases(request.user).select_related("property", "landlord", "tenant__account").filter(pk=lease_id).first()
    if lease is None:
        get_object_or_404(Lease.objects.only("pk"), pk=lease_id)
        raise PermissionDenied("Vous n’avez pas accès à ce contrat.")
    if lease.status not in {Lease.Status.DRAFT, Lease.Status.PENDING_SIGNATURE}:
        return signed_pdf(lease)
    content = lease_pdf(lease, (), now(), preview=True)
    response = FileResponse(BytesIO(content), content_type="application/pdf", filename=f"contrat-bail-{lease.pk}.pdf")
    response["Cache-Control"] = "private, no-store"
    return response


@endpoint("GET")
def verify(request, lease_id):
    document = current_document(party_lease(request.user, lease_id))
    try:
        with document.pdf.open("rb") as stored:
            actual = file_digest(stored, "sha256").hexdigest()
    except FileNotFoundError as error:
        raise Http404("PDF indisponible.") from error
    response = JsonResponse({"valid": actual == document.sha256, "sha256": document.sha256, "actual_sha256": actual})
    response["Cache-Control"] = "private, no-store"
    return response
