"""Tâches d'analyse, exécutées par le worker Celery (file « analysis »)."""
import hashlib
import logging

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from productions import workflow
from productions.models import Batch, Video

from . import filename_hints
from .dating import guess_event_date
from .probe import ProbeError, probe

logger = logging.getLogger(__name__)


def sha256_of(field_file, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with field_file.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_free_hints(source):
    """Étape 1 : tout ce qu'on apprend sans écouter (nom, métadonnées, empreinte)."""
    hints = filename_hints.parse(source.original_name)
    source.name_pattern = hints.pattern
    source.name_sequence = hints.sequence
    source.name_received_on = hints.received_on
    source.name_recorded_at = (
        timezone.make_aware(hints.recorded_at) if hints.recorded_at is not None else None
    )

    info = probe(source.file.path)
    source.duration_seconds = info.duration_seconds
    source.codec = info.codec
    source.sample_rate = info.sample_rate
    source.channels = info.channels
    source.bit_rate = info.bit_rate
    source.tag_creation_time = info.creation_time

    source.sha256 = sha256_of(source.file)
    source.analyzed_at = timezone.now()
    source.save()


def mark_duplicates(batch):
    first_by_hash = {}
    for source in batch.sources.order_by("created_at", "pk"):
        if not source.sha256:
            continue
        original = first_by_hash.setdefault(source.sha256, source)
        if original.pk != source.pk and source.duplicate_of_id != original.pk:
            source.duplicate_of = original
            source.save(update_fields=["duplicate_of"])


@shared_task
def analyze_batch(batch_id):
    batch = Batch.objects.get(pk=batch_id)
    Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ANALYZING, error_message="")
    try:
        _analyze(batch)
    except Exception as exc:
        logger.exception("Échec de l'analyse du dépôt %s", batch.pk)
        Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ERROR, error_message=str(exc))
        raise


def _analyze(batch):
    errors = []
    for source in batch.sources.all():
        try:
            read_free_hints(source)
        except ProbeError as exc:
            errors.append(f"{source.original_name} : {exc}")
    mark_duplicates(batch)

    if errors:
        Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ERROR, error_message="\n".join(errors))
        return

    # TODO(étape 0) : regroupement par culte, alignement des deux téléphones,
    # détection des trous et des passages parole/musique, piste maîtresse.
    # En attendant, un dépôt = un culte = une vidéo, sans trou détecté.
    with transaction.atomic():
        video = batch.videos.first() or Video.objects.create(
            batch=batch, template=batch.template, created_by=batch.created_by
        )
        if video.event_date is None:
            video.event_date = guess_event_date(batch.sources.all())
            video.save(update_fields=["event_date", "updated_at"])
        if settings.TRANSCRIPTION_ENABLED:
            # Étape 2 : écouter. La vidéo reste « en analyse » jusqu'à la fin de la transcription.
            from ai.tasks import transcribe_batch

            Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.TRANSCRIBING)
            transaction.on_commit(lambda: transcribe_batch.delay(batch.pk))
        else:
            if video.status == Video.Status.ANALYZING:
                workflow.analysis_finished(video)
            Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ANALYZED)
    logger.info("Dépôt %s analysé (%s fichiers).", batch.pk, batch.sources.count())
