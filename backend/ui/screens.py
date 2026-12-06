from organizations.access import get_or_create_default_organization, is_tenant
from organizations.dossier import profile_badge, tenant_profile
from payments.workflow import rent_screen
from properties.workflow import properties_screen

from .elements import button, card, text
from .registry import screen
from .workflow import navigate, page


@screen("ping")
def ping(request):
    return page("ping", "État du service", [text("Le service est disponible.")], tenant=is_tenant(request.user))


@screen("home")
def home(request):
    return rent_screen(request) if is_tenant(request.user) else properties_screen(request)


@screen("compte")
def account_screen(request):
    account = request.user
    tenant = is_tenant(account)
    if not tenant:
        get_or_create_default_organization(account)
    profile = tenant_profile(account) if tenant else None
    return page("compte", "Compte", [
        card(account.full_name, lines=[account.phone]),
        *([card("Mon dossier", badge=profile_badge(profile), action=navigate("mon-dossier"))] if profile else []),
        button("Se déconnecter", {"type": "logout"}, "danger"),
    ], tenant=tenant, active="compte")
