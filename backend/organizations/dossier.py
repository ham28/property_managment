from uuid import uuid4

from django import forms
from django.db import transaction
from django.db.models import F
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.timezone import localdate, now
from rest_framework.exceptions import PermissionDenied

from ui.elements import alert, button, card, chips, field, row, text
from ui.format import date_fr
from ui.inputs import CIN_NUMBER, NAME, PHONE, PatternField, normalize_phone
from ui.registry import screen
from ui.workflow import command_button, endpoint, form_errors, image_file, invalid, link, navigate, page, photo, submission, success

from .access import active_tenants, is_tenant, owned_property
from .models import Guarantor, OrganizationMembership, TenantProfile


Status = TenantProfile.Status
EDITABLE = (Status.INCOMPLETE, Status.REJECTED)
CIN = ("recto", "verso")


def tenant_profile(account):
    member = OrganizationMembership.objects.filter(
        account=account, role=OrganizationMembership.Role.TENANT, joined_at__isnull=False,
        removed_at__isnull=True, organization__deleted_at__isnull=True,
    ).order_by("-joined_at", "-pk").first()
    if member:
        return TenantProfile.objects.get_or_create(membership=member)[0]
    return None


def my_profile(request):
    profile = tenant_profile(request.user)
    if not profile:
        raise Http404
    return profile


def owned_profile(account, membership_id, property_id=None):
    if is_tenant(account):
        raise Http404
    profiles = TenantProfile.objects.filter(membership__organization__owner=account,
                                            membership__organization__deleted_at__isnull=True,
                                            membership__removed_at__isnull=True)
    if property_id is not None:
        home = owned_property(account, property_id)
        profiles = profiles.filter(membership__in=active_tenants(home.organization_id))
    return get_object_or_404(profiles.select_related("membership__account"), membership_id=membership_id)


def profile_badge(profile):
    return {"label": profile.get_status_display(), "tone": {
        Status.INCOMPLETE: "neutral", Status.PENDING: "warning",
        Status.VALIDATED: "success", Status.REJECTED: "error",
    }[profile.status]}


def short_date(value):
    return date_fr(localdate(value))[:5]


def pending_alert():
    return alert("Dossier en attente de validation", "Votre propriétaire doit le valider.", tone="neutral")


def photo_url(profile, side):
    return f"/api/dossiers/{profile.membership_id}/cin/{side}"


def guarantor_card(guarantor, *, editable=False, call=False):
    relation = guarantor.relation_other or guarantor.get_relation_display()
    return card(f"{guarantor.full_name} · {relation}",
                lines=[f"{guarantor.phone} · {guarantor.address}", f"CIN : {guarantor.cin_number}"],
                action=navigate(f"mon-dossier/garants/{guarantor.pk}/modifier") if editable else None,
                buttons=[button("Appeler", {"type": "call", "phone": guarantor.phone}, "secondary")] if call else None)


def cin_row(profile, *, editable=False):
    entries = []
    for side in CIN:
        present = bool(getattr(profile, f"cin_{side}"))
        url = photo_url(profile, side) if present else None
        if editable:
            picker = photo(f"cin_{side}", f"Photo du {side}", hint="Prenez la photo bien à plat, sans reflet.")
            picker["upload"] = {"endpoint": f"/api/mon-dossier/cin/{side}", "method": "POST"}
            if url:
                picker["preview_url"] = url
            entries.append(picker)
        elif url:
            entries.append({"type": "image", "url": url, "alt": f"Photo du {side}"})
    return {"type": "row", "children": entries} if not editable else row(*entries)


