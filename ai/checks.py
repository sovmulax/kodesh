from django.conf import settings
from django.core.checks import Warning, register


@register()
def simulation_hors_developpement(app_configs, **kwargs):
    if settings.OPENROUTER_SIMULATION and not settings.DEBUG:
        return [
            Warning(
                "L'IA est simulée (OPENROUTER_SIMULATION=1) : thèmes, titres et descriptions ne viennent pas d'un "
                "vrai modèle.",
                hint="Mettez OPENROUTER_SIMULATION=0 et renseignez OPENROUTER_API_KEY en production.",
                id="ai.W001",
            )
        ]
    return []
