from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.utils.timezone import now
from rest_framework.authtoken.models import Token

from organizations.access import TENANT_GROUP
from organizations.models import OrganizationMembership
from ui.elements import field, screen_response
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, link, submission, success

from .models import Account


class LoginForm(forms.Form):
    phone = forms.CharField(max_length=32)
    password = forms.CharField(strip=False, max_length=128)


class RegisterForm(LoginForm):
    full_name = forms.CharField(max_length=255)
    email = forms.EmailField(required=False)
    invitation_code = forms.CharField(required=False, max_length=64)


def credentials():
    return [field("phone", "Téléphone", "phone", True),
            field("password", "Mot de passe", "password", True)]


@screen("login")
def login_screen(request):
    return screen_response("login", "Connexion", [
        submission("login", credentials(), "auth/login", label="Se connecter"),
        link("Créer un compte", "register"),
    ])


@screen("register")
def register_screen(request):
    return screen_response("register", "Inscription", [
        submission("register", [field("full_name", "Nom complet", required=True), *credentials(),
            field("email", "Courriel"), field("invitation_code", "Code d’invitation",
                hint="Renseignez le code reçu si vous êtes locataire.")], "auth/register", label="Créer le compte"),
        link("Se connecter", "login"),
    ])


@endpoint("POST", public=True)
def login(request):
    bound = LoginForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    account = authenticate(request, **bound.cleaned_data)
    if account is None:
        return invalid({"password": "Téléphone ou mot de passe incorrect."})
    token, _ = Token.objects.get_or_create(user=account)
    return success("Connexion réussie.", "home", token=token)


@endpoint("POST", public=True)
def register(request):
    bound = RegisterForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    data = bound.cleaned_data
    code = data.pop("invitation_code")
    data["email"] = data["email"] or None
    try:
        with transaction.atomic():
            if code:
                accepted = OrganizationMembership.objects.filter(
                    invitation_code=code, invited_phone=data["phone"], organization__deleted_at__isnull=True,
                    account__isnull=True, joined_at__isnull=True, removed_at__isnull=True,
                    role=OrganizationMembership.Role.TENANT,
                )
                account = Account.objects.create_user(**data)
                if not accepted.update(account=account, invitation_code=None, joined_at=now()):
                    transaction.set_rollback(True)
                    return invalid({"invitation_code": "Code invalide pour ce numéro de téléphone."})
                group, _ = Group.objects.get_or_create(name=TENANT_GROUP)
                account.groups.add(group)
            else:
                account = Account.objects.create_user(**data)
            token = Token.objects.create(user=account)
    except IntegrityError:
        if Account.objects.filter(phone=data["phone"]).exists():
            return invalid({"phone": "Ce numéro est déjà utilisé."})
        raise
    return success("Compte créé.", "home", token=token)