@screen("mon-dossier")
def dossier_screen(request):
    profile = my_profile(request)
    editable = profile.status in EDITABLE
    rejected = profile.status == Status.REJECTED
    elements = []
    if rejected:
        elements.append(alert("Dossier refusé", f"Motif : {profile.reject_reason}", tone="error"))
    elif not editable:
        elements.append(pending_alert() if profile.status == Status.PENDING else alert("Dossier validé", "", tone="success"))
    account = profile.membership.account
    elements += [text("Mes informations", "label"), text(f"Nom complet : {account.full_name}"),
                 text(f"Téléphone : {account.phone}")]
    if editable:
        elements.append(submission("dossier", [field("cin_number", "Numéro de CIN · 12 chiffres", required=True,
                                   placeholder="12 chiffres", value=profile.cin_number, validation=CIN_NUMBER),
                                   field("address", "Adresse actuelle", required=True, placeholder="Quartier, ville",
                                         value=profile.address), cin_row(profile, editable=True)], "mon-dossier",
                                   label="Envoyer à nouveau" if rejected else "Enregistrer mon dossier"))
    else:
        elements.append(text("Numéro de CIN", "label"))
        elements.append(text(profile.cin_number))
        elements.append(text("Adresse actuelle", "label"))
        elements.append(text(profile.address))
        elements.append(text("Carte d'identité (CIN)", "label"))
        elements.append(cin_row(profile))
    elements += [text("Garants", "label")]
    elements += [guarantor_card(guarantor, editable=editable) for guarantor in profile.guarantors.order_by("pk")]
    if editable:
        elements.append(link("+ Ajouter un garant", "mon-dossier/garants/nouveau", "secondary"))
    subtitle = ("À corriger avant de continuer" if rejected else
                "À compléter pour accéder à vos loyers" if editable else None)
    return page("mon_dossier", "Mon dossier", elements, tenant=True, active="compte", subtitle=subtitle,
                layout="focused" if editable else None)


def require_editable(profile):
    if profile.status not in EDITABLE:
        raise PermissionDenied("Dossier déjà envoyé.")


def lock_profile(profile):
    TenantProfile.objects.filter(pk=profile.pk).update(status=F("status"))
    profile.refresh_from_db()
    require_editable(profile)


class PhotoForm(forms.Form):
    file = forms.ImageField()


@endpoint("POST")
def upload_cin(request, side):
    if side not in CIN:
        raise Http404
    field_name = f"cin_{side}"
    saved = None
    try:
        with transaction.atomic():
            profile = my_profile(request)
            lock_profile(profile)
            form = PhotoForm(request.data, request.FILES)
            if not form.is_valid():
                return form_errors(form)
            image = form.cleaned_data["file"]
            photo = getattr(profile, field_name)
            storage, previous = photo.storage, photo.name
            extension = image.image.format.lower()
            photo.save(f"{uuid4().hex}.{extension}", image, save=False)
            saved = photo
            profile.save(update_fields=[field_name])
            if previous:
                transaction.on_commit(lambda: storage.delete(previous), robust=True)
    except Exception:
        if saved:
            saved.delete(save=False)
        raise
    return JsonResponse({"ok": True, "preview_url": photo_url(profile, side)})


@endpoint("POST")
@transaction.atomic
def submit_dossier(request):
    profile = my_profile(request)
    lock_profile(profile)
    class ProfileForm(forms.ModelForm):
        cin_number = PatternField(CIN_NUMBER)
        address = forms.CharField(max_length=200, strip=True)

        class Meta:
            model = TenantProfile
            fields = ("cin_number", "address")

    bound = ProfileForm(request.data, instance=profile)
    bound.is_valid()
    errors = {key: messages[0] for key, messages in bound.errors.items()}
    errors.update({f"cin_{side}": "Photo manquante." for side in CIN if not getattr(profile, f"cin_{side}")})
    if not profile.guarantors.exists():
        errors["garants"] = "Ajoutez au moins un garant."
    if errors:
        return invalid(errors)
    profile.cin_number = bound.cleaned_data["cin_number"]
    profile.address = bound.cleaned_data["address"]
    profile.status, profile.submitted_at = Status.PENDING, now()
    profile.decided_at, profile.decided_by, profile.reject_reason = None, None, ""
    profile.save(update_fields=["cin_number", "address", "status", "submitted_at", "decided_at", "decided_by", "reject_reason"])
    return success("Dossier envoyé.", next_action={**navigate("mon-loyer"), "reset": True})


