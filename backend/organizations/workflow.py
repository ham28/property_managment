from secrets import token_urlsafe

from django import forms
from django.db import IntegrityError, transaction

from ui.elements import card, field, list_
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, link, navigate, page, submission, success

from .access import owned_organization, owned_organizations, require_owner
from .models import Organization, OrganizationMembership


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ("name", "description")


class InvitationForm(forms.Form):
    invited_name = forms.CharField(max_length=255)
    invited_phone = forms.CharField(max_length=32)


@screen("organisations")
def organizations_screen(request):
    cards = [
        card(organization.name, subtitle=organization.description, action=navigate(f"organisations/{organization.pk}"))
        for organization in owned_organizations(request.user).order_by("name", "pk")
    ]
    return page("organisations", "Organisations", [
        link("Créer une organisation", "organisations/nouvelle"), list_(cards, "Aucune organisation."),
    ])


@screen("organisations/nouvelle")
def create_screen(request):
    require_owner(request.user)
    return page("organisation_creation", "Nouvelle organisation", [
        submission("organisation", [field("name", "Nom", required=True),
            field("description", "Description", "textarea")], "organisations"),
    ])


@screen("organisations/<int:organization_id>")
def organization_screen(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    root = f"organisations/{organization.pk}"
    return page("organisation", organization.name, [
        link("Biens", f"{root}/biens"), link("Locataires", f"{root}/locataires"),
    ])


@screen("organisations/<int:organization_id>/locataires")
def tenants_screen(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    tenants = organization.organizationmembership_set.filter(
        role=OrganizationMembership.Role.TENANT, removed_at__isnull=True,
    ).order_by("invited_name", "pk")
    cards = []
    for tenant in tenants:
        lines = [f"Code d’invitation · {tenant.invitation_code}"] if tenant.invitation_code else []
        cards.append(card(tenant.invited_name, subtitle=tenant.invited_phone, lines=lines, badge={
            "label": "Inscrit" if tenant.joined_at else "Invité",
            "tone": "success" if tenant.joined_at else "neutral",
        }))
    return page("locataires", "Locataires", [
        link("Inviter un locataire", f"organisations/{organization.pk}/locataires/invitation"),
        list_(cards, "Aucun locataire."),
    ])


@screen("organisations/<int:organization_id>/locataires/invitation")
def invite_screen(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    return page("invitation", "Inviter un locataire", [
        submission("invitation", [field("invited_name", "Nom", required=True),
            field("invited_phone", "Téléphone", "phone", True)],
            f"organisations/{organization.pk}/locataires", label="Générer le code"),
    ])


@endpoint("POST")
def create_organization(request):
    require_owner(request.user)
    bound = OrganizationForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    organization = bound.save(commit=False)
    organization.owner = request.user
    organization.save()
    return success("Organisation créée.", f"organisations/{organization.pk}")


@endpoint("POST")
def invite(request, organization_id):
    organization = owned_organization(request.user, organization_id)
    bound = InvitationForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    data = bound.cleaned_data
    try:
        with transaction.atomic():
            OrganizationMembership.objects.create(
                organization=organization, role=OrganizationMembership.Role.TENANT,
                invitation_code=token_urlsafe(24), **data,
            )
    except IntegrityError:
        if organization.organizationmembership_set.filter(
            invited_phone=data["invited_phone"], removed_at__isnull=True,
        ).exists():
            return invalid({"invited_phone": "Ce numéro figure déjà dans l’organisation."})
        raise
    return success("Invitation créée.", f"organisations/{organization.pk}/locataires")
