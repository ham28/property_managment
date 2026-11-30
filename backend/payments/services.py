from datetime import date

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
    first_month = lease.start_date.year * 12 + lease.start_date.month - 1
    last_month = lease.end_date.year * 12 + lease.end_date.month - 1
    for month_index in range(first_month, last_month + 1):
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        RentDue.objects.get_or_create(
            lease=lease,
            period=f"{year:04d}-{month:02d}",
            defaults={"due_date": date(year, month, lease.due_day), "amount": lease.rent_amount},
        )
