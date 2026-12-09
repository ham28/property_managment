from calendar import monthrange
from datetime import date, timedelta

from django.utils.timezone import localdate, now

from ui.elements import alert, card
from ui.format import date_fr

from .models import Lease


LIVE = (Lease.Status.ACTIVE, Lease.Status.NOTICE)
SIGNED = (*LIVE, Lease.Status.EXPIRED, Lease.Status.ENDED)


def add_months(day, months):
    year, index = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, index + 1, min(day.day, monthrange(year, index + 1)[1]))


def refresh_lease_statuses(leases, today):
    overdue = leases.filter(status=Lease.Status.NOTICE, termination_state=Lease.TerminationState.PENDING,
                            termination_requested_at__date__lte=today - timedelta(days=7))
    overdue.update(termination_state=Lease.TerminationState.ACCEPTED, termination_decided_at=now(),
                   termination_decided_by=None, termination_decision_reason="Accepté automatiquement")
    leases.filter(status=Lease.Status.ACTIVE, end_date__lte=today).update(status=Lease.Status.EXPIRED)
    leases.filter(status=Lease.Status.NOTICE, termination_date__lte=today).update(status=Lease.Status.ENDED)


def refresh_lease_status(lease, today):
    refresh_lease_statuses(Lease.objects.filter(pk=lease.pk), today)
    lease.refresh_from_db(fields=["status", "termination_date", "termination_requested_at", "terminated_by",
                                  "termination_state", "termination_decided_at", "termination_decided_by",
                                  "termination_decision_reason"])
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
    if lease.status == Lease.Status.NOTICE and lease.termination_state == Lease.TerminationState.PENDING:
        return {"label": "Congé en attente de réponse", "tone": "warning"}
    if lease.status == Lease.Status.NOTICE and lease.termination_state == Lease.TerminationState.ACCEPTED:
        return {"label": "Préavis en cours", "tone": "warning"}
    tone = {Lease.Status.ACTIVE: "success", Lease.Status.NOTICE: "warning", Lease.Status.EXPIRED: "error"}
    return {"label": lease.get_status_display(), "tone": tone.get(lease.status, "neutral")}


def can_renew(lease, today):
    return lease.end_date is not None and (lease.status == Lease.Status.EXPIRED or
        lease.status == Lease.Status.ACTIVE and 0 < (lease.end_date - today).days <= 30)


def termination_card(lease):
    if lease.termination_state == Lease.TerminationState.NONE:
        return None
    author = "Le propriétaire" if lease.terminated_by_id == lease.landlord_id else "Le locataire"
    label, tone = {
        Lease.TerminationState.PENDING: ("En attente de réponse", "warning"),
        Lease.TerminationState.ACCEPTED: ("Accepté", "success"),
        Lease.TerminationState.REFUSED: ("Refusé", "error"),
    }[lease.termination_state]
    lines = [f"Congé donné par : {author}"]
    if lease.termination_requested_at:
        lines.append(f"Demande déposée le : {date_fr(localdate(lease.termination_requested_at))}")
    if lease.termination_date:
        lines.append(f"Date de départ : {date_fr(lease.termination_date)}")
    if lease.termination_state == Lease.TerminationState.PENDING and lease.termination_requested_at:
        deadline = localdate(lease.termination_requested_at) + timedelta(days=7)
        lines.append(f"Acceptation automatique le : {date_fr(deadline)}")
    if lease.termination_reason:
        lines.append(f"Motif du départ : {lease.termination_reason}")
    if lease.termination_state != Lease.TerminationState.PENDING:
        if lease.termination_decided_by_id is None:
            who = "Acceptation automatique"
        elif lease.termination_decided_by_id == lease.landlord_id:
            who = "Le propriétaire"
        else:
            who = "Le locataire"
        when = f" le {date_fr(localdate(lease.termination_decided_at))}" if lease.termination_decided_at else ""
        lines.append(f"Décision : {who}{when}")
        if lease.termination_state == Lease.TerminationState.REFUSED and lease.termination_decision_reason:
            lines.append(f"Motif du refus : {lease.termination_decision_reason}")
    return card("Détails du congé", badge={"label": label, "tone": tone}, lines=lines)


def lease_alert(lease, today, account=None):
    if lease.termination_state == Lease.TerminationState.REFUSED:
        if account is not None and account.pk == lease.terminated_by_id:
            return alert("Congé refusé", f"Motif : {lease.termination_decision_reason}", tone="error",
                         action={"type": "navigate", "target": f"/api/ui/baux/{lease.pk}/conge",
                                 "label": "Donner un nouveau congé"})
        return None
    if lease.status == Lease.Status.NOTICE:
        if lease.termination_state == Lease.TerminationState.PENDING:
            author = account is not None and account.pk == lease.terminated_by_id
            if not author:
                party = "Le propriétaire" if lease.terminated_by_id == lease.landlord_id else "Le locataire"
                requested = localdate(lease.termination_requested_at)
                return alert("Congé reçu", f"{party} quitte le logement le {date_fr(lease.termination_date)}. "
                             f"Demande du {date_fr(requested)[:5]}. "
                             f"Sans réponse avant le {date_fr(requested + timedelta(days=7))[:5]}, "
                             "il sera accepté automatiquement.", tone="warning")
            return alert("Congé en attente de réponse", f"Départ prévu le {date_fr(lease.termination_date)}.", tone="warning")
        if lease.termination_state == Lease.TerminationState.ACCEPTED:
            if account is not None and account.pk == lease.terminated_by_id:
                party = "Votre propriétaire" if account.pk == lease.tenant.account_id else "Le locataire"
                return alert("Congé accepté", f"{party} a accepté. Départ le {date_fr(lease.termination_date)}.", tone="success")
            return None
    if lease.status == Lease.Status.EXPIRED:
        return alert("Contrat échu", "", tone="error")
    if can_renew(lease, today):
        return alert(f"Le contrat se termine le {date_fr(lease.end_date)}", "", tone="warning")
    return None
