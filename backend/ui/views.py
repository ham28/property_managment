from hashlib import sha256

from django.http import HttpResponseNotModified, JsonResponse
from django.utils.cache import patch_cache_control, patch_vary_headers
from django.utils.http import parse_etags
from rest_framework.authentication import TokenAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import NotAuthenticated

from payments.workflow import navigation_badge
from organizations.dossier import EDITABLE, dossier_screen, tenant_profile
from organizations.access import require_owner
from .workflow import DASHBOARD

from .registry import resolve_screen


PUBLIC_SCREENS = {"login", "register"}


class ScreenTokenAuthentication(TokenAuthentication):
    def authenticate(self, request):
        if request.parser_context["kwargs"]["path"] in PUBLIC_SCREENS:
            return None
        return super().authenticate(request)


@api_view(["GET"])
@authentication_classes([ScreenTokenAuthentication])
@permission_classes([])
def ui_screen(request, path):
    match = resolve_screen(path)
    if match is None:
        return JsonResponse({"detail": "Écran introuvable."}, status=404)
    if path not in PUBLIC_SCREENS and not request.user.is_authenticated:
        raise NotAuthenticated("Un jeton d’authentification est requis.")
    if path in (DASHBOARD, f"{DASHBOARD}/recapitulatif"):
        require_owner(request.user)

    profile = (tenant_profile(request.user) if request.user.is_authenticated
               and path != "mon-dossier" and not path.startswith("mon-dossier/") else None)
    payload = (dossier_screen(request) if profile and profile.status in EDITABLE
               else match.func(request, **match.kwargs))
    for tab in (payload.get("navigation") or {}).get("items", []):
        if badge := navigation_badge(request.user, tab["target"]):
            tab["badge"] = badge
    response = JsonResponse(payload)
    etag = f'"{sha256(response.content).hexdigest()}"'
    candidates = parse_etags(request.headers.get("If-None-Match", ""))
    if any(candidate == "*" or candidate.removeprefix("W/") == etag for candidate in candidates):
        response = HttpResponseNotModified()

    response["ETag"] = etag
    patch_cache_control(response, private=True, no_cache=True)
    patch_vary_headers(response, ["Authorization"])
    return response
