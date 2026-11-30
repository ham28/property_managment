from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils.timezone import now


class AccountManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, full_name, password=None, **extra_fields):
        if not phone:
            raise ValueError("Le numéro de téléphone est obligatoire.")
        if extra_fields.get("email"):
            extra_fields["email"] = self.normalize_email(extra_fields["email"])
        account = self.model(phone=phone, full_name=full_name, **extra_fields)
        account.set_password(password)
        account.save(using=self._db)
        return account

    def create_superuser(self, phone, full_name, password=None, **extra_fields):
        if not extra_fields.setdefault("is_staff", True) or not extra_fields.setdefault("is_superuser", True):
            raise ValueError("Un superutilisateur doit avoir accès à l’administration.")
        return self.create_user(phone, full_name, password, **extra_fields)


class Account(AbstractBaseUser, PermissionsMixin):
    phone = models.CharField("téléphone", max_length=32, unique=True)
    full_name = models.CharField("nom complet", max_length=255)
    email = models.EmailField("courriel", null=True, blank=True)
    is_active = models.BooleanField("actif", default=True)
    is_staff = models.BooleanField("accès à l’administration", default=False)
    created_at = models.DateTimeField("créé le", default=now, editable=False)

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["full_name"]
    objects = AccountManager()

    def __str__(self):
        return self.full_name
