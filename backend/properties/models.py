from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.timezone import now


class Property(models.Model):
    class Kind(models.TextChoices):
        HOUSE = "house", "Maison"
        APARTMENT = "apartment", "Appartement"

    organization = models.ForeignKey("organizations.Organization", models.CASCADE, verbose_name="organisation")
    name = models.CharField("nom", max_length=255)
    kind = models.CharField("type", max_length=9, choices=Kind.choices)
    address = models.CharField("adresse", max_length=255)
    description = models.TextField(blank=True)
    furnished = models.BooleanField("meublé", default=False)
    surface_m2 = models.PositiveIntegerField("surface", null=True, blank=True, validators=[MinValueValidator(1)])
    rooms = models.PositiveIntegerField("pièces", null=True, blank=True, validators=[MinValueValidator(1)])
    rent_amount = models.PositiveIntegerField("loyer")
    due_day = models.PositiveSmallIntegerField("jour d’échéance", validators=[MinValueValidator(1), MaxValueValidator(28)])
    created_at = models.DateTimeField("créé le", default=now, editable=False)
    archived_at = models.DateTimeField("archivé le", null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(due_day__range=(1, 28)), name="property_due_day_range"),
        ]

    def __str__(self):
        return self.name


class PropertyItem(models.Model):
    property = models.ForeignKey(Property, models.CASCADE, verbose_name="bien")
    label = models.CharField("libellé", max_length=255)
    description = models.TextField(blank=True)
    entry_photo = models.ImageField("photo d’entrée", upload_to="inventaire/", null=True, blank=True)
    created_at = models.DateTimeField("créé le", default=now, editable=False)

    def __str__(self):
        return self.label
