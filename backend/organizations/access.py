from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from leases.models import Lease
from properties.models import Property

from .models import Organization, OrganizationMembership


TENANT_GROUP = "Locataires"


def is_tenant(account):
    return (
        account.groups.filter(name=TENANT_GROUP).exists()
        or OrganizationMembership.objects.filter(account=account, role=OrganizationMembership.Role.TENANT).exists()
    )


def require_owner(account):
    if is_tenant(account):
        raise PermissionDenied("Cette action est réservée aux propriétaires.")


def owned_organizations(account):
    require_owner(account)
    return Organization.objects.filter(owner=account, deleted_at__isnull=True)


def owned_organization(account, organization_id):
    return get_object_or_404(owned_organizations(account), pk=organization_id)


def owned_property(account, property_id):
    return get_object_or_404(
        Property.objects.filter(organization__in=owned_organizations(account), archived_at__isnull=True),
        pk=property_id,
    )


def tenant_leases(account):
    return Lease.objects.filter(
        tenant__account=account, tenant__role=OrganizationMembership.Role.TENANT,
        tenant__joined_at__isnull=False, tenant__removed_at__isnull=True,
        tenant__organization_id=F("property__organization_id"),
        property__organization__deleted_at__isnull=True,
        status__in=[Lease.Status.ACTIVE, Lease.Status.ENDED],
    )


def owned_leases(account):
    return Lease.objects.filter(property__organization__in=owned_organizations(account))
