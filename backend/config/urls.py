from django.contrib import admin
from django.urls import path

from accounts import workflow as accounts
from leases import views as leases
from organizations import workflow as organizations
from organizations import dossier
from payments import workflow as payments
from properties import workflow as properties
from ui.views import ui_screen


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/ui/<path:path>", ui_screen),
    path("api/auth/login", accounts.login),
    path("api/auth/register", accounts.register),
    path("api/auth/logout", accounts.logout),
    path("api/organisations", organizations.create_organization),
    path("api/organisations/<int:organization_id>/locataires", organizations.create_tenant),
    path("api/organisations/<int:organization_id>/biens", properties.create_property),
    path("api/biens/<int:property_id>", properties.update_property),
    path("api/biens/<int:property_id>/archiver", properties.archive_property),
    path("api/biens/<int:property_id>/elements", properties.create_item),
    path("api/biens/<int:property_id>/elements/<int:item_id>", properties.update_item),
    path("api/biens/<int:property_id>/elements/<int:item_id>/photo", properties.item_photo),
    path("api/loyers/declarer", payments.declare),
    path("api/paiements/<int:payment_id>/confirmer", payments.confirm_payment),
    path("api/paiements/<int:payment_id>/rejeter", payments.reject_payment),
    path("api/paiements/<int:payment_id>/accepter", payments.accept_payment),
    path("api/paiements/<int:payment_id>/refuser", payments.refuse_payment),
    path("api/paiements/<int:payment_id>/accepter-tout", payments.accept_batch),
    path("api/paiements/<int:payment_id>/refuser-tout", payments.refuse_batch),
    path("api/paiements/<int:payment_id>/justificatif", payments.proof_photo),
    path("api/properties/<int:property_id>/leases", leases.create),
    path("api/leases/<int:lease_id>", leases.update),
    path("api/leases/<int:lease_id>/send", leases.send),
    path("api/leases/<int:lease_id>/sign", leases.sign),
    path("api/leases/<int:lease_id>/pdf", leases.pdf),
    path("api/leases/<int:lease_id>/preview", leases.preview),
    path("api/leases/<int:lease_id>/verify", leases.verify),
    path("api/mon-dossier", dossier.submit_dossier),
    path("api/mon-dossier/cin/<str:side>", dossier.upload_cin),
    path("api/mon-dossier/garants", dossier.create_guarantor),
    path("api/mon-dossier/garants/<int:guarantor_id>", dossier.change_guarantor),
    path("api/mon-dossier/garants/<int:guarantor_id>/supprimer", dossier.delete_guarantor),
    path("api/dossiers/<int:membership_id>/valider", dossier.validate_dossier),
    path("api/dossiers/<int:membership_id>/refuser", dossier.reject_dossier),
    path("api/dossiers/<int:membership_id>/cin/<str:side>", dossier.cin_photo),
    path("api/baux/<int:lease_id>/conge", leases.give_notice),
    path("api/baux/<int:lease_id>/conge/accepter", leases.accept_notice),
    path("api/baux/<int:lease_id>/conge/refuser", leases.refuse_notice),
    path("api/baux/<int:lease_id>/renouveler", leases.renew),
    path("api/baux/<int:lease_id>/terminer", leases.finish),
    path("api/baux/<int:lease_id>/historique/pdf", payments.history_pdf),
]
