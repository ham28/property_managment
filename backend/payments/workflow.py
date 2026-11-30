from django import forms
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils.timezone import localdate, now
from rest_framework.exceptions import PermissionDenied

from leases.models import Lease
from organizations.access import get_or_create_default_organization, is_tenant, owned_leases, tenant_leases
from ui.elements import card, chips, container, field, list_, text
from ui.format import date_fr, datetime_fr, mois_annee, mois_fr, montant
from ui.inputs import MoneyField
from ui.registry import screen
from ui.workflow import endpoint, form_errors, image_file, invalid, link, navigate, page, photo, submission, success

from .models import Payment, PaymentEvent, RentDue
from .services import RentDueState, rent_due_state


class DeclarationForm(forms.ModelForm):
    amount = MoneyField(min_value=1)

    class Meta:
        model = Payment
        fields = ("amount", "method", "reference", "proof")


class RejectionForm(forms.Form):
    reject_reason = forms.CharField()


def rent_dues(leases):
    return RentDue.objects.filter(lease__in=leases).select_related("lease__property").order_by("due_date", "pk")


METHODS = ("Espèces", "Mvola", "Orange Money", "Airtel Money", "Virement")


def payment_pending(due):
    return due.payments.filter(status=Payment.Status.DECLARED).exists()


def rejection_reason(due):
    return due.payments.filter(status=Payment.Status.REJECTED).order_by(
        "-decided_at", "-pk",
    ).values_list("reject_reason", flat=True).first()


def due_badge(state, pending=False):
    if pending and state != RentDueState.PAID:
        return {"label": "En attente de confirmation", "tone": "warning"}
    label, tone = {
        RentDueState.PAID: ("Payé", "success"), RentDueState.LATE: ("En retard", "error"),
        RentDueState.PENDING: ("À payer", "warning"),
    }[state]
    return {"label": label, "tone": tone}


@screen("mon-loyer")
def rent_screen(request):
    if not is_tenant(request.user):
        raise PermissionDenied("Cet écran est réservé aux locataires.")
    today = localdate()
    dues = list(rent_dues(tenant_leases(request.user)).select_related("lease"))
    states = {due.pk: rent_due_state(due, today)[0] for due in dues}
    active = [due for due in dues if due.lease.status == Lease.Status.ACTIVE]
    current = (next((due for due in active if due.period == f"{today:%Y-%m}"), None)
               or next((due for due in active if states[due.pk] != RentDueState.PAID), None)
               or (active[-1] if active else None))
    elements = []
    if current:
        state, pending = states[current.pk], payment_pending(current)
        reason = rejection_reason(current)
        elements.append(card(mois_annee(current.period), amount=montant(current.amount),
            lines=[f"À payer avant le {current.due_date.day} {mois_fr(current.due_date.month)}",
                   *([f"Paiement refusé : {reason}"] if reason and not pending and state != RentDueState.PAID else [])],
            badge=due_badge(state, pending)))
        if state != RentDueState.PAID and not pending:
            elements.append(link("J'ai payé", f"loyers/{current.pk}/declarer"))
    elements.extend([text("Historique", "label"), list_([
        card(f"{mois_annee(due.period)} · {montant(due.amount)}", badge=due_badge(states[due.pk], payment_pending(due)),
             lines=[rejection] if (rejection := rejection_reason(due)) else None,
             buttons=[link("J'ai payé", f"loyers/{due.pk}/declarer", "secondary")]
             if due.lease.status == Lease.Status.ACTIVE and states[due.pk] != RentDueState.PAID and not payment_pending(due)
             else None)
        for due in reversed(dues) if due != current
    ], "Aucun loyer.")])
    return page("mon_loyer", "Mon loyer", elements, tenant=True)


def active_due(account, due_id):
    return get_object_or_404(rent_dues(tenant_leases(account).filter(status=Lease.Status.ACTIVE)), pk=due_id)


