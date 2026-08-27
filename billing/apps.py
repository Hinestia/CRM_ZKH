from django.apps import AppConfig


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "billing"
    verbose_name = "Начисления и платежи"

    def ready(self):
        from . import signals  # noqa: F401
