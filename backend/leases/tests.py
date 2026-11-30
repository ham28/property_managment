from functools import partial
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import now
from PIL import Image, ImageDraw
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from reportlab.platypus import SimpleDocTemplate

from accounts.models import Account
from organizations.models import Organization, OrganizationMembership
from payments.models import RentDue
from properties.models import Property, PropertyItem

from .articles import build_articles
from .models import Lease, LeaseDocument, LeaseSignature


def png(name="signature.png", ink="#173247"):
    buffer = BytesIO()
    image = Image.new("RGB", (320, 100), "white")
    ImageDraw.Draw(image).line([(15, 75), (70, 25), (95, 70), (155, 30), (200, 68), (285, 50)],
                               fill=ink, width=4)
    image.save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


def authenticated(account):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=account).key}")
    return client


class LeaseFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("0320000000", "Bailleur")
        cls.tenant = Account.objects.create_user("0320000001", "Locataire")
        cls.third = Account.objects.create_user("0320000002", "Tiers")
        organization = Organization.objects.create(name="Organisation", owner=cls.owner)
        cls.item = Property.objects.create(
            organization=organization, name="Maison témoin", kind=Property.Kind.HOUSE,
            address="Antananarivo", rent_amount=500, due_day=15,
        )
        memberships = OrganizationMembership.objects
        cls.member = memberships.create(
            organization=organization, account=cls.tenant, role=OrganizationMembership.Role.TENANT,
            invited_name=cls.tenant.full_name, invited_phone=cls.tenant.phone, joined_at=now(),
        )
        other = Organization.objects.create(name="Autre organisation", owner=cls.third)
        cls.other_member = memberships.create(
            organization=other, account=cls.third, role=OrganizationMembership.Role.TENANT,
            invited_name="Tiers", invited_phone=cls.third.phone, joined_at=now(),
        )

    def setUp(self):
        self.owner_api = authenticated(self.owner)
        self.tenant_api = authenticated(self.tenant)
        self.third_api = authenticated(self.third)
        self.media = TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        settings = self.settings(MEDIA_ROOT=self.media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.payload = {
            "tenant": self.member.pk, "start_date": "2026-01-01", "end_date": "2026-03-31",
            "rent_amount": 500, "deposit_amount": 500, "due_day": 15, "terms_text": "Clauses & inventaire.",
        }

    def create(self):
        response = self.owner_api.post(f"/api/properties/{self.item.pk}/leases", self.payload, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return Lease.objects.get()

    def send(self, lease):
        response = self.owner_api.post(f"/api/leases/{lease.pk}/send", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.PENDING_SIGNATURE)

    def sign(self, client, lease):
        return client.post(f"/api/leases/{lease.pk}/sign", {"signature": png()}, format="multipart",
                           REMOTE_ADDR="192.0.2.12", HTTP_X_FORWARDED_FOR="198.51.100.8")

    def test_full_workflow_and_verification(self):
        PropertyItem.objects.create(property=self.item, label="Fenêtre", description="Bon état", entry_photo=png("photo.png"))
        screen = self.owner_api.get(f"/api/ui/biens/{self.item.pk}/baux/nouveau").json()
        fields = {field["key"]: field for field in screen["elements"][1]["fields"]}
        self.assertEqual(fields["rent_amount"]["value"], self.item.rent_amount)
        self.assertEqual(fields["due_day"]["value"], self.item.due_day)
        self.assertEqual(fields["terms_text"]["value"], "")
        self.assertFalse(fields["terms_text"]["required"])
        lease = self.create()
        root = f"/api/leases/{lease.pk}"
        updates = {**self.payload, "terms_text": "Clauses modifiées & inventaire."}
        self.assertEqual(self.owner_api.put(root, updates, format="json").status_code, 200)
        self.assertEqual(self.tenant_api.get(f"/api/ui/baux/{lease.pk}").status_code, 404)
        self.send(lease)
        self.assertEqual(self.owner_api.put(root, self.payload, format="json").status_code, 403)
        self.assertEqual(self.owner_api.get(f"/api/ui/baux/{lease.pk}/modifier").status_code, 403)
        self.assertEqual(self.sign(self.third_api, lease).status_code, 404)
        fields = self.tenant_api.get(f"/api/ui/baux/{lease.pk}/signature").json()["elements"]
        self.assertIn({"type": "signature_pad", "key": "signature", "label": "Votre signature", "required": True}, fields)
        self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)
        self.assertFalse(LeaseDocument.objects.exists())
        self.assertFalse(RentDue.objects.exists())
        duplicate = self.sign(self.tenant_api, lease)
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("signature", duplicate.json()["errors"])
        self.assertEqual(self.sign(self.owner_api, lease).status_code, 200)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.ACTIVE)
        self.assertEqual(lease.terms_text, updates["terms_text"])
        self.assertEqual(self.owner_api.put(root, self.payload, format="json").status_code, 403)
        self.assertEqual(self.sign(self.owner_api, lease).status_code, 400)

        signatures = {signature.role: signature for signature in LeaseSignature.objects.all()}
        self.assertEqual(signatures[LeaseSignature.Role.TENANT].signer, self.tenant)
        self.assertEqual(signatures[LeaseSignature.Role.LANDLORD].signer, self.owner)
        for signature in signatures.values():
            self.assertEqual(signature.version, lease.version)
            self.assertEqual(signature.ip, "192.0.2.12")
            self.assertLessEqual(signature.signed_at, lease.activated_at)

        document = LeaseDocument.objects.get(lease=lease, version=lease.version)
        self.assertEqual(document.generated_at, lease.activated_at)
        response = self.tenant_api.get(f"{root}/pdf")
        self.assertEqual(response.headers["Content-Type"], "application/pdf")
        content = b"".join(response.streaming_content)
        response.close()
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertEqual(sha256(content).hexdigest(), document.sha256)
        screen = self.owner_api.get(f"/api/ui/baux/{lease.pk}/pdf").json()
        self.assertEqual(screen["elements"][0]["sha256"], document.sha256)
        self.assertEqual(self.third_api.get(f"{root}/pdf").status_code, 404)
        self.assertEqual(self.third_api.get(f"{root}/verify").status_code, 404)
        self.assertEqual(APIClient().get(f"{root}/pdf").status_code, 401)
        self.assertTrue(self.owner_api.get(f"{root}/verify").json()["valid"])
        self.assertEqual(list(RentDue.objects.filter(lease=lease).order_by("period").values_list("period", flat=True)),
                         ["2026-01", "2026-02", "2026-03"])
        with open(document.pdf.path, "ab") as file:
            file.write(b"\n% document modifie")
        verification = self.tenant_api.get(f"{root}/verify").json()
        self.assertFalse(verification["valid"])
        self.assertNotEqual(verification["actual_sha256"], verification["sha256"])

    def test_validation_rejects_foreign_tenant_and_reversed_dates(self):
        url = f"/api/properties/{self.item.pk}/leases"
        payload = {**self.payload, "tenant": self.other_member.pk, "end_date": "2025-12-31"}
        response = self.owner_api.post(url, payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"tenant", "end_date"})
        self.assertFalse(Lease.objects.exists())

    def test_failed_finalization_leaves_previous_signature_and_allows_retry(self):
        lease = self.create()
        self.send(lease)
        self.assertEqual(self.sign(self.owner_api, lease).status_code, 200)
        with patch("leases.services.generate_rent_dues", side_effect=RuntimeError("Échec simulé")):
            with self.assertRaises(RuntimeError):
                self.sign(self.tenant_api, lease)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.PENDING_SIGNATURE)
        self.assertEqual(LeaseSignature.objects.count(), 1)
        self.assertFalse(LeaseDocument.objects.exists())
        self.assertEqual(len(list(Path(self.media.name).rglob("*.png"))), 1)
        self.assertEqual(len(list(Path(self.media.name).rglob("*.pdf"))), 0)
        self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)

    def test_articles_with_optional_clauses_and_text_inventory(self):
        self.payload.update(rent_amount=650000, deposit_amount=1200000, terms_text=" ")
        lease = self.create()
        PropertyItem.objects.create(property=self.item, label="Fenêtre", description="Bon état", entry_photo=png("photo.png"))
        articles = build_articles(lease)
        self.assertEqual([title for title, _ in articles], [
            "Objet", "Durée", "Loyer", "Caution", "Paiement et preuve", "Inventaire d’entrée",
            "Obligations du locataire", "Obligations du bailleur", "Résiliation", "Modification",
        ])
        self.assertEqual(articles[1][1], "Du 01/01/2026 au 31/03/2026.")
        self.assertIn("650 000 Ar par mois, payable au plus tard le 15", articles[2][1])
        self.assertIn("1 200 000 Ar", articles[3][1])
        self.assertIn("\n- Fenêtre : Bon état\n", articles[5][1])
        self.assertNotIn("photo.png", articles[5][1])
        self.send(lease)
        detail = self.tenant_api.get(f"/api/ui/baux/{lease.pk}").json()["elements"]
        signature = self.tenant_api.get(f"/api/ui/baux/{lease.pk}/signature").json()["elements"]
        self.assertEqual(detail[1:21], signature[1:21])
        self.assertEqual(signature[1]["value"], "1) Objet")
        self.assertEqual(signature[20]["value"], articles[-1][1])
        lease.terms_text = "Condition particulière."
        self.assertEqual(build_articles(lease), [*articles, ("Clauses particulières", "Condition particulière.")])

    def test_pdf_contains_articles_and_only_two_signature_images(self):
        self.payload["rent_amount"] = 650000
        self.payload.pop("terms_text")
        lease = self.create()
        self.assertEqual(lease.terms_text, "")
        PropertyItem.objects.create(property=self.item, label="Fenêtre", description="Bon état",
                                    entry_photo=png("photo.png", ink="#990000"))
        self.send(lease)
        self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)
        with patch("leases.pdf.SimpleDocTemplate", new=partial(SimpleDocTemplate, pageCompression=0)):
            response = self.owner_api.post(f"/api/leases/{lease.pk}/sign",
                {"signature": png(ink="#009900")}, format="multipart")
        self.assertEqual(response.status_code, 200)
        document = LeaseDocument.objects.get()
        with document.pdf.open("rb") as pdf:
            content = pdf.read()
        self.assertIn(rb"1\) Objet", content)
        self.assertIn(b"650 000 Ar", content)
        self.assertEqual(content.count(b"/Subtype /Image"), 2)
