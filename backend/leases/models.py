from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.timezone import now


class Lease(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        PENDING_SIGNATURE = "pending_signature", "En attente de signature"
        ACTIVE = "active", "Actif"
        NOTICE = "notice", "Préavis en cours"
        EXPIRED = "expired", "Échu"
        ENDED = "ended", "Terminé"
        CANCELLED = "cancelled", "Annulé"

    class TerminationState(models.TextChoices):
        NONE = "none", "Aucun congé"
        PENDING = "pending", "En attente"
        ACCEPTED = "accepted", "Accepté"
        REFUSED = "refused", "Refusé"

    property = models.ForeignKey("properties.Property", models.PROTECT, verbose_name="bien")
    tenant = models.ForeignKey("organizations.OrganizationMembership", models.PROTECT, verbose_name="locataire")
    landlord = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, verbose_name="bailleur")
    start_date = models.DateField("date de début")
    end_date = models.DateField("date de fin", null=True, blank=True)
    notice_months = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(12)])
    end_conditions = models.TextField(blank=True, default="")
    termination_date = models.DateField(null=True, blank=True)
    termination_requested_at = models.DateTimeField(null=True, blank=True)
    terminated_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                      related_name="+")
    termination_reason = models.TextField(blank=True, default="")
    termination_state = models.CharField(max_length=8, choices=TerminationState.choices, default=TerminationState.NONE)
    termination_decided_at = models.DateTimeField(null=True, blank=True)
    termination_decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                               related_name="+")
    termination_decision_reason = models.TextField(blank=True, default="")
    renewed_from = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="renewals")
    rent_amount = models.PositiveIntegerField("loyer")
    deposit_amount = models.PositiveIntegerField("dépôt de garantie")
    due_day = models.PositiveSmallIntegerField("jour d’échéance", validators=[MinValueValidator(1), MaxValueValidator(28)])
    terms_text = models.TextField("clauses", blank=True)
    contract_snapshot = models.JSONField(null=True, blank=True)
    status = models.CharField("statut", max_length=17, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField("créé le", default=now, editable=False)
    activated_at = models.DateTimeField("activé le", null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(due_day__range=(1, 28)), name="lease_due_day_range"),
        ]


class LeaseSignature(models.Model):
    class Role(models.TextChoices):
        LANDLORD = "landlord", "Bailleur"
        TENANT = "tenant", "Locataire"

    lease = models.ForeignKey(Lease, models.CASCADE, verbose_name="bail")
    signer = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, verbose_name="signataire")
    role = models.CharField("rôle", max_length=8, choices=Role.choices)
    version = models.PositiveIntegerField("version du bail")
    image = models.ImageField("signature", upload_to="signatures/")
    signed_at = models.DateTimeField("signé le", default=now, editable=False)
    ip = models.GenericIPAddressField("adresse IP", null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lease", "role", "version"], name="unique_signature_per_lease_version"),
        ]


class LeaseDocument(models.Model):
    lease = models.ForeignKey(Lease, models.CASCADE, verbose_name="bail")
    version = models.PositiveIntegerField()
    pdf = models.FileField(upload_to="baux/")
    sha256 = models.CharField(max_length=64)
    generated_at = models.DateTimeField("généré le", default=now, editable=False)
