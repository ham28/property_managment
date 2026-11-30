from organizations.access import get_or_create_default_organization, is_tenant
from payments.workflow import rent_screen
from properties.workflow import properties_screen

from .elements import button, card, screen_response, text
from .registry import screen
from .workflow import page


@screen("ping")
def ping(request):
    return screen_response("ping", "État du service", [text("Le service est disponible.")])


@screen("home")
def home(request):
    return rent_screen(request) if is_tenant(request.user) else properties_screen(request)


@screen("compte")
def account_screen(request):
    account = request.user
    tenant = is_tenant(account)
    if not tenant:
        get_or_create_default_organization(account)
    return page("compte", "Compte", [
        card(account.full_name, lines=[account.phone]),
        button("Se déconnecter", {"type": "logout"}, "danger"),
    ], tenant=tenant, root=True)
