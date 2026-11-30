from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import localdate, now
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Account
from leases.models import Lease
from organizations.models import Organization, OrganizationMembership
from payments.models import Payment, PaymentEvent, RentDue
from properties.models import Property, PropertyItem


def photo():
    buffer = BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, "PNG")
    return SimpleUploadedFile("photo.png", buffer.getvalue(), content_type="image/png")


def client_for(account):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=account)[0].key}")
    return client


class WorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("0320000000", "Propriétaire")
        cls.other_owner = Account.objects.create_user("0320000001", "Autre propriétaire")
        cls.tenant = Account.objects.create_user("0330000000", "Locataire")
        cls.other_tenant = Account.objects.create_user("0330000001", "Autre locataire")
        cls.organization = Organization.objects.create(name="Organisation visible", owner=cls.owner)
        cls.other_organization = Organization.objects.create(name="Organisation privée", owner=cls.other_owner)
        today = localdate()
        for organization, tenant in ((cls.organization, cls.tenant), (cls.other_organization, cls.other_tenant)):
            membership = OrganizationMembership.objects.create(
                organization=organization, account=tenant, role=OrganizationMembership.Role.TENANT,
                invited_name=tenant.full_name, invited_phone=tenant.phone, joined_at=now(),
            )
            item = Property.objects.create(organization=organization, name=organization.name,
                kind=Property.Kind.HOUSE, address="Antananarivo", rent_amount=500, due_day=5)
            lease = Lease.objects.create(property=item, tenant=membership, landlord=organization.owner,
                start_date=today - timedelta(days=90), end_date=today + timedelta(days=90),
                rent_amount=500, deposit_amount=500, due_day=5, status=Lease.Status.ACTIVE)
            due_date = today - timedelta(days=3)
            due = RentDue.objects.create(lease=lease, period=due_date.strftime("%Y-%m"), due_date=due_date, amount=500)
            if tenant == cls.tenant:
                cls.item, cls.lease, cls.due = item, lease, due
            else:
                cls.other_item, cls.other_lease, cls.other_due = item, lease, due

    def setUp(self):
        self.owner_api = client_for(self.owner)
        self.tenant_api = client_for(self.tenant)
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = self.settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def post(self, client, path, data=None):
        return client.post(f"/api/{path}", data or {}, format="json")

    def test_owner_registration_and_login_issue_token(self):
        data = {"phone": "0340000000", "password": "Exemple123", "full_name": "Nouveau compte"}
        response = self.post(self.client, "auth/register", data)
        self.assertEqual(response.status_code, 200)
        token = response["Authorization"]
        self.assertEqual(response.json()["next"]["target"], "/api/ui/home")
        response = self.post(self.client, "auth/login", {"phone": data["phone"], "password": data["password"]})
        self.assertEqual(response["Authorization"], token)
        response = self.client.get("/api/ui/home", headers={"Authorization": token})
        self.assertIn("Organisations", [item["label"] for item in response.json()["navigation"]["items"]])
        response = self.post(self.client, "auth/login", {"phone": data["phone"], "password": "invalide"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json()["errors"])

    def test_invitation_is_displayed_and_consumed_for_matching_phone(self):
        root = f"organisations/{self.organization.pk}/locataires"
        response = self.post(self.owner_api, root, {"invited_phone": "0340000000", "invited_name": "Invité"})
        self.assertEqual(response.status_code, 200)
        membership = self.organization.organizationmembership_set.get(invited_phone="0340000000")
        code = membership.invitation_code
        self.assertContains(self.owner_api.get(f"/api/ui/{root}"), code)
        payload = {"password": "Exemple123", "full_name": "Invité", "invitation_code": code}
        response = self.post(self.client, "auth/register", {**payload, "phone": "0340000001"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("invitation_code", response.json()["errors"])
        self.assertFalse(Account.objects.filter(phone="0340000001").exists())
        response = self.post(self.client, "auth/register", {**payload, "phone": "0340000000"})
        self.assertEqual(response.status_code, 200)
        membership.refresh_from_db()
        self.assertIsNone(membership.invitation_code)
        self.assertIsNotNone(membership.joined_at)
        self.assertEqual(membership.account.phone, "0340000000")
        self.assertNotContains(self.owner_api.get(f"/api/ui/{root}"), code)
        self.assertEqual(self.post(client_for(membership.account), "organisations", {"name": "Interdite"}).status_code, 403)
        membership.delete()
        self.assertEqual(self.post(client_for(Account.objects.get(phone="0340000000")), "organisations", {"name": "Interdite"}).status_code, 403)

    def test_permissions_between_organizations_and_tenants(self):
        response = self.owner_api.get("/api/ui/organisations")
        self.assertContains(response, self.organization.name)
        self.assertNotContains(response, self.other_organization.name)
        for path in (
            f"organisations/{self.other_organization.pk}", f"biens/{self.other_item.pk}",
            f"baux/{self.other_lease.pk}/historique",
        ):
            self.assertEqual(self.owner_api.get(f"/api/ui/{path}").status_code, 404)
        self.assertEqual(self.owner_api.put(f"/api/biens/{self.other_item.pk}", {}, format="json").status_code, 404)
        self.assertEqual(self.tenant_api.get(f"/api/ui/biens/{self.item.pk}").status_code, 403)
        self.assertEqual(self.tenant_api.get(f"/api/ui/baux/{self.other_lease.pk}/historique").status_code, 404)
        self.assertEqual(self.post(self.tenant_api, f"loyers/{self.other_due.pk}/paiements").status_code, 404)
        self.assertEqual(self.post(self.tenant_api, "paiements/1/confirmer").status_code, 403)

    def test_property_forms_and_error_contract(self):
        self.assertEqual(self.post(self.owner_api, "organisations", {"name": "Nouvelle organisation"}).status_code, 200)
        path = f"organisations/{self.organization.pk}/biens"
        data = {"name": "Maison", "kind": Property.Kind.HOUSE, "address": "Tana", "rent_amount": 450, "due_day": 29}
        response = self.post(self.owner_api, path, data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {"ok", "message", "errors"})
        self.assertIn("due_day", response.json()["errors"])
        response = self.post(self.owner_api, path, {**data, "due_day": 15})
        self.assertEqual(response.status_code, 200)
        item = self.organization.property_set.get(name="Maison")
        response = self.owner_api.put(f"/api/biens/{item.pk}", {**data, "due_day": 18}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Property.objects.get(pk=item.pk).due_day, 18)

    def test_home_uses_role_and_ignores_other_organizations(self):
        future_date = self.due.due_date + timedelta(days=40)
        future = RentDue.objects.create(lease=self.lease, period=future_date.strftime("%Y-%m"),
                                       due_date=future_date, amount=500)
        owner_home = self.owner_api.get("/api/ui/home")
        self.assertContains(owner_home, self.item.name)
        self.assertNotContains(owner_home, self.other_item.name)
        self.assertEqual(owner_home.json()["elements"][3]["items"][0]["badge"]["label"], "En retard")
        tenant_home = self.tenant_api.get("/api/ui/home").json()
        self.assertEqual([item["target"] for item in tenant_home["navigation"]["items"]],
                         ["/api/ui/home", "/api/ui/loyers", "/api/ui/baux"])
        upcoming = tenant_home["elements"][1]["items"][0]
        self.assertEqual(upcoming["title"], future.period)
        self.assertEqual(upcoming["badge"]["label"], "À venir")

    def test_item_with_optional_image_and_private_download(self):
        path = f"biens/{self.item.pk}/elements"
        self.assertEqual(self.post(self.owner_api, path, {"label": "Porte"}).status_code, 200)
        self.assertFalse(PropertyItem.objects.get(label="Porte").entry_photo)
        response = self.owner_api.post(f"/api/{path}", {"label": "Fenêtre", "entry_photo": photo()}, format="multipart")
        self.assertEqual(response.status_code, 200)
        entry = PropertyItem.objects.get(label="Fenêtre")
        url = f"/api/{path}/{entry.pk}/photo"
        response = self.owner_api.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"\x89PNG"))
        self.assertEqual(client_for(self.other_owner).get(url).status_code, 404)

    def test_payment_state_confirmation_and_event_history(self):
        response = self.tenant_api.get("/api/ui/loyers")
        entry = response.json()["elements"][0]["items"][0]
        self.assertEqual(entry["badge"]["label"], "En retard")
        self.assertIn("Jours de retard · 3", entry["lines"])
        declaration = self.tenant_api.get(entry["action"]["target"]).json()
        self.assertTrue(next(item["submit"]["offline_queue"] for item in declaration["elements"] if item["type"] == "form"))
        path = f"loyers/{self.due.pk}/paiements"
        response = self.post(self.tenant_api, path, {"amount": 0})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"amount", "method"})
        self.assertEqual(self.post(self.tenant_api, path, {"amount": 500, "method": "Espèces"}).status_code, 200)
        payment = Payment.objects.get()
        self.assertFalse(payment.proof)
        confirmation = f"paiements/{payment.pk}/confirmer"
        self.assertContains(self.owner_api.get("/api/ui/paiements"), payment.declared_by.full_name)
        self.assertEqual(self.post(client_for(self.other_owner), confirmation).status_code, 404)
        self.assertEqual(self.post(self.tenant_api, confirmation).status_code, 403)
        self.assertEqual(self.post(self.owner_api, confirmation).status_code, 200)
        self.assertEqual(self.post(self.owner_api, confirmation).status_code, 400)
        self.assertEqual(list(PaymentEvent.objects.order_by("pk").values_list("action", "actor_id")),
                         [(PaymentEvent.Action.DECLARED, self.tenant.pk), (PaymentEvent.Action.CONFIRMED, self.owner.pk)])
        entries = self.tenant_api.get("/api/ui/loyers").json()["elements"][0]["items"]
        self.assertEqual(entries[0]["badge"]["label"], "Payé")
        history = self.tenant_api.get(f"/api/ui/baux/{self.lease.pk}/historique").json()["elements"][0]["items"]
        self.assertEqual([item["title"] for item in history], ["Confirmé", "Déclaré"])

    def test_multipart_payment_and_rejection(self):
        response = self.tenant_api.post(f"/api/loyers/{self.due.pk}/paiements",
            {"amount": 500, "method": "Virement", "proof": photo()}, format="multipart")
        self.assertEqual(response.status_code, 200)
        payment = Payment.objects.get()
        url = f"/api/paiements/{payment.pk}/justificatif"
        response = self.owner_api.get(url)
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertEqual(client_for(self.other_owner).get(url).status_code, 404)
        path = f"paiements/{payment.pk}/rejeter"
        self.assertIn("reject_reason", self.post(self.owner_api, path).json()["errors"])
        self.assertEqual(self.post(self.owner_api, path, {"reject_reason": "Référence illisible"}).status_code, 200)
        event = PaymentEvent.objects.get(action=PaymentEvent.Action.REJECTED)
        self.assertEqual(event.note, "Référence illisible")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.REJECTED)
