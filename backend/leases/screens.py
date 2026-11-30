from organizations.access import is_tenant, owned_organizations, owned_property
from properties.models import Property
from ui.elements import card, field, list_, text
from ui.format import date_fr, montant
from ui.registry import screen
from ui.workflow import link, navigate, page, submission

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .articles import build_articles
from .models import Lease
from .views import check_signature, current_document


@screen("baux")
def leases_screen(request):
    tenant = is_tenant(request.user)
    leases = party_leases(request.user).select_related("property", "tenant").order_by("-created_at", "-pk")
    elements = [] if tenant else [link("Créer un bail", "baux/nouveau")]
    elements.append(list_([
        card(lease.property.name, subtitle=lease.tenant.invited_name, lines=[lease.get_status_display()],
             action=navigate(f"baux/{lease.pk}"))
        for lease in leases
    ], "Aucun bail."))
    return page("baux", "Baux", elements, tenant=tenant)


@screen("baux/nouveau")
def select_property(request):
    properties = Property.objects.filter(
        organization__in=owned_organizations(request.user), archived_at__isnull=True,
    ).select_related("organization").order_by("name", "pk")
    return page("bail_bien", "Choisir un bien", [list_([
        card(item.name, subtitle=item.organization.name, lines=[item.address],
             action=navigate(f"biens/{item.pk}/baux/nouveau")) for item in properties
    ], "Aucun bien disponible.")])


def lease_fields(property, lease=None):
    return [
        field("tenant", "Locataire", "select", True, value=lease.tenant_id if lease else None,
              options=[{"value": member.pk, "label": member.account.full_name}
                       for member in eligible_tenants(property).select_related("account").order_by("invited_name", "pk")]),
        field("start_date", "Date de début", "date", True, value=lease.start_date.isoformat() if lease else None),
        field("end_date", "Date de fin", "date", True, value=lease.end_date.isoformat() if lease else None),
        field("rent_amount", "Loyer (Ar)", "number", True, value=lease.rent_amount if lease else property.rent_amount),
        field("deposit_amount", "Caution (Ar)", "number", True, value=lease.deposit_amount if lease else property.rent_amount),
        field("due_day", "Jour d’échéance", "number", True, value=lease.due_day if lease else property.due_day),
        field("terms_text", "Clauses particulières (facultatif)", "textarea", value=lease.terms_text if lease else ""),
    ]


@screen("biens/<int:property_id>/baux/nouveau")
def create_screen(request, property_id):
    property = owned_property(request.user, property_id)
    return page("bail_creation", "Nouveau bail", [
        text(property.name, "subtitle"),
        submission("bail", lease_fields(property), f"properties/{property.pk}/leases"),
    ])


@screen("baux/<int:lease_id>/modifier")
def edit_screen(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    return page("bail_modification", "Modifier le bail", [
        text(lease.property.name, "subtitle"),
        submission("bail", lease_fields(lease.property, lease), f"leases/{lease.pk}", method="PUT"),
    ])


def article_elements(lease):
    return [
        element
        for number, (title, body) in enumerate(build_articles(lease), start=1)
        for element in (text(f"{number}) {title}", "subtitle"), text(body))
    ]


@screen("baux/<int:lease_id>")
def detail_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    tenant = request.user.pk != lease.landlord_id
    elements = [
        card(lease.property.name, subtitle=lease.get_status_display(), lines=[
            f"Bailleur · {lease.landlord.full_name}", f"Locataire · {lease.tenant.invited_name}",
            f"Du {date_fr(lease.start_date)} au {date_fr(lease.end_date)}",
            f"Loyer · {montant(lease.rent_amount)}", f"Caution · {montant(lease.deposit_amount)}",
            f"Jour d’échéance · {lease.due_day}",
        ]),
        *article_elements(lease),
    ]
    root = f"baux/{lease.pk}"
    if lease.status == Lease.Status.DRAFT:
        elements.extend([link("Modifier le bail", f"{root}/modifier"),
                         submission("envoi", [], f"leases/{lease.pk}/send", label="Envoyer pour signature")])
    elif lease.status == Lease.Status.PENDING_SIGNATURE:
        role = party_role(lease, request.user)
        if lease.leasesignature_set.filter(role=role, version=lease.version).exists():
            elements.append(text("Votre signature est enregistrée."))
        else:
            elements.append(link("Signer le bail", f"{root}/signature"))
    elif lease.status in {Lease.Status.ACTIVE, Lease.Status.ENDED}:
        if lease.leasedocument_set.filter(version=lease.version).exists():
            elements.append(link("Consulter le PDF", f"{root}/pdf"))
        elements.append(link("Historique des paiements", f"{root}/historique"))
    return page("bail", "Détail du bail", elements, tenant=tenant)


@screen("baux/<int:lease_id>/signature")
def signature_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    role = party_role(lease, request.user)
    check_signature(lease, role)
    return page("bail_signature", "Signer le bail", [
        text(lease.property.name, "subtitle"), *article_elements(lease),
        {"type": "signature_pad", "key": "signature", "label": "Votre signature", "required": True},
        submission("signature", [], f"leases/{lease.pk}/sign", label="Signer le bail"),
    ], tenant=request.user.pk != lease.landlord_id)


@screen("baux/<int:lease_id>/pdf")
def pdf_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    document = current_document(lease)
    return page("bail_pdf", "Bail signé", [
        {"type": "pdf_viewer", "url": f"/api/leases/{lease.pk}/pdf", "sha256": document.sha256},
    ], tenant=request.user.pk != lease.landlord_id)
