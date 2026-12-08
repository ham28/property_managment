from config.time import today as current_day
from datetime import date, timedelta

from django.db import models, transaction

from .models import Payment, RentDue


class RentDueState(models.TextChoices):
    PAID = "paid", "Payé"
    LATE = "late", "En retard"
    PENDING = "pending", "En attente"


def rent_due_state(rent_due, today):
    paid_amount = rent_due.payments.filter(status=Payment.Status.CONFIRMED).aggregate(
        total=models.Sum("amount", default=0),
    )["total"]
    if paid_amount >= rent_due.amount:
        return RentDueState.PAID, 0
    days_late = (today - rent_due.due_date).days
    if days_late > 0:
        return RentDueState.LATE, days_late
    return RentDueState.PENDING, 0


@transaction.atomic
def generate_rent_dues(lease):
    return ensure_rent_dues(lease, current_day())


@transaction.atomic
def ensure_rent_dues(lease, today):
    if lease.end_date and lease.end_date <= lease.start_date:
        return
    horizon_year, horizon_month = divmod(today.year * 12 + today.month - 1 + 12, 12)
    last_day = lease.end_date - timedelta(days=1) if lease.end_date else date(horizon_year, horizon_month + 1, 28)
    if lease.termination_date:
        last_day = min(last_day, lease.termination_date)
    first_month = lease.start_date.year * 12 + lease.start_date.month - 1
    last_month = last_day.year * 12 + last_day.month - 1
    for month_index in range(first_month, last_month + 1):
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        due_date = date(year, month, lease.due_day)
        if lease.termination_date and due_date > lease.termination_date:
            break
        RentDue.objects.get_or_create(
            lease=lease,
            period=f"{year:04d}-{month:02d}",
            defaults={"due_date": due_date, "amount": lease.rent_amount},
        )
