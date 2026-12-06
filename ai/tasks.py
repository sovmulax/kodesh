"""Tâches d'IA exécutées par Celery.

- `transcribe_batch`, `transcribe_video` : file « transcription » (une seule à la fois,
  elle occupe le processeur), sauf la transcription rapide par OpenRouter, envoyée
  dans la file « ai » : elle attend le réseau, pas le processeur ;
- les autres : file « ai » (appels à OpenRouter, rapides).
"""
import logging

from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction

from productions import journal, workflow
from productions.models import Batch, Video, VideoEvent

from . import grouping, listening, services, transcription
from .models import AITask

logger = logging.getLogger(__name__)


def _user(user_id):
    return get_user_model().objects.filter(pk=user_id).first() if user_id else None


@shared_task
def transcribe_video(video_id):
    video = Video.objects.get(pk=video_id)
    if not video.master_audio:
        raise ValueError(f"La vidéo {video_id} n'a pas encore de piste maîtresse.")
    text, segments = transcription.transcribe_file(video.master_audio.path)
    Video.objects.filter(pk=video.pk).update(transcript=text, transcript_segments=segments)
    logger.info("Vidéo %s transcrite (%s segments).", video_id, len(segments))


def queue_for(batch):
    """File Celery de la transcription d'un dépôt, selon le moteur choisi au dépôt."""
    return "ai" if batch.transcription_engine == Batch.TranscriptionEngine.OPENROUTER else "transcription"


def engine_label(batch):
    if batch.transcription_engine == Batch.TranscriptionEngine.OPENROUTER:
        task = AITask.objects.filter(key=AITask.Key.TRANSCRIPTION).first()
        model = task.effective_model if task else settings.OPENROUTER_TRANSCRIPTION_MODEL
        return (f"avec OpenRouter ({model}), par passages de {settings.OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS:.0f} s "
                f"au plus, {settings.OPENROUTER_TRANSCRIPTION_CONCURRENCY} à la fois")
    return f"sur le serveur (faster-whisper, modèle {settings.WHISPER_MODEL})"


def retry_transcription(batch):
    """Relance l'écoute d'un dépôt : seuls les fichiers en échec sont transcrits à nouveau."""
    batch.sources.exclude(transcription_error="").update(transcribed_at=None)
    Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.TRANSCRIBING)
    queue = queue_for(batch)
    transaction.on_commit(lambda: transcribe_batch.apply_async(args=[batch.pk], queue=queue))


@shared_task
def transcribe_batch(batch_id):
    """Écoute un dépôt : transcription de chaque fichier, regroupement en vidéos, thème de chacune,
    puis chaque vidéo passe « à valider »."""
    batch = Batch.objects.get(pk=batch_id)
    sources = listening.sources_to_listen(batch)
    todo = [s for s in sources if s.transcribed_at is None]
    audio = sum(s.duration_seconds or 0 for s in todo)
    journal.note(batch, f"Transcription de {len(todo)} fichier(s), {journal.format_seconds(audio)} d'audio, "
                        f"{engine_label(batch)}.")
    listening.announce(todo)
    usages = {}
    if batch.transcription_engine == Batch.TranscriptionEngine.OPENROUTER:
        usages = listening.transcribe_with_openrouter(todo)
    else:
        for source in todo:
            listening.transcribe_source(source)

    journal.note(batch, "Regroupement des fichiers en vidéos…")
    try:
        grouping.group_batch(batch)
    except Exception as exc:
        logger.exception("Regroupement impossible pour le dépôt %s", batch.pk)
        journal.note(batch, f"Regroupement des fichiers impossible : {exc}", journal.Level.ERROR)
    listening.attach_usages(usages)

    listened = {s.pk for s in todo}
    videos = [
        video for video in batch.videos.order_by("pk").prefetch_related("sources")
        if video.status == Video.Status.ANALYZING or any(s.pk in listened for s in video.sources.all())
    ]
    with transaction.atomic():
        Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ANALYZED)
        for video in videos:
            _finish_video(batch, video, single=len(videos) == 1)
        if not videos:
            journal.note(batch, "Analyse terminée, sans vidéo : rattachez les fichiers à une vidéo.",
                         journal.Level.WARNING)


