from config.time import today as current_day
from django import forms
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.timezone import now

from leases.models import Lease
from leases.lifecycle import LIVE, can_renew, current_contract, lease_alert, lease_period, refresh_lease_statuses, status_badge, termination_card
from leases.screens import ending_actions, notice_response_controls
from organizations.access import (
    active_tenants, get_or_create_default_organization, is_tenant, owned_organization, owned_organizations, owned_property,
)
from organizations.dossier import Status as ProfileStatus, dossier_card
from payments.services import RentDueState, rent_due_state
from payments.workflow import due_history
from ui.elements import button, card, field, list_, row, text
from ui.format import date_fr, montant
from ui.inputs import RENT, ROOMS, SURFACE, MoneyField, days
from ui.registry import screen
from ui.workflow import DASHBOARD, command_button, endpoint, form_errors, image_file, invalid, link, navigate, page, photo, remember, replayed, submission, success

from .inventory import inventory_locked, lock_inventory, require_editable_inventory
from .models import Property, PropertyItem


class PropertyForm(forms.ModelForm):
    rent_amount = MoneyField(RENT, min_value=1)
    surface_m2 = MoneyField(SURFACE, required=False)
    rooms = MoneyField(ROOMS, required=False)

    class Meta:
        model = Property
        fields = ("name", "kind", "address", "description", "rent_amount", "due_day", "furnished", "surface_m2", "rooms")


class ItemForm(forms.ModelForm):
    class Meta:
        model = PropertyItem
        fields = ("label", "description", "entry_photo")


@screen("biens")
def properties_screen(request):
    get_or_create_default_organization(request.user)
    properties = Property.objects.filter(organization__in=owned_organizations(request.user),
                                         archived_at__isnull=True).order_by("name", "pk")
    return page("biens", "Mes biens", [
        list_([property_card(item) for item in properties], "Aucun bien pour le moment. Ajoutez votre premier bien."),
        link("+ Ajouter un bien", "biens/nouveau", pinned=True),
    ])


def current_lease(item):
    leases = item.lease_set.all()
    refresh_lease_statuses(leases, current_day())
    return current_contract(leases.exclude(status__in=[Lease.Status.ENDED, Lease.Status.EXPIRED, Lease.Status.CANCELLED]),
                            pending_first=True)


def property_card(item):
    lease = current_lease(item)
    tenant = lease.tenant if lease and lease.status in LIVE else None
    rent = lease.rent_amount if tenant else item.rent_amount
    badge = None
    lines = None
    if lease and lease.status == Lease.Status.NOTICE and lease.termination_state == Lease.TerminationState.ACCEPTED:
        badge = {"label": f"Disponible dès le {date_fr(lease.termination_date)}", "tone": "success"}
        lines = [f"Départ de {tenant.account.full_name} le {date_fr(lease.termination_date)} · {montant(rent)} par mois"]
    elif lease is None:
        badge = {"label": "Disponible", "tone": "success"}
    if lease and lease.status == Lease.Status.ACTIVE:
        today = current_day()
        due = lease.rentdue_set.filter(period=f"{today:%Y-%m}").first()
        if due:
            state, _ = rent_due_state(due, today)
            label, tone = {
                RentDueState.PAID: ("Loyer payé", "success"), RentDueState.PENDING: ("À payer", "warning"),
                RentDueState.LATE: ("En retard", "error"),
            }[state]
            badge = {"label": label, "tone": tone}
    root = f"biens/{item.pk}"
    return card(item.name, lines=lines or [f"Locataire : {tenant.invited_name} · {montant(rent)} par mois"
                if tenant else "Aucun locataire pour le moment"], badge=badge,
                buttons=None if tenant else [link("Ajouter un locataire", f"{root}/locataires/nouveau", "secondary")],
                action=navigate(root))


