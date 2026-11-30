from django.contrib import admin

from .models import Lease, LeaseDocument, LeaseSignature


class LeaseWorkflowAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register([Lease, LeaseDocument, LeaseSignature], LeaseWorkflowAdmin)
