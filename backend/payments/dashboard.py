from config.time import today as current_day
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlencode

from django.db.models import F, Sum

from leases.lifecycle import LIVE, SIGNED, add_months
from leases.models import Lease
from organizations.access import owned_leases, owned_organizations
from organizations.models import TenantProfile
from properties.models import Property
from ui.elements import alert, button, card, list_, switcher, text
from ui.format import date_fr, mois_annee, montant
from ui.registry import screen
from ui.workflow import DASHBOARD, navigate, page

from .models import Payment
from .workflow import annotated_dues, owned_payments, payment_actions, prepare_dues


STATES = {
    "payes": ("Payé", "success", "paid"),
    "valider": ("À valider", "warning", "pending"),
    "payer": ("À payer", "neutral", "none"),
    "retard": ("En retard", "error", "late"),
}
SORTS = {"retard": "Plus en retard d'abord", "nom": "Nom", "bien": "Bien", "echeance": "Échéance proche"}
MONTHS = ("Janv.", "Févr.", "Mars", "Avr.", "Mai", "Juin", "Juil.", "Août", "Sept.", "Oct.", "Nov.", "Déc.")


def dashboard_url(**params):
    return navigate(DASHBOARD)["target"] + (f"?{urlencode(params)}" if params else "")


def tenant_path(lease):
    return f"biens/{lease.property_id}/locataires/{lease.tenant_id}"


def due_status(due, today):
    if due.paid:
        return "payes"
    if due.pending:
        return "valider"
    return "retard" if due.due_date < today else "payer"


def leased_homes(account, today):
    leases = owned_leases(account)
    prepare_dues(leases, today)
    signed = leases.filter(status__in=SIGNED, tenant__organization_id=F("property__organization_id"))
    leases = signed.filter(
                           tenant__account__is_active=True, tenant__joined_at__isnull=False,
                           tenant__removed_at__isnull=True, property__archived_at__isnull=True).select_related(
        "property", "tenant__account").order_by("-start_date", "-pk")
    return list(leases), list(annotated_dues(signed))


def months_to(today):
    return [add_months(today.replace(day=1), -offset) for offset in range(12)]


def month_label(period):
    month = date.fromisoformat(f"{period}-01")
    return f"{MONTHS[month.month - 1].rstrip('.')} {month:%y}"


def future_periods(dues, today):
    current = f"{today:%Y-%m}"
    return sorted({due.period for due in dues if due.period > current and (due.paid or due.pending)})


