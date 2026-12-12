import json
from collections.abc import Mapping
from functools import wraps
from uuid import UUID

from django.http import FileResponse, Http404, JsonResponse
from rest_framework.authentication import TokenAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ParseError
from rest_framework.permissions import AllowAny, IsAuthenticated

from .elements import button, form, screen_response
from .models import RequestKey


DASHBOARD = "tableau-de-bord"


def navigate(path):
    return {"type": "navigate", "target": f"/api/ui/{path}"}


def link(label, path, variant="primary", *, pinned=None):
    return button(label, navigate(path), variant, pinned=pinned)


def command_button(label, path, variant="primary", *, message=None, pinned=None, offline=False, optimistic=None):
    action = {"type": "submit", "endpoint": f"/api/{path}", "method": "POST"}
    if offline:
        action["offline_queue"] = True
    if optimistic is not None:
        action["optimistic"] = optimistic
    if message:
        action = {"type": "confirm", "message": message, "then": action}
    return button(label, action, variant, pinned=pinned)


def submission(name, fields, endpoint, *, label="Enregistrer", method="POST", offline=False, cancel=False, tone=None,
               optimistic=None):
    submit = {
        "label": label, "endpoint": f"/api/{endpoint}", "method": method, "offline_queue": offline,
    }
    if tone:
        submit["tone"] = tone
    if optimistic is not None:
        submit["optimistic"] = optimistic
    return form(name, fields, submit, cancel={"label": "Annuler"} if cancel else None)


def photo(key, label, *, hint=None):
    element = {"type": "photo_picker", "key": key, "label": label, "required": False}
    if hint:
        element["hint"] = hint
    return element


def page(name, title, elements, *, tenant=False, active=None, subtitle=None, layout=None):
    tabs = (
        [("Mon loyer", "money", "mon-loyer"), ("Mon contrat", "file", "mon-contrat"), ("Compte", "user", "compte")]
        if tenant else
        [("Tableau de bord", "chart", DASHBOARD), ("Biens", "home", "biens"), ("Compte", "user", "compte")]
    )
    return screen_response(name, title, elements, {
        "type": "tabs", "active": navigate(active or ("mon-loyer" if tenant else "biens"))["target"], "items": [
        {"label": label, "icon": icon, "target": navigate(path)["target"]}
        for label, icon, path in tabs
    ]} if layout != "focused" else None, subtitle=subtitle, layout=layout)


def invalid(errors, *, message="Vérifiez le formulaire."):
    return JsonResponse({"ok": False, "message": message, "errors": errors}, status=400)


def replay_key(request):
    try:
        return UUID(str(request.data.get("request_id")))
    except (ValueError, TypeError):
        return None


def pending_badge(path):
    return [{"path": path, "value": {"label": "En attente d'envoi", "tone": "warning"}}]


def form_errors(bound_form):
    return invalid({key: messages[0] for key, messages in bound_form.errors.items()})


def success(message, path=None, *, token=None, next_action=None):
    response = JsonResponse({"ok": True, "message": message, "next": navigate(path) if path else next_action})
    if token is not None:
        response["Authorization"] = f"Token {token.key}"
        response["Cache-Control"] = "no-store"
    return response


def image_file(image):
    if not image:
        raise Http404("Photo indisponible.")
    try:
        response = FileResponse(image.open("rb"))
    except FileNotFoundError as error:
        raise Http404("Photo indisponible.") from error
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def endpoint(method, *, public=False):
    methods = (method,) if isinstance(method, str) else method
    def decorate(handler):
        @api_view(methods)
        @authentication_classes([] if public else [TokenAuthentication])
        @permission_classes([AllowAny if public else IsAuthenticated])
        @wraps(handler)
        def view(request, *args, **kwargs):
            try:
                key = None
                if request.method in {"POST", "PUT"}:
                    if not isinstance(request.data, Mapping):
                        return invalid({"__all__": "Le corps de la demande doit être un objet."})
                    key = None if public else replay_key(request)
                    if key is not None and request.user.is_authenticated:
                        seen = RequestKey.objects.filter(account=request.user, key=key).first()
                        if seen is not None:
                            if seen.body is None:
                                return success("Demande déjà traitée.")
                            return JsonResponse(seen.body, status=seen.status)
                response = handler(request, *args, **kwargs)
                if key is not None and response.status_code == 200 and isinstance(response, JsonResponse):
                    RequestKey.objects.get_or_create(account=request.user, key=key,
                                                     defaults={"status": 200, "body": json.loads(response.content)})
                return response
            except ParseError:
                return invalid({"__all__": "Le corps de la demande est invalide."})
        return view
    return decorate
