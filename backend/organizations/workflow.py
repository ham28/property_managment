from secrets import randbelow, token_urlsafe

from django import forms
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404

from ui.elements import button, card, field, steps
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, link, page, submission, success

from .access import owned_organization, owned_organizations, owned_property, require_owner
from .models import Organization, OrganizationMembership


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ("name", "description")


class InvitationForm(forms.Form):
    invited_name = forms.CharField(max_length=255)
    invited_phone = forms.CharField(max_length=32)

    def clean_invited_phone(self):
        return "".join(self.cleaned_data["invited_phone"].split())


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


@endpoint("POST")
def invite(request, organization_id):
    return save_invitation(request, owned_organization(request.user, organization_id))


def save_invitation(request, organization, property=None):
    bound = InvitationForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    data = bound.cleaned_data
    try:
        with transaction.atomic():
            invitation = OrganizationMembership.objects.create(
                organization=organization, role=OrganizationMembership.Role.TENANT,
                invitation_code=f"bien:{property.pk}:{randbelow(1000000):06d}" if property else token_urlsafe(24), **data,
            )
    except IntegrityError:
        if organization.organizationmembership_set.filter(
            invited_phone=data["invited_phone"], removed_at__isnull=True,
        ).exists():
            return invalid({"invited_phone": "Ce numéro est déjà associé à un locataire."})
        raise
    return success("Invitation créée.", f"invitations/{invitation.pk}" if property else "biens")


@screen("biens/<int:property_id>/locataires/nouveau")
def property_invite_screen(request, property_id):
    property = owned_property(request.user, property_id)
    return page("invitation", "Ajouter un locataire", [
        steps("Comment ça marche", [
            "1. Vous saisissez son nom et son numéro.",
            "2. Un code d'invitation est créé.",
            "3. Le locataire crée son compte avec ce code et retrouve son contrat.",
        ]),
        submission("invitation", [field("invited_name", "Nom complet", required=True),
            field("invited_phone", "Téléphone", "phone", True, hint="Il utilisera ce numéro pour se connecter.")],
            f"biens/{property.pk}/locataires", label="Créer l'invitation", cancel=True),
    ], subtitle=f"Pour : {property.name}")


@endpoint("POST")
def invite_property(request, property_id):
    property = owned_property(request.user, property_id)
    return save_invitation(request, property.organization, property)


@screen("invitations/<int:invitation_id>")
def invitation_screen(request, invitation_id):
    invitation = get_object_or_404(OrganizationMembership, pk=invitation_id,
        organization__in=owned_organizations(request.user), role=OrganizationMembership.Role.TENANT,
        removed_at__isnull=True, joined_at__isnull=True, invitation_code__startswith="bien:")
    _, property_id, code = invitation.invitation_code.split(":")
    property = owned_property(request.user, property_id)
    if property.organization_id != invitation.organization_id:
        raise Http404
    return page("code_invitation", "Invitation créée", [
        card("Code d'invitation", amount=f"{code[:3]} {code[3:]}",
             lines=[f"À donner à {invitation.invited_name}", invitation.invited_phone]),
        button("Partager le code", {"type": "share",
            "text": f"Votre code d'invitation : {code}. Créez votre compte dans l'application Gestion locative."}, pinned=True),
        link("Terminé", f"biens/{property.pk}"),
    ], layout="centered")
