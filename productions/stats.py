"""Statistiques : la production des vidéos et la consommation de l'IA, sur une période choisie.

Le coût de l'IA est celui qu'OpenRouter renvoie avec chaque requête (`ai.AIUsage.cost`), en crédits
OpenRouter, c'est-à-dire en dollars. Les requêtes de l'IA simulée (modèle « simulation/… ») sont comptées
à part : elles ne coûtent rien et fausseraient les moyennes.
"""
import calendar
import datetime
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

from django.conf import settings
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from ai.models import AITask, AIUsage

from .models import Batch, Short, SourceFile, Video, VideoEvent

PERIODS = [
    ("mois", "Ce mois-ci"),
    ("3mois", "3 derniers mois"),
    ("12mois", "12 derniers mois"),
    ("tout", "Depuis le début"),
]
DEFAULT_PERIOD = "12mois"
MAX_MONTHS = 36
MIN_MONTHS = 6
SIMULATED = "simulation/"

# Ordre fixe des séries (couleurs --k-series-1 à 4) : une tâche garde sa couleur d'un graphique à l'autre.
TASK_ORDER = [AITask.Key.TRANSCRIPTION, AITask.Key.METADATA, AITask.Key.SHORTS, AITask.Key.GROUPING]
TASK_SHORT_LABELS = {
    AITask.Key.TRANSCRIPTION: "Transcription",
    AITask.Key.METADATA: "Fiche YouTube",
    AITask.Key.SHORTS: "Shorts",
    AITask.Key.GROUPING: "Regroupement",
}


