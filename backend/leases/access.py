from config.time import today as current_day
from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from organizations.access import active_tenants, is_tenant, owned_leases
from organizations.models import OrganizationMembership

from .lifecycle import SIGNED, refresh_lease_status
from .models import Lease, LeaseSignature


def eligible_tenants(property):
    return active_tenants(property.organization_id)


def party_leases(account):
    if is_tenant(account):
        return Lease.objects.filter(
            tenant__account=account, tenant__role=OrganizationMembership.Role.TENANT,
            tenant__joined_at__isnull=False, tenant__removed_at__isnull=True,
            tenant__organization_id=F("property__organization_id"),
            property__organization__deleted_at__isnull=True,
            status__in=[Lease.Status.PENDING_SIGNATURE, *SIGNED],
        )
    return owned_leases(account).filter(landlord=account)


def party_lease(account, lease_id):
    lease = get_object_or_404(party_leases(account).select_related("property", "tenant__account", "landlord"), pk=lease_id)
    return refresh_lease_status(lease, current_day())


def party_role(lease, account):
    return LeaseSignature.Role.LANDLORD if lease.landlord_id == account.pk else LeaseSignature.Role.TENANT


def draft_lease(account, lease_id):
    lease = get_object_or_404(owned_leases(account).filter(landlord=account, property__archived_at__isnull=True)
                              .select_related("property"), pk=lease_id)
    if lease.status != Lease.Status.DRAFT:
        raise PermissionDenied("Ce bail est verrouillé.")
    return lease
