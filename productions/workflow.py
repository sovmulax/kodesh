"""Circuit d'une vidéo, de l'analyse à la publication.

    en analyse → à valider → en rendu → à approuver → approuvée → publiée
                    ↑                        │
                    └──── renvoyée ←─────────┘

Toutes les transitions passent par ici : elles vérifient le statut de départ et
les droits de l'utilisateur, puis inscrivent l'action dans l'historique.
"""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import Gap, Video, VideoEvent

Status = Video.Status
Action = VideoEvent.Action

APPROVE_PERMISSION = "productions.approve_video"
EDIT_PERMISSION = "productions.change_video"


class WorkflowError(Exception):
    """Transition impossible dans l'état actuel de la vidéo."""


def _lock(video):
    return Video.objects.select_for_update().get(pk=video.pk)


def _require_status(video, *allowed):
    if video.status not in allowed:
        labels = ", ".join(str(Status(s).label) for s in allowed)
        raise WorkflowError(f"Action impossible : la vidéo est « {video.get_status_display()} » (attendu : {labels}).")


def _require_perm(user, perm):
    if user is not None and not user.has_perm(perm):
        raise PermissionDenied("Vous n'avez pas le droit de faire cette action.")


RENDER_WAITING = "En attente du serveur de rendu"


def _transition(video, new_status, *, user, action, comment="", task="", **fields):
    video.status = new_status
    for name, value in fields.items():
        setattr(video, name, value)
    video.save(update_fields=["status", "updated_at", *fields])
    VideoEvent.objects.create(video=video, user=user, action=action, comment=comment, task=task)
    return video


def log(video, action, *, user=None, comment="", task=""):
    return VideoEvent.objects.create(video=video, user=user, action=action, comment=comment, task=task)


@transaction.atomic
def analysis_finished(video):
    video = _lock(video)
    _require_status(video, Status.ANALYZING)
    return _transition(video, Status.TO_VALIDATE, user=None, action=Action.CREATED)


@transaction.atomic
def decide_gap(gap, decision, *, user):
    _require_perm(user, EDIT_PERMISSION)
    video = _lock(gap.video)
    _require_status(video, Status.TO_VALIDATE, Status.SENT_BACK)
    if decision not in (Gap.Decision.FILL, Gap.Decision.CUT):
        raise WorkflowError("Décision inconnue.")
    if decision == Gap.Decision.FILL and gap.covered_by_id is None:
        raise WorkflowError("Aucun autre téléphone ne couvre ce passage : il ne peut pas être comblé.")
    gap.decision = decision
    gap.decided_by = user
    gap.decided_at = timezone.now()
    gap.save(update_fields=["decision", "decided_by", "decided_at"])
    log(
        video,
        Action.GAP_DECIDED,
        user=user,
        comment=f"{Gap.Decision(decision).label} : {_format_time(gap.start)} → {_format_time(gap.end)}",
    )
    return gap


def can_start_render(video):
    return video.status in (Status.TO_VALIDATE, Status.SENT_BACK) and not video.pending_gaps().exists()


@transaction.atomic
def start_render(video, *, user):
    _require_perm(user, EDIT_PERMISSION)
    video = _lock(video)
    _require_status(video, Status.TO_VALIDATE, Status.SENT_BACK)
    pending = video.pending_gaps().count()
    if pending:
        raise WorkflowError(f"Il reste {pending} trou(s) à décider avant le rendu.")
    now = timezone.now()
    return _transition(video, Status.RENDERING, user=user, action=Action.RENDER_STARTED,
                       task=VideoEvent.Task.RENDER, render_progress=0.0, render_step=RENDER_WAITING,
                       render_started_at=now, render_updated_at=now, error_message="")


@transaction.atomic
def render_finished(video, comment=""):
    video = _lock(video)
    _require_status(video, Status.RENDERING)
    return _transition(video, Status.TO_APPROVE, user=None, action=Action.RENDER_FINISHED, comment=comment,
                       task=VideoEvent.Task.RENDER, error_message="")


@transaction.atomic
def render_failed(video, message):
    """Le rendu a échoué : la vidéo revient « à valider », pour corriger puis relancer."""
    video = _lock(video)
    _require_status(video, Status.RENDERING)
    return _transition(
        video, Status.TO_VALIDATE, user=None, action=Action.RENDER_FAILED, comment=message,
        task=VideoEvent.Task.RENDER, error_message=message,
    )


@transaction.atomic
def resubmit(video, *, user):
    """Après un renvoi, si seules les métadonnées ont changé, pas besoin de refaire le rendu."""
    _require_perm(user, EDIT_PERMISSION)
    video = _lock(video)
    _require_status(video, Status.SENT_BACK)
    if not video.output:
        raise WorkflowError("La vidéo n'a pas encore été rendue.")
    return _transition(video, Status.TO_APPROVE, user=user, action=Action.SUBMITTED)


@transaction.atomic
def approve(video, *, user):
    _require_perm(user, APPROVE_PERMISSION)
    video = _lock(video)
    _require_status(video, Status.TO_APPROVE)
    if not video.title.strip():
        raise WorkflowError("Impossible d'approuver une vidéo sans titre.")
    return _transition(
        video, Status.APPROVED, user=user, action=Action.APPROVED, approved_by=user, approved_at=timezone.now()
    )


@transaction.atomic
def send_back(video, *, user, comment):
    _require_perm(user, APPROVE_PERMISSION)
    if not comment or not comment.strip():
        raise WorkflowError("Indiquez ce qu'il faut corriger.")
    video = _lock(video)
    _require_status(video, Status.TO_APPROVE)
    return _transition(video, Status.SENT_BACK, user=user, action=Action.SENT_BACK, comment=comment.strip())


@transaction.atomic
def mark_published(video, *, user, youtube_url=""):
    _require_perm(user, EDIT_PERMISSION)
    video = _lock(video)
    _require_status(video, Status.APPROVED)
    return _transition(video, Status.PUBLISHED, user=user, action=Action.PUBLISHED, youtube_url=youtube_url)


def _format_time(seconds):
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
