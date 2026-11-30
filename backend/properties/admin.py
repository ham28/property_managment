from django.contrib import admin

from .models import Property, PropertyItem


admin.site.register([Property, PropertyItem])
