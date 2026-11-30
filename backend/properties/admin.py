from django.contrib import admin
from django.db import transaction

from .inventory import lock_inventory, require_editable_inventory
from .models import Property, PropertyItem


admin.site.register(Property)


@admin.register(PropertyItem)
class PropertyItemAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return ("property",) if obj else ()

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        lock_inventory(obj.property_id)
        require_editable_inventory(obj.property)
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        self.delete_queryset(request, PropertyItem.objects.filter(pk=obj.pk))

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        for property in Property.objects.filter(propertyitem__in=queryset).distinct().order_by("pk"):
            lock_inventory(property.pk)
            require_editable_inventory(property)
        super().delete_queryset(request, queryset)
