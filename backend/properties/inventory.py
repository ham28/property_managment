from django.core.exceptions import PermissionDenied
from django.db.models import F

from leases.models import Lease

from .models import Property


LOCKED_INVENTORY = "L'inventaire ne peut plus être modifié : un bail est en cours de signature ou actif."


def lock_inventory(property_id):
    Property.objects.filter(pk=property_id).update(due_day=F("due_day"))


def inventory_locked(property):
    return property.lease_set.filter(status__in=[Lease.Status.PENDING_SIGNATURE, Lease.Status.ACTIVE]).exists()


def require_editable_inventory(property):
    if inventory_locked(property):
        raise PermissionDenied(LOCKED_INVENTORY)
