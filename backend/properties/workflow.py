from django import forms
from django.shortcuts import get_object_or_404

from organizations.access import owned_leases, owned_organization, owned_property
from ui.elements import card, field, list_
from ui.format import montant
from ui.registry import screen
from ui.workflow import endpoint, form_errors, image_file, link, navigate, page, photo, submission, success

from .models import Property, PropertyItem


class PropertyForm(forms.ModelForm):
    class Meta:
        model = Property
        fields = ("name", "kind", "address", "description", "rent_amount", "due_day")


class ItemForm(forms.ModelForm):
    class Meta:
        model = PropertyItem
        fields = ("label", "description", "entry_photo")


@screen("organisations/<int:organization_id>/biens")
def properties_screen(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    properties = organization.property_set.filter(archived_at__isnull=True).order_by("name", "pk")
    return page("biens", f"Biens · {organization.name}", [
        link("Ajouter un bien", f"organisations/{organization.pk}/biens/nouveau"),
        list_([property_card(item) for item in properties], "Aucun bien."),
    ])


def property_card(item):
    return card(item.name, subtitle=item.get_kind_display(), lines=[item.address],
                action=navigate(f"biens/{item.pk}"))


@screen("biens/<int:property_id>")
def property_screen(request, property_id):
    item = owned_property(request.user, property_id)
    inventory = [
        card(entry.label, subtitle=entry.description,
             image_url=f"/api/biens/{item.pk}/elements/{entry.pk}/photo" if entry.entry_photo else None)
        for entry in item.propertyitem_set.order_by("created_at", "pk")
    ]
    histories = [
        link(f"Historique du bail · {lease.tenant.invited_name}", f"baux/{lease.pk}/historique")
        for lease in owned_leases(request.user).filter(property=item).select_related("tenant").order_by("pk")
    ]
    return page("bien", item.name, [
        card(item.get_kind_display(), subtitle=item.address, lines=[
            item.description, f"Loyer · {montant(item.rent_amount)}", f"Jour d’échéance · {item.due_day}",
        ]),
        link("Modifier le bien", f"biens/{item.pk}/modifier"),
        link("Ajouter un élément", f"biens/{item.pk}/elements/nouveau"),
        list_(inventory, "Aucun élément."), *histories,
    ])


def property_fields(item=None):
    return [
        field("name", "Nom", required=True, value=item.name if item else None),
        field("kind", "Type", "select", True, value=item.kind if item else None,
              options=[{"value": value, "label": label} for value, label in Property.Kind.choices]),
        field("address", "Adresse", required=True, value=item.address if item else None),
        field("description", "Description", "textarea", value=item.description if item else None),
        field("rent_amount", "Loyer (Ar)", "number", True, value=item.rent_amount if item else None),
        field("due_day", "Jour d’échéance", "number", True, value=item.due_day if item else None, hint="De 1 à 28."),
    ]


@screen("organisations/<int:organization_id>/biens/nouveau")
def property_create_screen(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    return page("bien_creation", "Nouveau bien", [
        submission("bien", property_fields(), f"organisations/{organization.pk}/biens"),
    ])


@screen("biens/<int:property_id>/modifier")
def property_edit_screen(request, property_id):
    item = owned_property(request.user, property_id)
    return page("bien_modification", "Modifier le bien", [
        submission("bien", property_fields(item), f"biens/{item.pk}", method="PUT"),
    ])


@screen("biens/<int:property_id>/elements/nouveau")
def item_screen(request, property_id):
    item = owned_property(request.user, property_id)
    return page("element_creation", "Nouvel élément", [
        photo("entry_photo", "Photo d’entrée"),
        submission("element", [field("label", "Libellé", required=True),
            field("description", "Description", "textarea")], f"biens/{item.pk}/elements"),
    ])


def save_property(request, item):
    bound = PropertyForm(request.data, instance=item)
    if not bound.is_valid():
        return form_errors(bound)
    bound.save()
    return success("Bien enregistré.", f"biens/{item.pk}")


@endpoint("POST")
def create_property(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    return save_property(request, Property(organization=organization))


@endpoint("PUT")
def update_property(request, property_id):
    return save_property(request, owned_property(request.user, property_id))


@endpoint("POST")
def create_item(request, property_id):
    item = owned_property(request.user, property_id)
    bound = ItemForm(request.data, request.FILES, instance=PropertyItem(property=item))
    if not bound.is_valid():
        return form_errors(bound)
    bound.save()
    return success("Élément ajouté.", f"biens/{item.pk}")


@endpoint("GET")
def item_photo(request, property_id, item_id):
    item = owned_property(request.user, property_id)
    entry = get_object_or_404(item.propertyitem_set, pk=item_id)
    return image_file(entry.entry_photo)
