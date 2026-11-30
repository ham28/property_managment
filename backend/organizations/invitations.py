from django.db.models import Q


def property_memberships(property):
    return Q(invitation_code__startswith=f"bien:{property.pk}:") | Q(lease__property=property)


def invitation_match(code):
    if len(code) == 6 and code.isascii() and code.isdigit():
        return Q(invitation_code=code) | Q(invitation_code__startswith="bien:", invitation_code__endswith=f":{code}")
    return Q(invitation_code=code) & ~Q(invitation_code__startswith="bien:")


def consumed_code(membership):
    if membership.invitation_code.startswith("bien:"):
        prefix, property_id, _ = membership.invitation_code.split(":")
        return f"{prefix}:{property_id}:inscrit-{membership.pk}"
    return None
