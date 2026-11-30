from datetime import date

from rest_framework.exceptions import PermissionDenied

from organizations.access import is_tenant, owned_property
from ui.elements import card, field, list_, progress, row, text
from ui.format import date_fr, montant
from ui.inputs import days
from ui.registry import screen
from ui.workflow import link, page, submission

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .contract import TITLE, contract_blocks, contract_subtitle
from .models import Lease
from .snapshot import contract_data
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
        field("terms_text", "Clauses particulières (facultatif)", "textarea", value=lease.terms_text if lease else "",
              placeholder="Ex. Animaux acceptés"),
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


def lease_link(lease, user, *, pdf=False):
    root = f"baux/{lease.pk}"
    if lease.status == Lease.Status.DRAFT:
        return link("Continuer", f"{root}/signature")
    if lease.status == Lease.Status.PENDING_SIGNATURE:
        if not lease.leasesignature_set.filter(role=party_role(lease, user), version=lease.version).exists():
            return link("Signer le contrat", f"{root}/signature")
        return text("Votre signature est enregistrée.")
    if lease.status in {Lease.Status.ACTIVE, Lease.Status.ENDED}:
        if lease.leasedocument_set.filter(version=lease.version).exists():
            return link("Voir le contrat", f"{root}/pdf" if pdf else root)
    return text(lease.get_status_display())


@screen("mon-contrat")
def tenant_contract(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    leases = party_leases(request.user).exclude(status=Lease.Status.ENDED)
    lease = leases.filter(status=Lease.Status.ACTIVE).first() or leases.order_by("-created_at", "-pk").first()
    elements = [summary(lease), lease_link(lease, request.user, pdf=True)] if lease else [
        list_([], "Aucun contrat pour le moment."),
    ]
    return page("mon_contrat", "Mon contrat", elements, tenant=True, root=True)


@screen("baux/<int:lease_id>")
def detail_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    elements = [summary(lease), text(TITLE, "title"), text(contract_subtitle(lease)), *contract_elements(lease),
                lease_link(lease, request.user, pdf=True)]
    if lease.status == Lease.Status.DRAFT:
        elements.append(link("Modifier le contrat", f"{root}/modifier", "secondary"))
    elif lease.status in {Lease.Status.ACTIVE, Lease.Status.ENDED}:
        elements.append(link("Historique des paiements", f"{root}/historique", "secondary"))
    return page("bail", "Détail du contrat", elements)


@screen("baux/<int:lease_id>/signature")
def signature_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    elements = [progress(100), summary(lease), link("Lire le contrat complet", root, "secondary")]
    if lease.status == Lease.Status.DRAFT:
        elements.append(submission("envoi", [], f"leases/{lease.pk}/send",
                                   label="Envoyer pour signature", cancel=True))
    else:
        check_signature(lease, party_role(lease, request.user))
        elements.extend([
            {"type": "signature_pad", "key": "signature", "label": "Votre signature", "required": True},
            submission("signature", [], f"leases/{lease.pk}/sign", label="Valider ma signature", cancel=True),
        ])
    return page("bail_signature", "Signer le contrat", elements, subtitle="Étape 2 sur 2 · Signature")


@screen("baux/<int:lease_id>/pdf")
def pdf_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    document = current_document(lease)
    return page("bail_pdf", "Bail signé", [
        {"type": "pdf_viewer", "url": f"/api/leases/{lease.pk}/pdf", "sha256": document.sha256},
    ], tenant=request.user.pk != lease.landlord_id)
