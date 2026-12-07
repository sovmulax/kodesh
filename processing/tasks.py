"""Tâches d'analyse, exécutées par le worker Celery (file « analysis »)."""
import hashlib
import logging
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from productions import journal, workflow
from productions.models import Batch, Short, SourceFile, Video

from . import filename_hints
from .probe import ProbeError, probe
from .waveform import WaveformError, peaks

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
    source.has_video = info.has_video
    source.width = info.width
    source.height = info.height

    source.sha256 = sha256_of(source.file)
    source.waveform = waveform_of(source)
    source.analyzed_at = timezone.now()
    source.save()
    if source.has_video:
        filmstrip_of(source)


def filmstrip_of(source):
    """Bande de vignettes d'un rush pour l'écran de montage ; sans elle, la frise montre un aplat."""
    from . import filmstrip

    name = f"filmstrips/source-{source.pk}.jpg"
    target = Path(settings.MEDIA_ROOT) / name
    try:
        frames = filmstrip.make(source.file.path, source.duration_seconds, target)
    except filmstrip.FilmstripError as exc:
        logger.warning("Vignettes impossibles pour %s : %s", source, exc)
        return False
    SourceFile.objects.filter(pk=source.pk).update(filmstrip=name, filmstrip_frames=frames)
    source.filmstrip, source.filmstrip_frames = name, frames
    return True


@shared_task
def make_filmstrip(source_id):
    source = SourceFile.objects.filter(pk=source_id, has_video=True).first()
    if source and source.file and source.duration_seconds:
        filmstrip_of(source)


def waveform_of(source):
    """Forme d'onde du fichier ; vide si ffmpeg n'y arrive pas (elle n'est qu'une aide visuelle)."""
    try:
        return peaks(source.file.path)
    except WaveformError as exc:
        logger.warning("Forme d'onde impossible pour %s : %s", source, exc)
        return []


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
        journal.note(batch, f"L'analyse s'est arrêtée : {exc}", journal.Level.ERROR)
        raise


def _describe(source):
    parts = [journal.format_seconds(source.duration_seconds)]
    if source.has_video:
        parts.append(f"rush vidéo {source.width or '?'}×{source.height or '?'}")
    if source.codec:
        parts.append(f"{source.codec}{f' {source.sample_rate} Hz' if source.sample_rate else ''}")
    if source.name_recorded_at:
        parts.append(f"enregistré le {timezone.localtime(source.name_recorded_at):%d/%m/%Y à %H:%M}")
    elif source.name_received_on:
        parts.append(f"reçu par WhatsApp le {source.name_received_on:%d/%m/%Y}")
    elif source.tag_creation_time:
        parts.append(f"enregistré le {timezone.localtime(source.tag_creation_time):%d/%m/%Y à %H:%M}")
    return " · ".join(parts)


def _analyze(batch):
    sources = list(batch.sources.all())
    journal.note(batch, f"Lecture de {len(sources)} fichier(s) : durée, format, date, empreinte…")
    errors = []
    for source in sources:
        try:
            read_free_hints(source)
        except ProbeError as exc:
            errors.append(f"{source.original_name} : {exc}")
            journal.note(batch, f"{source.original_name} : illisible ({exc}).", journal.Level.ERROR)
        else:
            journal.note(batch, f"{source.original_name} : {_describe(source)}.")
    mark_duplicates(batch)
    for source in batch.sources.filter(duplicate_of__isnull=False).select_related("duplicate_of"):
        journal.note(batch, f"{source.original_name} : même contenu que {source.duplicate_of.original_name}, "
                            "il ne sera pas transcrit une seconde fois.", journal.Level.WARNING)

    if errors:
        Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ERROR, error_message="\n".join(errors))
        return

    # Les vidéos naissent après l'écoute, quand les fichiers sont regroupés par culte (ai.grouping).
    # TODO(étape 0) : alignement des deux téléphones, détection des trous et des passages
    # parole/musique, piste maîtresse.
    manual = batch.is_manual
    with transaction.atomic():
        if settings.TRANSCRIPTION_ENABLED and not manual:
            # Étape 2 : écouter, puis regrouper.
            from ai.tasks import queue_for, transcribe_batch

            Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.TRANSCRIBING)
            queue = queue_for(batch)
            transaction.on_commit(lambda: transcribe_batch.apply_async(args=[batch.pk], queue=queue))
        else:
            # Mode manuel : une seule vidéo, rien n'est écouté.
            # Sans transcription, le regroupement ne s'appuie que sur les dates.
            from ai.grouping import group_batch, group_together

            if manual:
                group_together(batch)
            else:
                group_batch(batch, use_ai=False)
            for video in batch.videos.filter(status=Video.Status.ANALYZING):
                workflow.analysis_finished(video)
            Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ANALYZED)
            if manual:
                journal.note(batch, "Analyse terminée. Mode manuel : rien n'a été transcrit, renseignez la fiche "
                                    "YouTube de la vidéo vous-même.", journal.Level.SUCCESS)
            else:
                journal.note(batch, "Analyse terminée (transcription désactivée).", journal.Level.SUCCESS)
    logger.info("Dépôt %s analysé (%s fichiers).", batch.pk, batch.sources.count())