def _month_start(moment):
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _add_months(moment, months):
    month = moment.month - 1 + months
    return moment.replace(year=moment.year + month // 12, month=month % 12 + 1)


@dataclass
class Period:
    key: str
    label: str
    start: datetime.datetime | None  # None : depuis le début
    months: list  # débuts de mois affichés sur les graphiques, du plus ancien au plus récent


def period(key, now=None):
    now = timezone.localtime(now or timezone.now())
    key = key if key in dict(PERIODS) else DEFAULT_PERIOD
    this_month = _month_start(now)
    if key == "mois":
        start, count = this_month, MIN_MONTHS
    elif key == "3mois":
        start, count = now - datetime.timedelta(days=91), MIN_MONTHS
    elif key == "12mois":
        start, count = now - datetime.timedelta(days=365), 12
    else:
        start = None
        first = [moment for moment in (Video.objects.order_by("created_at").values_list("created_at", flat=True).first(),
                                       AIUsage.objects.order_by("created_at").values_list("created_at", flat=True).first())
                 if moment]
        oldest = _month_start(timezone.localtime(min(first))) if first else this_month
        count = (this_month.year - oldest.year) * 12 + this_month.month - oldest.month + 1
        count = min(max(count, MIN_MONTHS), MAX_MONTHS)
    months = [_add_months(this_month, -i) for i in range(count - 1, -1, -1)]
    return Period(key=key, label=dict(PERIODS)[key], start=start, months=months)


def _since(queryset, start, field="created_at"):
    return queryset.filter(**{f"{field}__gte": start}) if start else queryset


def _by_month(queryset, months, value=None, field="created_at"):
    """{début de mois: total} sur les mois affichés."""
    rows = (queryset.filter(**{f"{field}__gte": months[0]})
            .annotate(month=TruncMonth(field)).values("month")
            .annotate(total=value or Count("pk")).values_list("month", "total"))
    totals = {}
    for month, total in rows:
        month = _month_start(timezone.localtime(month) if timezone.is_aware(month) else month)
        totals[month.date()] = totals.get(month.date(), 0) + (total or 0)
    return [totals.get(month.date(), 0) for month in months]


def month_label(month):
    names = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    return f"{names[month.month - 1]} {month:%y}"


def _bars(months, series):
    """Barres d'un graphique : [{label, total, segments: [{key, label, value, share}]}], hauteur en % du maximum."""
    columns = []
    for index, month in enumerate(months):
        segments = [{"key": key, "label": label, "value": values[index]} for key, label, values in series]
        columns.append({"label": month_label(month), "month": month, "segments": segments,
                        "total": sum(s["value"] for s in segments)})
    peak = max((float(c["total"]) for c in columns), default=0) or 1
    for column in columns:
        column["height"] = round(float(column["total"]) / peak * 100, 1)
        for segment in column["segments"]:
            segment["height"] = round(float(segment["value"]) / peak * 100, 1)
    return {"columns": columns, "peak": peak, "series": [(key, label) for key, label, _values in series]}


# --- Production -------------------------------------------------------------------------

def production(p):
    start = p.start
    published_events = _since(VideoEvent.objects.filter(action=VideoEvent.Action.PUBLISHED), start)
    sources = _since(SourceFile.objects.all(), start)
    renders = _since(VideoEvent.objects.filter(action__in=[VideoEvent.Action.RENDER_FINISHED,
                                                           VideoEvent.Action.RENDER_FAILED]), start)
    finished = renders.filter(action=VideoEvent.Action.RENDER_FINISHED).count()
    failed = renders.filter(action=VideoEvent.Action.RENDER_FAILED).count()

    # Délai entre le dépôt et la publication, pour les vidéos publiées sur la période
    delays = [
        (published - created).total_seconds() / 86400
        for created, published in published_events.values_list("video__created_at", "created_at")
    ]
    deposited = sources.aggregate(seconds=Sum("duration_seconds"), files=Count("pk"))
    status_counts = dict(Video.objects.values_list("status").annotate(n=Count("pk")))
    pipeline = [
        {"status": status, "label": label, "count": status_counts.get(status, 0)}
        for status, label in Video.Status.choices
    ]
    pipeline_peak = max((row["count"] for row in pipeline), default=0) or 1
    for row in pipeline:
        row["width"] = round(row["count"] / pipeline_peak * 100, 1)

    return {
        "videos_created": _since(Video.objects.all(), start).count(),
        "videos_published": published_events.values("video").distinct().count(),
        "batches": _since(Batch.objects.all(), start).count(),
        "files": deposited["files"] or 0,
        "deposited_seconds": deposited["seconds"] or 0,
        "shorts_rendered": _since(Short.objects.filter(status=Short.Status.RENDERED), start).count(),
        "renders_finished": finished,
        "renders_failed": failed,
        "render_success": round(finished / (finished + failed) * 100) if finished + failed else None,
        "median_days": round(median(delays), 1) if delays else None,
        "pipeline": pipeline,
        "chart": _bars(p.months, [
            ("created", "Vidéos créées", _by_month(Video.objects.all(), p.months)),
            ("published", "Vidéos publiées",
             _by_month(VideoEvent.objects.filter(action=VideoEvent.Action.PUBLISHED), p.months)),
        ]),
    }


# --- IA ---------------------------------------------------------------------------------

def _money(value):
    return value if value is not None else Decimal(0)


def ai(p, now=None):
    now = timezone.localtime(now or timezone.now())
    usages = AIUsage.objects.exclude(model__startswith=SIMULATED)
    period_usages = _since(usages, p.start)
    totals = period_usages.aggregate(cost=Sum("cost"), requests=Count("pk"), prompt=Sum("prompt_tokens"),
                                     completion=Sum("completion_tokens"), audio=Sum("audio_seconds"),
                                     videos=Count("video", distinct=True))
    cost = _money(totals["cost"])

    by_task = {row["task_key"]: row for row in period_usages.values("task_key").annotate(
        cost=Sum("cost"), requests=Count("pk"), prompt=Sum("prompt_tokens"), completion=Sum("completion_tokens"),
        audio=Sum("audio_seconds"))}
    tasks = []
    for index, key in enumerate(TASK_ORDER, start=1):
        row = by_task.get(key, {})
        task_cost = _money(row.get("cost"))
        tasks.append({
            "key": key, "series": index, "label": AITask.Key(key).label, "short": TASK_SHORT_LABELS[key],
            "requests": row.get("requests", 0), "prompt": row.get("prompt") or 0,
            "completion": row.get("completion") or 0, "audio": row.get("audio") or 0,
            "cost": task_cost, "share": round(float(task_cost / cost) * 100) if cost else 0,
        })

    models = list(period_usages.values("model").annotate(cost=Sum("cost"), requests=Count("pk"),
                                                         last=Max("created_at")).order_by(F("cost").desc(nulls_last=True), "-requests"))
    for row in models:
        row["cost"] = _money(row["cost"])
        row["share"] = round(float(row["cost"] / cost) * 100) if cost else 0

    top_videos = list(period_usages.exclude(video=None).values("video", "video__title", "video__subject")
                      .annotate(cost=Sum("cost"), requests=Count("pk")).order_by(F("cost").desc(nulls_last=True))[:5])
    for row in top_videos:
        row["cost"] = _money(row["cost"])
        row["name"] = row["video__title"] or row["video__subject"] or f"Vidéo n° {row['video']}"

    # Mois en cours : dépense, projection sur le mois entier, budget éventuel
    month_start = _month_start(now)
    month_cost = _money(usages.filter(created_at__gte=month_start).aggregate(c=Sum("cost"))["c"])
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    elapsed = max((now - month_start).total_seconds() / 86400, 1)
    projection = month_cost / Decimal(str(elapsed)) * days_in_month if month_cost else Decimal(0)
    budget = Decimal(str(getattr(settings, "AI_MONTHLY_BUDGET", 0) or 0))

    events = _since(VideoEvent.objects.all(), p.start).aggregate(
        ok=Count("pk", filter=Q(action__in=[VideoEvent.Action.AI_GENERATED, VideoEvent.Action.TRANSCRIBED])),
        failed=Count("pk", filter=Q(action__in=[VideoEvent.Action.AI_FAILED,
                                                VideoEvent.Action.TRANSCRIPTION_FAILED])))

    series = [(t["key"], t["short"], _by_month(usages.filter(task_key=t["key"]), p.months, Sum("cost")))
              for t in tasks]
    return {
        "cost": cost,
        "requests": totals["requests"] or 0,
        "prompt_tokens": totals["prompt"] or 0,
        "completion_tokens": totals["completion"] or 0,
        "audio_seconds": totals["audio"] or 0,
        "videos": totals["videos"] or 0,
        "cost_per_video": cost / totals["videos"] if totals["videos"] else None,
        "tasks": tasks,
        "models": models,
        "top_videos": top_videos,
        "month_cost": month_cost,
        "projection": projection,
        "budget": budget,
        "budget_share": round(float(month_cost / budget) * 100) if budget else None,
        "projection_share": round(float(projection / budget) * 100) if budget else None,
        "failures": events["failed"],
        "successes": events["ok"],
        "simulated": _since(AIUsage.objects.filter(model__startswith=SIMULATED), p.start).count(),
        "chart": _bars(p.months, series),
    }
