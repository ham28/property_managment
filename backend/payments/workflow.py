import json
from uuid import uuid4

from django import forms
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils.timezone import localdate, now
from rest_framework.exceptions import PermissionDenied

from leases.access import party_leases
from leases.lifecycle import LIVE, current_contract, lease_alert, lease_period, refresh_lease_statuses
from leases.models import Lease
from organizations.access import get_or_create_default_organization, is_tenant, owned_leases, tenant_leases
from organizations.dossier import Status as ProfileStatus, pending_alert, tenant_profile
from ui.elements import alert, button, card, checklist, chips, field, list_, progress, text
from ui.elements import link as inline_link
from ui.format import date_fr, datetime_fr, mois_annee, mois_fr, montant
from ui.registry import screen
from ui.workflow import endpoint, form_errors, image_file, invalid, link, navigate, page, photo, submission, success

from .models import Payment, PaymentEvent, RentDue
from .services import RentDueState, ensure_rent_dues, rent_due_state


class DeclarationForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ("method", "reference", "proof")


class RejectionForm(forms.Form):
    reject_reason = forms.CharField()


def rent_dues(leases):
    return RentDue.objects.filter(lease__in=leases).select_related("lease__property").order_by("due_date", "pk")


METHODS = ("Espèces", "Mvola", "Orange Money", "Airtel Money", "Virement")


def tenant_dues(account, *, active=False):
    leases = tenant_leases(account)
    if active:
        return annotated_dues(leases.filter(status__in=LIVE)).filter(
            Q(lease__termination_date__isnull=True) | Q(due_date__lte=F("lease__termination_date")))
    return annotated_dues(leases)


def prepare_dues(leases, today):
    refresh_lease_statuses(leases, today)
    for lease in leases.filter(status__in=LIVE, end_date__isnull=True):
        ensure_rent_dues(lease, today)


def annotated_dues(leases):
    payments = Payment.objects.filter(rent_due=OuterRef("pk"))
    return rent_dues(leases).annotate(
        paid=Exists(payments.filter(status=Payment.Status.CONFIRMED)),
        pending=Exists(payments.filter(status=Payment.Status.DECLARED)),
        latest_status=Subquery(payments.order_by("-declared_at", "-pk").values("status")[:1]),
        latest_reason=Subquery(payments.order_by("-declared_at", "-pk").values("reject_reason")[:1]),
    )


def rejected(due):
    return not due.paid and not due.pending and due.latest_status == Payment.Status.REJECTED


def due_badge(state):
    label, tone = {
        RentDueState.PAID: ("Payé", "success"), RentDueState.LATE: ("En retard", "error"),
        RentDueState.PENDING: ("À payer", "warning"),
    }[state]
    return {"label": label, "tone": tone}


def tenant_badge(due, today, *, current=False):
    if due.paid:
        return due_badge(RentDueState.PAID)
    if due.pending:
        return {"label": "En attente de confirmation", "tone": "warning"}
    if rejected(due):
        return {"label": "Refusé", "tone": "error"}
    if due.due_date < today:
        return due_badge(RentDueState.LATE)
    return due_badge(RentDueState.PENDING) if current else {"label": "À venir", "tone": "neutral"}


