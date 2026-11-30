from django import forms
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.timezone import localdate, now

from leases.models import Lease
from organizations.access import is_tenant, owned_leases, tenant_leases
from ui.elements import card, field, list_
from ui.format import date_fr, datetime_fr, montant
from ui.registry import screen
from ui.workflow import endpoint, form_errors, image_file, invalid, link, navigate, page, photo, submission, success

from .models import Payment, PaymentEvent, RentDue
from .services import RentDueState, rent_due_state


class DeclarationForm(forms.ModelForm):
    amount = forms.IntegerField(min_value=1)

    class Meta:
        model = Payment
        fields = ("amount", "method", "reference", "proof")


class RejectionForm(forms.Form):
    reject_reason = forms.CharField()


def rent_dues(leases):
    return RentDue.objects.filter(lease__in=leases).select_related("lease__property").order_by("due_date", "pk")


def due_card(due, state, days_late, *, action=None):
    labels = {
        RentDueState.PAID: ("Payé", "success"),
        RentDueState.LATE: ("En retard", "error"),
        RentDueState.PENDING: ("À venir", "neutral"),
    }
    label, tone = labels[state]
    lines = [f"Échéance · {date_fr(due.due_date)}", f"Montant · {montant(due.amount)}"]
    if days_late:
        lines.append(f"Jours de retard · {days_late}")
    return card(due.period, subtitle=due.lease.property.name, lines=lines,
                badge={"label": label, "tone": tone}, action=action)


@screen("loyers")
def rent_screen(request):
    leases = tenant_leases(request.user)
    today = localdate()
    cards = []
    for due in rent_dues(leases):
        state, days_late = rent_due_state(due, today)
        target = f"loyers/{due.pk}/declarer" if state != RentDueState.PAID and due.lease.status == Lease.Status.ACTIVE else None
        cards.append(due_card(due, state, days_late, action=navigate(target) if target else None))
    return page("loyers", "Mes loyers", [
        list_(cards, "Aucun loyer."),
        *[link(f"Historique · {lease.property.name}", f"baux/{lease.pk}/historique")
          for lease in leases.select_related("property").order_by("pk")],
    ], tenant=True)


def active_due(account, due_id):
    return get_object_or_404(rent_dues(tenant_leases(account).filter(status=Lease.Status.ACTIVE)), pk=due_id)


@screen("loyers/<int:due_id>/declarer")
def declaration_screen(request, due_id):
    due = active_due(request.user, due_id)
    return page("declaration_paiement", "Déclarer un paiement", [
        due_card(due, *rent_due_state(due, localdate())),
        photo("proof", "Justificatif"),
        submission("declaration", [
            field("amount", "Montant (Ar)", "number", True),
            field("method", "Mode de paiement", required=True),
            field("reference", "Référence"),
        ], f"loyers/{due.pk}/paiements", label="Déclarer", offline=True),
    ], tenant=True)


def owned_payments(account):
    return Payment.objects.filter(rent_due__lease__in=owned_leases(account)).select_related(
        "rent_due__lease__property", "declared_by",
    )


def payment_card(payment, *, action=None, show_proof=False):
    return card(payment.declared_by.full_name, subtitle=payment.rent_due.lease.property.name, lines=[
        f"Période · {payment.rent_due.period}", f"Montant · {montant(payment.amount)}",
        f"Mode de paiement · {payment.method}", *([f"Référence · {payment.reference}"] if payment.reference else []),
    ], image_url=f"/api/paiements/{payment.pk}/justificatif" if show_proof and payment.proof else None, action=action)


@screen("paiements")
def pending_screen(request):
    pending = owned_payments(request.user).filter(status=Payment.Status.DECLARED).order_by("declared_at", "pk")
    return page("paiements", "Paiements à valider", [
        list_([payment_card(payment, action=navigate(f"paiements/{payment.pk}")) for payment in pending],
              "Aucun paiement à valider."),
    ])


@screen("paiements/<int:payment_id>")
def review_screen(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id, status=Payment.Status.DECLARED)
    return page("validation_paiement", "Valider un paiement", [
        payment_card(payment, show_proof=True),
        submission("confirmation", [], f"paiements/{payment.pk}/confirmer", label="Confirmer le paiement"),
        submission("rejet", [field("reject_reason", "Motif du rejet", "textarea", True)],
                   f"paiements/{payment.pk}/rejeter", label="Rejeter le paiement"),
        link("Historique du bail", f"baux/{payment.rent_due.lease_id}/historique"),
    ])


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
    ], tenant=tenant)


@endpoint("POST")
def declare(request, due_id):
    due = active_due(request.user, due_id)
    bound = DeclarationForm(request.data, request.FILES, instance=Payment(rent_due=due, declared_by=request.user))
    if not bound.is_valid():
        return form_errors(bound)
    with transaction.atomic():
        payment = bound.save()
        PaymentEvent.objects.create(payment=payment, actor=request.user, action=PaymentEvent.Action.DECLARED)
    return success("Paiement déclaré.", "loyers")


def decide(account, payment, status, reason=""):
    with transaction.atomic():
        updated = Payment.objects.filter(pk=payment.pk, status=Payment.Status.DECLARED).update(
            status=status, decided_by=account, decided_at=now(), reject_reason=reason,
        )
        if not updated:
            return invalid({"__all__": "Ce paiement a déjà été traité."})
        PaymentEvent.objects.create(payment=payment, actor=account, action=status, note=reason)
    return success("Paiement confirmé." if status == Payment.Status.CONFIRMED else "Paiement rejeté.", "paiements")


@endpoint("POST")
def confirm_payment(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    return decide(request.user, payment, Payment.Status.CONFIRMED)


@endpoint("POST")
def reject_payment(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    bound = RejectionForm(request.data)
    if not bound.is_valid():
        return form_errors(bound)
    return decide(request.user, payment, Payment.Status.REJECTED, bound.cleaned_data["reject_reason"])


@endpoint("GET")
def proof_photo(request, payment_id):
    payment = get_object_or_404(owned_payments(request.user), pk=payment_id)
    return image_file(payment.proof)
