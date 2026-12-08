from datetime import date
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
from organizations.models import Organization, OrganizationMembership, TenantProfile
from payments.models import RentDue
from properties.models import Property, PropertyItem

from .articles import build_articles
from .contract import contract_blocks, contract_subtitle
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
        for member in (cls.member, cls.other_member):
            TenantProfile.objects.create(membership=member, status=TenantProfile.Status.VALIDATED)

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
        screen = self.owner_api.get(f"/api/ui/biens/{self.item.pk}/contrat/nouveau").json()
        fields = {field["key"]: field for item in screen["elements"][2]["fields"]
                  for field in item.get("fields", [item])}
        self.assertEqual(fields["tenant"]["value"], self.member.pk)
        self.assertEqual(fields["rent_amount"]["value"], self.item.rent_amount)
        self.assertEqual(fields["due_day"]["value"], self.item.due_day)
        self.assertEqual(fields["clauses"]["value"], [])
        self.assertEqual(fields["clauses"]["type"], "list")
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
        self.assertEqual(signature[1]["action"]["target"], f"/api/ui/baux/{lease.pk}/apercu")
        values = [element["value"] for element in detail if element["type"] == "text"]
        self.assertIn("1) Objet", values)
        self.assertIn(articles[-1][1], values)
        self.assertIn("IV. ANNEXES", values)
        lease.terms_text = "Condition particulière."
        self.assertEqual(build_articles(lease), articles)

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
        self.assertIn(rb"I. D\311SIGNATION DES PARTIES", content)
        self.assertIn(rb"II. D\311SIGNATION DU LOGEMENT", content)
        approval = rb"Lu et approuv\351"
        generated = rb"Document g\351n\351r\351 le"
        self.assertEqual(content.count(approval), 2)
        self.assertEqual(content.count(generated), 1)
        self.assertGreater(content.index(generated), content.rindex(approval))
        self.assertNotIn(rb"Sign\351 le", content)
        self.assertNotIn(rb"Sign\351 par", content)
        self.assertIn(b"Logement non meubl", content)

    def test_furnished_contract_is_frozen_between_signatures(self):
        self.item.furnished, self.item.surface_m2, self.item.rooms = True, 65, 3
        self.item.save(update_fields=["furnished", "surface_m2", "rooms"])
        window = PropertyItem.objects.create(property=self.item, label="Fenêtre", description="Texte original")
        self.payload.update(rent_amount="650 000", deposit_amount="650 000")
        lease = self.create()
        self.send(lease)
        self.assertEqual(lease.contract_snapshot["rent_amount"], 650000)
        expected = build_articles(lease)
        self.assertEqual(expected[5][0], "Inventaire d'entrée et état du mobilier")
        self.assertIn("Le logement est loué meublé", expected[5][1])
        self.assertIn(("Surface : 65 m²", "body"), list(contract_blocks(lease)))
        self.assertIn(("Pièces : 3", "body"), list(contract_blocks(lease)))
        self.assertIn("Logement meublé", contract_subtitle(lease))
        self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)
        Property.objects.filter(pk=self.item.pk).update(name="Bien modifié", furnished=False, surface_m2=99)
        PropertyItem.objects.filter(pk=window.pk).update(description="Texte modifié")
        Lease.objects.filter(pk=lease.pk).update(terms_text="Clauses modifiées")
        lease.refresh_from_db()
        self.assertEqual(build_articles(lease), expected)
        detail = self.tenant_api.get(f"/api/ui/baux/{lease.pk}")
        self.assertContains(detail, "Texte original")
        self.assertNotContains(detail, "Texte modifié")
        with patch("leases.pdf.SimpleDocTemplate", new=partial(SimpleDocTemplate, pageCompression=0)):
            self.assertEqual(self.sign(self.owner_api, lease).status_code, 200)
        with LeaseDocument.objects.get().pdf.open("rb") as pdf:
            content = pdf.read()
        self.assertIn(b"Texte original", content)
        self.assertIn(b"Surface : 65", content)
        self.assertNotIn(b"Surface : 99", content)
        self.assertIn(rb"Logement meubl\351", content)

    def test_review_preview_and_numbered_clauses(self):
        self.payload["clauses"] = ["  Pas de tapage nocturne ", "", " Interdiction de fumer "]
        lease = self.create()
        self.assertEqual(lease.terms_text, "Pas de tapage nocturne\nInterdiction de fumer")
        root = f"/api/ui/baux/{lease.pk}"
        api = f"/api/leases/{lease.pk}"
        fields = self.owner_api.get(f"{root}/modifier").json()["elements"][-1]["fields"]
        self.assertEqual(fields[-1]["value"], ["Pas de tapage nocturne", "Interdiction de fumer"])
        response = self.owner_api.put(api, {**self.payload, "clauses": "invalide"}, format="json")
        self.assertIn("clauses", response.json()["errors"])
        self.assertEqual(self.owner_api.put(api, self.payload, format="json").json()["next"]["target"], f"{root}/relecture")
        relecture = self.owner_api.get(f"{root}/relecture").json()
        self.assertEqual((relecture["title"], relecture["subtitle"]), ("Relire le contrat", "Étape 2 sur 2 · Relecture"))
        self.assertEqual(relecture["elements"][-1]["submit"]["label"], "Envoyer pour signature")
        self.assertEqual(relecture["elements"][-1]["submit"]["endpoint"], f"{api}/send")
        viewer = self.owner_api.get(f"{root}/apercu").json()["elements"][0]
        self.assertEqual(viewer["filename"], f"contrat-bail-{lease.pk}.pdf")
        self.assertTrue(viewer["exportable"])
        self.assertEqual(viewer["url"], f"{api}/preview")
        self.assertEqual(self.third_api.get(f"{api}/preview").status_code, 403)
        self.assertEqual(self.tenant_api.get(f"{api}/preview").status_code, 403)

        def read_pdf(client, route):
            response = client.get(route)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/pdf")
            try:
                return b"".join(response.streaming_content)
            finally:
                response.close()

        with patch("leases.pdf.SimpleDocTemplate", new=partial(SimpleDocTemplate, pageCompression=0)):
            draft = read_pdf(self.owner_api, f"{api}/preview")
            self.send(lease)
            self.assertEqual(lease.contract_snapshot["clauses"], ["Pas de tapage nocturne", "Interdiction de fumer"])
            pending = read_pdf(self.tenant_api, f"{api}/preview")
            self.assertFalse(LeaseDocument.objects.exists())
            for content in (draft, pending):
                self.assertIn(rb"APER\307U \227 NON SIGN\311", content)
                self.assertIn(b"1 - Pas de tapage nocturne", content)
                self.assertIn(b"2 - Interdiction de fumer", content)
                self.assertEqual(content.count(rb"\300 signer"), 2)
                self.assertNotIn(b"/Subtype /Image", content)
        for client, role in ((self.owner_api, "bailleur"), (self.tenant_api, "locataire")):
            signature = client.get(f"{root}/signature").json()
            self.assertEqual(signature["subtitle"], f"Signature du {role}")
            self.assertEqual(signature["layout"], "focused")
            self.assertIsNone(signature["navigation"])
            self.assertEqual(signature["elements"][1]["action"]["target"], f"{root}/apercu")
        self.assertEqual(self.sign(self.owner_api, lease).status_code, 200)
        self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)
        self.assertEqual(read_pdf(self.tenant_api, f"{api}/preview"), read_pdf(self.owner_api, f"{api}/pdf"))
        self.assertEqual(LeaseDocument.objects.count(), 1)

    @patch("properties.inventory.current_day", return_value=date(2026, 2, 1))
    def test_inventory_writes_are_blocked_from_submission_through_activation(self, _today):
        lease = self.create()
        root = f"/api/biens/{self.item.pk}/elements"
        self.assertEqual(self.owner_api.post(root, {"label": "Porte"}, format="json").status_code, 200)
        entry = self.item.propertyitem_set.get()
        item_url = f"{root}/{entry.pk}"
        self.assertEqual(self.owner_api.put(item_url, {"label": "Fenêtre"}, format="json").status_code, 200)
        self.send(lease)
        for status in (Lease.Status.PENDING_SIGNATURE, Lease.Status.ACTIVE):
            lease.refresh_from_db()
            self.assertEqual(lease.status, status)
            responses = [
                self.owner_api.post(root, {"label": "Table"}, format="json"),
                self.owner_api.put(item_url, {"label": "Table"}, format="json"),
            ]
            for response in responses:
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["detail"],
                    "L'inventaire ne peut plus être modifié : un bail est en cours de signature ou actif.")
            self.assertEqual(list(self.item.propertyitem_set.values_list("label", flat=True)), ["Fenêtre"])
            if status == Lease.Status.PENDING_SIGNATURE:
                self.assertEqual(self.sign(self.tenant_api, lease).status_code, 200)
                self.assertEqual(self.sign(self.owner_api, lease).status_code, 200)
