from django.contrib import admin

from .models import Organization, OrganizationMembership


admin.site.register([Organization, OrganizationMembership])
