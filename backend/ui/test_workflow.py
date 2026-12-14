from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from uuid import UUID

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import localdate, now
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Account
from leases.models import Lease
from leases.snapshot import capture_contract
from organizations.models import Organization, OrganizationMembership, TenantProfile
from payments.models import Payment, PaymentEvent, RentDue
from properties.models import Property, PropertyItem
from ui.format import date_fr, mois_annee
from ui.models import RequestKey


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
            TenantProfile.objects.create(membership=membership, status=TenantProfile.Status.VALIDATED)
            item = Property.objects.create(organization=organization, name=f"Maison {tenant.full_name}",
                kind=Property.Kind.HOUSE, address="Antananarivo", rent_amount=500, due_day=5)
            lease = Lease.objects.create(property=item, tenant=membership, landlord=organization.owner,
                start_date=today - timedelta(days=90), end_date=today + timedelta(days=90),
                rent_amount=500, deposit_amount=500, due_day=5, status=Lease.Status.ACTIVE)
            lease.contract_snapshot = capture_contract(lease)
            lease.save(update_fields=["contract_snapshot"])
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

    def test_account_tabs_and_logout(self):
        owner = Account.objects.create_user("0340012345", "Compte existant")
        client = client_for(owner)
        page = client.get("/api/ui/compte").json()
        self.assertEqual(page["elements"][-1]["action"], {"type": "logout"})
        self.assertEqual([item["target"] for item in page["navigation"]["items"]],
                         ["/api/ui/tableau-de-bord", "/api/ui/biens", "/api/ui/compte"])
        self.assertEqual([item["target"] for item in self.tenant_api.get("/api/ui/compte").json()["navigation"]["items"]],
                         ["/api/ui/mon-loyer", "/api/ui/mon-contrat", "/api/ui/compte"])
        self.assertTrue(Organization.objects.filter(owner=owner, name=owner.full_name).exists())
        self.assertEqual(self.post(APIClient(), "auth/logout").status_code, 401)
        self.assertEqual(self.post(client, "auth/logout").status_code, 204)
        self.assertFalse(Token.objects.filter(user=owner).exists())
        self.assertEqual(client.get("/api/ui/compte").status_code, 401)

    def test_navigation_and_visible_labels_follow_mockups(self):
        self.lease.status = Lease.Status.DRAFT
        self.lease.save(update_fields=["status"])
        property_url = f"/api/ui/biens/{self.item.pk}"
        owner_screens = [
            ("/api/ui/biens", "Mes biens", "biens"), ("/api/ui/biens/nouveau", "Ajouter un bien", "biens"),
            (property_url, self.item.name, "biens"), (f"{property_url}/modifier", "Modifier le bien", "biens"),
            (f"{property_url}/elements/nouveau", "État des lieux", "biens"),
            (f"{property_url}/locataires/nouveau", "Ajouter un locataire", "biens"),
            (f"{property_url}/contrat/nouveau", "Créer le contrat", "biens"),
            ("/api/ui/tableau-de-bord", "Tableau de bord", "tableau-de-bord"),
            (f"/api/ui/baux/{self.lease.pk}/relecture", "Relire le contrat", "biens"),
        ]
        for client, screens in [
            (self.owner_api, owner_screens),
            (self.tenant_api, [("/api/ui/mon-loyer", "Mon loyer", "mon-loyer"),
                               ("/api/ui/mon-contrat", "Mon contrat", "mon-contrat")]),
            (APIClient(), [("/api/ui/login", "Gestion locative", None),
                           ("/api/ui/register", "Créer un compte propriétaire", None)]),
        ]:
            for path, title, active in screens:
                with self.subTest(path=path):
                    result = client.get(path)
                    self.assertEqual(result.status_code, 200)
                    page = result.json()
                    self.assertEqual(page["title"], title)
                    if active:
                        self.assertEqual(page["navigation"]["active"], f"/api/ui/{active}")
                    else:
                        self.assertIsNone(page["navigation"])
                        self.assertEqual(page["layout"], "focused")
                        self.assertEqual(page["elements"][-1]["type"], "link")
                    self.assert_no_legacy_copy(page)
        for route in ("organisations", "organisations/nouvelle", "paiements", "baux", "baux/nouveau", "loyers"):
            self.assertEqual(self.owner_api.get(f"/api/ui/{route}").status_code, 404)
        for route in ("register/locataire", "invitations/1"):
            self.assertEqual(APIClient().get(f"/api/ui/{route}").status_code, 404)
        self.assertEqual(self.post(APIClient(), "auth/register/locataire").status_code, 404)
        self.assertEqual(self.post(self.owner_api, f"biens/{self.item.pk}/locataires").status_code, 404)

    def assert_no_legacy_copy(self, node):
        if isinstance(node, dict):
            self.assertNotIn(node.get("key"), {"email", "invitation_code", "code"})
            for key, value in node.items():
                if key in {"title", "subtitle", "label", "hint", "placeholder", "value", "lines", "empty_text"}:
                    for text in value if isinstance(value, list) else [value]:
                        if isinstance(text, str):
                            self.assertNotIn("organisation", text.casefold())
                            self.assertNotEqual(text, "Retour")
                elif isinstance(value, (dict, list)):
                    self.assert_no_legacy_copy(value)
        elif isinstance(node, list):
            for item in node:
                self.assert_no_legacy_copy(item)

    def test_owner_registration_and_login_issue_token(self):
        data = {"phone": "0340000000", "password": "Exemple123", "full_name": "Nouveau compte"}
        response = self.post(self.client, "auth/register", data)
        self.assertEqual(response.status_code, 200)
        token = response["Authorization"]
        self.assertEqual(response.json()["next"]["target"], "/api/ui/home")
        response = self.post(self.client, "auth/login", {"phone": data["phone"], "password": data["password"]})
        self.assertEqual(response["Authorization"], token)
        response = self.client.get("/api/ui/home", headers={"Authorization": token})
        self.assertEqual([item["label"] for item in response.json()["navigation"]["items"]],
                         ["Tableau de bord", "Biens", "Compte"])
        account = Account.objects.get(phone=data["phone"])
        organization = Organization.objects.get(owner=account, name=data["full_name"])
        self.assertTrue(organization.organizationmembership_set.filter(
            account=account, role=OrganizationMembership.Role.OWNER,
        ).exists())
        response = self.post(self.client, "auth/login", {"phone": data["phone"], "password": "invalide"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json()["errors"])

    def test_owner_creates_multiple_tenants_who_can_log_in(self):
        root = f"organisations/{self.organization.pk}/locataires?bien={self.item.pk}"
        screen = self.owner_api.get(f"/api/ui/biens/{self.item.pk}/locataires/nouveau").json()
        self.assertEqual(screen["subtitle"], "Vous lui donnerez son numéro et son mot de passe.")
        self.assertEqual(screen["elements"][0]["submit"]["endpoint"], f"/api/{root}")
        for phone, name in (("034 00 000 00", "Alain"), ("034 00 000 01", "Jeanne")):
            payload = {"phone": phone, "password": "Exemple123", "full_name": name}
            response = self.post(self.owner_api, root, payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["message"], f"Compte de {name} créé.")
            self.assertEqual(response.json()["next"]["target"], f"/api/ui/biens/{self.item.pk}")
            login = self.post(APIClient(), "auth/login", {"phone": phone, "password": payload["password"]})
            self.assertEqual(login.status_code, 200)
            self.assertIn("Authorization", login)
            member = self.organization.organizationmembership_set.get(account__phone=phone.replace(" ", ""))
            self.assertIsNotNone(member.joined_at)
            self.assertIsNone(member.invitation_code)
        self.assertEqual(self.post(self.owner_api, root, payload).json()["errors"], {
            "phone": "Ce numéro est déjà utilisé.",
        })
        self.assertEqual(self.post(self.tenant_api, root, payload).status_code, 403)
        detail = self.owner_api.get(f"/api/ui/biens/{self.item.pk}").json()
        cards = next(element["items"] for element in detail["elements"] if element["type"] == "list")
        self.assertEqual({card["title"] for card in cards}, {"Alain", "Jeanne", self.tenant.full_name})
        self.assertEqual(next(card["badge"]["label"] for card in cards if "badge" in card), "Contrat en cours")

    def test_permissions_between_organizations_and_tenants(self):
        response = self.owner_api.get("/api/ui/biens")
        self.assertContains(response, self.item.name)
        self.assertNotContains(response, self.other_item.name)
        for path in (
            f"organisations/{self.other_organization.pk}", f"biens/{self.other_item.pk}",
            f"baux/{self.other_lease.pk}/historique",
        ):
            self.assertEqual(self.owner_api.get(f"/api/ui/{path}").status_code, 404)
        self.assertEqual(self.owner_api.put(f"/api/biens/{self.other_item.pk}", {}, format="json").status_code, 404)
        self.assertEqual(self.tenant_api.get(f"/api/ui/biens/{self.item.pk}").status_code, 403)
        self.assertEqual(self.tenant_api.get(f"/api/ui/baux/{self.other_lease.pk}/historique").status_code, 404)
        self.assertIn("months", self.post(self.tenant_api, "loyers/declarer", {
            "months": [self.other_due.pk], "method": "Espèces",
        }).json()["errors"])
        self.assertEqual(self.post(self.tenant_api, "paiements/1/confirmer").status_code, 403)

    def test_property_forms_and_error_contract(self):
        self.assertEqual(self.post(self.owner_api, "organisations", {"name": "Nouvelle organisation"}).status_code, 200)
        path = f"organisations/{self.organization.pk}/biens"
        data = {"name": "Maison", "kind": Property.Kind.HOUSE, "address": "Tana", "rent_amount": "650 000", "due_day": 29}
        response = self.post(self.owner_api, path, data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {"ok", "message", "errors"})
        self.assertIn("due_day", response.json()["errors"])
        response = self.post(self.owner_api, path, {**data, "due_day": 15})
        self.assertEqual(response.status_code, 200)
        item = self.organization.property_set.get(name="Maison")
        self.assertEqual(item.rent_amount, 650000)
        response = self.owner_api.put(f"/api/biens/{item.pk}", {**data, "due_day": 18}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Property.objects.get(pk=item.pk).due_day, 18)

    def test_home_uses_role_and_ignores_other_organizations(self):
        future_date = self.due.due_date + timedelta(days=40)
        RentDue.objects.create(lease=self.lease, period=future_date.strftime("%Y-%m"),
                               due_date=future_date, amount=500)
        owner_home = self.owner_api.get("/api/ui/home")
        self.assertContains(owner_home, self.item.name)
        self.assertNotContains(owner_home, self.other_item.name)
        self.assertEqual(owner_home.json(), self.owner_api.get("/api/ui/tableau-de-bord").json())
        self.assertEqual(owner_home.json()["elements"][-1]["items"][0]["badge"]["label"], "En retard · 3 j")
        tenant_home = self.tenant_api.get("/api/ui/home").json()
        self.assertEqual(tenant_home, self.tenant_api.get("/api/ui/mon-loyer").json())
        self.assertEqual([item["target"] for item in tenant_home["navigation"]["items"]],
                         ["/api/ui/mon-loyer", "/api/ui/mon-contrat", "/api/ui/compte"])
        self.assertEqual(tenant_home["elements"][0]["amount"], "500 Ar")
        self.assertEqual(tenant_home["elements"][-1]["badge"]["label"], "À venir")

    def test_item_with_optional_image_and_private_download(self):
        self.lease.status = Lease.Status.DRAFT
        self.lease.save(update_fields=["status"])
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
        response = self.tenant_api.get("/api/ui/mon-loyer")
        entry, pay = response.json()["elements"][:2]
        self.assertEqual(entry["badge"]["label"], "En retard")
        dashboard = self.owner_api.get("/api/ui/tableau-de-bord").json()
        self.assertEqual(dashboard["elements"][-1]["items"][0]["badge"]["label"], "En retard · 3 j")
        declaration = self.tenant_api.get(pay["action"]["target"]).json()
        self.assertTrue(next(item["submit"]["offline_queue"] for item in declaration["elements"] if item["type"] == "form"))
        path = "loyers/declarer"
        response = self.post(self.tenant_api, path, {"months": []})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"months"})
        self.assertEqual(self.post(self.tenant_api, path, {"months": [self.due.pk], "method": "Espèces"}).status_code, 200)
        payment = Payment.objects.get()
        self.assertEqual(payment.amount, self.due.amount)
        self.assertIsNotNone(payment.batch)
        self.assertFalse(payment.proof)
        confirmation = f"paiements/{payment.pk}/confirmer"
        self.assertContains(self.owner_api.get("/api/ui/tableau-de-bord"), payment.declared_by.full_name)
        self.assertEqual(self.post(client_for(self.other_owner), confirmation).status_code, 404)
        self.assertEqual(self.post(self.tenant_api, confirmation).status_code, 403)
        self.assertEqual(self.post(self.owner_api, confirmation).status_code, 200)
        self.assertEqual(self.post(self.owner_api, confirmation).status_code, 400)
        self.assertEqual(list(PaymentEvent.objects.order_by("pk").values_list("action", "actor_id")),
                         [(PaymentEvent.Action.DECLARED, self.tenant.pk), (PaymentEvent.Action.CONFIRMED, self.owner.pk)])
        elements = self.tenant_api.get("/api/ui/mon-loyer").json()["elements"]
        entry = next(node for node in elements if node["type"] == "list")["items"][0]
        self.assertEqual(entry["badge"]["label"], "Payé")
        history = self.tenant_api.get(f"/api/ui/baux/{self.lease.pk}/historique").json()["elements"][0]["items"]
        self.assertEqual([item["title"] for item in history], ["Confirmé", "Déclaré"])

    def test_declaration_replay_with_request_key_is_idempotent(self):
        path = "loyers/declarer"
        key = "8c3f7b0e-0000-4000-8000-000000000001"
        body = {"months": [self.due.pk], "method": "Espèces", "request_id": key}
        self.assertEqual(self.post(self.tenant_api, path, body).status_code, 200)
        self.assertEqual(str(Payment.objects.get().request_key), key)
        self.assertEqual(self.post(self.tenant_api, path, body).status_code, 200)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(PaymentEvent.objects.count(), 1)

    def test_several_months_with_request_key_are_declared_once(self):
        others = [self.extra_due(offset) for offset in (40, 80)]
        months = [self.due.pk, *(due.pk for due in others)]
        key = "8c3f7b0e-0000-4000-8000-000000000002"
        body = {"months": months, "method": "Virement", "request_id": key}
        first = self.post(self.tenant_api, "loyers/declarer", body)
        self.assertEqual(first.status_code, 200)
        payments = list(Payment.objects.order_by("pk"))
        self.assertEqual(len({payment.batch for payment in payments}), 1)
        self.assertEqual(PaymentEvent.objects.count(), 3)
        self.assertCountEqual([payment.request_key for payment in payments], [UUID(key), None, None])
        second = self.post(self.tenant_api, "loyers/declarer", body)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(Payment.objects.count(), 3)
        self.assertEqual(PaymentEvent.objects.count(), 3)

    def test_request_id_replay_returns_same_response_once(self):
        payload = {"name": "Villa idempotente", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                   "rent_amount": "500", "due_day": 10, "request_id": "6b0e0000-0000-4000-8000-000000000001"}
        path = f"organisations/{self.organization.pk}/biens"
        first = self.post(self.owner_api, path, payload)
        second = self.post(self.owner_api, path, payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(Property.objects.filter(name="Villa idempotente").count(), 1)
        self.assertEqual(RequestKey.objects.filter(account=self.owner).count(), 1)

    def test_request_id_is_forgotten_after_an_error(self):
        key = "6b0e0000-0000-4000-8000-000000000002"
        path = f"organisations/{self.organization.pk}/biens"
        self.assertEqual(self.post(self.owner_api, path, {"request_id": key}).status_code, 400)
        self.assertFalse(RequestKey.objects.filter(key=key).exists())
        payload = {"name": "Après erreur", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                   "rent_amount": "500", "due_day": 10, "request_id": key}
        self.assertEqual(self.post(self.owner_api, path, payload).status_code, 200)
        self.assertEqual(Property.objects.filter(name="Après erreur").count(), 1)

    def test_old_request_key_without_body_is_acknowledged_without_effect(self):
        key = "6b0e0000-0000-4000-8000-000000000003"
        RequestKey.objects.create(account=self.owner, key=key)
        payload = {"name": "Ne doit pas exister", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                   "rent_amount": "500", "due_day": 10, "request_id": key}
        response = self.post(self.owner_api, f"organisations/{self.organization.pk}/biens", payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message"], "Demande déjà traitée.")
        self.assertFalse(Property.objects.filter(name="Ne doit pas exister").exists())

    def test_multipart_payment_and_rejection(self):
        response = self.tenant_api.post("/api/loyers/declarer",
            {"months": f"[{self.due.pk}]", "method": "Virement", "proof": photo()}, format="multipart")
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

    def test_three_months_share_proof_and_decisions(self):
        first = self.due
        others = [RentDue.objects.create(lease=self.lease, period=day.strftime("%Y-%m"), due_date=day, amount=750)
                  for day in (first.due_date + timedelta(days=40), first.due_date + timedelta(days=80))]
        ids = [first.pk, *(due.pk for due in others)]
        declaration = self.tenant_api.get(f"/api/ui/loyers/{others[0].pk}/declarer").json()
        field = declaration["elements"][-1]["fields"][0]
        self.assertEqual([option["value"] for option in field["options"]], ids)
        self.assertEqual(field["value"], [others[0].pk])
        response = self.tenant_api.post("/api/loyers/declarer",
            {"months": str(ids), "method": "Virement", "proof": photo()}, format="multipart")
        self.assertEqual(response.status_code, 200)
        payments = list(Payment.objects.order_by("pk"))
        self.assertEqual(len(payments), 3)
        self.assertEqual(len({payment.batch for payment in payments}), 1)
        self.assertEqual(len({payment.proof.name for payment in payments}), 1)
        self.assertEqual(len(payments[0].proof.storage.listdir("paiements")[1]), 1)
        self.assertEqual(PaymentEvent.objects.count(), 3)
        self.assertIn("months", self.post(self.tenant_api, "loyers/declarer",
            {"months": ids, "method": "Virement"}).json()["errors"])
        owner_page = self.owner_api.get("/api/ui/tableau-de-bord").json()
        self.assertEqual(owner_page["elements"][-1]["items"][0]["badge"]["label"], "À valider")
        self.assertIn("2 000 Ar", owner_page["elements"][-1]["items"][0]["lines"][0])
        self.assertEqual(owner_page["navigation"]["items"][0]["badge"], {"label": "1", "tone": "warning"})
        self.assertEqual(self.post(self.owner_api, f"paiements/{payments[1].pk}/rejeter",
                                  {"reason": "Preuve illisible"}).status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.REJECTED).count(), 3)
        self.assertEqual(PaymentEvent.objects.filter(action=PaymentEvent.Action.REJECTED).count(), 3)
        tenant_page = self.tenant_api.get("/api/ui/mon-loyer").json()
        self.assertEqual(tenant_page["navigation"]["items"][0]["badge"], {"label": "", "tone": "error"})
        self.assertEqual([node["text"] for node in tenant_page["elements"] if node["type"] == "alert"],
                         ["Motif : Preuve illisible"] * 3)
        self.assertEqual(tenant_page["elements"][0]["action"]["label"], "Déclarer à nouveau")
        self.assertEqual(self.post(self.tenant_api, "loyers/declarer", {"months": ids, "method": "Virement"}).status_code, 200)
        tenant_page = self.tenant_api.get("/api/ui/mon-loyer").json()
        self.assertNotIn("badge", tenant_page["navigation"]["items"][0])
        self.assertFalse(any(node["type"] == "alert" for node in tenant_page["elements"]))
        pending = list(Payment.objects.filter(status=Payment.Status.DECLARED).order_by("pk"))
        Payment.objects.filter(pk=pending[0].pk).update(status=Payment.Status.REJECTED)
        self.assertEqual(self.post(self.owner_api, f"paiements/{pending[1].pk}/confirmer").status_code, 400)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.DECLARED).count(), 2)
        Payment.objects.filter(pk=pending[0].pk).update(status=Payment.Status.DECLARED)
        self.assertEqual(self.post(self.owner_api, f"paiements/{pending[1].pk}/confirmer").status_code, 200)
        self.assertEqual(PaymentEvent.objects.filter(action=PaymentEvent.Action.CONFIRMED).count(), 3)

    def test_tenant_orders_upcoming_and_paid_months_separately(self):
        def create_due(offset):
            day = self.due.due_date + timedelta(days=offset)
            return RentDue.objects.create(lease=self.lease, period=day.strftime("%Y-%m"), due_date=day, amount=500)

        past_paid = [create_due(offset) for offset in (-40, -80, -120, -160)]
        future_far, future_near = create_due(80), create_due(40)
        future_paid = create_due(120)
        self.assertNotContains(self.tenant_api.get("/api/ui/mon-loyer"), "Voir tout l'historique")
        Payment.objects.create(rent_due=future_paid, amount=future_paid.amount, method="Espèces",
                               declared_by=self.tenant, status=Payment.Status.CONFIRMED)
        future_only = self.tenant_api.get("/api/ui/mon-loyer").json()["elements"]
        self.assertEqual(future_only[-1]["action"]["target"], "/api/ui/mon-loyer/historique")
        self.assertFalse(any(node.get("value") == "Historique" for node in future_only))
        for due in past_paid:
            Payment.objects.create(rent_due=due, amount=due.amount, method="Espèces", declared_by=self.tenant,
                                   status=Payment.Status.CONFIRMED)
        elements = self.tenant_api.get("/api/ui/mon-loyer").json()["elements"]
        self.assertEqual(elements[0]["title"], mois_annee(self.due.period))
        self.assertEqual(elements[2]["value"], "Prochains loyers")
        self.assertEqual([node["title"] for node in elements[3:6]],
                         [f"{mois_annee(due.period)} · 500 Ar" for due in (future_near, future_far, future_paid)])
        self.assertEqual(elements[5]["badge"], {"label": "Payé", "tone": "success"})
        self.assertEqual(elements[6]["value"], "Historique")
        self.assertEqual([node["title"] for node in elements[7]["items"]],
                         [f"{mois_annee(due.period)} · 500 Ar" for due in past_paid[:3]])
        self.assertEqual(elements[8], {"type": "link", "label": "Voir tout l'historique",
                         "action": {"type": "navigate", "target": "/api/ui/mon-loyer/historique"}})

    def second_lease(self):
        today = localdate()
        item = Property.objects.create(organization=self.organization, name="Second bien",
                                       kind=Property.Kind.HOUSE, address="Antananarivo", rent_amount=700, due_day=10)
        lease = Lease.objects.create(property=item, tenant=self.lease.tenant, landlord=self.owner,
                                     start_date=today - timedelta(days=90), end_date=today + timedelta(days=90),
                                     rent_amount=700, deposit_amount=700, due_day=10, status=Lease.Status.ACTIVE)
        lease.contract_snapshot = capture_contract(lease)
        lease.save(update_fields=["contract_snapshot"])
        return item, lease

    def test_single_lease_shows_the_property_name(self):
        page = self.tenant_api.get("/api/ui/mon-loyer").json()
        self.assertEqual(page["subtitle"], self.item.name)
        self.assertFalse(any(node["type"] == "container" for node in page["elements"]))

    def test_two_leases_group_months_by_property(self):
        item, lease = self.second_lease()
        day = self.due.due_date
        second = RentDue.objects.create(lease=lease, period=day.strftime("%Y-%m"), due_date=day, amount=700)
        page = self.tenant_api.get("/api/ui/mon-loyer").json()
        blocks = [node for node in page["elements"] if node["type"] == "container"]
        self.assertEqual(len(blocks), 2)
        declares = {block["children"][0]["value"]: next(child["action"]["target"] for child in block["children"]
                   if child["type"] == "button" and child["label"] == "Déclarer un paiement") for block in blocks}
        self.assertEqual(declares, {self.item.name: f"/api/ui/loyers/{self.due.pk}/declarer",
                                    item.name: f"/api/ui/loyers/{second.pk}/declarer"})
        form = self.tenant_api.get(f"/api/ui/loyers/{second.pk}/declarer").json()
        self.assertEqual(form["elements"][0]["value"], item.name)
        self.assertEqual([option["value"] for option in next(node for node in form["elements"]
                         if node["type"] == "form")["fields"][0]["options"]], [second.pk])
        extras = [RentDue.objects.create(lease=lease, period=(day + timedelta(days=offset)).strftime("%Y-%m"),
                  due_date=day + timedelta(days=offset), amount=700) for offset in (40, 80)]
        ids = [second.pk, *(due.pk for due in extras)]
        months = next(node for node in self.tenant_api.get(f"/api/ui/loyers/{second.pk}/declarer").json()["elements"]
                      if node["type"] == "form")["fields"][0]["options"]
        self.assertCountEqual([option["value"] for option in months], ids)
        self.assertEqual(self.post(self.tenant_api, "loyers/declarer",
                                   {"months": ids, "method": "Virement"}).status_code, 200)
        self.assertEqual(Payment.objects.filter(rent_due__lease=lease).count(), 3)
        self.assertFalse(Payment.objects.filter(rent_due=self.due).exists())

    def test_dashboard_card_opens_the_tenant_screen(self):
        day = self.due.due_date + timedelta(days=40)
        second = RentDue.objects.create(lease=self.lease, period=day.strftime("%Y-%m"), due_date=day, amount=500)
        self.assertEqual(self.post(self.tenant_api, "loyers/declarer", {
            "months": [self.due.pk, second.pk], "method": "Virement", "reference": "AB123",
        }).status_code, 200)
        payment = Payment.objects.get(rent_due=self.due)
        response = self.owner_api.get("/api/ui/tableau-de-bord").json()
        self.assertFalse(any(node["type"] in {"button", "form", "container"} for node in response["elements"]))
        pending = response["elements"][-1]["items"][0]
        self.assertEqual(pending["type"], "card")
        self.assertEqual((pending["title"], pending["subtitle"]), (self.tenant.full_name, self.item.name))
        self.assertEqual(pending["badge"]["label"], "À valider")
        self.assertEqual(pending["lines"], ["2 paiements à valider · 1 000 Ar"])
        self.assertNotIn("buttons", pending)
        self.assertEqual(pending["action"]["target"], f"/api/ui/paiements/{payment.pk}")

    def test_shared_payment_histories(self):
        for offset, status in [(-120, Payment.Status.CONFIRMED), (-80, Payment.Status.DECLARED),
                               (40, Payment.Status.REJECTED), (80, None)]:
            day = self.due.due_date + timedelta(days=offset)
            due = RentDue.objects.create(lease=self.lease, period=day.strftime("%Y-%m"), due_date=day, amount=500)
            if status:
                Payment.objects.create(rent_due=due, amount=500, method="Virement", declared_by=self.tenant,
                                       status=status, reject_reason="Preuve illisible" if status == Payment.Status.REJECTED else "",
                                       decided_at=now() if status == Payment.Status.CONFIRMED else None)
        property_path = f"/api/ui/biens/{self.item.pk}"
        owner_path = f"{property_path}/locataires/{self.lease.tenant_id}"
        tenant_path = "/api/ui/mon-loyer/historique"
        self.assertEqual(self.owner_api.get(property_path).json()["elements"][1]["items"][0]["action"]["target"], owner_path)
        self.assertEqual(client_for(self.other_owner).get(owner_path).status_code, 404)
        self.assertEqual(self.tenant_api.get(owner_path).status_code, 404)
        self.assertEqual(self.owner_api.get(tenant_path).status_code, 403)
        owner = self.owner_api.get(owner_path).json()
        tenant = self.tenant_api.get(tenant_path).json()
        self.assertEqual(owner["navigation"]["active"], "/api/ui/tableau-de-bord")
        self.assertEqual(tenant["navigation"]["active"], "/api/ui/mon-loyer")
        contact, contract, dossier, progress, heading, *rest = owner["elements"]
        *dues, export = rest
        self.assertEqual([btn["action"]["type"] for btn in contact["children"]], ["call", "sms"])
        self.assertEqual(dossier["title"], "Dossier")
        self.assertEqual(contract["buttons"][0]["action"]["target"], f"/api/ui/baux/{self.lease.pk}/apercu")
        self.assertEqual(heading["value"], "Historique des paiements")
        self.assertEqual(progress, {"type": "progress", "value": 20, "label": "1 mois payé sur 5"})
        self.assertEqual(tenant["elements"], [progress, *dues, export])
        self.assertEqual(export["action"]["target"], f"/api/ui/baux/{self.lease.pk}/historique/pdf")
        self.assertEqual([due["badge"]["label"] for due in dues],
                         ["Payé", "À valider", "En retard", "Refusé", "À venir"])
        self.assertEqual(dues[0]["lines"], [f"Payé le {date_fr(localdate())[:5]} · Virement"])
        self.assertEqual(dues[1]["lines"], [f"Déclaré le {date_fr(localdate())[:5]} · Virement"])
        self.assertEqual(dues[2]["lines"], ["3 jours de retard"])
        self.assertEqual(dues[3]["lines"], ["Motif : Preuve illisible"])
        self.assertEqual(dues[3]["tone"], "error")

    def test_payment_histories_without_contract(self):
        self.lease.status = Lease.Status.DRAFT
        self.lease.save(update_fields=["status"])
        self.other_item.organization = self.organization
        self.other_item.save(update_fields=["organization"])
        owner_elements = self.owner_api.get(
            f"/api/ui/biens/{self.other_item.pk}/locataires/{self.lease.tenant_id}"
        ).json()["elements"]
        self.assertEqual(owner_elements[1]["value"], "Aucun contrat pour ce locataire.")
        self.assertEqual(owner_elements[2]["action"]["target"],
                         f"/api/ui/biens/{self.other_item.pk}/contrat/nouveau?locataire={self.lease.tenant_id}")
        self.assertEqual(self.tenant_api.get("/api/ui/mon-loyer/historique").json()["elements"][0]["value"],
                         "Aucun contrat pour le moment.")

    def extra_due(self, offset):
        day = self.due.due_date + timedelta(days=offset)
        return RentDue.objects.create(lease=self.lease, period=day.strftime("%Y-%m"), due_date=day, amount=500)

    def declare(self, dues):
        return self.post(self.tenant_api, "loyers/declarer",
                         {"months": [due.pk for due in dues], "method": "Virement", "reference": "AB123"})

    def test_payment_fiche_and_single_month_decisions(self):
        dues = [self.due, self.extra_due(40), self.extra_due(80)]
        self.assertEqual(self.declare(dues).status_code, 200)
        rows = [Payment.objects.get(rent_due=due) for due in dues]
        url = f"/api/ui/paiements/{rows[0].pk}"
        fiche = self.owner_api.get(url).json()
        self.assertEqual(fiche["screen"], "paiement")
        self.assertEqual(fiche["navigation"]["active"], "/api/ui/tableau-de-bord")
        header, *months = fiche["elements"][:-2]
        self.assertEqual((header["title"], header["subtitle"]), (self.tenant.full_name, self.item.name))
        self.assertIn("Référence : AB123", header["lines"])
        self.assertEqual([node["badge"]["label"] for node in months], ["À valider"] * 3)
        self.assertEqual([button["label"] for button in months[0]["buttons"]], ["Accepter", "Refuser"])
        self.assertEqual(fiche["elements"][-2]["label"], "Tout accepter")
        self.assertEqual(fiche["elements"][-1]["label"], "Tout refuser")
        for account in (self.other_owner, self.other_tenant):
            self.assertEqual(client_for(account).get(url).status_code, 404)
        self.assertEqual([node["badge"]["label"] for node in self.tenant_api.get(url).json()["elements"][1:]],
                         ["À valider"] * 3)
        first, second, third = rows
        self.assertEqual(self.post(self.owner_api, f"paiements/{first.pk}/accepter").status_code, 200)
        self.assertIn("reject_reason", self.post(self.owner_api, f"paiements/{second.pk}/refuser").json()["errors"])
        self.assertEqual(self.post(self.owner_api, f"paiements/{second.pk}/refuser",
                                   {"reason": "Montant incorrect"}).status_code, 200)
        first.refresh_from_db()
        second.refresh_from_db()
        third.refresh_from_db()
        self.assertEqual((first.status, second.status, third.status),
                         (Payment.Status.CONFIRMED, Payment.Status.REJECTED, Payment.Status.DECLARED))
        self.assertEqual(second.reject_reason, "Montant incorrect")
        refreshed = self.tenant_api.get(url).json()["elements"]
        self.assertEqual([node["badge"]["label"] for node in refreshed[1:]], ["Payé", "Refusé", "À valider"])

    def test_payment_batch_routes_decide_remaining_months(self):
        first, second = self.due, self.extra_due(40)
        self.assertEqual(self.declare([first, second]).status_code, 200)
        root = Payment.objects.get(rent_due=first)
        self.assertEqual(self.post(self.owner_api, f"paiements/{root.pk}/accepter-tout").status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.CONFIRMED).count(), 2)
        third, fourth = self.extra_due(80), self.extra_due(120)
        self.assertEqual(self.declare([third, fourth]).status_code, 200)
        root = Payment.objects.get(rent_due=third)
        self.assertIn("reject_reason", self.post(self.owner_api, f"paiements/{root.pk}/refuser-tout").json()["errors"])
        self.assertEqual(self.post(self.owner_api, f"paiements/{root.pk}/refuser-tout",
                                   {"reason": "Paiement non reçu"}).status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.REJECTED).count(), 2)

    def test_tenant_screen_groups_and_accepts_all_declarations(self):
        dues = [self.due, self.extra_due(40), self.extra_due(80)]
        for due in dues:
            self.assertEqual(self.declare([due]).status_code, 200)
        rows = [Payment.objects.get(rent_due=due) for due in dues]
        self.assertEqual(len({row.batch for row in rows}), 3)
        dashboard = self.owner_api.get("/api/ui/tableau-de-bord").json()
        card = dashboard["elements"][-1]["items"][0]
        self.assertEqual(card["badge"]["label"], "À valider")
        self.assertEqual(card["lines"], ["3 paiements à valider · 1 500 Ar"])
        self.assertEqual(dashboard["navigation"]["items"][0]["badge"], {"label": "1", "tone": "warning"})
        fiche = self.owner_api.get(card["action"]["target"]).json()
        months = [node for node in fiche["elements"] if node["type"] == "card" and "badge" in node]
        self.assertEqual([node["badge"]["label"] for node in months], ["À valider"] * 3)
        self.assertEqual(fiche["elements"][-2]["label"], "Tout accepter")
        self.assertEqual(fiche["elements"][-1]["label"], "Tout refuser")
        self.assertEqual(self.post(self.owner_api, f"paiements/{rows[0].pk}/accepter").status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.DECLARED).count(), 2)
        self.assertEqual(self.post(self.owner_api, f"paiements/{rows[0].pk}/accepter-tout").status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.CONFIRMED).count(), 3)
        self.assertFalse(Payment.objects.filter(status=Payment.Status.DECLARED).exists())

    def test_tenant_screen_refuses_all_declarations(self):
        dues = [self.due, self.extra_due(40), self.extra_due(80)]
        for due in dues:
            self.assertEqual(self.declare([due]).status_code, 200)
        rows = [Payment.objects.get(rent_due=due) for due in dues]
        self.assertIn("reject_reason",
                      self.post(self.owner_api, f"paiements/{rows[0].pk}/refuser-tout").json()["errors"])
        self.assertEqual(self.post(self.owner_api, f"paiements/{rows[0].pk}/refuser-tout",
                                   {"reason": "Paiement non reçu"}).status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.REJECTED).count(), 3)

    def test_refusal_screen_targets_one_month_or_remaining(self):
        first, second = self.due, self.extra_due(40)
        self.assertEqual(self.declare([first, second]).status_code, 200)
        row = Payment.objects.get(rent_due=first)
        single = self.owner_api.get(f"/api/ui/paiements/{row.pk}/refuser?mois={row.pk}").json()
        self.assertEqual(single["elements"][-1]["submit"]["endpoint"], f"/api/paiements/{row.pk}/refuser")
        self.assertEqual(single["elements"][-1]["submit"]["label"], "Refuser le paiement")
        batch = self.owner_api.get(f"/api/ui/paiements/{row.pk}/refuser").json()
        self.assertEqual(batch["elements"][-1]["submit"]["endpoint"], f"/api/paiements/{row.pk}/refuser-tout")
        self.assertEqual(batch["elements"][-1]["submit"]["label"], "Refuser les mois restants")

    def test_payment_history_pdf_is_private(self):
        Payment.objects.create(rent_due=self.due, amount=500, method="Virement", declared_by=self.tenant,
                               status=Payment.Status.CONFIRMED, decided_at=now())
        url = f"/api/baux/{self.lease.pk}/historique/pdf"
        response = self.owner_api.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()
        self.assertEqual(self.tenant_api.get(url).status_code, 200)
        self.assertEqual(client_for(self.other_owner).get(url).status_code, 404)
        viewer = self.owner_api.get(f"/api/ui/baux/{self.lease.pk}/historique/pdf").json()
        self.assertEqual(viewer["elements"][0]["type"], "pdf_viewer")
        self.assertTrue(viewer["elements"][0]["exportable"])

    def test_history_progress_and_delay_labels_agree_with_count(self):
        year, month = map(int, self.due.period.split("-"))
        period = f"{year - (month == 1):04d}-{month - 1 or 12:02d}"
        RentDue.objects.create(lease=self.lease, period=period, due_date=localdate() - timedelta(days=1), amount=500)
        history = self.tenant_api.get("/api/ui/mon-loyer/historique").json()["elements"]
        self.assertEqual(history[0]["label"], "0 mois payés sur 2")
        self.assertEqual([node["lines"] for node in history[1:3]], [["3 jours de retard"], ["1 jour de retard"]])
        Payment.objects.create(rent_due=self.due, amount=500, method="Espèces", declared_by=self.tenant,
                               status=Payment.Status.CONFIRMED, decided_at=now())
        history = self.tenant_api.get("/api/ui/mon-loyer/historique").json()["elements"]
        self.assertEqual(history[0]["label"], "1 mois payé sur 2")
        Payment.objects.create(rent_due=RentDue.objects.get(lease=self.lease, period=period), amount=500,
                               method="Espèces", declared_by=self.tenant, status=Payment.Status.CONFIRMED,
                               decided_at=now())
        history = self.tenant_api.get("/api/ui/mon-loyer/historique").json()["elements"]
        self.assertEqual(history[0]["label"], "2 mois payés sur 2")