def _finish_video(batch, video, *, single):
    """Transcription provisoire et thème d'une vidéo, puis elle passe « à valider »."""
    sources = listening.video_sources(video)
    failures = [s for s in sources if s.transcription_error and s.transcribed_at is None]
    partial = [s for s in sources if s.transcription_error and s.transcribed_at is not None]
    label = "Vidéo" if single else f"Vidéo n° {video.pk}"
    hints = None
    try:
        hints = listening.assemble_video(video)
    except Exception as exc:
        logger.exception("Assemblage impossible pour la vidéo %s", video.pk)
        journal.note(batch, f"{label} : assemblage de la transcription impossible : {exc}", journal.Level.ERROR)
        failures.append(exc)
    else:
        _journal_flags(batch, sources)

    video.refresh_from_db()
    if failures:
        names = ", ".join(getattr(s, "original_name", "assemblage") for s in failures)
        workflow.log(video, VideoEvent.Action.TRANSCRIPTION_FAILED, comment=f"Fichiers non transcrits : {names}.",
                     task=VideoEvent.Task.TRANSCRIPTION)
    if partial:
        names = ", ".join(s.original_name for s in partial)
        workflow.log(video, VideoEvent.Action.TRANSCRIPTION_FAILED, comment=f"Transcription incomplète : {names}.",
                     task=VideoEvent.Task.TRANSCRIPTION)
    if hints is not None and video.transcript:
        summary = _summary(video, hints)
        workflow.log(video, VideoEvent.Action.TRANSCRIBED, comment=summary, task=VideoEvent.Task.TRANSCRIPTION)
        speaker = f" · orateur : {video.speaker}" if video.speaker else ""
        journal.note(batch, f"{label} prête à relire. {summary.rstrip('.')}{speaker}.", journal.Level.SUCCESS)
    else:
        journal.note(batch, f"{label} : analyse terminée, sans transcription exploitable.", journal.Level.WARNING)
    if video.status == Video.Status.ANALYZING:
        workflow.analysis_finished(video)
    if video.transcript and settings.AI_AUTO_METADATA and services.is_ready(AITask.Key.METADATA):
        journal.progress(batch, f"ia:metadata:{video.pk}", "L'IA rédige le thème, le titre, la description et les tags…", 0)
        transaction.on_commit(lambda: generate_metadata.delay(video.pk))


def _journal_flags(batch, sources):
    for source in sources:
        source.refresh_from_db(fields=["theme_hints"])
        for key in ("ecarte", "hors_sujet"):
            if (source.theme_hints or {}).get(key):
                journal.note(batch, f"{source.original_name} : {source.theme_hints[key]}", journal.Level.WARNING)


def _summary(video, hints):
    parts = [f"Thème repéré : {video.theme}" if video.theme else "Thème non annoncé par l'orateur"]
    if video.bible_references:
        parts.append(f"références : {video.bible_references}")
    if hints.keywords:
        parts.append(f"mots-clés : {', '.join(hints.keywords[:5])}")
    return " · ".join(parts) + "."


def _run(service, video_id, user_id):
    video = Video.objects.get(pk=video_id)
    user = _user(user_id)
    kind = service.__name__.removeprefix("generate_").removeprefix("propose_")
    key = f"ia:{kind}:{video.pk}"
    pending = video.batch.log_entries.filter(key=key, progress__lt=1).exists()
    try:
        service(video, user=user)
    except Exception as exc:
        # L'équipe voit l'échec dans l'historique de la vidéo (et dans le journal du dépôt s'il l'attend).
        logger.exception("Échec de la tâche d'IA sur la vidéo %s", video_id)
        workflow.log(video, VideoEvent.Action.AI_FAILED, user=user, comment=str(exc)[:500], task=kind)
        if pending:
            journal.progress(video.batch_id, key, f"L'IA n'a pas pu répondre : {str(exc)[:300]}", 1,
                             level=journal.Level.ERROR)
        return
    if pending:
        video.refresh_from_db()
        journal.progress(video.batch_id, key, f"L'IA propose le titre « {video.title} ».", 1,
                         level=journal.Level.SUCCESS)


@shared_task
def generate_metadata(video_id, user_id=None):
    _run(services.generate_metadata, video_id, user_id)


@shared_task
def propose_shorts(video_id, user_id=None):
    _run(services.propose_shorts, video_id, user_id)
