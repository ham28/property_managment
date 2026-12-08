import os
from datetime import date

from django.conf import settings
from django.utils.timezone import localdate


def today():
    if settings.DEBUG:
        value = os.environ.get("DJANGO_FAKE_TODAY", "")
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return localdate()
