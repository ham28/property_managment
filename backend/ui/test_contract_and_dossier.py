from datetime import timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase
from django.utils.timezone import localdate, now
from reportlab.platypus import SimpleDocTemplate

from accounts.models import Account
from leases.articles import build_articles
from leases.lifecycle import add_months
from leases.models import Lease
from leases.snapshot import capture_contract
from leases.tests import png
from organizations.models import Guarantor, Organization, OrganizationMembership, TenantProfile
from payments.models import Payment
from payments.services import ensure_rent_dues
from properties.models import Property, PropertyItem
from ui.format import date_fr
from ui.models import RequestKey
from ui.test_workflow import client_for


class ContractAndDossierTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("0390000001", "Bailleur")
        cls.tenant = Account.objects.create_user("0390000002", "Locataire")
        cls.other_owner = Account.objects.create_user("0390000003", "Autre propriétaire")
        cls.other_tenant = Account.objects.create_user("0390000004", "Autre locataire")
        space = Organization.objects.create(name="Espace", owner=cls.owner)
        cls.home = Property.objects.create(organization=space, name="Maison témoin", kind=Property.Kind.HOUSE,
                                           address="Antananarivo", rent_amount=500, due_day=15)
        cls.member = OrganizationMembership.objects.create(
            organization=space, role=OrganizationMembership.Role.TENANT, account=cls.tenant,
            joined_at=now(), invited_name=cls.tenant.full_name, invited_phone=cls.tenant.phone,
        )
        cls.profile = TenantProfile.objects.create(membership=cls.member)

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=Path(directory) / "media"))
        self.owner_api, self.tenant_api = map(client_for, (self.owner, self.tenant))
        self.today = localdate()
        self.contract_url = f"/api/properties/{self.home.pk}/leases"
        self.fiche = f"/api/ui/biens/{self.home.pk}/locataires/{self.member.pk}"

    def test_dossier_validation_cycle_and_private_photos(self):
        guarantors = "/api/mon-dossier/garants"
        dossier = "/api/mon-dossier"
        review = f"/api/dossiers/{self.member.pk}"
        photo_url = f"{review}/cin/recto"
        response = self.tenant_api.get("/api/ui/mon-loyer")
        self.assertEqual((response.json()["screen"], response.json()["layout"]), ("mon_dossier", "focused"))
        personal = self.tenant_api.get("/api/ui/mon-dossier").json()
        self.assertIn("Mes informations", [node.get("value") for node in personal["elements"]])
        profile_fields = next(node for node in personal["elements"] if node["type"] == "form")["fields"]
        self.assertEqual([node.get("key") for node in profile_fields if node.get("key")], ["cin_number"])
        self.assertTrue(next(node for node in personal["elements"] if node["type"] == "form")["submit"]["offline_queue"])
        response = self.tenant_api.post(dossier, {}, format="multipart")
        self.assertEqual(set(response.json()["errors"]), {"cin_recto", "cin_verso", "garants", "cin_number"})
        self.assertEqual(response.json()["errors"]["cin_recto"], "Photo manquante.")
        upload = f"{dossier}/cin/recto"
        self.assertEqual(self.owner_api.post(upload, {"file": png()}, format="multipart").status_code, 404)
        self.assertEqual(self.tenant_api.post(upload, {"file": png()}, format="multipart").json(),
                         {"ok": True, "preview_url": photo_url})
        self.profile.refresh_from_db()
        old = self.profile.cin_recto.name
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.tenant_api.post(upload, {"file": png(ink="#920000")}, format="multipart").status_code, 200)
        self.profile.refresh_from_db()
        self.assertNotEqual(self.profile.cin_recto.name, old)
        self.assertFalse(self.profile.cin_recto.storage.exists(old))
        body = {"full_name": "Jean Rabe", "phone": "034 00 000 00", "address": "Antananarivo",
                "cin_number": "0123", "relation": "other"}
        response = self.tenant_api.post(guarantors, body, format="json")
        self.assertEqual(set(response.json()["errors"]), {"cin_number", "relation_other"})
        body.update(cin_number="012 345 678 901", relation_other="Collègue")
        self.assertEqual(self.tenant_api.post(guarantors, body, format="json").status_code, 200)
        guarantor = self.profile.guarantors.get()
        self.assertEqual(guarantor.cin_number, "012345678901")
        self.assertEqual(self.tenant_api.put(f"{guarantors}/{guarantor.pk}", body, format="json").status_code, 200)
        elements = self.tenant_api.get("/api/ui/mon-dossier").json()["elements"]
        form_fields = next(node for node in elements if node["type"] == "form")["fields"]
        recto, _ = next(node for node in form_fields if node.get("type") == "row")["fields"]
        self.assertEqual(recto["preview_url"], photo_url)
        self.assertEqual(recto["upload"], {"endpoint": upload, "method": "POST"})
        dossier_data = {"cin_number": "0123 4567 8901"}
        missing = self.tenant_api.post(dossier, dossier_data, format="json")
        self.assertEqual(missing.json()["errors"], {"cin_verso": "Photo manquante."})
        self.assertEqual(self.tenant_api.post(f"{dossier}/cin/verso", {"file": png()}, format="multipart").status_code, 200)
        response = self.tenant_api.post(dossier, dossier_data, format="json")
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.cin_number, "012345678901")
        self.assertEqual(response.json()["next"], {"type": "navigate", "target": "/api/ui/mon-loyer", "reset": True})
        self.assertEqual(self.tenant_api.post(upload, {"file": png()}, format="multipart").status_code, 403)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, TenantProfile.Status.PENDING)
        with self.assertRaises(ValueError):
            _ = self.profile.cin_recto.url
        self.assertEqual(self.tenant_api.get("/api/ui/mon-loyer").json()["elements"][0]["title"],
                         "Dossier en attente de validation")
        self.assertEqual(self.tenant_api.delete(f"{guarantors}/{guarantor.pk}").status_code, 403)
        self.assertEqual(self.owner_api.get(f"{self.fiche}/dossier").status_code, 200)
        owner_dossier = self.owner_api.get(f"{self.fiche}/dossier").json()["elements"]
        self.assertEqual(owner_dossier[0]["title"], "Locataire")
        self.assertEqual(owner_dossier[0]["lines"], [self.tenant.full_name, self.tenant.phone, "CIN : 012345678901"])
        for client in (self.owner_api, self.tenant_api):
            response = client.get(photo_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            self.assertEqual(response["Cache-Control"], "private, no-store")
            response.close()
        for account in (self.other_owner, self.other_tenant):
            self.assertEqual(client_for(account).get(photo_url).status_code, 404)
        response = self.owner_api.post(f"{review}/refuser", {"reason": "Photo illisible"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next"], {"type": "back", "count": 2})
        self.assertContains(self.tenant_api.get("/api/ui/compte"), "Photo illisible")
        self.assertEqual(self.tenant_api.post(dossier, dossier_data, format="multipart").status_code, 200)
        response = self.owner_api.post(f"{review}/valider", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next"], {"type": "back", "count": 1})
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, TenantProfile.Status.VALIDATED)
        self.assertEqual(self.profile.decided_by, self.owner)
        self.assertEqual(self.tenant_api.get("/api/ui/compte").json()["screen"], "compte")

    def test_dossier_returns_saved_cin(self):
        self.profile.cin_number = "012345678901"
        self.profile.save(update_fields=["cin_number"])
        elements = self.tenant_api.get("/api/ui/mon-dossier").json()["elements"]
        form = next(node for node in elements if node["type"] == "form")
        keys = [node.get("key") for node in form["fields"] if node.get("key")]
        self.assertEqual(keys, ["cin_number"])
        cin = next(node for node in form["fields"] if node.get("key") == "cin_number")
        self.assertEqual(cin["value"], "012345678901")
        self.assertTrue(form["submit"]["offline_queue"])

    def test_creation_replays_are_idempotent(self):
        organization = self.home.organization_id
        bien = {"name": "Villa replay", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                "rent_amount": "500", "due_day": 10, "request_id": "11111111-0000-4000-8000-000000000001"}
        path = f"/api/organisations/{organization}/biens"
        self.assertEqual(self.owner_api.post(path, bien, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(path, bien, format="json").status_code, 200)
        self.assertEqual(Property.objects.filter(name="Villa replay").count(), 1)

        element = {"label": "Porte replay", "description": "Bois",
                   "request_id": "11111111-0000-4000-8000-000000000002"}
        path = f"/api/biens/{self.home.pk}/elements"
        self.assertEqual(self.owner_api.post(path, element, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(path, element, format="json").status_code, 200)
        self.assertEqual(PropertyItem.objects.filter(property=self.home, label="Porte replay").count(), 1)

        locataire = {"full_name": "Locataire Replay", "phone": "0341234567", "password": "secret123",
                     "request_id": "11111111-0000-4000-8000-000000000003"}
        path = f"/api/organisations/{organization}/locataires"
        self.assertEqual(self.owner_api.post(path, locataire, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(path, locataire, format="json").status_code, 200)
        self.assertEqual(Account.objects.filter(phone="0341234567").count(), 1)

        garant = {"full_name": "Garant Replay", "phone": "034 00 000 11", "address": "Antananarivo",
                  "cin_number": "012345678901", "relation": "other", "relation_other": "Voisin",
                  "request_id": "11111111-0000-4000-8000-000000000004"}
        path = "/api/mon-dossier/garants"
        self.assertEqual(self.tenant_api.post(path, garant, format="json").status_code, 200)
        self.assertEqual(self.tenant_api.post(path, garant, format="json").status_code, 200)
        self.assertEqual(self.profile.guarantors.filter(full_name="Garant Replay").count(), 1)

        bail = {"tenant": self.member.pk, "start_date": self.today.replace(day=1).isoformat(),
                "rent_amount": "500", "deposit_amount": "250", "due_day": 15, "duration": "fixed",
                "end_date": add_months(self.today, 4).isoformat(),
                "request_id": "11111111-0000-4000-8000-000000000005"}
        self.assertEqual(self.owner_api.post(self.contract_url, bail, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(self.contract_url, bail, format="json").status_code, 200)
        self.assertEqual(Lease.objects.filter(property=self.home).count(), 1)

    def test_update_replays_are_idempotent(self):
        item = PropertyItem.objects.create(property=self.home, label="Fenêtre salon")
        guarantor = Guarantor.objects.create(profile=self.profile, full_name="Jean Rabe", phone="034 00 000 00",
                                             address="Antananarivo", cin_number="012345678901", relation="friend")

        bien = {"name": "Maison rénovée", "kind": Property.Kind.HOUSE, "address": "Antananarivo",
                "rent_amount": "600", "due_day": 20,
                "request_id": "22222222-0000-4000-8000-000000000001"}
        path = f"/api/biens/{self.home.pk}"
        first = self.owner_api.put(path, bien, format="json")
        replay = self.owner_api.put(path, bien, format="json")
        self.assertEqual((first.status_code, replay.status_code), (200, 200))
        self.assertEqual(replay.json(), first.json())
        self.home.refresh_from_db()
        self.assertEqual((self.home.name, self.home.rent_amount, self.home.due_day), ("Maison rénovée", 600, 20))

        element = {"label": "Fenêtre modifiée", "description": "Double vitrage",
                   "request_id": "22222222-0000-4000-8000-000000000002"}
        path = f"/api/biens/{self.home.pk}/elements/{item.pk}"
        first = self.owner_api.put(path, element, format="json")
        replay = self.owner_api.put(path, element, format="json")
        self.assertEqual((first.status_code, replay.status_code), (200, 200))
        self.assertEqual(replay.json(), first.json())
        item.refresh_from_db()
        self.assertEqual(item.label, "Fenêtre modifiée")

        garant = {"full_name": "Jean Rabe", "phone": "034 00 000 00", "address": "Analakely",
                  "cin_number": "012345678901", "relation": "other", "relation_other": "Voisin",
                  "request_id": "22222222-0000-4000-8000-000000000003"}
        path = f"/api/mon-dossier/garants/{guarantor.pk}"
        first = self.tenant_api.put(path, garant, format="json")
        replay = self.tenant_api.put(path, garant, format="json")
        self.assertEqual((first.status_code, replay.status_code), (200, 200))
        self.assertEqual(replay.json(), first.json())
        guarantor.refresh_from_db()
        self.assertEqual((guarantor.address, guarantor.relation_other), ("Analakely", "Voisin"))
        self.assertEqual(self.profile.guarantors.count(), 1)

        self.assertEqual(RequestKey.objects.filter(account=self.owner).count(), 2)
        self.assertEqual(RequestKey.objects.filter(account=self.tenant).count(), 1)

    def test_offline_flags_on_key_screens(self):
        item = PropertyItem.objects.create(property=self.home, label="Fenêtre salon")
        guarantor = Guarantor.objects.create(profile=self.profile, full_name="Jean Rabe", phone="034 00 000 00",
                                             address="Antananarivo", cin_number="012345678901", relation="friend")

        def assert_offline_queue(offline, client, path):
            with self.subTest(path=path):
                elements = client.get(path).json()["elements"]
                submit = next(node for node in elements if node["type"] == "form")["submit"]
                self.assertEqual(submit["offline_queue"], offline)

        expected_offline = [
            (self.owner_api, "/api/ui/biens/nouveau"),
            (self.owner_api, f"/api/ui/biens/{self.home.pk}/modifier"),
            (self.owner_api, f"/api/ui/biens/{self.home.pk}/elements/nouveau"),
            (self.owner_api, f"/api/ui/biens/{self.home.pk}/elements/{item.pk}/modifier"),
            (self.owner_api, f"/api/ui/biens/{self.home.pk}/contrat/nouveau"),
            (self.tenant_api, "/api/ui/mon-dossier"),
            (self.tenant_api, "/api/ui/mon-dossier/garants/nouveau"),
            (self.tenant_api, f"/api/ui/mon-dossier/garants/{guarantor.pk}/modifier"),
        ]
        expected_online = [
            (self.owner_api, f"/api/ui/biens/{self.home.pk}/locataires/nouveau"),
        ]
        for client, path in expected_offline:
            assert_offline_queue(True, client, path)
        for client, path in expected_online:
            assert_offline_queue(False, client, path)

        lease = Lease.objects.create(property=self.home, tenant=self.member, landlord=self.owner,
                                     start_date=self.today, end_date=add_months(self.today, 6),
                                     rent_amount=500, deposit_amount=250, due_day=15, status=Lease.Status.ACTIVE)
        pending = Lease.objects.create(property=self.home, tenant=self.member, landlord=self.owner,
                                       start_date=self.today, end_date=add_months(self.today, 6),
                                       rent_amount=500, deposit_amount=250, due_day=15,
                                       status=Lease.Status.PENDING_SIGNATURE)
        pending.contract_snapshot = capture_contract(pending)
        pending.save(update_fields=["contract_snapshot"])
        assert_offline_queue(True, self.owner_api, f"/api/ui/baux/{lease.pk}/conge")
        assert_offline_queue(False, self.owner_api, f"/api/ui/baux/{pending.pk}/signature")

    def make_lease(self, *, open_=False, end=None):
        payload = {"tenant": self.member.pk, "start_date": self.today.replace(day=1).isoformat(),
                   "rent_amount": 500, "deposit_amount": 250, "due_day": 15, "clauses": ["Clause de test"]}
        if open_:
            payload.update(duration="open", notice_months=2, end_conditions="Reprise du logement")
        else:
            payload.update(duration="fixed", end_date=(end or add_months(self.today, 4)).isoformat())
        response = self.owner_api.post(self.contract_url, payload, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return Lease.objects.latest("pk")

    def activate(self, lease):
        root = f"/api/leases/{lease.pk}"
        self.assertEqual(self.owner_api.post(f"{root}/send", {}).status_code, 200)
        for client in (self.owner_api, self.tenant_api):
            response = client.post(f"{root}/sign", {"signature": png()}, format="multipart")
            self.assertEqual(response.status_code, 200, response.content)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.ACTIVE)

    def test_open_contract_pdf_and_notice(self):
        lease = self.make_lease(open_=True)
        with patch("leases.pdf.SimpleDocTemplate", new=partial(SimpleDocTemplate, pageCompression=0)):
            self.activate(lease)
        self.assertIsNone(lease.end_date)
        self.assertEqual(lease.contract_snapshot["duration"], "open")
        self.assertEqual(lease.contract_snapshot["notice_months"], 2)
        self.assertIn("durée indéterminée", build_articles(lease)[1][1])
        self.assertIn("Conditions de fin fixées par le bailleur : Reprise du logement.", build_articles(lease)[8][1])
        with lease.leasedocument_set.get().pdf.open() as file:
            content = file.read()
        self.assertIn(rb"dur\351e ind\351termin\351e", content)
        self.assertIn(rb"pr\351avis \351crit de 2 mois", content)
        self.assertEqual(lease.rentdue_set.count(), 13)
        ensure_rent_dues(lease, self.today)
        self.assertEqual(lease.rentdue_set.count(), 13)
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save()
        departure = add_months(self.today, 2)
        root = f"/api/baux/{lease.pk}/conge"
        result = self.tenant_api.post(root, {"departure_date": self.today.isoformat()}, format="json")
        self.assertIn("Au plus tôt le", result.json()["errors"]["departure_date"])
        preserved = lease.rentdue_set.order_by("due_date").last()
        Payment.objects.create(rent_due=preserved, amount=preserved.amount, declared_by=self.tenant, method="Espèces")
        result = self.tenant_api.post(root, {"departure_date": departure.isoformat(), "reason": "Déménagement"},
                                      format="json")
        self.assertEqual(result.status_code, 200, result.content)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.NOTICE)
        self.assertEqual(lease.terminated_by, self.tenant)
        ensure_rent_dues(lease, self.today)
        self.assertEqual(list(lease.rentdue_set.filter(due_date__gt=departure)), [preserved])
        self.assertEqual(self.tenant_api.get("/api/ui/mon-loyer").json()["elements"][0]["title"],
                         "Congé en attente de réponse")
        group = self.tenant_api.get("/api/ui/mon-contrat").json()["elements"][0]["children"]
        self.assertEqual(group[1]["title"], "Congé en attente de réponse")
        self.assertIn("Congé reçu", [node.get("title") for node in self.owner_api.get(self.fiche).json()["elements"]])
        with patch("leases.screens.current_day", return_value=departure):
            badges = [node["badge"]["label"] for node in
                      self.tenant_api.get("/api/ui/mon-contrat").json()["elements"][0]["children"]
                      if node.get("type") == "card" and "badge" in node]
            self.assertIn("Terminé", badges)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.ENDED)

    def test_fixed_contract_renewal_expiry_finish_and_archive(self):
        incomplete = self.owner_api.post(self.contract_url, {
            "tenant": self.member.pk, "start_date": self.today.isoformat(),
            "rent_amount": 500, "deposit_amount": 250, "due_day": 15,
        }, format="json")
        self.assertIn("end_date", incomplete.json()["errors"])
        end = self.today + timedelta(days=5)
        lease = self.make_lease(end=end)
        self.activate(lease)
        archive = f"/api/biens/{self.home.pk}/archiver"
        self.assertContains(self.owner_api.post(archive, {}), "Terminez d'abord le contrat.", status_code=400)
        root = f"/api/baux/{lease.pk}"
        self.assertContains(self.owner_api.get(self.fiche), "Renouveler le contrat")
        self.assertEqual(self.owner_api.post(f"{root}/renouveler", {}).status_code, 200)
        draft = lease.renewals.get()
        self.assertEqual(draft.start_date, end + timedelta(days=1))
        self.assertEqual(draft.end_date - draft.start_date, lease.end_date - lease.start_date)
        self.assertEqual((draft.rent_amount, draft.deposit_amount, draft.terms_text), (500, 250, "Clause de test"))
        with patch("properties.workflow.current_day", return_value=end):
            self.assertIn("Contrat échu", [node.get("title") for node in self.owner_api.get(self.fiche).json()["elements"]])
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.EXPIRED)
        self.activate(draft)
        lease.refresh_from_db()
        self.assertEqual(lease.status, Lease.Status.ENDED)
        with patch("leases.views.today", return_value=draft.end_date):
            self.assertEqual(self.owner_api.post(f"/api/baux/{draft.pk}/terminer", {}).status_code, 200)
        self.assertEqual(self.owner_api.post(archive, {}).status_code, 200)
        self.assertEqual(self.owner_api.get(f"/api/ui/biens/{self.home.pk}").status_code, 404)
        self.assertNotContains(self.owner_api.get("/api/ui/biens"), self.home.name)
        self.assertEqual(self.owner_api.get(f"/api/ui/baux/{lease.pk}/historique").status_code, 200)

    def test_notice_accept_refuse_and_automatic_acceptance(self):
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save(update_fields=["status"])
        lease = self.make_lease(open_=True)
        self.activate(lease)
        notice = f"/api/baux/{lease.pk}/conge"
        departure = add_months(self.today, 3)
        self.assertEqual(self.tenant_api.post(notice, {"departure_date": departure.isoformat()}, format="json").status_code, 200)
        lease.refresh_from_db()
        self.assertEqual(lease.termination_state, Lease.TerminationState.PENDING)
        original_dues = lease.rentdue_set.count()
        refused = f"{notice}/refuser"
        self.assertEqual(self.tenant_api.post(f"{notice}/accepter", {}, format="json").status_code, 403)
        self.assertEqual(self.tenant_api.post(refused, {"reason": "Ma demande"}, format="json").status_code, 403)
        refusal_screen = self.owner_api.get(f"/api/ui/baux/{lease.pk}/conge/refuser").json()
        refusal_fields = refusal_screen["elements"][0]["fields"]
        self.assertEqual(refusal_fields[0]["hint"], "Le locataire verra ce message.")
        self.assertEqual(refusal_fields[1]["fills"], "reason")
        self.assertEqual(self.owner_api.post(refused, {}, format="json").status_code, 400)
        response = self.owner_api.post(refused, {"reason": "Date non adaptée"}, format="json")
        self.assertEqual(response.status_code, 200)
        lease.refresh_from_db()
        self.assertEqual((lease.status, lease.termination_state, lease.termination_date),
                         (Lease.Status.ACTIVE, Lease.TerminationState.REFUSED, None))
        self.assertGreaterEqual(lease.rentdue_set.count(), original_dues)
        refused_screen = self.tenant_api.get("/api/ui/mon-contrat").json()
        refusal_alert = next(node for group in refused_screen["elements"] for node in group["children"]
                             if node.get("title") == "Congé refusé")
        self.assertEqual(refusal_alert["action"]["label"], "Donner un nouveau congé")

        second = self.make_lease(open_=True)
        self.activate(second)
        second_root = f"/api/baux/{second.pk}/conge"
        self.assertEqual(self.owner_api.post(second_root, {"departure_date": departure.isoformat()}, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(f"{second_root}/accepter", {}, format="json").status_code, 403)
        tenant_screen = self.tenant_api.get("/api/ui/mon-contrat").json()
        groups = tenant_screen["elements"]
        titles = [node.get("title") for group in groups for node in group["children"]]
        self.assertLess(titles.index("Congé refusé"), titles.index("Congé reçu"))
        self.assertEqual(tenant_screen["navigation"]["items"][1]["badge"]["label"], "")
        notice_group = next(group for group in groups
                            if any(node.get("label") == "Accepter le congé" for node in group["children"]))
        self.assertTrue(any(node.get("title") == "Congé reçu" for node in notice_group["children"]))
        self.assertEqual([node["label"] for node in notice_group["children"] if node.get("type") == "button"][-2:],
                         ["Accepter le congé", "Refuser"])
        self.assertEqual(self.tenant_api.post(f"{second_root}/accepter", {}, format="json").status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.termination_state, Lease.TerminationState.ACCEPTED)
        property_screen = self.owner_api.get(f"/api/ui/biens/{self.home.pk}").json()
        self.assertTrue(any(node.get("title") == "Logement disponible" for node in property_screen["elements"]))

        third = self.make_lease(open_=True)
        self.activate(third)
        third_root = f"/api/baux/{third.pk}/conge"
        self.tenant_api.post(third_root, {"departure_date": departure.isoformat()}, format="json")
        dashboard = self.owner_api.get("/api/ui/tableau-de-bord").json()
        self.assertIn("Congé à traiter", [node.get("title") for node in dashboard["elements"]])
        self.assertEqual(dashboard["navigation"]["items"][0]["badge"]["label"], "1")
        Lease.objects.filter(pk=third.pk).update(termination_requested_at=now() - timedelta(days=8))
        self.owner_api.get(f"/api/ui/biens/{self.home.pk}/locataires/{self.member.pk}")
        third.refresh_from_db()
        self.assertEqual(third.termination_state, Lease.TerminationState.ACCEPTED)
        self.assertIsNone(third.termination_decided_by)
        self.assertEqual(third.termination_decision_reason, "Accepté automatiquement")

    def test_notice_details_card_follows_banner(self):
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save(update_fields=["status"])
        lease = self.make_lease(open_=True)
        self.activate(lease)
        for client, path in ((self.owner_api, self.fiche), (self.tenant_api, "/api/ui/mon-contrat")):
            self.assertNotIn("Détails du congé", [node.get("title") for node in client.get(path).json()["elements"]])
        departure = add_months(self.today, 3)
        body = {"departure_date": departure.isoformat(), "reason": "Déménagement"}
        self.assertEqual(self.tenant_api.post(f"/api/baux/{lease.pk}/conge", body, format="json").status_code, 200)
        lines = ["Congé donné par : Le locataire",
                 f"Demande déposée le : {date_fr(self.today)}",
                 f"Date de départ : {date_fr(departure)}",
                 f"Acceptation automatique le : {date_fr(self.today + timedelta(days=7))}",
                 "Motif du départ : Déménagement"]
        tenant_group = self.tenant_api.get("/api/ui/mon-contrat").json()["elements"][0]["children"]
        self.assertEqual(tenant_group[1]["title"], "Congé en attente de réponse")
        self.assertEqual((tenant_group[2]["title"], tenant_group[2]["badge"], tenant_group[2]["lines"]),
                         ("Détails du congé", {"label": "En attente de réponse", "tone": "warning"}, lines))
        owner_screen = self.owner_api.get(self.fiche).json()["elements"]
        self.assertEqual(owner_screen[0]["title"], "Congé reçu")
        self.assertEqual(owner_screen[1], tenant_group[2])
        self.assertEqual(self.owner_api.post(f"/api/baux/{lease.pk}/conge/accepter", {}, format="json").status_code, 200)
        accepted = next(node for node in self.owner_api.get(self.fiche).json()["elements"]
                        if node.get("title") == "Détails du congé")
        self.assertEqual(accepted["badge"], {"label": "Accepté", "tone": "success"})
        self.assertEqual(accepted["lines"][-1], f"Décision : Le propriétaire le {date_fr(self.today)}")

    def test_lease_card_leads_each_contract_group(self):
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save(update_fields=["status"])
        other = Property.objects.create(organization=self.home.organization, name="Studio voisin",
                                        kind=Property.Kind.HOUSE, address="Analakely", rent_amount=400, due_day=5)
        home_lease = self.make_lease(open_=True)
        self.activate(home_lease)
        response = self.owner_api.post(f"/api/properties/{other.pk}/leases", {
            "tenant": self.member.pk, "start_date": self.today.replace(day=1).isoformat(),
            "rent_amount": 400, "deposit_amount": 200, "due_day": 5, "duration": "open",
            "notice_months": 1, "end_conditions": "Reprise du logement",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        other_lease = Lease.objects.latest("pk")
        self.activate(other_lease)
        self.assertEqual(self.owner_api.post(f"/api/baux/{other_lease.pk}/conge",
                                             {"departure_date": add_months(self.today, 1).isoformat()},
                                             format="json").status_code, 200)
        other_lease.refresh_from_db()
        self.assertEqual(other_lease.termination_state, Lease.TerminationState.PENDING)
        groups = self.tenant_api.get("/api/ui/mon-contrat").json()["elements"]
        self.assertEqual(len(groups), 2)
        for group in groups:
            head = group["children"][0]
            self.assertEqual(head["type"], "card")
            self.assertIn(head["title"], {self.home.name, other.name})
        notice_group = next(group for group in groups
                            if any(node.get("label") == "Accepter le congé" for node in group["children"]))
        self.assertEqual(notice_group["children"][0]["title"], other.name)
        index = groups.index(notice_group)
        accept = next(node for node in notice_group["children"] if node.get("label") == "Accepter le congé")
        self.assertEqual(accept["action"]["then"]["optimistic"],
                         [{"path": f"/elements/{index}/children/0/badge",
                           "value": {"label": "En attente d'envoi", "tone": "warning"}}])

    def test_tenant_sees_a_card_per_lease_across_properties(self):
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save(update_fields=["status"])
        other = Property.objects.create(organization=self.home.organization, name="Studio voisin",
                                        kind=Property.Kind.HOUSE, address="Analakely", rent_amount=400, due_day=5)
        active = self.make_lease(open_=True)
        self.activate(active)
        response = self.owner_api.post(f"/api/properties/{other.pk}/leases", {
            "tenant": self.member.pk, "start_date": self.today.replace(day=1).isoformat(),
            "rent_amount": 400, "deposit_amount": 200, "due_day": 5, "duration": "open",
            "notice_months": 1, "end_conditions": "Reprise du logement",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        pending = Lease.objects.latest("pk")
        self.assertEqual(self.owner_api.post(f"/api/leases/{pending.pk}/send", {}).status_code, 200)
        groups = self.tenant_api.get("/api/ui/mon-contrat").json()["elements"]
        self.assertEqual(len(groups), 2)
        cards = [node["title"] for group in groups for node in group["children"] if node.get("type") == "card"]
        self.assertEqual(cards, [self.home.name, other.name])
        previews = [node["action"]["target"] for group in groups for node in group["children"]
                    if node.get("type") == "button" and node.get("label") == "Voir le contrat"]
        self.assertEqual(previews, [f"/api/ui/baux/{active.pk}/apercu", f"/api/ui/baux/{pending.pk}/apercu"])

    def test_property_availability_badges(self):
        empty = Property.objects.create(organization=self.home.organization, name="Studio libre",
                                        kind=Property.Kind.HOUSE, address="Analakely", rent_amount=400, due_day=5)
        free = {"label": "Disponible", "tone": "success"}
        screen = self.owner_api.get(f"/api/ui/biens/{empty.pk}").json()["elements"]
        self.assertEqual((screen[0]["title"], screen[0]["badge"]), ("Disponible", free))
        listing = self.owner_api.get("/api/ui/biens").json()["elements"][0]["items"]
        self.assertEqual(next(node for node in listing if node["title"] == "Studio libre")["badge"], free)

    def test_property_available_from_badge_after_accepted_notice(self):
        self.profile.status = TenantProfile.Status.VALIDATED
        self.profile.save(update_fields=["status"])
        lease = self.make_lease(open_=True)
        self.activate(lease)
        departure = add_months(self.today, 3)
        self.tenant_api.post(f"/api/baux/{lease.pk}/conge", {"departure_date": departure.isoformat()}, format="json")
        self.owner_api.post(f"/api/baux/{lease.pk}/conge/accepter", {}, format="json")
        badge = {"label": f"Disponible dès le {date_fr(departure)}", "tone": "success"}
        screen = self.owner_api.get(f"/api/ui/biens/{self.home.pk}").json()["elements"]
        self.assertEqual((screen[0]["title"], screen[0]["badge"]), ("Logement disponible", badge))
        listing = self.owner_api.get("/api/ui/biens").json()["elements"][0]["items"]
        self.assertEqual(next(node for node in listing if node["title"] == self.home.name)["badge"], badge)

    def test_contract_form_preselects_tenant(self):
        OrganizationMembership.objects.create(
            organization=self.home.organization, account=self.other_tenant,
            role=OrganizationMembership.Role.TENANT, joined_at=now(),
            invited_name=self.other_tenant.full_name, invited_phone=self.other_tenant.phone)
        url = f"/api/ui/biens/{self.home.pk}/contrat/nouveau"
        selected = self.owner_api.get(f"{url}?locataire={self.member.pk}").json()["elements"][-1]["fields"]
        self.assertEqual(next(field for field in selected if field["key"] == "tenant")["value"], self.member.pk)
        default = self.owner_api.get(url).json()["elements"][-1]["fields"]
        self.assertIsNone(next(field for field in default if field["key"] == "tenant").get("value"))
