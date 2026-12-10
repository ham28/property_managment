from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils.timezone import now


class RentDue(models.Model):
    lease = models.ForeignKey("leases.Lease", models.CASCADE, verbose_name="bail")
    period = models.CharField("période", max_length=7, validators=[
        RegexValidator(r"^[0-9]{4}-(0[1-9]|1[0-2])\Z", "Utilisez le format AAAA-MM."),
    ])
    due_date = models.DateField("date d’échéance")
    amount = models.PositiveIntegerField("montant")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lease", "period"], name="unique_rent_due_per_period"),
        ]

    def __str__(self):
        return self.period


class PaymentStatus(models.TextChoices):
    DECLARED = "declared", "Déclaré"
    CONFIRMED = "confirmed", "Confirmé"
    REJECTED = "rejected", "Rejeté"


class Payment(models.Model):
    batch = models.UUIDField(null=True, blank=True, db_index=True)
    request_key = models.UUIDField(null=True, blank=True, db_index=True)
    Status = PaymentStatus

    rent_due = models.ForeignKey(RentDue, models.PROTECT, related_name="payments", verbose_name="échéance")
    amount = models.PositiveIntegerField("montant")
    method = models.CharField("mode de paiement", max_length=64)
    reference = models.CharField("référence", max_length=255, blank=True)
    proof = models.ImageField("justificatif", upload_to="paiements/", null=True, blank=True)
    declared_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="declared_payments", verbose_name="déclaré par")
    declared_at = models.DateTimeField("déclaré le", default=now, editable=False)
    status = models.CharField("statut", max_length=9, choices=Status.choices, default=Status.DECLARED)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="decided_payments", null=True, blank=True, verbose_name="décidé par")
    decided_at = models.DateTimeField("décidé le", null=True, blank=True)
    reject_reason = models.TextField("motif du rejet", blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["declared_by", "request_key"],
                condition=models.Q(request_key__isnull=False),
                name="unique_payment_request_key",
            ),
        ]


class PaymentEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Un événement de paiement ne peut pas être modifié.")

    def delete(self):
        raise ValueError("Un événement de paiement ne peut pas être supprimé.")

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            raise ValueError("Un événement de paiement ne peut pas être modifié.")
        return super().bulk_create(objs, *args, **kwargs)


class PaymentEvent(models.Model):
    Action = PaymentStatus

    payment = models.ForeignKey(Payment, models.PROTECT, verbose_name="paiement")
    action = models.CharField(max_length=9, choices=Action.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, verbose_name="auteur")
    at = models.DateTimeField("date", default=now, editable=False)
    note = models.TextField(blank=True)

    objects = PaymentEventQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Un événement de paiement ne peut pas être modifié.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Un événement de paiement ne peut pas être supprimé.")