class GuarantorForm(forms.ModelForm):
    full_name = PatternField(NAME, max_length=255)
    phone = PatternField(PHONE, normalize=normalize_phone, max_length=32)
    cin_number = PatternField(CIN_NUMBER)

    class Meta:
        model = Guarantor
        fields = ("full_name", "phone", "address", "cin_number", "relation", "relation_other")

    def clean(self):
        data = super().clean()
        if data.get("relation") == Guarantor.Relation.OTHER:
            if not data.get("relation_other"):
                self.add_error("relation_other", "Précisez la relation.")
        else:
            data["relation_other"] = ""
        return data


@screen("mon-dossier/garants/nouveau")
@screen("mon-dossier/garants/<int:guarantor_id>/modifier")
def guarantor_screen(request, guarantor_id=None):
    profile = my_profile(request)
    require_editable(profile)
    guarantor = get_object_or_404(profile.guarantors, pk=guarantor_id) if guarantor_id else None
    root = "mon-dossier/garants"
    config = [
        ("full_name", "Nom complet", "text", "Ex. Jean Rabe"),
        ("phone", "Téléphone", "phone", "034 00 000 00"),
        ("address", "Adresse", "text", "Quartier, ville"),
        ("cin_number", "Numéro de CIN", "text", "12 chiffres"),
    ]
    rules = {"full_name": NAME, "phone": PHONE, "cin_number": CIN_NUMBER}
    fields = [field(key, label, kind, True, placeholder=placeholder, value=getattr(guarantor, key, None),
                    validation=rules.get(key))
              for key, label, kind, placeholder in config]
    fields.extend([
        field("relation", "Relation avec le locataire", "select", True, value=getattr(guarantor, "relation", None),
              options=[{"value": value, "label": label} for value, label in Guarantor.Relation.choices]),
        {**field("relation_other", "Précisez la relation", required=True, placeholder="Ex. Collègue, voisin…",
                 value=getattr(guarantor, "relation_other", None)),
         "visible_when": {"key": "relation", "equals": "other"}},
    ])
    elements = [submission("garant", fields, f"{root}/{guarantor_id}" if guarantor else root,
                           method="PUT" if guarantor else "POST",
                           label="Enregistrer" if guarantor else "Ajouter ce garant", cancel=True)]
    if guarantor:
        elements.append(command_button("Supprimer ce garant", f"{root}/{guarantor_id}/supprimer",
                                       "danger", message="Supprimer ce garant ?"))
    return page("garant", "Modifier le garant" if guarantor else "Ajouter un garant", elements,
                tenant=True, layout="focused")


@transaction.atomic
def save_guarantor(request, guarantor_id=None, *, delete=False):
    profile = my_profile(request)
    lock_profile(profile)
    guarantor = get_object_or_404(profile.guarantors, pk=guarantor_id) if guarantor_id else Guarantor(profile=profile)
    if delete:
        guarantor.delete()
        return success("Garant supprimé.", next_action={"type": "back", "count": 1})
    form = GuarantorForm(request.data, instance=guarantor)
    if not form.is_valid():
        return form_errors(form)
    form.save()
    return success("Garant enregistré.", next_action={"type": "back", "count": 1})


create_guarantor = endpoint("POST")(save_guarantor)


@endpoint(("PUT", "DELETE"))
def change_guarantor(request, guarantor_id):
    return save_guarantor(request, guarantor_id, delete=request.method == "DELETE")


@endpoint("POST")
def delete_guarantor(request, guarantor_id):
    return save_guarantor(request, guarantor_id, delete=True)


def dossier_card(profile, root):
    if not profile:
        return None
    count = profile.guarantors.count()
    lines = ([f"CIN et {count} {'garant' if count == 1 else 'garants'} envoyés le {short_date(profile.submitted_at)}"]
             if profile.submitted_at else None)
    label = "Examiner le dossier"
    return card("Dossier", badge=profile_badge(profile), lines=lines, buttons=[link(label, f"{root}/dossier", "secondary")])


