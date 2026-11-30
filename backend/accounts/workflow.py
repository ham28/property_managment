from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils.timezone import now
from rest_framework.authtoken.models import Token

from organizations.access import TENANT_GROUP, get_or_create_default_organization
from organizations.invitations import consumed_code, invitation_match
from organizations.models import OrganizationMembership
from ui.elements import field, menu, screen_response, switcher
from ui.registry import screen
from ui.workflow import endpoint, form_errors, invalid, link, navigate, submission, success

from .models import Account


class LoginForm(forms.Form):
    phone = forms.CharField(max_length=32)
    password = forms.CharField(strip=False, max_length=128)

    def clean_phone(self):
        return "".join(self.cleaned_data["phone"].split())


class RegisterForm(LoginForm):
    full_name = forms.CharField(max_length=255)
    invitation_code = forms.CharField(required=False, max_length=64)


def credentials(password_hint):
    return [field("phone", "Téléphone", "phone", True, placeholder="034 00 000 00"),
            field("password", "Mot de passe", "password", True, placeholder=password_hint)]


@screen("login")
def login_screen(request):
    return screen_response("login", "Gestion locative", [
        menu([{"label": "", "icon": "home", "action": navigate("login")}]),
        submission("login", credentials("Votre mot de passe"), "auth/login", label="Se connecter"),
        link("Créer un compte", "register"),
    ], layout="centered", subtitle="Loyers et contrats, simplement.")


@screen("register")
@screen("register/locataire")
def register_screen(request):
    tenant = request.path.endswith("/locataire")
    fields = [field("full_name", "Nom complet", required=True, placeholder="Ex. Hery Rakoto"),
              *credentials("Choisissez un mot de passe")]
    if tenant:
        fields.append(field("invitation_code", "Code d'invitation", required=True,
                            placeholder="Ex. 482913", hint="Donné par votre propriétaire"))
    return screen_response("register", "Créer un compte", [
        switcher("Je suis", [{"label": label, "target": navigate(path)["target"], "selected": selected}
                             for label, path, selected in [
            ("Propriétaire", "register", not tenant), ("Locataire", "register/locataire", tenant)]]),
        submission("register", fields, "auth/register/locataire" if tenant else "auth/register", label="Créer mon compte"),
        link("J'ai déjà un compte", "login"),
    ], subtitle="Cela prend moins d'une minute.")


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
    return register_account(request)


@endpoint("POST", public=True)
def register_tenant(request):
    return register_account(request, tenant=True)


def register_account(request, *, tenant=False):
    bound = RegisterForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    data = bound.cleaned_data
    code = "".join(data.pop("invitation_code").split())
    if tenant and not code:
        return invalid({"invitation_code": "Saisissez le code d’invitation."})
    try:
        with transaction.atomic():
            if code:
                accepted = OrganizationMembership.objects.filter(
                    invitation_match(code), invited_phone=data["phone"], organization__deleted_at__isnull=True,
                    account__isnull=True, joined_at__isnull=True, removed_at__isnull=True,
                    role=OrganizationMembership.Role.TENANT,
                )
                account = Account.objects.create_user(**data)
                matches = list(accepted[:2])
                if len(matches) != 1 or not accepted.filter(pk=matches[0].pk).update(
                    account=account, invitation_code=consumed_code(matches[0]), joined_at=now(),
                ):
                    transaction.set_rollback(True)
                    return invalid({"invitation_code": "Code invalide pour ce numéro de téléphone."})
                group, _ = Group.objects.get_or_create(name=TENANT_GROUP)
                account.groups.add(group)
            else:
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
