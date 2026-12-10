from django import forms
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils.timezone import now

from accounts.models import Account
from accounts.workflow import RegisterForm, account_fields, accounts_with_phone
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, page, remember, replayed, submission, success

from .access import TENANT_GROUP, owned_organization, owned_property, require_owner
from .models import Organization, OrganizationMembership, TenantProfile


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ("name", "description")


@endpoint("POST")
def create_organization(request):
    require_owner(request.user)
    bound = OrganizationForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    organization = bound.save(commit=False)
    organization.owner = request.user
    organization.save()
    return success("Espace créé.", "biens")


@screen("biens/<int:property_id>/locataires/nouveau")
def tenant_create_screen(request, property_id):
    property = owned_property(request.user, property_id)
    return page("creation_locataire", "Ajouter un locataire", [
        submission("locataire", account_fields("Donnez-lui ce numéro et ce mot de passe pour qu'il se connecte."),
                   f"organisations/{property.organization_id}/locataires?bien={property.pk}",
                   label="Créer le compte", cancel=True),
    ], subtitle="Vous lui donnerez son numéro et son mot de passe.")


@endpoint("POST")
def create_tenant(request, organization_id):
    if replayed(request):
        return success("Compte créé.", "biens")
    organization = owned_organization(request.user, organization_id)
    properties = organization.property_set.filter(archived_at__isnull=True)
    property_id = request.query_params.get("bien", request.data.get("property_id"))
    if property_id is not None:
        try:
            property_id = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(property_id)
        except forms.ValidationError:
            return invalid({"property_id": "Sélectionnez un bien valide."})
        property = get_object_or_404(properties, pk=property_id)
    else:
        property = properties.order_by("pk").first()

    bound = RegisterForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    data = bound.cleaned_data
    if accounts_with_phone(data["phone"]).exists():
        return invalid({"phone": "Ce numéro est déjà utilisé."})
    try:
        with transaction.atomic():
            account = Account.objects.create_user(**data)
            memberships = organization.organizationmembership_set
            identity = {"account": account, "joined_at": now(), "invited_name": account.full_name}
            if not memberships.filter(invited_phone=account.phone, role=OrganizationMembership.Role.TENANT,
                                      account__isnull=True, joined_at__isnull=True,
                                      removed_at__isnull=True).update(**identity):
                memberships.create(role=OrganizationMembership.Role.TENANT, invited_phone=account.phone, **identity)
            TenantProfile.objects.create(membership=memberships.get(account=account, removed_at__isnull=True))
            group, _ = Group.objects.get_or_create(name=TENANT_GROUP)
            account.groups.add(group)
    except IntegrityError:
        if (Account.objects.filter(phone=data["phone"]).exists()
            or organization.organizationmembership_set.filter(invited_phone=data["phone"], removed_at__isnull=True).exists()):
            return invalid({"phone": "Ce numéro est déjà utilisé."})
        raise
    remember(request)
    return success(f"Compte de {account.full_name} créé.", f"biens/{property.pk}" if property else "biens")
