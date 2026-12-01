from datetime import date

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils.timezone import now

from accounts.models import Account
from leases.models import Lease, LeaseSignature
from organizations.models import Organization, OrganizationMembership
from properties.models import Property

from .models import Payment, PaymentEvent, RentDue
from .services import generate_rent_dues, rent_due_state


class RentalModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("0320000000", "Bailleur")
        cls.organization = Organization.objects.create(name="Immeuble", owner=cls.owner)
        cls.tenant = OrganizationMembership.objects.create(
            organization=cls.organization, role=OrganizationMembership.Role.TENANT,
            invited_name="Locataire", invited_phone="0330000000",
        )
        cls.property = Property.objects.create(
            organization=cls.organization, name="Logement", kind=Property.Kind.APARTMENT,
            address="Antananarivo", rent_amount=500, due_day=10,
        )
        cls.lease = Lease.objects.create(
            property=cls.property, tenant=cls.tenant, landlord=cls.owner,
            start_date=date(2025, 12, 20), end_date=date(2026, 2, 5),
            rent_amount=500, deposit_amount=500, due_day=10,
        )

    def test_account_phone_is_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.create_user(self.owner.phone, "Autre compte")

    def test_active_membership_phone_is_unique_within_organization(self):
        values = {
            "organization": self.organization, "role": self.tenant.role,
            "invited_name": self.tenant.invited_name, "invited_phone": self.tenant.invited_phone,
        }
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrganizationMembership.objects.create(**values)
        self.tenant.removed_at = now()
        self.tenant.save()
        OrganizationMembership.objects.create(**values)

    def test_invitation_code_is_unique_across_organizations(self):
        self.tenant.invitation_code = "invitation"
        self.tenant.save()
        other_organization = Organization.objects.create(name="Autre", owner=self.owner)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrganizationMembership.objects.create(
                organization=other_organization, role=self.tenant.role,
                invited_name=self.tenant.invited_name, invited_phone=self.tenant.invited_phone,
                invitation_code=self.tenant.invitation_code,
            )

    def test_signatures_are_unique_by_role_and_lease_version(self):
        values = {
            "lease": self.lease, "signer": self.owner,
            "role": LeaseSignature.Role.LANDLORD, "image": "signatures/exemple.png",
        }
        LeaseSignature.objects.create(**values, version=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LeaseSignature.objects.create(**values, version=1)
        LeaseSignature.objects.create(**values, version=2)

    def test_generate_rent_dues_is_idempotent(self):
        generate_rent_dues(self.lease)
        self.lease.rent_amount = 600
        generate_rent_dues(self.lease)
        self.assertEqual(
            list(RentDue.objects.order_by("period").values_list("period", "due_date", "amount")),
            [
                ("2025-12", date(2025, 12, 10), 500),
                ("2026-01", date(2026, 1, 10), 500),
                ("2026-02", date(2026, 2, 10), 500),
            ],
        )

    def test_rent_due_is_unique_per_lease_and_period(self):
        generate_rent_dues(self.lease)
        with self.assertRaises(IntegrityError), transaction.atomic():
            RentDue.objects.create(
                lease=self.lease, period="2026-01", due_date=date(2026, 1, 10), amount=500,
            )

    def test_lease_end_is_excluded(self):
        self.lease.start_date = date(2026, 12, 1)
        for end_date in (date(2027, 3, 1), date(2027, 2, 28)):
            self.lease.end_date = end_date
            generate_rent_dues(self.lease)
            self.assertEqual(list(RentDue.objects.order_by("period").values_list("period", flat=True)),
                             ["2026-12", "2027-01", "2027-02"])

    def test_rent_due_state_uses_confirmed_payments_only(self):
        generate_rent_dues(self.lease)
        due = RentDue.objects.get(lease=self.lease, period="2026-01")
        payment = Payment.objects.create(
            rent_due=due, amount=250, method="Espèces", declared_by=self.owner,
        )
        Payment.objects.create(
            rent_due=due, amount=250, method="Espèces", declared_by=self.owner,
            status=Payment.Status.CONFIRMED,
        )
        self.assertEqual(rent_due_state(due, date(2026, 1, 10)), ("pending", 0))
        self.assertEqual(rent_due_state(due, date(2026, 1, 13)), ("late", 3))
        payment.status = Payment.Status.CONFIRMED
        payment.save()
        self.assertEqual(rent_due_state(due, date(2026, 1, 13)), ("paid", 0))

    def test_payment_events_are_immutable(self):
        generate_rent_dues(self.lease)
        due = RentDue.objects.get(lease=self.lease, period="2026-01")
        payment = Payment.objects.create(
            rent_due=due, amount=500, method="Espèces", declared_by=self.owner,
        )
        event = PaymentEvent.objects.create(
            payment=payment, actor=self.owner, action=PaymentEvent.Action.DECLARED,
        )
        event.note = "Nouvelle note"
        with self.assertRaises(ValueError):
            event.save()
        with self.assertRaises(ValueError):
            event.delete()
        events = PaymentEvent.objects.filter(pk=event.pk)
        with self.assertRaises(ValueError):
            events.update(note="Nouvelle note")
        with self.assertRaises(ValueError):
            events.delete()
        event.refresh_from_db()
        self.assertEqual(event.note, "")
