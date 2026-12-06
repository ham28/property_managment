def clause_lines(text):
    return [line for part in text.splitlines() if (line := part.strip())]


def capture_contract(lease):
    home, member = lease.property, lease.tenant
    tenant = member.account
    return {
        "landlord": {"name": lease.landlord.full_name, "phone": lease.landlord.phone},
        "tenant": {"name": tenant.full_name if tenant else member.invited_name,
                   "phone": tenant.phone if tenant else member.invited_phone},
        "property": {"name": home.name, "kind": home.get_kind_display(), "address": home.address,
                     "description": home.description, "furnished": home.furnished,
                     "surface_m2": home.surface_m2, "rooms": home.rooms},
        "start_date": lease.start_date.isoformat(), "end_date": lease.end_date.isoformat() if lease.end_date else None,
        "duration": "fixed" if lease.end_date else "open", "notice_months": lease.notice_months,
        "end_conditions": lease.end_conditions,
        "rent_amount": lease.rent_amount, "deposit_amount": lease.deposit_amount,
        "due_day": lease.due_day, "terms_text": lease.terms_text,
        "clauses": clause_lines(lease.terms_text),
        "inventory": list(home.propertyitem_set.order_by("created_at", "pk").values("label", "description")),
    }


def contract_data(lease):
    return capture_contract(lease) if lease.status == lease.Status.DRAFT else lease.contract_snapshot
