"""Page « Statistiques » : production des vidéos et consommation de l'IA."""
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render

from . import stats


@login_required
@permission_required("ai.view_aiusage", raise_exception=True)
def statistics(request):
    period = stats.period(request.GET.get("periode"))
    context = {
        "period": period,
        "periods": stats.PERIODS,
        "production": stats.production(period),
        "ai": stats.ai(period),
    }
    return render(request, "productions/stats.html", context)