@screen("biens/<int:property_id>")
def property_screen(request, property_id):
    item = owned_property(request.user, property_id)
    lease = current_lease(item)
    locked = inventory_locked(item)
    inventory = [
        card(entry.label, subtitle=entry.description,
             image_url=f"/api/biens/{item.pk}/elements/{entry.pk}/photo" if entry.entry_photo else None,
             action=None if locked else navigate(f"biens/{item.pk}/elements/{entry.pk}/modifier"))
        for entry in item.propertyitem_set.order_by("created_at", "pk")
    ]
    root = f"biens/{item.pk}"
    ongoing = set(item.lease_set.filter(status__in=LIVE)
                  .values_list("tenant_id", flat=True))
    tenants = active_tenants(item.organization_id).select_related("account").order_by("account__full_name", "pk")
    return page("bien", item.name, [
        *([card("Logement disponible", lines=[f"Départ de {lease.tenant.account.full_name} le {date_fr(lease.termination_date)}"],
                badge={"label": f"Disponible dès le {date_fr(lease.termination_date)}", "tone": "success"})]
          if lease and lease.status == Lease.Status.NOTICE and lease.termination_state == Lease.TerminationState.ACCEPTED
          else [card("Disponible", badge={"label": "Disponible", "tone": "success"})] if lease is None else []),
        text("Locataires", "label"),
        list_([card(tenant.account.full_name, lines=[tenant.account.phone] +
                    ([f"Départ de {tenant.account.full_name} le {date_fr(lease.termination_date)}"]
                     if lease and lease.tenant_id == tenant.pk and lease.status == Lease.Status.NOTICE
                     and lease.termination_state == Lease.TerminationState.ACCEPTED else []),
                    badge=({"label": f"Disponible dès le {date_fr(lease.termination_date)}", "tone": "success"}
                           if lease and lease.tenant_id == tenant.pk and lease.status == Lease.Status.NOTICE
                           and lease.termination_state == Lease.TerminationState.ACCEPTED else
                           {"label": "Contrat en cours", "tone": "success"} if tenant.pk in ongoing else None),
                    action=navigate(f"{root}/locataires/{tenant.pk}"))
               for tenant in tenants], "Aucun locataire pour le moment."),
        link("Ajouter un locataire", f"{root}/locataires/nouveau", "secondary"),
        text("État des lieux", "label"), list_(inventory, "Aucun élément."),
        text("L’état des lieux est verrouillé.") if locked else link("Ajouter un élément", f"{root}/elements/nouveau"),
        text("Contrat", "label"),
        *([text(lease.get_status_display()), link("Voir le contrat", f"baux/{lease.pk}")] if lease else
          [link("Créer le contrat", f"{root}/contrat/nouveau")]),
        link("Modifier le bien", f"{root}/modifier", "secondary"),
        command_button("Supprimer le bien", f"{root}/archiver", "danger_outline", offline=True,
                       message=f"Supprimer {item.name} ? Le bien sera retiré de la liste, son historique est conservé."),
    ], subtitle=item.address)


@screen("biens/<int:property_id>/locataires/<int:membership_id>")
def property_tenant_screen(request, property_id, membership_id):
    if is_tenant(request.user):
        raise Http404
    item = owned_property(request.user, property_id)
    tenant = get_object_or_404(active_tenants(item.organization_id).select_related("account", "profile"), pk=membership_id)
    today = current_day()
    leases = item.lease_set.filter(tenant=tenant)
    refresh_lease_statuses(leases, today)
    lease = current_contract(leases.exclude(status=Lease.Status.DRAFT, renewed_from__isnull=False), pending_first=True)
    root = f"biens/{item.pk}/locataires/{tenant.pk}"
    phone = tenant.account.phone
    profile = getattr(tenant, "profile", None)
    dossier = dossier_card(profile, root)
    pending = profile and profile.status == ProfileStatus.PENDING
    elements = []
    if lease:
        if banner := lease_alert(lease, today, request.user):
            if can_renew(lease, today):
                action = command_button("Renouveler le contrat", f"baux/{lease.pk}/renouveler")
                banner["action"] = {**action["action"], "label": action["label"]}
            elements.append(banner)
        if details := termination_card(lease):
            elements.append(details)
        elements.extend(notice_response_controls(lease, request.user))
    elements.append({"type": "row", "children": [
        button("Appeler", {"type": "call", "phone": phone}, "secondary"),
        button("SMS", {"type": "sms", "phone": phone}, "secondary"),
    ]})
    if dossier and pending:
        elements.append(dossier)
    if lease:
        period = lease_period(lease).capitalize() if lease.end_date else "Durée indéterminée"
        elements.append(card("Contrat", lines=[period], badge=status_badge(lease),
                             amount=montant(lease.rent_amount), buttons=[
                                 link("Voir le contrat", f"baux/{lease.pk}/apercu", "secondary"),
                                 *ending_actions(lease, today),
                             ]))
    else:
        elements.extend([text("Aucun contrat pour ce locataire."),
                         link("Créer le contrat", f"biens/{item.pk}/contrat/nouveau?locataire={tenant.pk}")])
    if dossier and not pending:
        elements.append(dossier)
    if lease:
        elements.extend(due_history(lease, heading="Historique des paiements"))
    return page("fiche_locataire", tenant.account.full_name, elements,
                subtitle=f"{item.name} · {phone}", active=DASHBOARD)


@endpoint("POST")
@transaction.atomic
def archive_property(request, property_id):
    item = owned_property(request.user, property_id)
    lock_inventory(item.pk)
    if inventory_locked(item):
        message = "Terminez d'abord le contrat."
        return invalid({"__all__": message}, message=message)
    item.archived_at = now()
    item.save(update_fields=["archived_at"])
    return success("Bien supprimé.", "biens")


