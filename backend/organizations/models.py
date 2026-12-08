from django.conf import settings
from django.db import models
from django.utils.timezone import now
from django.core.files.storage import storages


class Organization(models.Model):
    name = models.CharField("nom", max_length=255)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, verbose_name="propriétaire")
    description = models.TextField(blank=True)
    created_at = models.DateTimeField("créée le", default=now, editable=False)
    deleted_at = models.DateTimeField("supprimée le", null=True, blank=True)

    def __str__(self):
        return self.name


class OrganizationMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Propriétaire"
        TENANT = "tenant", "Locataire"

    organization = models.ForeignKey(Organization, models.CASCADE, verbose_name="organisation")
    account = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, verbose_name="compte")
    role = models.CharField("rôle", max_length=6, choices=Role.choices)
    invited_name = models.CharField("nom de l’invité", max_length=255)
    invited_phone = models.CharField("téléphone de l’invité", max_length=32)
    invitation_code = models.CharField("code d’invitation", max_length=64, unique=True, null=True, blank=True)
    joined_at = models.DateTimeField("adhésion le", null=True, blank=True)
    removed_at = models.DateTimeField("retrait le", null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "invited_phone"],
                condition=models.Q(removed_at__isnull=True),
                name="unique_active_membership_phone",
            ),
        ]

    def __str__(self):
        return self.invited_name


def cin_storage():
    return storages["cin"]


class TenantProfile(models.Model):
    class Status(models.TextChoices):
        INCOMPLETE = "incomplete", "Incomplet"
        PENDING = "pending", "À valider"
        VALIDATED = "validated", "Validé"
        REJECTED = "rejected", "Refusé"

    membership = models.OneToOneField(OrganizationMembership, models.CASCADE, related_name="profile")
    cin_number = models.CharField(max_length=12, blank=True, default="")
    address = models.CharField(max_length=200, blank=True, default="")
    cin_recto = models.ImageField(storage=cin_storage, null=True, blank=True)
    cin_verso = models.ImageField(storage=cin_storage, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INCOMPLETE)
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True)
    reject_reason = models.TextField(blank=True)


class Guarantor(models.Model):
    class Relation(models.TextChoices):
        FATHER = "father", "Père"
        MOTHER = "mother", "Mère"
        BROTHER = "brother", "Frère"
        SISTER = "sister", "Sœur"
        FRIEND = "friend", "Ami(e)"
        OTHER = "other", "Autre"

    profile = models.ForeignKey(TenantProfile, models.CASCADE, related_name="guarantors")
    full_name = models.CharField(max_length=255)
    phone = models.CharField(max_length=32)
    address = models.CharField(max_length=255)
    cin_number = models.CharField(max_length=12)
    relation = models.CharField(max_length=7, choices=Relation.choices)
    relation_other = models.CharField(max_length=255, blank=True)
