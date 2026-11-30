from datetime import date

from rest_framework.exceptions import PermissionDenied

from organizations.access import is_tenant, owned_property
from ui.elements import card, field, list_, list_field, pdf_viewer, progress, row, text
from ui.format import date_fr, montant
from ui.inputs import days
from ui.registry import screen
from ui.workflow import link, page, submission

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .contract import TITLE, contract_blocks, contract_subtitle
from .models import Lease, LeaseSignature
from .snapshot import clause_lines, contract_data
from .views import check_signature, current_document


def lease_fields(property, lease=None):
    options = [{"value": member.pk, "label": member.account.full_name}
               for member in eligible_tenants(property).select_related("account").order_by("invited_name", "pk")]
    return [
        field("tenant", "Locataire", "select", True,
              value=lease.tenant_id if lease else options[0]["value"] if len(options) == 1 else None,
              options=options),
        row(field("start_date", "Début", "date", True, value=lease.start_date.isoformat() if lease else None),
            field("end_date", "Fin", "date", True, value=lease.end_date.isoformat() if lease else None)),
        row(field("rent_amount", "Loyer (Ar)", "money", True, value=lease.rent_amount if lease else property.rent_amount),
            field("deposit_amount", "Caution (Ar)", "money", True, value=lease.deposit_amount if lease else property.rent_amount)),
        field("due_day", "Jour de paiement", "select", True,
              value=lease.due_day if lease else property.due_day, options=days()),
        list_field("clauses", "Clauses particulières (facultatif)",
                   item_placeholder="Ex. Pas d'animaux de compagnie", add_label="Ajouter une clause",
                   suggestions=["Pas d'animaux de compagnie", "Pas de tapage nocturne",
                                "Interdiction de fumer à l'intérieur"],
                   value=clause_lines(lease.terms_text) if lease else []),
    ]


@screen("biens/<int:property_id>/contrat/nouveau")
def create_screen(request, property_id):
    property = owned_property(request.user, property_id)
    return page("bail_creation", "Créer le contrat", [
        progress(50), card("Bien", lines=[property.name]),
        submission("bail", lease_fields(property), f"properties/{property.pk}/leases", label="Continuer", cancel=True),
    ], subtitle="Étape 1 sur 2 · Conditions")


@screen("baux/<int:lease_id>/modifier")
def edit_screen(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    return page("bail_modification", "Modifier le bail", [
        text(lease.property.name, "subtitle"),
        submission("bail", lease_fields(lease.property, lease), f"leases/{lease.pk}", method="PUT", cancel=True),
    ])


def contract_elements(lease):
    return [
        text(value, "subtitle" if style in {"section", "article"} else "body")
        for value, style in contract_blocks(lease)
    ]


def summary(lease):
    data = contract_data(lease)
    start, end = (date_fr(date.fromisoformat(data[key])) for key in ("start_date", "end_date"))
    return card(data["property"]["name"], subtitle=lease.get_status_display(),
                lines=[f"{montant(data['rent_amount'])} par mois", f"Du {start} au {end}"])


def signature_link(lease, user):
    root = f"baux/{lease.pk}"
    if lease.status == Lease.Status.DRAFT:
        return link("Continuer", f"{root}/relecture")
    if lease.status == Lease.Status.PENDING_SIGNATURE:
        if not lease.leasesignature_set.filter(role=party_role(lease, user), version=lease.version).exists():
            return link("Signer le contrat", f"{root}/signature")
        return text("Votre signature est enregistrée.")
    return None


def lease_actions(lease, user):
    root = f"baux/{lease.pk}"
    actions = []
    if signature := signature_link(lease, user):
        actions.append(signature)
    if (lease.status in {Lease.Status.DRAFT, Lease.Status.PENDING_SIGNATURE}
        or lease.leasedocument_set.filter(version=lease.version).exists()):
        actions.append(link("Voir le contrat", f"{root}/apercu", "secondary"))
    return actions


@screen("mon-contrat")
def tenant_contract(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    leases = party_leases(request.user).exclude(status=Lease.Status.ENDED)
    lease = leases.filter(status=Lease.Status.ACTIVE).first() or leases.order_by("-created_at", "-pk").first()
    elements = [summary(lease), *lease_actions(lease, request.user)] if lease else [
        list_([], "Aucun contrat pour le moment."),
    ]
    return page("mon_contrat", "Mon contrat", elements, tenant=True, active="mon-contrat")


@screen("baux/<int:lease_id>")
def detail_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    elements = [summary(lease), text(TITLE, "title"), text(contract_subtitle(lease)), *contract_elements(lease),
                *lease_actions(lease, request.user)]
    if lease.status == Lease.Status.DRAFT:
        elements.append(link("Modifier le contrat", f"{root}/modifier", "secondary"))
    elif lease.status in {Lease.Status.ACTIVE, Lease.Status.ENDED}:
        elements.append(link("Historique des paiements", f"{root}/historique", "secondary"))
    return contract_page(request, "bail", "Détail du contrat", elements)


def contract_page(request, name, title, elements, **options):
    tenant = is_tenant(request.user)
    return page(name, title, elements, tenant=tenant, active="mon-contrat" if tenant else "biens", **options)


def preview_element(lease, *, exportable=True):
    if lease.status in {Lease.Status.DRAFT, Lease.Status.PENDING_SIGNATURE}:
        return pdf_viewer(f"/api/leases/{lease.pk}/preview", f"contrat-bail-{lease.pk}.pdf", exportable=exportable)
    document = current_document(lease)
    return pdf_viewer(f"/api/leases/{lease.pk}/pdf", f"contrat-bail-{lease.pk}.pdf",
                      sha256=document.sha256, exportable=exportable)


@screen("baux/<int:lease_id>/relecture")
def review_screen(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    return contract_page(request, "bail_relecture", "Relire le contrat", [
        preview_element(lease, exportable=False),
        link("Modifier", f"{root}/modifier", "secondary"),
        submission("envoi", [], f"leases/{lease.pk}/send", label="Envoyer pour signature", tone="primary"),
    ], subtitle="Étape 2 sur 2 · Relecture")


@screen("baux/<int:lease_id>/apercu")
def preview_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    return contract_page(request, "bail_apercu", "Contrat", [preview_element(lease)])


@screen("baux/<int:lease_id>/signature")
def signature_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    role = party_role(lease, request.user)
    check_signature(lease, role)
    subtitle = "Signature du bailleur" if role == LeaseSignature.Role.LANDLORD else "Signature du locataire"
    return contract_page(request, "bail_signature", "Signer le contrat", [
        summary(lease),
        link("Voir le contrat", f"{root}/apercu", "secondary"),
        {"type": "signature_pad", "key": "signature", "label": "Votre signature", "required": True},
        submission("signature", [], f"leases/{lease.pk}/sign", label="Valider ma signature", cancel=True),
    ], subtitle=subtitle, layout="focused")


@screen("baux/<int:lease_id>/pdf")
def pdf_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    current_document(lease)
    return contract_page(request, "bail_pdf", "Bail signé", [preview_element(lease)])
