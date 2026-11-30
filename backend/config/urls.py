from django.contrib import admin
from django.urls import path

from accounts import workflow as accounts
from leases import views as leases
from organizations import workflow as organizations
from payments import workflow as payments
from properties import workflow as properties
from ui.views import ui_screen


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/ui/<path:path>", ui_screen),
    path("api/auth/login", accounts.login),
    path("api/auth/register", accounts.register),
    path("api/auth/register/locataire", accounts.register_tenant),
    path("api/auth/logout", accounts.logout),
    path("api/organisations", organizations.create_organization),
    path("api/organisations/<int:organization_id>/locataires", organizations.invite),
    path("api/organisations/<int:organization_id>/biens", properties.create_property),
    path("api/biens/<int:property_id>", properties.update_property),
    path("api/biens/<int:property_id>/locataires", organizations.invite_property),
    path("api/biens/<int:property_id>/elements", properties.create_item),
    path("api/biens/<int:property_id>/elements/<int:item_id>", properties.update_item),
    path("api/biens/<int:property_id>/elements/<int:item_id>/photo", properties.item_photo),
    path("api/loyers/<int:due_id>/paiements", payments.declare),
    path("api/paiements/<int:payment_id>/confirmer", payments.confirm_payment),
    path("api/paiements/<int:payment_id>/rejeter", payments.reject_payment),
    path("api/paiements/<int:payment_id>/justificatif", payments.proof_photo),
    path("api/properties/<int:property_id>/leases", leases.create),
    path("api/leases/<int:lease_id>", leases.update),
    path("api/leases/<int:lease_id>/send", leases.send),
    path("api/leases/<int:lease_id>/sign", leases.sign),
    path("api/leases/<int:lease_id>/pdf", leases.pdf),
    path("api/leases/<int:lease_id>/verify", leases.verify),
]