@screen("biens/<int:property_id>/locataires/<int:membership_id>/dossier")
def owner_dossier_screen(request, property_id, membership_id):
    profile = owned_profile(request.user, membership_id, property_id)
    name = profile.membership.account.full_name
    account = profile.membership.account
    elements = [card("Locataire", lines=[name, account.phone, f"CIN : {profile.cin_number}", profile.address],
                      buttons=[button("Appeler", {"type": "call", "phone": account.phone}, "secondary")]),
                text("Carte d'identité (CIN)", "label"), cin_row(profile), text("Garants", "label")]
    elements += [guarantor_card(guarantor, call=True) for guarantor in profile.guarantors.order_by("pk")]
    subtitle = profile.get_status_display()
    if profile.status == Status.PENDING:
        subtitle = f"Envoyé le {short_date(profile.submitted_at)} · à valider"
        root = f"biens/{property_id}/locataires/{membership_id}/dossier"
        elements += [command_button("Valider le dossier", f"dossiers/{membership_id}/valider",
                                    message=f"Valider le dossier de {name} ?", pinned=True),
                     link("Refuser", f"{root}/refuser", "danger_outline", pinned=True)]
    elif profile.decided_at:
        subtitle = f"{subtitle} le {short_date(profile.decided_at)}"
        if profile.status == Status.REJECTED:
            elements.insert(0, alert("Dossier refusé", f"Motif : {profile.reject_reason}", tone="error"))
    return page("dossier_locataire", f"Dossier de {name}", elements, subtitle=subtitle)


@screen("biens/<int:property_id>/locataires/<int:membership_id>/dossier/refuser")
def reject_dossier_screen(request, property_id, membership_id):
    profile = owned_profile(request.user, membership_id, property_id)
    require_pending(profile)
    return page("dossier_refus", "Refuser le dossier", [
        submission("refus", [
            field("reason", "Motif", "textarea", True, placeholder="Expliquez ce qu'il faut corriger…",
                  hint="Le locataire verra ce message."),
            chips("reason", ["Photo illisible", "Informations incomplètes", "CIN non conforme"]),
        ], f"dossiers/{membership_id}/refuser", label="Refuser le dossier", tone="danger", cancel=True),
    ], subtitle=profile.membership.account.full_name)


def require_pending(profile):
    if profile.status != Status.PENDING:
        raise PermissionDenied("Ce dossier n’est pas en attente de validation.")


def decide_dossier(request, profile, status, reason=""):
    updated = TenantProfile.objects.filter(pk=profile.pk, status=Status.PENDING).update(
        status=status, decided_at=now(), decided_by=request.user, reject_reason=reason,
    )
    if not updated:
        raise PermissionDenied("Ce dossier n’est pas en attente de validation.")
    return success("Dossier validé." if status == Status.VALIDATED else "Dossier refusé.",
                   next_action={"type": "back", "count": 1 if status == Status.VALIDATED else 2})


@endpoint("POST")
def validate_dossier(request, membership_id):
    return decide_dossier(request, owned_profile(request.user, membership_id), Status.VALIDATED)


@endpoint("POST")
def reject_dossier(request, membership_id):
    profile = owned_profile(request.user, membership_id)
    require_pending(profile)
    value = request.data.get("reason")
    if not isinstance(value, str) or not value.strip():
        return invalid({"reason": "Indiquez un motif."})
    return decide_dossier(request, profile, Status.REJECTED, value.strip())


@endpoint("GET")
def cin_photo(request, membership_id, side):
    if side not in CIN:
        raise Http404
    profile = get_object_or_404(TenantProfile.objects.select_related("membership__organization"),
                                membership_id=membership_id, membership__removed_at__isnull=True,
                                membership__organization__deleted_at__isnull=True)
    if request.user.pk not in (profile.membership.account_id, profile.membership.organization.owner_id):
        raise Http404
    return image_file(getattr(profile, f"cin_{side}"))
