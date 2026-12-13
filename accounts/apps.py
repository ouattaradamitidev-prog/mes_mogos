from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"

    def ready(self):
        from . import admin_guard, checks  # noqa: F401 (échecs de connexion, alertes de check --deploy)
