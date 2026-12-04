"""Tâches d'IA exécutées par Celery.

- `transcribe_video` : file « transcription » (une seule à la fois, elle occupe le processeur) ;
- les autres : file « ai » (appels à OpenRouter, rapides).
"""
import logging

from celery import shared_task
from django.contrib.auth import get_user_model

from productions import workflow
from productions.models import Video, VideoEvent

from . import services, transcription

logger = logging.getLogger(__name__)


def _user(user_id):
    return get_user_model().objects.filter(pk=user_id).first() if user_id else None


@shared_task
def transcribe_video(video_id):
    video = Video.objects.get(pk=video_id)
    if not video.master_audio:
        raise ValueError(f"La vidéo {video_id} n'a pas encore de piste maîtresse.")
    text, segments = transcription.transcribe(video.master_audio.path)
    Video.objects.filter(pk=video.pk).update(transcript=text, transcript_segments=segments)
    logger.info("Vidéo %s transcrite (%s segments).", video_id, len(segments))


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
