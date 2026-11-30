from hashlib import sha256
from unittest.mock import patch

from django.test import TestCase
from rest_framework.authtoken.models import Token

from accounts.models import Account

from .elements import button, card, container, field, form, list_, menu, progress, screen_response, text
from .registry import screen


class ScreenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        account = Account.objects.create_user("0320000000", "Compte de test")
        cls.token = Token.objects.create(user=account)

    def setUp(self):
        self.headers = {"Authorization": f"Token {self.token.key}"}

    def test_converter_resolves_pattern(self):
        with patch.dict("ui.registry._patterns"):
            @screen("test/<int:id>")
            def example(request, id):
                return screen_response("exemple", "Exemple", [text(str(id))])

            response = self.client.get("/api/ui/test/42", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["elements"], [{"type": "text", "value": "42", "variant": "body"}])
            self.assertEqual(self.client.get("/api/ui/test/abc", headers=self.headers).status_code, 404)

    def test_unknown_screen_returns_404(self):
        self.assertEqual(self.client.get("/api/ui/inconnu", headers=self.headers).status_code, 404)

    def test_etag_matches_body_and_returns_304(self):
        response = self.client.get("/api/ui/ping", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        etag = f'"{sha256(response.content).hexdigest()}"'
        self.assertEqual(response["ETag"], etag)
        cached = self.client.get("/api/ui/ping", headers={**self.headers, "If-None-Match": f"W/{etag}"})
        self.assertEqual(cached.status_code, 304)
        self.assertEqual(cached["ETag"], etag)
        self.assertEqual(cached.content, b"")

    def test_token_required(self):
        response = self.client.get("/api/ui/ping")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response["WWW-Authenticate"], "Token")

    def test_public_screens_skip_token_authentication(self):
        for path in ("login", "register", "register/locataire"):
            for headers in ({}, {"Authorization": "Token invalide"}):
                with self.subTest(path=path, headers=headers):
                    response = self.client.get(f"/api/ui/{path}", headers=headers)
                    self.assertEqual(response.status_code, 200)
                    form = next(element for element in response.json()["elements"] if element["type"] == "form")
                    self.assertEqual(form["submit"]["endpoint"], f"/api/auth/{path}")

    def test_elements_follow_contract(self):
        action = {"type": "navigate", "target": "/api/ui/ping"}
        submit = {"label": "Valider", "endpoint": "/exemple", "method": "POST", "offline_queue": False}
        tile = card("Bien", lines=[], action=action)
        self.assertEqual(screen_response("exemple", "Exemple", [container([
            text("Bonjour"), button("Ouvrir", action), list_([tile], "Aucun bien"),
            form("exemple", [field("nom", "Nom", value="")], submit),
            menu([{"label": "Accueil", "icon": "home", "action": action}]), progress(0),
        ])]), {
            "schema_version": 1, "screen": "exemple", "title": "Exemple", "navigation": None,
            "elements": [{"type": "container", "children": [
                {"type": "text", "value": "Bonjour", "variant": "body"},
                {"type": "button", "label": "Ouvrir", "variant": "primary", "action": action},
                {"type": "list", "items": [{"type": "card", "title": "Bien", "lines": [], "action": action}],
                 "empty_text": "Aucun bien"},
                {"type": "form", "id": "exemple", "fields": [
                    {"key": "nom", "label": "Nom", "type": "text", "required": False, "value": ""},
                ], "submit": submit},
                {"type": "menu", "items": [{"label": "Accueil", "icon": "home", "action": action}]},
                {"type": "progress", "value": 0},
            ]}],
        })
