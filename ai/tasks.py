"""Tâches d'IA exécutées par Celery.

- `transcribe_batch`, `transcribe_video` : file « transcription » (une seule à la fois,
  elle occupe le processeur) ;
- les autres : file « ai » (appels à OpenRouter, rapides).
"""
import logging

from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction

from productions import workflow
from productions.models import Batch, Video, VideoEvent

from . import listening, services, transcription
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


@shared_task
def transcribe_batch(batch_id):
    """Écoute un dépôt : transcription de chaque fichier, thème, puis la vidéo passe « à valider »."""
    batch = Batch.objects.get(pk=batch_id)
    video = batch.videos.first()
    sources = listening.sources_to_listen(batch)
    for source in sources:
        if source.transcribed_at is None:
            listening.transcribe_source(source)

    failures = [s for s in sources if s.transcription_error]
    hints = None
    if video is not None:
        try:
            hints = listening.assemble_video(video)
        except Exception as exc:
            logger.exception("Assemblage impossible pour la vidéo %s", video.pk)
            failures.append(exc)

    with transaction.atomic():
        Batch.objects.filter(pk=batch.pk).update(status=Batch.Status.ANALYZED)
        if video is None:
            return
        video.refresh_from_db()
        if failures:
            names = ", ".join(getattr(s, "original_name", "assemblage") for s in failures)
            workflow.log(video, VideoEvent.Action.TRANSCRIPTION_FAILED, comment=f"Fichiers non transcrits : {names}.")
        if hints is not None and video.transcript:
            workflow.log(video, VideoEvent.Action.TRANSCRIBED, comment=_summary(video, hints))
        if video.status == Video.Status.ANALYZING:
            workflow.analysis_finished(video)
        if video.transcript and settings.AI_AUTO_METADATA and services.is_ready(AITask.Key.METADATA):
            transaction.on_commit(lambda: generate_metadata.delay(video.pk))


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
    try:
        service(video, user=user)
    except Exception as exc:
        # L'équipe voit l'échec dans l'historique de la vidéo.
        logger.exception("Échec de la tâche d'IA sur la vidéo %s", video_id)
        workflow.log(video, VideoEvent.Action.AI_FAILED, user=user, comment=str(exc)[:500])


@shared_task
def generate_metadata(video_id, user_id=None):
    _run(services.generate_metadata, video_id, user_id)


@shared_task
def propose_shorts(video_id, user_id=None):
    _run(services.propose_shorts, video_id, user_id)
