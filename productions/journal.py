"""Journal d'un dépôt : ce que Kodesh fait, ligne par ligne, affiché en direct sur
l'écran d'attente pendant l'analyse, la transcription et la rédaction.

Les tâches l'écrivent hors transaction : chaque ligne est visible dès qu'elle est écrite.
Une ligne « à clé » est mise à jour sur place (avancement d'une étape), sans plus
d'une écriture par seconde.
"""
import datetime
import time

from django.db.models import Q
from django.utils import timezone

from .models import Batch, BatchLogEntry

Level = BatchLogEntry.Level
_MIN_INTERVAL = 1.0  # secondes entre deux mises à jour d'une même ligne
_last_write = {}
# Une étape sans nouvelles depuis ce délai est considérée comme abandonnée (tâche tuée).
STALE_AFTER = datetime.timedelta(minutes=15)


def _batch_id(batch):
    return batch if isinstance(batch, int) else batch.pk


def note(batch, message, level=Level.INFO):
    return BatchLogEntry.objects.create(batch_id=_batch_id(batch), message=message[:2000], level=level)


def progress(batch, key, message, fraction, *, weight=None, level=Level.INFO, min_interval=_MIN_INTERVAL):
    """Crée ou met à jour la ligne `key`. `fraction` va de 0 à 1 (1 : étape terminée).

    Une étape intermédiaire arrivée moins de `min_interval` secondes après la précédente
    n'est pas écrite : à réserver aux avancements fréquents, dont le suivant arrive vite.
    """
    batch_id = _batch_id(batch)
    fraction = max(0.0, min(1.0, float(fraction)))
    now = time.monotonic()
    if 0 < fraction < 1 and now - _last_write.get((batch_id, key), float("-inf")) < min_interval:
        return None
    _last_write[(batch_id, key)] = now
    defaults = {"message": message[:2000], "progress": fraction, "level": level}
    if weight is not None:
        defaults["weight"] = weight
    entry, _created = BatchLogEntry.objects.update_or_create(batch_id=batch_id, key=key, defaults=defaults)
    return entry


def is_working(batch):
    """Le dépôt est-il encore en cours (analyse, transcription, ou une étape inachevée) ?"""
    if batch.status in Batch.BUSY_STATUSES:
        return True
    recent = timezone.now() - STALE_AFTER
    return batch.log_entries.filter(progress__lt=1, updated_at__gte=recent).exists()


def overall_progress(batch, sources=None):
    """Avancement d'ensemble, de 0 à 1, pour la barre de l'écran d'attente."""
    if batch.status == Batch.Status.UPLOADED:
        return 0.02
    if batch.status == Batch.Status.ANALYZING:
        sources = list(sources if sources is not None else batch.sources.all())
        read = sum(1 for s in sources if s.analyzed_at)
        return 0.02 + 0.08 * (read / len(sources) if sources else 0)
    if batch.status == Batch.Status.TRANSCRIBING:
        steps = list(batch.log_entries.filter(key__startswith="transcription:"))
        total = sum(max(e.weight, 1) for e in steps)
        done = sum(max(e.weight, 1) * (e.progress or 0) for e in steps)
        return 0.1 + 0.85 * (done / total if total else 0)
    if batch.status == Batch.Status.ANALYZED and is_working(batch):
        return 0.97
    return 1.0


def current_step(batch):
    """La dernière étape en cours, à afficher sous la barre."""
    entry = (
        batch.log_entries.filter(Q(progress__lt=1) | Q(progress__isnull=True)).order_by("-updated_at", "-pk").first()
    )
    return entry.message if entry else ""


def format_seconds(seconds):
    seconds = int(round(seconds or 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"
