from importlib import import_module

from django.apps import AppConfig


class UiConfig(AppConfig):
    name = "ui"

    def ready(self):
        for module in ("accounts.workflow", "organizations.workflow", "leases.screens", "ui.screens"):
            import_module(module)