@screen("loyers/<int:due_id>/declarer")
def declaration_screen(request, due_id):
    due = active_due(request.user, due_id)
    return page("declaration_paiement", "J'ai payé", [
        photo("proof", "Preuve (facultatif)"),
        text("Le propriétaire devra confirmer votre paiement."),
        submission("declaration", [
            field("amount", "Montant payé (Ar)", "money", True, value=due.amount),
            field("method", "Comment avez-vous payé ?", "select", True,
                  options=[{"value": method, "label": method} for method in METHODS]),
            field("reference", "Référence (facultatif)", placeholder="Ex. numéro de transaction"),
        ], f"loyers/{due.pk}/paiements", label="Envoyer au propriétaire", offline=True, cancel=True),
    ], tenant=True, subtitle=f"{mois_annee(due.period)} · {montant(due.amount)} à payer")


def owned_payments(account):
    return Payment.objects.filter(rent_due__lease__in=owned_leases(account)).select_related(
        "rent_due__lease__property", "declared_by",
    )


def payment_card(payment, *, review=False):
    description = f"{montant(payment.amount)} · "
    if review:
        description += f"{payment.method} · "
    description += f"déclaré le {date_fr(localdate(payment.declared_at))[:5]}"
    return card(f"{payment.declared_by.full_name} · {mois_annee(payment.rent_due.period)}",
        lines=[description, *([f"Référence : {payment.reference}"] if review and payment.reference else [])],
        image_url=f"/api/paiements/{payment.pk}/justificatif" if review and payment.proof else None,
        buttons=None if review else [link("Refuser", f"paiements/{payment.pk}/refuser", "secondary")])


@screen("loyers")
def owner_rents(request):
    get_or_create_default_organization(request.user)
    pending = list(owned_payments(request.user).filter(status=Payment.Status.DECLARED).order_by("declared_at", "pk"))
    elements = []
    if pending:
        elements.append(text(f"À valider · {len(pending)}", "label"))
        elements.extend(container([payment_card(payment), submission(
            f"confirmation-{payment.pk}", [], f"paiements/{payment.pk}/confirmer", label="Confirmer",
        )]) for payment in pending)
    late, current = [], []
    today = localdate()
    for due in rent_dues(owned_leases(request.user).filter(status=Lease.Status.ACTIVE)).select_related("lease__tenant"):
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
        payment_card(payment, review=True),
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
    events = PaymentEvent.objects.filter(payment__rent_due__lease=lease).select_related(
        "payment__rent_due", "actor",
    ).order_by("-at", "-pk")
    return page("historique", f"Historique · {lease.property.name}", [
        list_([card(event.get_action_display(), subtitle=event.actor.full_name, lines=[
            datetime_fr(event.at), f"Période · {event.payment.rent_due.period}",
            f"Montant · {montant(event.payment.amount)}", *([event.note] if event.note else []),
        ]) for event in events], "Aucun événement."),
    ], tenant=tenant, active="mon-loyer" if tenant else "loyers")


@endpoint("POST")
def declare(request, due_id):
    due = active_due(request.user, due_id)
    bound = DeclarationForm(request.data, request.FILES, instance=Payment(rent_due=due, declared_by=request.user))
    if not bound.is_valid():
        return form_errors(bound)
    with transaction.atomic():
        RentDue.objects.filter(pk=due.pk).update(amount=F("amount"))
        if payment_pending(due) or rent_due_state(due, localdate())[0] == RentDueState.PAID:
            return invalid({"amount": "Ce loyer est payé ou fait déjà l’objet d’une déclaration."})
        payment = bound.save()
        PaymentEvent.objects.create(payment=payment, actor=request.user, action=PaymentEvent.Action.DECLARED)
    return success("Paiement déclaré.", "mon-loyer")


def decide(account, payment, status, reason=""):
    with transaction.atomic():
        updated = Payment.objects.filter(pk=payment.pk, status=Payment.Status.DECLARED).update(
            status=status, decided_by=account, decided_at=now(), reject_reason=reason,
        )
        if not updated:
            return invalid({"__all__": "Ce paiement a déjà été traité."})
        PaymentEvent.objects.create(payment=payment, actor=account, action=status, note=reason)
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
