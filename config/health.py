"""État de santé pour les healthchecks Docker (et autoheal, partagé avec les autres applis du VPS).

Vérifie vraiment PostgreSQL et Redis : un simple 200 sur une page ne prouverait rien.
"""
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def health(request):
    checks = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 — tout échec rend le service malade
        checks["database"] = f"erreur : {exc.__class__.__name__}"
    if settings.CELERY_TASK_ALWAYS_EAGER:
        checks["redis"] = "inutile (tâches exécutées sur place)"
    else:
        try:
            import redis

            redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2).ping()
            checks["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["redis"] = f"erreur : {exc.__class__.__name__}"
    healthy = all(value == "ok" or value.startswith("inutile") for value in checks.values())
    return JsonResponse({"status": "ok" if healthy else "erreur", **checks}, status=200 if healthy else 503)
