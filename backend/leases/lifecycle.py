from calendar import monthrange
from datetime import date

from django.utils.timezone import localdate

from ui.elements import alert
from ui.format import date_fr

from .models import Lease


LIVE = (Lease.Status.ACTIVE, Lease.Status.NOTICE)
SIGNED = (*LIVE, Lease.Status.EXPIRED, Lease.Status.ENDED)


def add_months(day, months):
    year, index = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, index + 1, min(day.day, monthrange(year, index + 1)[1]))


def refresh_lease_statuses(leases, today):
    leases.filter(status=Lease.Status.ACTIVE, end_date__lte=today).update(status=Lease.Status.EXPIRED)
    leases.filter(status=Lease.Status.NOTICE, termination_date__lte=today).update(status=Lease.Status.ENDED)


def refresh_lease_status(lease, today):
    refresh_lease_statuses(Lease.objects.filter(pk=lease.pk), today)
    lease.refresh_from_db(fields=["status", "termination_date", "termination_requested_at", "terminated_by"])
    return lease


def current_contract(leases, *, pending_first=False):
    leases = leases.order_by("-created_at", "-pk")
    preferred = leases.filter(status__in=LIVE).first()
    if pending_first and not preferred:
        preferred = leases.filter(status=Lease.Status.PENDING_SIGNATURE).first()
    return preferred or leases.first()


def lease_period(lease):
    return (f"du {date_fr(lease.start_date)} au {date_fr(lease.end_date)}" if lease.end_date else
            f"Durée indéterminée · à partir du {date_fr(lease.start_date)}")


def status_badge(lease):
    tone = {Lease.Status.ACTIVE: "success", Lease.Status.NOTICE: "warning", Lease.Status.EXPIRED: "error"}
    return {"label": lease.get_status_display(), "tone": tone.get(lease.status, "neutral")}


def can_renew(lease, today):
    return lease.end_date is not None and (lease.status == Lease.Status.EXPIRED or
        lease.status == Lease.Status.ACTIVE and 0 < (lease.end_date - today).days <= 30)


def lease_alert(lease, today):
    if lease.status == Lease.Status.NOTICE:
        party = "le propriétaire" if lease.terminated_by_id == lease.landlord_id else "le locataire"
        requested = date_fr(localdate(lease.termination_requested_at))[:5]
        return alert("Congé donné", f"Fin du contrat le {date_fr(lease.termination_date)}. "
                     f"Demande du {requested} par {party}.", tone="warning")
    if lease.status == Lease.Status.EXPIRED:
        return alert("Contrat échu", "", tone="error")
    if can_renew(lease, today):
        return alert(f"Le contrat se termine le {date_fr(lease.end_date)}", "", tone="warning")
    return None
