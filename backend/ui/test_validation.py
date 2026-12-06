from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Account
from organizations.dossier import GuarantorForm
from payments.workflow import DeclarationForm
from properties.models import Property
from properties.workflow import PropertyForm
from ui.inputs import MONEY, RENT, MoneyField


class ValidationTests(TestCase):
    def test_registration_and_legacy_phone_login(self):
        client = APIClient()
        path = "/api/auth/register"
        payload = {"full_name": "A2", "phone": "261340000000", "password": "court"}
        errors = client.post(path, payload, format="json").json()["errors"]
        self.assertEqual(errors, {"full_name": "Entrez un nom valide.", "password": "Au moins 6 caractères.",
                                  "phone": "Numéro invalide. Exemple : 034 00 000 00."})
        payload.update(full_name="Éva Rabe", phone="+261 34.00-000 00", password="exemple")
        self.assertEqual(client.post(path, payload, format="json").status_code, 200)
        self.assertTrue(Account.objects.filter(phone="0340000000").exists())
        legacy = Account.objects.create_user("+261 33.00-000 01", "Compte existant", "exemple")
        for phone in ("0340000000", "034 00-000.00", "+261340000000", "0330000001", "+261 33 00 000 01"):
            with self.subTest(phone=phone):
                self.assertEqual(client.post("/api/auth/login", {"phone": phone, "password": "exemple"},
                                             format="json").status_code, 200)
        legacy.refresh_from_db()
        self.assertEqual(legacy.phone, "+261 33.00-000 01")
        self.assertEqual(client.post(path, {**payload, "phone": "0330000001"}, format="json").status_code, 400)
        result = client.post("/api/auth/login", {"phone": "invalide", "password": "exemple"}, format="json")
        self.assertEqual(set(result.json()["errors"]), {"password"})

    def test_guarantor_fields(self):
        payload = {"full_name": "J9", "phone": "123", "address": "Antananarivo",
                   "cin_number": "123", "relation": "father"}
        self.assertEqual(set(GuarantorForm(payload).errors), {"full_name", "phone", "cin_number"})
        payload.update(full_name="Zo", phone="+261 34.00-000 00", cin_number="012 345 678 901")
        form = GuarantorForm(payload)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["phone"], "0340000000")
        self.assertEqual(form.cleaned_data["cin_number"], "012345678901")

    def test_amounts_and_reference(self):
        for value in ("0", "1.0", "3,5", -1):
            with self.subTest(value=value), self.assertRaisesMessage(ValidationError, RENT["pattern_message"]):
                MoneyField(RENT).clean(value)
        self.assertEqual(MoneyField(RENT).clean(" 650 000 "), 650000)
        self.assertEqual(MoneyField(MONEY).clean("0"), 0)
        self.assertEqual(set(DeclarationForm({"method": "Espèces", "reference": "x" * 61, "amount": "1.5"}).errors),
                         {"reference", "amount"})
        self.assertTrue(DeclarationForm({"method": "Espèces", "reference": "x" * 60, "amount": "1 500"}).is_valid())

    def test_property_dimensions(self):
        payload = {"name": "Maison", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                   "rent_amount": "500", "due_day": 15, "surface_m2": 10000, "rooms": 100}
        self.assertEqual(set(PropertyForm(payload).errors), {"surface_m2", "rooms"})
        payload.update(surface_m2="1.0", rooms=0, rent_amount=0)
        self.assertEqual(set(PropertyForm(payload).errors), {"surface_m2", "rooms", "rent_amount"})
        payload.update(surface_m2=9999, rooms=99, rent_amount="650 000")
        self.assertTrue(PropertyForm(payload).is_valid())
        payload.update(surface_m2="", rooms="")
        self.assertTrue(PropertyForm(payload).is_valid())
