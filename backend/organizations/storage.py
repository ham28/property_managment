from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.functional import cached_property


class PrivateStorage(FileSystemStorage):
    @cached_property
    def base_location(self):
        media = Path(settings.MEDIA_ROOT)
        return str(media.with_name(f"{media.name}-prive"))

    def url(self, name):
        raise ValueError("Cette photo est privée.")
