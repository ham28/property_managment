from storages.backends.s3 import S3Storage


class MediaStorage(S3Storage):
    """Médias de l'application (photos, justificatifs, PDF de bail)."""

    location = "media"
    file_overwrite = False


class PrivateStorage(S3Storage):
    """Documents privés (pièces d'identité) : aucune URL directe."""

    location = "cin"
    file_overwrite = False

    def url(self, name, parameters=None, expire=None, http_method=None):
        raise ValueError("Cette photo est privée.")
