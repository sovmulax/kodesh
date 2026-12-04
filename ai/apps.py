from django.apps import AppConfig


class AiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ai"
    verbose_name = "Intelligence artificielle"

    def ready(self):
        from . import checks  # noqa: F401  (enregistre les contrôles)
