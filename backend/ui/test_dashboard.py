from datetime import date, datetime
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils.timezone import make_aware, now

from accounts.models import Account
from leases.models import Lease
from organizations.models import Organization, OrganizationMembership, TenantProfile
from payments.models import Payment, RentDue
from properties.models import Property
from ui.test_workflow import client_for


ROOT = "/api/ui/tableau-de-bord"
TODAY = date(2026, 12, 20)


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create_user("0347000000", "Jeanne Exemple")
        cls.other_owner = Account.objects.create_user("0348000000", "Propriétaire tiers")
        space = Organization.objects.create(owner=cls.owner, name="Espace de test")

        def contract(index, name, home_name, end=date(2027, 3, 1)):
            phone = f"034700000{index}"
            account = Account.objects.create_user(phone, name)
            home = Property.objects.create(organization=space, name=home_name, kind=Property.Kind.APARTMENT,
                                           address="Antananarivo", due_day=5, rent_amount=100)
            member = OrganizationMembership.objects.create(
                account=account, organization=space, role=OrganizationMembership.Role.TENANT,
                invited_name=name, invited_phone=phone, joined_at=now(),
            )
            TenantProfile.objects.create(membership=member, status=TenantProfile.Status.VALIDATED)
            return Lease.objects.create(property=home, tenant=member, landlord=cls.owner, start_date=date(2026, 7, 1),
                                        end_date=end, due_day=5, rent_amount=100, deposit_amount=100,
                                        status=Lease.Status.ACTIVE)

        cls.alpha = contract(1, "Ana Rabe", "Studio Z", date(2027, 1, 5))
        cls.beta = contract(2, "Bina Raja", "Maison Y")
        cls.gamma = contract(3, "Céline Raso", "Villa A")
        cls.delta = contract(4, "Dina Rakoto", "Maison B")
        cls.ended = contract(5, "Elo Rava", "Ancien studio", date(2026, 11, 30))

        def due(lease, day, amount, status=None, batch=None):
            result = RentDue.objects.create(lease=lease, period=f"{day:%Y-%m}", due_date=day, amount=amount)
            if status:
                decided = make_aware(datetime(day.year, day.month, day.day, 12)) \
                    if status == Payment.Status.CONFIRMED else None
                Payment.objects.create(rent_due=result, amount=amount, method="Virement", status=status, batch=batch,
                                       decided_at=decided, declared_by=lease.tenant.account)
            return result

        due(cls.alpha, date(2026, 11, 5), 200)
        due(cls.alpha, date(2026, 12, 5), 300)
        due(cls.beta, date(2026, 11, 5), 300, Payment.Status.DECLARED, uuid4())
        cls.pending_due = due(cls.beta, date(2026, 12, 4), 300, Payment.Status.DECLARED, uuid4())
        due(cls.gamma, date(2026, 11, 5), 500, Payment.Status.CONFIRMED)
        due(cls.gamma, date(2026, 12, 15), 500, Payment.Status.CONFIRMED)
        due(cls.delta, date(2026, 12, 25), 100)
        due(cls.ended, date(2026, 7, 5), 100, Payment.Status.CONFIRMED)
        TenantProfile.objects.filter(membership=cls.alpha.tenant).update(
            status=TenantProfile.Status.PENDING, submitted_at=now())

    def setUp(self):
        self.api = client_for(self.owner)
        for module in ("payments.dashboard", "properties.workflow", "payments.workflow"):
            self.enterContext(patch(f"{module}.current_day", return_value=TODAY))

    def get(self, suffix=""):
        response = self.api.get(ROOT + suffix)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def by_type(self, kind, suffix=""):
        return next(node for node in self.get(suffix)["elements"] if node["type"] == kind)

    def titles(self, suffix=""):
        return [row["title"] for row in self.by_type("list", suffix)["items"]]

    def pending_lot(self, lease, day):
        due = RentDue.objects.create(lease=lease, period=f"{day:%Y-%m}", due_date=day, amount=100)
        Payment.objects.create(rent_due=due, amount=100, method="Virement", status=Payment.Status.DECLARED,
                               batch=uuid4(), declared_by=lease.tenant.account)

    def test_dashboard_totals_and_alerts(self):
        dashboard = self.get()
        self.assertEqual(dashboard["subtitle"], "Décembre 2026")
        self.assertEqual(dashboard["navigation"]["active"], ROOT)
        self.assertEqual([(tab["label"], tab["icon"]) for tab in dashboard["navigation"]["items"]],
                         [("Tableau de bord", "chart"), ("Biens", "home"), ("Compte", "user")])
        self.assertEqual([node["type"] for node in dashboard["elements"]],
                         ["switcher", "text", "alert", "alert", "alert", "card", "bar_chart",
                          "stacked_bar", "filters", "sort", "list"])
        alerts = [node for node in dashboard["elements"] if node["type"] == "alert"]
        self.assertEqual([(node["title"], node["text"]) for node in alerts], [
            ("Dossiers à valider", "Ana Rabe"), ("Contrats qui se terminent dans 30 jours", "Ana Rabe"),
            ("Contrats échus", "Elo Rava"),
        ])
        self.assertEqual(alerts[0]["action"]["target"],
                         f"/api/ui/biens/{self.alpha.property_id}/locataires/{self.alpha.tenant_id}")
        collected = self.by_type("card")
        self.assertEqual((collected["amount"], collected["progress"]["value"], collected["tone"]), ("500 Ar", 41, "error"))
        self.assertEqual(collected["lines"], ["sur 1 200 Ar attendus", "En retard : 2 loyers · 500 Ar"])
        self.assertEqual([bar["value"] for bar in self.by_type("bar_chart")["bars"]], [41, 50, 0, 0, 0, 100, 0, 0, 0, 0, 0, 0])
        self.assertEqual([bar["tone"] for bar in self.by_type("bar_chart")["bars"]],
                         [*["warning"] * 5, "success", *["warning"] * 6])
        self.assertEqual([(item["label"], item["value"], item["tone"]) for item in self.by_type("stacked_bar")["segments"]],
                         [("Payé", 1, "success"), ("À valider", 1, "warning"), ("À payer", 1, "neutral"),
                          ("En retard", 1, "error")])

    def test_collected_sums_all_months_accepted_this_month(self):
        accepted = make_aware(datetime(2026, 12, 8, 12))
        for month in (1, 2):
            due = RentDue.objects.create(lease=self.alpha, period=f"2027-{month:02d}",
                                         due_date=date(2027, month, 5), amount=300)
            Payment.objects.create(rent_due=due, amount=300, method="Virement", status=Payment.Status.CONFIRMED,
                                   decided_at=accepted, declared_by=self.alpha.tenant.account)
        collected = self.by_type("card")
        self.assertEqual(collected["amount"], "1 100 Ar")
        self.assertEqual(collected["progress"]["value"], 91)

    def test_filters_sorts_and_payment_actions(self):
        self.assertEqual(self.titles(), ["Ana Rabe", "Bina Raja", "Céline Raso", "Dina Rakoto"])
        cases = {
            "?filtre=retard": ["Ana Rabe"], "?filtre=valider": ["Bina Raja"], "?filtre=payer": ["Dina Rakoto"],
            "?filtre=payes": ["Céline Raso"], "?tri=nom": ["Ana Rabe", "Bina Raja", "Céline Raso", "Dina Rakoto"],
            "?tri=bien": ["Dina Rakoto", "Bina Raja", "Ana Rabe", "Céline Raso"],
            "?tri=echeance": ["Ana Rabe", "Bina Raja", "Céline Raso", "Dina Rakoto"],
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(self.titles(query), expected)
        options = self.by_type("filters", "?filtre=payes&tri=bien")["options"]
        self.assertEqual([item["label"] for item in options], ["Tous", "En retard · 1", "À valider · 1", "À payer", "Payés"])
        self.assertEqual(options[-1], {"label": "Payés", "selected": True, "target": f"{ROOT}?filtre=payes&tri=bien"})
        late, waiting, paid, upcoming = self.by_type("list")["items"]
        self.assertEqual([row["badge"]["label"] for row in (late, waiting, paid, upcoming)],
                         ["En retard · 45 j", "À valider", "Payé", "À payer"])
        self.assertEqual(late["lines"], ["2 mois en retard · 500 Ar"])
        call, sms = late["buttons"]
        self.assertEqual(call["action"], {"type": "call", "phone": "0347000001"})
        self.assertEqual(sms["action"]["text"],
                         "Bonjour Ana Rabe, votre loyer de Novembre 2026 (200 Ar) est en retard. Merci de régulariser.")
        self.assertNotIn("buttons", waiting)
        self.assertEqual(waiting["lines"], ["2 paiements à valider · 600 Ar"])
        self.assertTrue(waiting["action"]["target"].startswith("/api/ui/paiements/"))
        Payment.objects.create(rent_due=self.alpha.rentdue_set.get(period="2026-12"), declared_by=self.alpha.tenant.account,
                               amount=300, method="Virement")
        default_card = self.by_type("list")["items"][0]
        self.assertEqual((default_card["title"], default_card["badge"]["label"]), ("Ana Rabe", "À valider"))
        self.assertEqual(default_card["lines"], ["1 paiement à valider · 300 Ar", "1 mois en retard · 200 Ar"])
        self.assertEqual(self.titles("?filtre=valider"), ["Bina Raja", "Ana Rabe"])
        self.assertEqual(self.by_type("filters", "?filtre=valider")["options"][2]["label"], "À valider · 2")
        RentDue.objects.create(lease=self.delta, period="2026-10", due_date=date(2026, 10, 5), amount=100)
        self.assertEqual(self.titles("?filtre=retard"), ["Dina Rakoto", "Ana Rabe"])

    def test_valider_filter_shows_one_card_per_tenant(self):
        self.pending_lot(self.beta, date(2026, 10, 5))
        self.pending_lot(self.beta, date(2026, 9, 5))
        items = self.by_type("list", "?filtre=valider")["items"]
        self.assertEqual([row["title"] for row in items], ["Bina Raja"])
        self.assertEqual([row["badge"]["label"] for row in items], ["À valider"])
        self.assertEqual(items[0]["lines"], ["4 paiements à valider · 800 Ar"])
        self.assertEqual(self.by_type("filters", "?filtre=valider")["options"][2]["label"], "À valider · 1")
        self.assertTrue(items[0]["action"]["target"].startswith("/api/ui/paiements/"))
        self.assertNotIn("buttons", items[0])

        fiche = self.api.get(items[0]["action"]["target"]).json()
        months = [node for node in fiche["elements"] if node["type"] == "card" and "badge" in node]
        self.assertEqual([node["badge"]["label"] for node in months], ["À valider"] * 4)
        accept = next(node for node in fiche["elements"] if node.get("label") == "Tout accepter")
        self.assertEqual(self.api.post(accept["action"]["then"]["endpoint"]).status_code, 200)
        self.assertEqual(self.by_type("list", "?filtre=valider")["items"], [])
        self.assertEqual(self.by_type("filters", "?filtre=valider")["options"][2]["label"], "À valider · 0")
        self.assertEqual(Payment.objects.filter(status=Payment.Status.DECLARED).count(), 0)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.CONFIRMED,
                                                declared_by=self.beta.tenant.account).count(), 4)

    def test_tenant_pending_can_be_refused_as_a_whole(self):
        items = self.by_type("list", "?filtre=valider")["items"]
        self.assertEqual(len(items), 1)
        fiche = self.api.get(items[0]["action"]["target"]).json()
        refuse = next(node for node in fiche["elements"] if node.get("label") == "Tout refuser")
        review = self.api.get(refuse["action"]["target"]).json()
        submit = review["elements"][-1]["submit"]
        self.assertTrue(submit["endpoint"].endswith("/refuser-tout"))
        self.assertEqual(self.api.post(submit["endpoint"], {"reason": "Paiement non reçu"},
                                       format="json").status_code, 200)
        self.assertEqual(self.by_type("list", "?filtre=valider")["items"], [])
        self.assertEqual(self.by_type("filters", "?filtre=valider")["options"][2]["label"], "À valider · 0")
        self.assertEqual(Payment.objects.filter(status=Payment.Status.REJECTED).count(), 2)

    def test_late_tenant_with_pending_shows_valider_in_tous(self):
        Payment.objects.create(rent_due=self.alpha.rentdue_set.get(period="2026-12"),
                               declared_by=self.alpha.tenant.account, amount=300, method="Virement")
        late, waiting = self.by_type("list")["items"][:2]
        self.assertEqual((late["title"], late["badge"]["label"]), ("Ana Rabe", "À valider"))
        self.assertEqual(late["lines"], ["1 paiement à valider · 300 Ar", "1 mois en retard · 200 Ar"])
        self.assertEqual(waiting["title"], "Bina Raja")

    def test_recap_permissions_and_fiche_order(self):
        recap = self.get("/recapitulatif")
        switch, table, hint = recap["elements"]
        self.assertTrue(switch["options"][1]["selected"])
        self.assertEqual(table["columns"], ["Locataire", "Janv 26", "Févr 26", "Mars 26", "Avr 26", "Mai 26",
                                            "Juin 26", "Juil 26", "Août 26", "Sept 26", "Oct 26", "Nov 26", "Déc 26"])
        self.assertEqual(table["focus_column"], 11)
        self.assertEqual([entry["symbol"] for entry in table["legend"]], ["paid", "pending", "late", "none"])
        self.assertEqual(hint["value"], "Touchez un nom pour ouvrir la fiche du locataire.")
        by_name = {row["title"]: [item["symbol"] for item in row["cells"]] for row in table["rows"]}
        self.assertEqual(by_name["Ana R."], [*["none"] * 10, "late", "late"])
        self.assertEqual(by_name["Bina R."][-2:], ["pending", "pending"])
        self.assertEqual(by_name["Céline R."][-2:], ["paid", "paid"])
        self.assertEqual(by_name["Dina R."][-1], "none")
        path = table["rows"][0]["action"]["target"]
        self.assertEqual(client_for(self.other_owner).get(path).status_code, 404)
        self.assertEqual(client_for(self.alpha.tenant.account).get(ROOT).status_code, 403)
        self.assertEqual(client_for(self.alpha.tenant.account).get(ROOT + "/recapitulatif").status_code, 403)
        self.assertEqual(client_for(self.other_owner).get(ROOT).json()["elements"][-1]["items"], [])
        fiche = self.api.get(path).json()
        self.assertEqual(fiche["navigation"]["active"], ROOT)
        self.assertEqual(fiche["subtitle"], "Studio Z · 0347000001")
        items = fiche["elements"]
        self.assertEqual([node["type"] for node in items],
                         ["alert", "row", "card", "card", "progress", "text", "card", "card", "button"])
        self.assertEqual([node["title"] for node in items[2:4]], ["Dossier", "Contrat"])
        self.assertEqual(items[2]["buttons"][0]["label"], "Examiner le dossier")
        self.assertEqual(items[1]["children"][1]["action"], {"type": "sms", "phone": "0347000001"})
        self.assertEqual(items[5]["value"], "Historique des paiements")
        self.assertEqual(items[-1]["action"]["target"], f"/api/ui/baux/{self.alpha.pk}/historique/pdf")
        TenantProfile.objects.filter(membership=self.alpha.tenant).update(status=TenantProfile.Status.VALIDATED)
        items = self.api.get(path).json()["elements"]
        self.assertEqual([node["title"] for node in items[2:4]], ["Contrat", "Dossier"])

    def test_recap_future_paid_month_appended_right(self):
        future = RentDue.objects.create(lease=self.alpha, period="2027-01", due_date=date(2027, 1, 5), amount=300)
        Payment.objects.create(rent_due=future, amount=300, method="Virement", status=Payment.Status.CONFIRMED,
                               decided_at=make_aware(datetime(2027, 1, 5, 12)), declared_by=self.alpha.tenant.account)
        table = self.get("/recapitulatif")["elements"][1]
        self.assertEqual(len(table["columns"]), 14)
        self.assertEqual(table["columns"][-1], "Janv 27")
        self.assertEqual(table["focus_column"], 11)
        ana = next(row for row in table["rows"] if row["title"] == "Ana R.")
        self.assertEqual(ana["cells"][-1], {"symbol": "paid"})
