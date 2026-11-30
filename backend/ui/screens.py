from django.utils.timezone import localdate

from leases.models import Lease
from organizations.access import is_tenant, owned_leases, owned_organizations, tenant_leases
from payments.services import RentDueState, rent_due_state
from payments.workflow import due_card, rent_dues
from properties.models import Property
from properties.workflow import property_card

from .elements import list_, screen_response, text
from .registry import screen
from .workflow import page


@screen("ping")
def ping(request):
    return screen_response("ping", "État du service", [text("Le service est disponible.")])


@screen("home")
def home(request):
    today = localdate()
    if is_tenant(request.user):
        upcoming = rent_dues(tenant_leases(request.user).filter(status=Lease.Status.ACTIVE)).filter(due_date__gte=today)
        cards = []
        for due in upcoming:
            state, days_late = rent_due_state(due, today)
            if state != RentDueState.PAID:
                cards.append(due_card(due, state, days_late))
                break
        return page("home", "Accueil", [text("Prochain loyer", "subtitle"),
            list_(cards, "Aucun loyer à venir.")], tenant=True)

    properties = Property.objects.filter(
        organization__in=owned_organizations(request.user), archived_at__isnull=True,
    ).order_by("name", "pk")
    overdue = rent_dues(owned_leases(request.user).filter(status=Lease.Status.ACTIVE)).filter(due_date__lt=today)
    cards = []
    for due in overdue:
        state, days_late = rent_due_state(due, today)
        if state == RentDueState.LATE:
            cards.append(due_card(due, state, days_late))
    return page("home", "Accueil", [
        text("Mes biens", "subtitle"), list_([property_card(item) for item in properties], "Aucun bien."),
        text("Retards en cours", "subtitle"), list_(cards, "Aucun retard."),
    ])
