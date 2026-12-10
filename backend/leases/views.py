from datetime import timedelta
from hashlib import file_digest
from io import BytesIO
from ipaddress import ip_address

from django import forms
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.timezone import now
from rest_framework.exceptions import PermissionDenied

from organizations.access import owned_leases, owned_property
from config.time import today
from properties.inventory import lock_inventory
from ui.workflow import endpoint, form_errors, invalid, remember, replayed, success
from ui.format import date_fr

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .forms import LeaseForm, SignatureForm
from .lifecycle import SIGNED, add_months, can_renew, refresh_lease_status
from .models import Lease
from .pdf import lease_pdf
from .services import SignatureRejected, add_signature
from payments.services import ensure_rent_dues
from .snapshot import capture_contract


def draft_rows(lease):
    return Lease.objects.filter(pk=lease.pk, status=Lease.Status.DRAFT)


def locked():
    return PermissionDenied("Ce bail est verrouillé.")


@endpoint("POST")
def create(request, property_id):
    if replayed(request):
        return success("Brouillon créé.")
    property = owned_property(request.user, property_id)
    form = LeaseForm(request.data, instance=Lease(property=property, landlord=request.user))
    if not form.is_valid():
        return form_errors(form)
    lease = form.save()
    remember(request)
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
    if lease.end_date and lease.end_date <= lease.start_date:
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
    if lease.status not in SIGNED:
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
    refresh_lease_status(lease, today())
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


class NoticeForm(forms.Form):
    departure_date = forms.DateField()
    reason = forms.CharField(required=False)


class NoticeRefusalForm(forms.Form):
    reason = forms.CharField(required=True, max_length=1000)


@endpoint("POST")
@transaction.atomic
def give_notice(request, lease_id):
    lease = party_lease(request.user, lease_id)
    if lease.status != Lease.Status.ACTIVE:
        raise locked()
    form = NoticeForm(request.data)
    if not form.is_valid():
        return form_errors(form)
    departure = form.cleaned_data["departure_date"]
    earliest = add_months(today(), lease.notice_months)
    if departure < earliest:
        return invalid({"departure_date": f"Au plus tôt le {date_fr(earliest)}."})
    if lease.end_date and departure > lease.end_date:
        return invalid({"departure_date": f"Au plus tard le {date_fr(lease.end_date)}."})
    if not Lease.objects.filter(pk=lease.pk, status=Lease.Status.ACTIVE).update(
        status=Lease.Status.NOTICE, termination_date=departure, terminated_by=request.user,
        termination_requested_at=now(), termination_reason=form.cleaned_data["reason"],
        termination_state=Lease.TerminationState.PENDING, termination_decided_at=None,
        termination_decided_by=None, termination_decision_reason="",
    ):
        raise locked()
    lease.rentdue_set.filter(due_date__gt=departure, payments__isnull=True).delete()
    target = (f"biens/{lease.property_id}/locataires/{lease.tenant_id}"
              if lease.landlord_id == request.user.pk else "mon-contrat")
    return success("Congé enregistré.", target)


def notice_decision_target(lease, account):
    return (f"biens/{lease.property_id}/locataires/{lease.tenant_id}"
            if account.pk == lease.landlord_id else "mon-contrat")


@endpoint("POST")
@transaction.atomic
def accept_notice(request, lease_id):
    lease = party_lease(request.user, lease_id)
    refresh_lease_status(lease, today())
    if (lease.status != Lease.Status.NOTICE or lease.termination_state != Lease.TerminationState.PENDING
            or lease.terminated_by_id == request.user.pk):
        raise locked()
    updated = Lease.objects.filter(pk=lease.pk, status=Lease.Status.NOTICE,
                                   termination_state=Lease.TerminationState.PENDING).update(
        termination_state=Lease.TerminationState.ACCEPTED, termination_decided_at=now(),
        termination_decided_by=request.user, termination_decision_reason="",
    )
    if not updated:
        raise locked()
    return success("Congé accepté.", notice_decision_target(lease, request.user))


@endpoint("POST")
@transaction.atomic
def refuse_notice(request, lease_id):
    lease = party_lease(request.user, lease_id)
    refresh_lease_status(lease, today())
    if (lease.status != Lease.Status.NOTICE or lease.termination_state != Lease.TerminationState.PENDING
            or lease.terminated_by_id == request.user.pk):
        raise locked()
    form = NoticeRefusalForm(request.data)
    if not form.is_valid():
        return form_errors(form)
    reason = form.cleaned_data["reason"].strip()
    if not reason:
        return invalid({"reason": "Indiquez un motif."})
    updated = Lease.objects.filter(pk=lease.pk, status=Lease.Status.NOTICE,
                                   termination_state=Lease.TerminationState.PENDING).update(
        status=Lease.Status.ACTIVE, termination_date=None, termination_state=Lease.TerminationState.REFUSED,
        termination_decided_at=now(), termination_decided_by=request.user, termination_decision_reason=reason,
    )
    if not updated:
        raise locked()
    lease.refresh_from_db()
    ensure_rent_dues(lease, today())
    return success("Congé refusé.", notice_decision_target(lease, request.user))


@endpoint("POST")
@transaction.atomic
def renew(request, lease_id):
    lease = get_object_or_404(owned_leases(request.user).filter(landlord=request.user), pk=lease_id)
    lock_inventory(lease.property_id)
    current_day = today()
    refresh_lease_status(lease, current_day)
    if not can_renew(lease, current_day):
        raise locked()
    if lease.property.archived_at:
        raise Http404
    draft = lease.renewals.exclude(status=Lease.Status.CANCELLED).first()
    if draft and draft.status != Lease.Status.DRAFT:
        raise locked()
    if not draft:
        start = lease.end_date + timedelta(days=1)
        draft = lease.renewals.create(
            property=lease.property, tenant=lease.tenant, landlord=lease.landlord, start_date=start,
            end_date=start + (lease.end_date - lease.start_date), rent_amount=lease.rent_amount,
            deposit_amount=lease.deposit_amount, due_day=lease.due_day, notice_months=lease.notice_months,
            end_conditions=lease.end_conditions, terms_text=lease.terms_text,
        )
    return success("Brouillon de renouvellement créé.", f"baux/{draft.pk}/modifier")


@endpoint("POST")
def finish(request, lease_id):
    lease = get_object_or_404(owned_leases(request.user).filter(landlord=request.user), pk=lease_id)
    refresh_lease_status(lease, today())
    if not Lease.objects.filter(pk=lease.pk, status=Lease.Status.EXPIRED).update(status=Lease.Status.ENDED):
        raise locked()
    return success("Contrat terminé.", next_action={"type": "refresh"})