@shared_task
def build_master_audio(video_id, user_id=None):
    """Assemble la piste maîtresse d'une vidéo (fichiers gardés, dans l'ordre choisi)."""
    import tempfile
    from pathlib import Path

    from django.contrib.auth import get_user_model
    from django.core.files import File

    from ai import listening
    from productions.models import VideoEvent

    from . import master

    video = Video.objects.select_related("template").get(pk=video_id)
    user = get_user_model().objects.filter(pk=user_id).first() if user_id else None
    sources = listening.kept_sources(video)
    template = video.template
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / f"piste-maitresse-{video.pk}.flac"
        try:
            result = master.build(sources, target, target_lufs=template.target_lufs,
                                  true_peak_db=template.true_peak_db)
        except master.MasterError as exc:
            logger.warning("Piste maîtresse impossible pour la vidéo %s : %s", video.pk, exc)
            workflow.log(video, VideoEvent.Action.MASTER_FAILED, user=user, comment=str(exc)[:500],
                         task=VideoEvent.Task.MASTER)
            return
        if video.master_audio:
            video.master_audio.delete(save=False)
        with target.open("rb") as fh:
            video.master_audio.save(target.name, File(fh), save=False)
    Video.objects.filter(pk=video.pk).update(master_audio=video.master_audio.name)
    measured = f", volume d'origine {result.measured_lufs:.1f} LUFS" if result.measured_lufs is not None else ""
    workflow.log(
        video, VideoEvent.Action.MASTER_BUILT, user=user, task=VideoEvent.Task.MASTER,
        comment=f"{len(sources)} fichier(s), {journal.format_seconds(result.duration_seconds)}"
                f"{measured}, ramené à {result.target_lufs:g} LUFS.",
    )


def _render_reporter(video, min_interval=2.0):
    """Écrit l'avancement du rendu sur la vidéo, au plus une fois toutes les `min_interval` secondes."""
    import time

    last = {"at": float("-inf"), "message": None}

    def report(fraction, message):
        now = time.monotonic()
        if message == last["message"] and now - last["at"] < min_interval:
            return
        last.update(at=now, message=message)
        Video.objects.filter(pk=video.pk, status=Video.Status.RENDERING).update(
            render_progress=round(fraction, 4), render_step=message[:200], render_updated_at=timezone.now())

    return report


@shared_task
def render_video(video_id):
    """Rend la vidéo (file « render ») ; elle passe ensuite « à approuver »."""
    import tempfile
    from pathlib import Path

    from ai import listening

    from . import render

    video = Video.objects.select_related(
        "template__logo", "template__intro", "template__outro", "template__intro_audio", "template__outro_audio",
        "speaker").get(pk=video_id)
    if video.status != Video.Status.RENDERING:
        logger.warning("Rendu de la vidéo %s ignoré : statut « %s ».", video.pk, video.status)
        return
    sources = listening.kept_sources(video)
    name = f"renders/video-{video.pk}-{timezone.now():%Y%m%d-%H%M%S}.mp4"
    target = Path(settings.MEDIA_ROOT) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part.mp4")
    try:
        with tempfile.TemporaryDirectory() as folder:
            result = render.render(video, sources, partial, workdir=folder, on_progress=_render_reporter(video))
        partial.replace(target)
    except Exception as exc:  # toute erreur ramène la vidéo « à valider », avec un bouton Relancer
        partial.unlink(missing_ok=True)
        if isinstance(exc, render.RenderError):
            message = str(exc)
            logger.warning("Rendu impossible pour la vidéo %s : %s", video.pk, message)
        else:
            message = f"Erreur inattendue pendant le rendu : {exc}"
            logger.exception("Échec du rendu de la vidéo %s", video.pk)
        workflow.render_failed(video, message[:1000])
        return
    old = video.output.name if video.output else ""
    Video.objects.filter(pk=video.pk).update(output=name)
    if old and old != name:
        video.output.storage.delete(old)
    notes = "".join(f" Attention : {note}." for note in result.notes)
    workflow.render_finished(video, comment=f"Vidéo de {journal.format_seconds(result.duration_seconds)}, "
                                            f"1080p, {result.picture}.{notes}")


@shared_task
def render_short(short_id):
    """Rend un Short retenu (file « render ») en MP4 vertical 1080×1920."""
    import tempfile
    from pathlib import Path

    from ai import listening

    from . import render, shorts

    short = Short.objects.select_related("video__template__logo", "video__template__background").get(pk=short_id)
    if short.status != Short.Status.RENDERING:
        logger.warning("Rendu du Short %s ignoré : statut « %s ».", short.pk, short.status)
        return
    name = f"shorts/short-{short.pk}-{timezone.now():%Y%m%d-%H%M%S}.mp4"
    target = Path(settings.MEDIA_ROOT) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part.mp4")
    try:
        with tempfile.TemporaryDirectory() as folder:
            seconds, notes = shorts.render_short(short, listening.kept_sources(short.video), partial, workdir=folder)
        partial.replace(target)
    except Exception as exc:  # le Short redevient « retenu », avec l'erreur affichée
        partial.unlink(missing_ok=True)
        if isinstance(exc, render.RenderError):
            message = str(exc)
            logger.warning("Rendu impossible pour le Short %s : %s", short.pk, message)
        else:
            message = f"Erreur inattendue pendant le rendu : {exc}"
            logger.exception("Échec du rendu du Short %s", short.pk)
        Short.objects.filter(pk=short.pk).update(status=Short.Status.ACCEPTED, error_message=message[:1000])
        return
    old = short.output.name if short.output else ""
    Short.objects.filter(pk=short.pk).update(output=name, status=Short.Status.RENDERED,
                                             error_message=" ".join(f"Attention : {n}." for n in notes))
    if old and old != name:
        short.output.storage.delete(old)