@screen("mon-loyer")
def rent_screen(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    today = localdate()
    leases = tenant_leases(request.user)
    prepare_dues(leases, today)
    contract = current_contract(leases)
    dues = list(annotated_dues(leases))
    live_dues = [due for due in dues if due.lease.status in LIVE
                 and (not due.lease.termination_date or due.due_date <= due.lease.termination_date)]
    live_ids = {due.pk for due in live_dues}
    unpaid = [due for due in dues if not due.paid and (due.pk in live_ids or due.due_date < today)]
    payable = [due for due in unpaid if not due.pending and due.pk in live_ids]
    elements = [
        alert(f"Paiement refusé · {mois_annee(due.period)}", f"Motif : {due.latest_reason}", tone="error",
              action={**navigate(f"loyers/{due.pk}/declarer"), "label": "Déclarer à nouveau"})
        for due in payable if rejected(due)
    ]
    profile = tenant_profile(request.user)
    if profile and profile.status == ProfileStatus.PENDING:
        elements.insert(0, pending_alert())
    if contract and (banner := lease_alert(contract, today)):
        elements.insert(0, banner)
    current = unpaid[0] if unpaid else None
    if current:
        elements.append(card(mois_annee(current.period), amount=montant(current.amount),
            lines=[f"À payer avant le {current.due_date.day} {mois_fr(current.due_date.month)}"],
            badge=tenant_badge(current, today, current=True), tone="error" if rejected(current) else None))
        if payable:
            elements.append(link("J'ai payé", f"loyers/{payable[0].pk}/declarer"))
    upcoming = [due for due in live_dues if due != current and (not due.paid or due.due_date >= today)]
    for due in unpaid:
        if due != current and due.pk not in live_ids:
            elements.append(card(f"{mois_annee(due.period)} · {montant(due.amount)}",
                                 badge=tenant_badge(due, today), tone="error" if rejected(due) else None))
    if upcoming:
        elements.append(text("Prochains loyers", "label"))
        for due in upcoming:
            elements.append(card(f"{mois_annee(due.period)} · {montant(due.amount)}",
                                 badge=tenant_badge(due, today), tone="error" if rejected(due) else None))
            if rejected(due):
                elements.append(text(f"Motif : {due.latest_reason}", tone="error"))
    history = [due for due in reversed(dues) if due.paid and due.due_date < today][:3]
    if history:
        elements.extend([text("Historique", "label"), list_([
            card(f"{mois_annee(due.period)} · {montant(due.amount)}", badge=due_badge(RentDueState.PAID))
            for due in history
        ], "")])
    if any(due.paid for due in dues):
        elements.append(inline_link("Voir tout l'historique", navigate("mon-loyer/historique")))
    return page("mon_loyer", "Mon loyer", elements, tenant=True)


def due_history(lease, *, heading=False):
    today = localdate()
    if lease.status in LIVE and not lease.end_date:
        ensure_rent_dues(lease, today)
    latest_confirmation = Payment.objects.filter(rent_due=OuterRef("pk"), status=Payment.Status.CONFIRMED).order_by(
        F("decided_at").desc(nulls_last=True), "-declared_at", "-pk",
    )
    dues = list(annotated_dues([lease]).annotate(
        paid_at=Subquery(latest_confirmation.values("decided_at")[:1]),
        paid_declared_at=Subquery(latest_confirmation.values("declared_at")[:1]),
        paid_method=Subquery(latest_confirmation.values("method")[:1]),
    ))
    paid = sum(due.paid for due in dues)
    elements = [progress(100 * paid // len(dues) if dues else 0, f"{paid} mois payés sur {len(dues)}")]
    if heading:
        elements.append(text("Loyers", "label"))
    for due in dues:
        lines = []
        if due.paid:
            date = date_fr(localdate(due.paid_at or due.paid_declared_at))[:5]
            lines.append(f"Payé le {date} · {due.paid_method}")
        elif rejected(due):
            lines.append(f"Motif : {due.latest_reason}")
        elif not due.pending and due.due_date < today:
            days = (today - due.due_date).days
            lines.append(f"{days} {'jour' if days == 1 else 'jours'} de retard")
        elements.append(card(f"{mois_annee(due.period)} · {montant(due.amount)}", badge=tenant_badge(due, today),
                             lines=lines or None, tone="error" if rejected(due) else None))
    return elements


@screen("mon-loyer/historique")
def tenant_history(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    leases = party_leases(request.user).select_related("property")
    refresh_lease_statuses(leases, localdate())
    lease = current_contract(leases)
    return page("historique_locataire", "Historique de mes paiements",
                due_history(lease) if lease else [text("Aucun contrat pour le moment.")],
                tenant=True, active="mon-loyer",
                subtitle=f"{lease.property.name} · {lease_period(lease)}" if lease else None)


@screen("loyers/<int:due_id>/declarer")
def declaration_screen(request, due_id):
    prepare_dues(tenant_leases(request.user), localdate())
    payable = tenant_dues(request.user, active=True).filter(paid=False, pending=False)
    due = get_object_or_404(payable, pk=due_id)
    options = [{"value": item.pk, "label": f"{mois_annee(item.period)} · {montant(item.amount)}", "amount": item.amount}
               for item in payable]
    return page("declaration_paiement", "J'ai payé", [
        photo("proof", "Preuve (facultatif)"),
        text("Le propriétaire devra confirmer votre paiement."),
        submission("declaration", [
            checklist("months", "Mois à payer", options, [due.pk], "Total à payer"),
            field("method", "Comment avez-vous payé ?", "select", True,
                  options=[{"value": method, "label": method} for method in METHODS]),
            field("reference", "Référence (facultatif)", placeholder="Ex. numéro de transaction"),
        ], "loyers/declarer", label="Envoyer au propriétaire", offline=True, cancel=True),
    ], tenant=True, subtitle="Choisissez les mois que vous payez")


def owned_payments(account):
    return Payment.objects.filter(rent_due__lease__in=owned_leases(account)).select_related(
        "rent_due__lease__property", "declared_by",
    )


def batch_rows(payment):
    return Payment.objects.filter(batch=payment.batch) if payment.batch else Payment.objects.filter(pk=payment.pk)


def payment_card(payments, *, review=False):
    payments = sorted(payments, key=lambda row: (row.rent_due.due_date, row.pk))
    payment = payments[0]
    months = [mois_annee(row.rent_due.period) for row in payments]
    period = months[0] if len(months) == 1 else f"{months[0]} → {months[-1]}"
    total = montant(sum(row.amount for row in payments))
    summary = f"{total} · {payment.method} · déclaré le {date_fr(localdate(payment.declared_at))[:5]}"
    tenant = payment.declared_by.full_name
    root = f"paiements/{payment.pk}"
    if review:
        lines = [summary]
        if len(months) > 1:
            lines.append(f"{len(months)} mois : {', '.join(months)}")
        if payment.reference:
            lines.append(f"Référence : {payment.reference}")
        return card(f"{tenant} · {period}", lines=lines,
                    image_url=f"/api/{root}/justificatif" if payment.proof else None)
    period_line = period if len(months) == 1 else f"{period} · {len(months)} mois : {', '.join(months)}"
    lines = [period_line, summary]
    if payment.reference:
        lines.append(f"Référence : {payment.reference}")
    actions = [
        button("Confirmer", {
            "type": "confirm", "message": f"Confirmer le paiement de {tenant} pour {period} ({total}) ?",
            "then": {"type": "submit", "endpoint": f"/api/{root}/confirmer", "method": "POST"},
        }),
        button("Refuser", navigate(f"{root}/refuser"), "danger_outline"),
    ]
    return card(f"{tenant} · {payment.rent_due.lease.property.name}", lines=lines, buttons=actions)


def navigation_badge(account, target):
    if target == "/api/ui/mon-loyer":
        if tenant_dues(account, active=True).filter(pending=False, paid=False, latest_status=Payment.Status.REJECTED).exists():
            return {"label": "", "tone": "error"}
    elif target == "/api/ui/loyers":
        pending = owned_payments(account).filter(status=Payment.Status.DECLARED)
        count = pending.filter(batch__isnull=True).count() + pending.exclude(batch=None).values("batch").distinct().count()
        if count:
            return {"label": str(count), "tone": "warning"}
    return None


@screen("loyers")
def owner_rents(request):
    get_or_create_default_organization(request.user)
    pending = list(owned_payments(request.user).filter(status=Payment.Status.DECLARED).order_by("declared_at", "pk"))
    batches = {}
    for payment in pending:
        batches.setdefault(payment.batch or payment.pk, []).append(payment)
    elements = []
    if batches:
        elements.append(text(f"À valider · {len(batches)}", "label"))
        elements.extend(payment_card(payments) for payments in batches.values())
    late, current = [], []
    today = localdate()
    leases = owned_leases(request.user)
    prepare_dues(leases, today)
    for due in rent_dues(leases.filter(status__in=LIVE)).select_related("lease__tenant"):
        state, delay = rent_due_state(due, today)
        title = f"{due.lease.tenant.invited_name} · {mois_annee(due.period)}"
        if state == RentDueState.LATE:
            late.append(card(title, lines=[f"{montant(due.amount)} · {delay} jours de retard"], badge=due_badge(state)))
        elif state == RentDueState.PAID:
            current.append(card(title, lines=[montant(due.amount)], badge=due_badge(state)))
    if late:
        elements.extend([text(f"En retard · {len(late)}", "label"), list_(late, "")])
    if current:
        elements.extend([text("À jour", "label"), list_(current, "")])
    return page("loyers", "Loyers", elements or [list_([], "Aucun loyer à suivre pour le moment.")], active="loyers")


@screen("paiements/<int:payment_id>/refuser")
def review_screen(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id, status=Payment.Status.DECLARED)
    return page("refus_paiement", "Refuser le paiement", [
        payment_card(list(owned_payments(request.user).filter(pk__in=batch_rows(payment))), review=True),
        submission("rejet", [
            field("reason", "Motif", "textarea", True, placeholder="Expliquez pourquoi…",
                  hint="Le locataire verra ce message."),
            chips("reason", ["Montant incorrect", "Paiement non reçu", "Preuve illisible"]),
        ], f"paiements/{payment.pk}/rejeter", label="Refuser le paiement", tone="danger", cancel=True),
    ], active="loyers")


@screen("baux/<int:lease_id>/historique")
def history_screen(request, lease_id):
    tenant = is_tenant(request.user)
    leases = tenant_leases(request.user) if tenant else owned_leases(request.user)
    lease = get_object_or_404(leases.select_related("property"), pk=lease_id)
    prepare_dues(leases.filter(pk=lease_id), localdate())
    events = PaymentEvent.objects.filter(payment__rent_due__lease=lease).select_related(
        "payment__rent_due", "actor",
    ).order_by("-at", "-pk")
    return page("historique", f"Historique · {lease.property.name}", [
        list_([card(event.get_action_display(), subtitle=event.actor.full_name, lines=[
            datetime_fr(event.at), f"Période · {event.payment.rent_due.period}",
            f"Montant · {montant(event.payment.amount)}", *([event.note] if event.note else []),
        ]) for event in events], "Aucun événement."),
    ], tenant=tenant, active="mon-loyer" if tenant else "loyers")


def selected_months(request):
    raw = request.data.get("months")
    if isinstance(raw, str) and hasattr(request.data, "getlist"):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, list) or not raw or any(type(pk) is not int or not 0 < pk < 2**63 for pk in raw):
        return None
    return set(raw)


@endpoint("POST")
def declare(request):
    months = selected_months(request)
    if not months:
        return invalid({"months": "Sélectionnez au moins un mois valide."})
    bound = DeclarationForm(request.data, request.FILES)
    if not bound.is_valid():
        return form_errors(bound)
    draft = bound.save(commit=False)
    saved_proof = False
    try:
        with transaction.atomic():
            refresh_lease_statuses(tenant_leases(request.user), localdate())
            dues = tenant_dues(request.user, active=True).filter(pk__in=months)
            dues.update(amount=F("amount"))
            selected = list(dues.filter(paid=False, pending=False).select_related("lease__property__organization"))
            if len(selected) != len(months):
                return invalid({"months": "Un ou plusieurs mois ne sont pas disponibles."})
            if len({due.lease.property.organization.owner_id for due in selected}) != 1:
                return invalid({"months": "Sélectionnez les mois d’un seul propriétaire par déclaration."})
            if draft.proof:
                draft.proof.save(draft.proof.name, draft.proof.file, save=False)
                saved_proof = True
            batch = uuid4()
            payments = Payment.objects.bulk_create([
                Payment(rent_due=due, declared_by=request.user, batch=batch, amount=due.amount,
                        method=draft.method, reference=draft.reference, proof=draft.proof.name)
                for due in selected
            ])
            PaymentEvent.objects.bulk_create([
                PaymentEvent(payment=payment, actor=request.user, action=PaymentEvent.Action.DECLARED)
                for payment in payments
            ])
    except Exception:
        if saved_proof:
            draft.proof.delete(save=False)
        raise
    return success("Paiement déclaré.", "mon-loyer")


def decide(account, payment, status, reason=""):
    rows = batch_rows(payment)
    ids = list(rows.values_list("pk", flat=True))
    owned_ids = owned_payments(account).filter(pk__in=ids).values("pk")
    allowed = Payment.objects.filter(pk__in=owned_ids, status=Payment.Status.DECLARED)
    with transaction.atomic():
        updated = allowed.update(status=status, decided_by=account, decided_at=now(), reject_reason=reason)
        if updated != len(ids):
            transaction.set_rollback(True)
            return invalid({"__all__": "Ce paiement a déjà été traité."})
        PaymentEvent.objects.bulk_create([
            PaymentEvent(payment_id=pk, actor=account, action=status, note=reason) for pk in ids
        ])
    if status == Payment.Status.CONFIRMED:
        return success("Paiement confirmé.", next_action={"type": "refresh"})
    return success("Paiement refusé.", "loyers")


@endpoint("POST")
def confirm_payment(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    return decide(request.user, payment, Payment.Status.CONFIRMED)


@endpoint("POST")
def reject_payment(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    bound = RejectionForm({"reject_reason": request.data.get("reason", request.data.get("reject_reason"))})
    if not bound.is_valid():
        if "reason" in request.data:
            return invalid({"reason": bound.errors["reject_reason"][0]})
        return form_errors(bound)
    return decide(request.user, payment, Payment.Status.REJECTED, bound.cleaned_data["reject_reason"])


@endpoint("GET")
def proof_photo(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    return image_file(payment.proof)
