from django import forms
from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from rest_framework.authtoken.models import Token

from organizations.access import get_or_create_default_organization
from ui.elements import field, link, menu, screen_response
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, navigate, submission, success

from .models import Account


class LoginForm(forms.Form):
    phone = forms.CharField(max_length=32)
    password = forms.CharField(strip=False, max_length=128)

    def clean_phone(self):
        return "".join(self.cleaned_data["phone"].split())


class RegisterForm(LoginForm):
    full_name = forms.CharField(max_length=255)

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not password.strip():
            raise forms.ValidationError("Saisissez un mot de passe.")
        return password


def account_fields(password_hint=None):
    return [
        field("full_name", "Nom complet", required=True, placeholder="Ex. Hery Rakoto"),
        field("phone", "Téléphone", "phone", True, placeholder="034 00 000 00"),
        field("password", "Mot de passe", "password", True, placeholder="Choisissez un mot de passe", hint=password_hint),
    ]


@screen("login")
def login_screen(request):
    return screen_response("login", "Gestion locative", [
        menu([{"label": "", "icon": "home", "action": navigate("login")}]),
        submission("login", [
            field("phone", "Téléphone", "phone", True, placeholder="034 00 000 00"),
            field("password", "Mot de passe", "password", True, placeholder="Votre mot de passe"),
        ], "auth/login", label="Se connecter"),
        link("Propriétaire ? Créer un compte", navigate("register")),
    ], layout="focused", subtitle="Loyers et contrats, simplement.")


@screen("register")
def register_screen(request):
    return screen_response("register", "Créer un compte propriétaire", [
        submission("register", account_fields(), "auth/register", label="Créer mon compte"),
        link("J'ai déjà un compte", navigate("login")),
    ], layout="focused", subtitle="Cela prend moins d'une minute.")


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
    try:
        with transaction.atomic():
            account = Account.objects.create_user(**data)
            get_or_create_default_organization(account)
            token = Token.objects.create(user=account)
    except IntegrityError:
        if Account.objects.filter(phone=data["phone"]).exists():
            return invalid({"phone": "Ce numéro est déjà utilisé."})
        raise
    return success("Compte créé.", "home", token=token)


@endpoint("POST")
def logout(request):
    request.auth.delete()
    return HttpResponse(status=204)