def property_fields(item=None):
    return [
        field("name", "Nom du bien", required=True, value=item.name if item else None,
              placeholder="Ex. Appartement Ambohimanarina"),
        field("kind", "Type", "select", True, value=item.kind if item else None,
              options=[{"value": value, "label": label} for value, label in reversed(Property.Kind.choices)]),
        field("furnished", "Logement meublé", "switch", value=item.furnished if item else False),
        field("address", "Adresse", required=True, value=item.address if item else None, placeholder="Quartier, ville"),
        row(field("rent_amount", "Loyer (Ar)", "money", True, value=item.rent_amount if item else None,
                  placeholder="650 000", validation=RENT),
            field("due_day", "Jour de paiement", "select", True, value=item.due_day if item else None, options=days())),
        row(field("surface_m2", "Surface (m²)", "number", value=item.surface_m2 if item else None,
                  placeholder="Facultatif", validation=SURFACE),
            field("rooms", "Pièces", "number", value=item.rooms if item else None, placeholder="Facultatif", validation=ROOMS)),
        field("description", "Description (facultatif)", "textarea", value=item.description if item else None,
              placeholder="Ex. Séjour, 2 chambres, cuisine"),
    ]


@screen("biens/nouveau")
def property_create_screen(request):
    organization = get_or_create_default_organization(request.user)
    return page("bien_creation", "Ajouter un bien", [
        submission("bien", property_fields(), f"organisations/{organization.pk}/biens", label="Ajouter le bien",
                   offline=True, cancel=True),
    ])


@screen("biens/<int:property_id>/modifier")
def property_edit_screen(request, property_id):
    item = owned_property(request.user, property_id)
    return page("bien_modification", "Modifier le bien", [
        submission("bien", property_fields(item), f"biens/{item.pk}", method="PUT", offline=True, cancel=True),
    ])


@screen("biens/<int:property_id>/elements/nouveau")
@screen("biens/<int:property_id>/elements/<int:item_id>/modifier")
def item_screen(request, property_id, item_id=None):
    property = owned_property(request.user, property_id)
    require_editable_inventory(property)
    entry = get_object_or_404(property.propertyitem_set, pk=item_id) if item_id is not None else None
    endpoint_path = f"biens/{property.pk}/elements"
    return page("element_modification" if entry else "element_creation", "État des lieux", [
        photo("entry_photo", "Photo (facultatif)", hint="La photo sert de preuve de l'état à l'entrée."),
        submission("element", [field("label", "Élément", required=True, value=entry.label if entry else None,
                                     placeholder="Ex. Fenêtre du séjour"),
            field("description", "Description de l'état", "textarea", value=entry.description if entry else None,
                  placeholder="Ex. Deux battants. Vitrage intact.")],
            f"{endpoint_path}/{entry.pk}" if entry else endpoint_path, method="PUT" if entry else "POST",
            label="Enregistrer" if entry else "Ajouter à l'état des lieux", offline=True, cancel=True),
    ], subtitle="Modifier un élément du bien" if entry else "Ajouter un élément du bien")


def save_property(request, item):
    data = request.data.copy()
    if item.pk:
        for key in ("furnished", "surface_m2", "rooms"):
            if key not in data:
                data[key] = getattr(item, key)
    bound = PropertyForm(data, instance=item)
    if not bound.is_valid():
        return form_errors(bound)
    bound.save()
    return success("Bien enregistré.", f"biens/{item.pk}")


@endpoint("POST")
def create_property(request, organization_id):
    if replayed(request):
        return success("Bien enregistré.", "biens")
    organization = owned_organization(request.user, organization_id)
    response = save_property(request, Property(organization=organization))
    if response.status_code == 200:
        remember(request)
    return response


@endpoint("PUT")
def update_property(request, property_id):
    return save_property(request, owned_property(request.user, property_id))


@endpoint("POST")
def create_item(request, property_id):
    if replayed(request):
        return success("Élément ajouté.", f"biens/{property_id}")
    response = save_item(request, property_id)
    if response.status_code == 200:
        remember(request)
    return response


@endpoint("PUT")
def update_item(request, property_id, item_id):
    return save_item(request, property_id, item_id)


def save_item(request, property_id, item_id=None):
    property = owned_property(request.user, property_id)
    with transaction.atomic():
        lock_inventory(property.pk)
        require_editable_inventory(property)
        entry = (get_object_or_404(property.propertyitem_set, pk=item_id)
                 if item_id is not None else PropertyItem(property=property))
        bound = ItemForm(request.data, request.FILES, instance=entry)
        if not bound.is_valid():
            return form_errors(bound)
        bound.save()
    return success("Élément modifié." if item_id is not None else "Élément ajouté.", f"biens/{property.pk}")


@endpoint("GET")
def item_photo(request, property_id, item_id):
    item = owned_property(request.user, property_id)
    entry = get_object_or_404(item.propertyitem_set, pk=item_id)
    return image_file(entry.entry_photo)
