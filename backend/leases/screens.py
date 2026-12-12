from config.time import today as current_day
from rest_framework.exceptions import PermissionDenied

from organizations.access import is_tenant, owned_property
from ui.elements import alert, card, container, field, list_, list_field, pdf_viewer, progress, row, text
from ui.format import date_fr, montant
from ui.inputs import MONEY, RENT, days
from ui.registry import screen
from ui.workflow import command_button, link, page, pending_badge, submission

from .access import draft_lease, eligible_tenants, party_lease, party_leases, party_role
from .contract import TITLE, contract_blocks, contract_subtitle
from .lifecycle import SIGNED, add_months, can_renew, lease_alert, lease_period, refresh_lease_statuses, status_badge, termination_card
from .models import Lease, LeaseSignature
from .snapshot import clause_lines, contract_data
from .views import check_signature, current_document


def lease_fields(property, lease=None, selected_tenant=None):
    options = [{"value": member.pk, "label": member.account.full_name}
               for member in eligible_tenants(property).select_related("account").order_by("invited_name", "pk")]
    fixed, open_ = ({"key": "duration", "equals": value} for value in ("fixed", "open"))
    return [
        field("tenant", "Locataire", "select", True,
              value=lease.tenant_id if lease else selected_tenant if selected_tenant in [option["value"] for option in options]
              else options[0]["value"] if len(options) == 1 else None,
              options=options),
        field("start_date", "Début du contrat", "date", True, value=lease.start_date.isoformat() if lease else None),
        field("duration", "Durée du contrat", "segmented", True, value="open" if lease and not lease.end_date else "fixed",
              options=[{"value": "fixed", "label": "Date de fin précise"},
                       {"value": "open", "label": "Durée indéterminée"}]),
        field("end_date", "Fin du contrat", "date", True, visible_when=fixed,
              value=lease.end_date.isoformat() if lease and lease.end_date else None),
        field("notice_months", "Préavis pour mettre fin au contrat", "select", True, visible_when=open_,
              value=lease.notice_months if lease else 1, hint="Délai à respecter par le locataire et le propriétaire.",
              options=[{"value": n, "label": f"{n} mois"} for n in range(1, 7)]),
        field("end_conditions", "Conditions de fin (facultatif)", "textarea", visible_when=open_,
              value=lease.end_conditions if lease else None,
              placeholder="Ex. Le propriétaire peut reprendre le logement pour y habiter."),
        row(field("rent_amount", "Loyer (Ar)", "money", True, value=lease.rent_amount if lease else property.rent_amount,
                  validation=RENT),
            field("deposit_amount", "Caution (Ar)", "money", True, value=lease.deposit_amount if lease else property.rent_amount,
                  validation=MONEY)),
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
    selected = request.query_params.get("locataire")
    selected = int(selected) if selected and selected.isdigit() else None
    return page("bail_creation", "Créer le contrat", [
        progress(50), card("Bien", lines=[property.name]),
        submission("bail", lease_fields(property, selected_tenant=selected), f"properties/{property.pk}/leases",
                   label="Continuer", offline=True, cancel=True),
    ], subtitle="Étape 1 sur 2 · Conditions")


@screen("baux/<int:lease_id>/modifier")
def edit_screen(request, lease_id):
    lease = draft_lease(request.user, lease_id)
    return page("bail_modification", "Modifier le bail", [
        text(lease.property.name, "subtitle"),
        submission("bail", lease_fields(lease.property, lease), f"leases/{lease.pk}", method="PUT",
                   offline=True, cancel=True),
    ])


def contract_elements(lease):
    return [
        text(value, "subtitle" if style in {"section", "article"} else "body")
        for value, style in contract_blocks(lease)
    ]


def summary(lease):
    data = contract_data(lease)
    period = (f"Du {date_fr(lease.start_date)} au {date_fr(lease.termination_date)} (congé)"
              if lease.status == Lease.Status.NOTICE else lease_period(lease).capitalize())
    return card(data["property"]["name"], badge=status_badge(lease),
                lines=[f"{montant(data['rent_amount'])} par mois", period])


def notice_response_controls(lease, account, *, pinned=True, optimistic=None):
    if (lease.status != Lease.Status.NOTICE or lease.termination_state != Lease.TerminationState.PENDING
            or lease.terminated_by_id == account.pk):
        return []
    name = lease.landlord.full_name if lease.terminated_by_id == lease.tenant.account_id else lease.tenant.account.full_name
    root = f"baux/{lease.pk}/conge"
    return [command_button("Accepter le congé", f"{root}/accepter", message=f"Accepter le congé de {name} ?",
                           offline=True, pinned=pinned, optimistic=optimistic),
            link("Refuser", f"{root}/refuser", "danger_outline", pinned=pinned)]


def ending_actions(lease, today):
    root = f"baux/{lease.pk}"
    actions = []
    if lease.status == Lease.Status.ACTIVE:
        actions.append(link("Donner congé", f"{root}/conge", "danger_outline"))
    if can_renew(lease, today):
        actions.append(command_button("Renouveler le contrat", f"{root}/renouveler", offline=True))
    if lease.status == Lease.Status.EXPIRED:
        actions.append(command_button("Terminer le contrat", f"{root}/terminer", "secondary"))
    return actions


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


def lease_group(lease, today, account, index):
    elements = []
    if banner := lease_alert(lease, today, account):
        elements.append(banner)
    if details := termination_card(lease):
        elements.append(details)
    badge_index = len(elements)
    elements.append(summary(lease))
    elements.extend(lease_actions(lease, account))
    path = f"/elements/{index}/children/{badge_index}/badge"
    elements.extend(notice_response_controls(lease, account, pinned=False, optimistic=pending_badge(path)))
    if lease.status == Lease.Status.ACTIVE:
        elements.append(link("Donner congé", f"baux/{lease.pk}/conge", "danger_outline"))
    return elements


@screen("mon-contrat")
def tenant_contract(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    today = current_day()
    leases = party_leases(request.user)
    refresh_lease_statuses(leases, today)
    ordered = list(leases.order_by("-created_at", "-pk"))
    ordered.sort(key=lambda lease: lease.status != Lease.Status.ACTIVE)
    elements = [container(lease_group(lease, today, request.user, index))
                for index, lease in enumerate(ordered)]
    if not ordered:
        elements.append(list_([], "Aucun contrat pour le moment."))
    return page("mon_contrat", "Mon contrat", elements, tenant=True, active="mon-contrat")


@screen("baux/<int:lease_id>")
def detail_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    root = f"baux/{lease.pk}"
    elements = [summary(lease), text(TITLE, "title"), text(contract_subtitle(lease)), *contract_elements(lease),
                *lease_actions(lease, request.user)]
    if lease.status == Lease.Status.DRAFT:
        elements.append(link("Modifier le contrat", f"{root}/modifier", "secondary"))
    elif lease.status in SIGNED:
        elements.append(link("Historique des paiements", f"{root}/historique", "secondary"))
    return contract_page(request, "bail", "Détail du contrat", elements)


def contract_page(request, name, title, elements, **options):
    tenant = is_tenant(request.user)
    return page(name, title, elements, tenant=tenant, active="mon-contrat" if tenant else "biens", **options)


@screen("baux/<int:lease_id>/conge")
def notice_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    if lease.status != Lease.Status.ACTIVE:
        raise PermissionDenied("Ce bail est verrouillé.")
    tenant = party_role(lease, request.user) == LeaseSignature.Role.TENANT
    earliest = add_months(current_day(), lease.notice_months)
    subject = "Votre propriétaire sera prévenu" if tenant else "Le locataire sera prévenu"
    return contract_page(request, "conge", "Donner congé", [
        alert(f"Préavis : {lease.notice_months} mois",
              "Les loyers restent dus " + ("jusqu'à votre départ." if tenant else "jusqu'au départ du locataire."),
              tone="warning"),
        text(f"{subject} tout de suite. La date de votre demande est enregistrée comme preuve."),
        submission("conge", [
            field("departure_date", "Date de départ", "date", True, value=earliest.isoformat(),
                  hint=f"Au plus tôt le {date_fr(earliest)}"),
            field("reason", "Motif (facultatif)", "textarea", placeholder="Ex. Déménagement pour le travail"),
        ], f"baux/{lease.pk}/conge", label="Envoyer mon congé" if tenant else "Envoyer le congé",
            tone="danger", offline=True, cancel=True),
    ], subtitle=lease.property.name)


@screen("baux/<int:lease_id>/conge/refuser")
def refuse_notice_screen(request, lease_id):
    lease = party_lease(request.user, lease_id)
    if (lease.status != Lease.Status.NOTICE or lease.termination_state != Lease.TerminationState.PENDING
            or lease.terminated_by_id == request.user.pk):
        raise PermissionDenied("Aucun congé à traiter.")
    author = "Le propriétaire" if lease.terminated_by_id == lease.landlord_id else "Le locataire"
    return contract_page(request, "refus_conge", "Refuser le congé", [
        submission("refus_conge", [field("reason", "Motif", "textarea", True, placeholder="Expliquez pourquoi…",
                  hint=f"{author} verra ce message."),
            {"type": "chips", "fills": "reason", "items": ["Date non adaptée", "Préavis non respecté",
                                                                  "Loyers à régler avant le départ"]}],
            f"baux/{lease.pk}/conge/refuser", label="Refuser le congé", tone="danger", offline=True, cancel=True),
    ], subtitle=lease.tenant.account.full_name if lease.terminated_by_id == lease.tenant.account_id else lease.landlord.full_name)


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
        submission("envoi", [], f"leases/{lease.pk}/send", label="Envoyer pour signature", tone="primary", offline=True),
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