def percent(paid, expected):
    return min(100, 100 * paid // expected) if expected else 0


def amount(dues):
    return sum(due.amount for due in dues)


def month_statistics(dues, months, today, pending):
    by_period = defaultdict(list)
    for due in dues:
        by_period[due.period].append(due)
    current = by_period[f"{today:%Y-%m}"]
    confirmed = Payment.objects.filter(
        rent_due_id__in=[due.pk for due in dues], status=Payment.Status.CONFIRMED,
        decided_at__year=today.year, decided_at__month=today.month,
    ).aggregate(total=Sum("amount", default=0))["total"]
    expected = amount(current)
    late = [due for due in dues if due_status(due, today) == "retard"]
    summary = card("Encaissé ce mois", amount=montant(confirmed), progress={"value": percent(confirmed, expected)},
                   lines=[f"sur {montant(expected)} attendus",
                          f"En retard : {len(late)} loyers · {montant(amount(late))}" if late else "Aucun retard"],
                   tone="error" if late else "success")
    bars = []
    for month in months:
        rows = by_period[f"{month:%Y-%m}"]
        rate = percent(amount(due for due in rows if due.paid), amount(rows))
        bars.append({"label": MONTHS[month.month - 1], "value": rate, "tone": "success" if rate >= 90 else "warning"})
    counts = defaultdict(int)
    for due in current:
        counts[due_status(due, today)] += 1
    return [
        summary,
        {"type": "bar_chart", "title": "Taux d'encaissement", "subtitle": "6 derniers mois", "bars": bars},
        {"type": "stacked_bar", "title": "Répartition des loyers", "segments": [
            {"label": label, "tone": tone, "value": pending if state == "valider" else counts[state]}
            for state, (label, tone, _) in STATES.items()
        ]},
    ]


def payment_batches(account):
    batches = defaultdict(list)
    by_due = {}
    rows = owned_payments(account).filter(status=Payment.Status.DECLARED).select_related(
        "rent_due__lease__property", "rent_due__lease__tenant__account")
    for row in rows.order_by("declared_at", "pk"):
        key = row.batch or row.pk
        batches[key].append(row)
        by_due.setdefault(row.rent_due_id, key)
    return {due_id: batches[key] for due_id, key in by_due.items()}


def pending_lots(batches):
    lots = {}
    for rows in batches.values():
        lots.setdefault(rows[0].batch or rows[0].pk, rows)
    return sorted(lots.values(), key=lambda rows: rows[0].declared_at)


def batch_card(lot):
    lines, buttons = payment_actions(lot)
    lease = lot[0].rent_due.lease
    return card(lease.tenant.account.full_name, subtitle=lease.property.name,
                badge={"label": "À valider", "tone": "warning"},
                lines=lines, buttons=buttons, action=navigate(f"paiements/{lot[0].pk}"))


def tenant_rows(leases, dues, today):
    by_home = defaultdict(list)
    for due in dues:
        by_home[(due.lease.property_id, due.lease.tenant_id)].append(due)
    seen = set()
    for lease in leases:
        key = (lease.property_id, lease.tenant_id)
        if key in seen or lease.status not in LIVE:
            continue
        seen.add(key)
        rows = by_home[key]
        pending = next((due for due in rows if due_status(due, today) == "valider"), None)
        late = [due for due in rows if due_status(due, today) == "retard"]
        current = [due for due in rows if due.period == f"{today:%Y-%m}"]
        future = [due for due in rows if due.due_date >= today and due_status(due, today) == "payer"]
        paid = next((due for due in reversed(rows) if due.paid), None)
        reference = (late[0] if late else pending) or next(iter(current or future), paid)
        state = due_status(reference, today) if reference else "payer"
        yield lease, state, reference, late, pending


def tenant_card(row, batches, today):
    lease, state, due, late, _ = row
    account = lease.tenant.account
    label, tone, _ = STATES[state]
    lines, buttons, action = [], None, navigate(tenant_path(lease))
    if due:
        lines.append(f"{montant(due.amount)} · échéance le {date_fr(due.due_date)[:5]}")
    if state == "retard":
        label += f" · {(today - due.due_date).days} j"
        if len(late) > 1:
            lines = [f"{len(late)} mois en retard · {montant(amount(late))}"]
        message = (f"Bonjour {account.full_name}, votre loyer de {mois_annee(due.period)} "
                   f"({montant(due.amount)}) est en retard. Merci de régulariser.")
        buttons = [
            button("Appeler", {"type": "call", "phone": account.phone}, "secondary"),
            button("Relancer par SMS", {"type": "sms", "phone": account.phone, "text": message}, "secondary"),
        ]
    elif state == "valider" and due.pk in batches:
        details, buttons = payment_actions(batches[due.pk])
        lines.extend(details)
        action = navigate(f"paiements/{batches[due.pk][0].pk}")
    return card(account.full_name, subtitle=lease.property.name, badge={"label": label, "tone": tone},
                lines=lines, buttons=buttons, action=action)


def todo_alerts(account, leases, today):
    homes = {}
    for lease in leases:
        homes.setdefault(lease.tenant_id, lease.property_id)
    spaces = {}
    for home in Property.objects.filter(organization__in=owned_organizations(account),
                                        archived_at__isnull=True).order_by("pk"):
        spaces.setdefault(home.organization_id, home.pk)
    dossiers = []
    profiles = TenantProfile.objects.filter(
        status=TenantProfile.Status.PENDING, membership__organization_id__in=spaces,
        membership__account__is_active=True, membership__removed_at__isnull=True, membership__joined_at__isnull=False,
    ).select_related("membership__account").order_by("membership__account__full_name", "pk")
    for profile in profiles:
        member = profile.membership
        home = homes.get(member.pk, spaces[member.organization_id])
        dossiers.append((member.account.full_name, f"biens/{home}/locataires/{member.pk}"))

    def targets(rows):
        return list(dict.fromkeys((lease.tenant.account.full_name, tenant_path(lease)) for lease in rows))

    groups = [
        ("Dossiers à valider", "warning", dossiers),
        ("Congé à traiter", "warning", targets(
            lease for lease in leases if lease.status == Lease.Status.NOTICE
            and lease.termination_state == Lease.TerminationState.PENDING
            and lease.terminated_by_id != lease.landlord_id)),
        ("Contrats qui se terminent dans 30 jours", "warning", targets(
            lease for lease in leases if lease.status in LIVE
            and (date_end := lease.termination_date or lease.end_date)
            and today < date_end <= today + timedelta(days=30))),
        ("Contrats échus", "error", targets(lease for lease in leases if lease.status == Lease.Status.EXPIRED)),
    ]
    return [alert(title, ", ".join(dict.fromkeys(name for name, _ in rows)), tone=tone,
                  action={**navigate(rows[0][1]), "label": "Voir la fiche"})
            for title, tone, rows in groups if rows]


def dashboard_page(elements, today, *, recap=False):
    options = [
        {"label": "Vue d'ensemble", "target": dashboard_url(), "selected": not recap},
        {"label": "Récapitulatif", "target": f"{dashboard_url()}/recapitulatif", "selected": recap},
    ]
    return page("recapitulatif" if recap else "tableau_de_bord", "Tableau de bord",
                [switcher("Vue", options), *elements], active=DASHBOARD, subtitle=mois_annee(f"{today:%Y-%m}"))


@screen(DASHBOARD)
def dashboard_screen(request):
    today = current_day()
    leases, dues = leased_homes(request.user, today)
    selected = request.query_params.get("filtre", "tous")
    if selected not in STATES:
        selected = "tous"
    sort = request.query_params.get("tri", "retard")
    if sort not in SORTS:
        sort = "retard"
    rows = list(tenant_rows(leases, dues, today))
    batches = payment_batches(request.user)
    lots = pending_lots(batches)
    counts = {
        "retard": sum(row[1] == "retard" for row in rows),
        "valider": len(lots),
    }
    filters = [("tous", "Tous"), ("retard", f"En retard · {counts['retard']}"),
               ("valider", f"À valider · {counts['valider']}"), ("payer", "À payer"), ("payes", "Payés")]

    def sort_key(row):
        lease, state, due, _, _ = row
        name = lease.tenant.account.full_name.casefold()
        home = lease.property.name.casefold()
        due_date = due.due_date if due else date.max
        key = {"retard": (state != "retard", due_date if state == "retard" else date.max),
               "nom": (name,), "bien": (home,), "echeance": (due_date,)}[sort]
        return (*key, name, home, lease.pk)

    if selected == "valider":
        cards = [batch_card(lot) for lot in lots]
    else:
        visible = [row for row in rows if selected == "tous" or row[1] == selected]
        cards = [tenant_card(row, batches, today) for row in sorted(visible, key=sort_key)]
    banners = todo_alerts(request.user, leases, today)
    return dashboard_page([
        *([text("À traiter", "label"), *banners] if banners else []),
        *month_statistics(dues, months_to(today), today, counts["valider"]),
        {"type": "filters", "options": [
            {"label": label, "target": dashboard_url(filtre=value, tri=sort), "selected": value == selected}
            for value, label in filters
        ]},
        {"type": "sort", "label": "Trier :", "options": [
            {"label": label, "target": dashboard_url(filtre=selected, tri=value), "selected": value == sort}
            for value, label in SORTS.items()
        ]},
        list_(cards, "Aucun résultat pour ce filtre." if rows else
              "Aucun locataire pour le moment. Ajoutez un bien puis un locataire."),
    ], today)


@screen(f"{DASHBOARD}/recapitulatif")
def recap_screen(request):
    today = current_day()
    leases, dues = leased_homes(request.user, today)
    periods = [f"{month:%Y-%m}" for month in reversed(months_to(today))] + future_periods(dues, today)
    cells = defaultdict(dict)
    for due in dues:
        if due.period in periods:
            key = (due.lease.property_id, due.lease.tenant_id)
            cells[key].setdefault(due.period, STATES[due_status(due, today)][2])
    rows = {}
    for lease in leases:
        key = (lease.property_id, lease.tenant_id)
        if lease.status not in LIVE and key not in cells:
            continue
        name = lease.tenant.account.full_name.split()
        abbreviated = f"{name[0]} {name[-1][0]}." if len(name) > 1 else " ".join(name)
        rows.setdefault(key, {"title": abbreviated, "subtitle": lease.property.name,
                              "action": navigate(tenant_path(lease)), "cells": [
                                  {"symbol": cells[key].get(period, "none")} for period in periods
                              ]})
    return dashboard_page([
        {"type": "table", "columns": ["Locataire", *[month_label(period) for period in periods]],
         "focus_column": periods.index(f"{today:%Y-%m}"),
         "rows": sorted(rows.values(), key=lambda row: (row["title"].casefold(), row["subtitle"].casefold())),
         "legend": [
             {"symbol": "paid", "label": "Payé"}, {"symbol": "pending", "label": "À valider"},
             {"symbol": "late", "label": "En retard"}, {"symbol": "none", "label": "Aucun paiement"},
         ]},
        text("Touchez un nom pour ouvrir la fiche du locataire."),
    ], today, recap=True)
