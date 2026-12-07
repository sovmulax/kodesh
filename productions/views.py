import datetime
import mimetypes
import re
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils._os import safe_join
from django.views.decorators.http import require_POST

from ai import grouping, listening
from ai import services as ai_services
from ai import tasks as ai_tasks
from ai.models import AITask
from library.preview import media_type, preview_context
from processing import render as rendering
from processing.tasks import analyze_batch, build_master_audio, make_filmstrip, render_short, render_video

from . import editing, journal, steps, storage, workflow
from .forms import BatchUploadForm, PublishForm, SendBackForm, VideoInfoForm, VideoTemplateForm, VideoTrimForm
from .models import Batch, Gap, Short, SourceFile, Video, VideoEvent

# Sections de l'accueil, dans l'ordre du parcours ; les sections vides ne sont pas affichées.
DASHBOARD_COLUMNS = [
    (Video.Status.SENT_BACK, "L'administrateur a demandé des corrections."),
    (Video.Status.TO_VALIDATE, "À préparer : fichiers, fiche YouTube, puis rendu."),
    (Video.Status.ANALYZING, ""),
    (Video.Status.RENDERING, ""),
    (Video.Status.TO_APPROVE, "En attente de relecture par un administrateur."),
    (Video.Status.APPROVED, "Prêtes à être mises en ligne dans YouTube Studio."),
    (Video.Status.ERROR, ""),
]


def _is_htmx(request):
    return request.headers.get("HX-Request") == "true"


@login_required
def dashboard(request):
    videos = list(Video.objects.select_related("template__background", "template__logo", "speaker")
                  .exclude(status=Video.Status.PUBLISHED))
    by_status = {}
    for video in videos:
        _decorate_card(video)
        by_status.setdefault(video.status, []).append(video)
    columns = [
        {"status": status, "label": Video.Status(status).label, "help": help_text, "videos": by_status.get(status, [])}
        for status, help_text in DASHBOARD_COLUMNS
        if by_status.get(status)
    ]
    tiles = [
        {"status": status, "label": label, "count": len(by_status.get(status, [])), "anchor": f"section-{status}"}
        for status, label in [(Video.Status.TO_VALIDATE, "À préparer"), (Video.Status.RENDERING, "En rendu"),
                              (Video.Status.TO_APPROVE, "À approuver"), (Video.Status.APPROVED, "À publier")]
    ]
    batches = [b for b in Batch.objects.exclude(status=Batch.Status.ANALYZED).select_related("template")[:10]]
    for batch in batches:
        batch.progress = journal.overall_progress(batch)
    context = {
        "columns": columns,
        "tiles": tiles,
        "batches": batches,
        "published": Video.objects.filter(status=Video.Status.PUBLISHED).order_by("-updated_at")[:10],
        "disk": storage.disk() if request.user.has_perm("productions.manage_storage") else None,
    }
    return render(request, "productions/dashboard.html", context)


def _decorate_card(video):
    """Ce qu'affiche la carte d'une vidéo : vignette, prochaine action, avancement du parcours."""
    template = video.template
    media = media_type(template.background)
    video.thumb_image = template.background.file.url if media == "image" else ""
    video.thumb_video = template.background.file.url if media == "video" else ""
    video.thumb_logo = template.logo.file.url if template.logo and template.logo.file else ""
    video.next_action, video.next_step = steps.next_action(video)
    video.journey = [i < steps.journey_progress(video) for i in range(len(steps.ORDER))]


@login_required
@permission_required("productions.add_batch", raise_exception=True)
def batch_create(request, mode=BatchUploadForm.AUDIO):
    fast = ai_services.is_ready(AITask.Key.TRANSCRIPTION)
    remembered = "transcription_engine" if mode == BatchUploadForm.AUDIO else f"transcription_engine_{mode}"
    initial = {"transcription_engine": request.session.get(remembered, Batch.TranscriptionEngine.LOCAL)}
    form = BatchUploadForm(request.POST or None, request.FILES or None, fast_transcription=fast, initial=initial,
                           mode=mode)
    if request.method == "POST" and form.is_valid():
        engine = form.chosen_engine
        with transaction.atomic():
            batch = Batch.objects.create(
                template=form.cleaned_data["template"], label=form.cleaned_data["label"], created_by=request.user,
                transcription_engine=engine,
            )
            files = form.cleaned_data["files"]
            for uploaded in files:
                SourceFile.objects.create(
                    batch=batch, file=uploaded, original_name=uploaded.name, size_bytes=uploaded.size
                )
            size = f"{sum(f.size for f in files) / 1_000_000:.1f}".replace(".", ",")
            who = request.user.get_full_name() or request.user.username
            journal.note(batch, f"{len(files)} fichier(s) reçu(s), {size} Mo, déposé(s) par {who}. "
                                f"Transcription : {batch.engine_phrase}.")
            transaction.on_commit(lambda: analyze_batch.delay(batch.pk))
        if "transcription_engine" in form.fields:
            request.session[remembered] = engine
        messages.success(request, f"{batch.sources.count()} fichier(s) déposé(s). L'analyse démarre.")
        return redirect("productions:batch_detail", pk=batch.pk)
    return render(request, "productions/batch_form.html", {"form": form, "mode": mode})


@login_required
def batch_detail(request, pk):
    batch = get_object_or_404(Batch.objects.select_related("template", "created_by"), pk=pk)
    sources = list(batch.sources.select_related("duplicate_of", "video"))
    working = journal.is_working(batch)
    videos = list(batch.videos.order_by("pk"))
    for video in videos:
        video.files = [s for s in sources if s.video_id == video.pk]
    context = {
        "batch": batch,
        "sources": sources,
        "videos": videos,
        "unclassified": [s for s in sources if s.video_id is None and s.duplicate_of_id is None],
        "can_move": not working and request.user.has_perm(workflow.EDIT_PERMISSION),
        "working": working,
        "log": batch.log_entries.all(),
        "progress": journal.overall_progress(batch, sources) if working else 1,
        "current_step": journal.current_step(batch) if working else "",
        "elapsed": journal.format_seconds((timezone.now() - batch.created_at).total_seconds()),
    }
    template = "productions/batch_detail.html#status" if _is_htmx(request) else "productions/batch_detail.html"
    return render(request, template, context)


@login_required
@require_POST
def source_move(request, pk):
    """L'équipe rattache un fichier à une autre vidéo du dépôt (ou à une nouvelle)."""
    source = get_object_or_404(SourceFile.objects.select_related("batch", "video"), pk=pk)
    if not request.user.has_perm(workflow.EDIT_PERMISSION):
        raise PermissionDenied
    choice = request.POST.get("video", "")
    if choice == grouping.NEW:
        target = grouping.NEW
    elif choice:
        target = get_object_or_404(Video, pk=choice, batch=source.batch)
    else:
        target = None
    try:
        old, new, old_deleted = grouping.move_source(source, target, user=request.user)
    except grouping.MoveError as exc:
        messages.error(request, str(exc))
        return redirect("productions:batch_detail", pk=source.batch_id)
    if new is not None and choice == grouping.NEW and new.transcript and settings.AI_AUTO_METADATA \
            and ai_services.is_ready(AITask.Key.METADATA):
        transaction.on_commit(lambda: ai_tasks.generate_metadata.delay(new.pk, request.user.pk))
    where = f"vers « {new} »" if new is not None else "dans les fichiers non classés"
    note = f" « {old} » n'avait plus de fichier : elle a été supprimée." if old_deleted else ""
    advice = " Relancez l'IA sur les vidéos concernées pour mettre à jour titre et description." if old or new else ""
    messages.success(request, f"« {source.original_name} » déplacé {where}.{note}{advice}")
    return redirect("productions:batch_detail", pk=source.batch_id)


@login_required
def video_preview(request, pk):
    """Le modèle de la vidéo, rempli avec ses vraies informations."""
    video = get_object_or_404(Video.objects.select_related("template", "speaker"), pk=pk)
    return render(request, "library/template_preview.html", preview_context(video.template, video))


def _video_context(request, video, **extra):
    user = request.user
    context = {
        "video": video,
        "form": VideoInfoForm(instance=video),
        "trim_form": VideoTrimForm(instance=video),
        "template_form": VideoTemplateForm(instance=video),
        "gaps": video.gaps.select_related("covered_by", "decided_by"),
        "shorts": video.shorts.all(),
        "events": video.events.select_related("user")[:30],
        "sources": video.sources.all(),
        "can_edit": video.is_editable and user.has_perm(workflow.EDIT_PERMISSION),
        "can_approve": video.status == Video.Status.TO_APPROVE and user.has_perm(workflow.APPROVE_PERMISSION),
        "can_resubmit": video.status == Video.Status.SENT_BACK and bool(video.output),
        "can_publish": video.status == Video.Status.APPROVED and user.has_perm(workflow.EDIT_PERMISSION),
        "pending_gaps": video.pending_gaps().count(),
        "send_back_form": SendBackForm(),
        "publish_form": PublishForm(),
        "ai_simulated": settings.OPENROUTER_SIMULATION,
        "retryable_events": _retryable_events(video),
        "order": _order_rows(video),
    }
    forced_step = extra.pop("step", None)
    kept = listening.kept_sources(video)
    context["render_kind"] = rendering.kind_of(kept)
    context["can_render"] = _can_render_shorts(user, video, context["render_kind"])
    shorts = list(context["shorts"])
    journey = steps.video_steps(video, kept=len(kept), pending_gaps=context["pending_gaps"],
                                is_rush=context["render_kind"] == rendering.RUSH, shorts=shorts,
                                active=forced_step or request.GET.get("etape"))
    index = next(i for i, step in enumerate(journey) if step.active)
    context.update(
        shorts=shorts,
        shorts_to_render=sum(1 for short in shorts if short.status == Short.Status.ACCEPTED and not short.output),
        steps=journey,
        step=journey[index].key,
        previous_step=journey[index - 1] if index > 0 else None,
        next_step=journey[index + 1] if index + 1 < len(journey) else None,
        next_action=steps.next_action(video, journey),
        publish_track=_publish_track(video),
        send_back_comment=_send_back_comment(video),
        thumb_image=video.template.background.file.url if media_type(video.template.background) == "image" else "",
        montage=_montage_summary(video, kept),
        files_freed=storage.working_files_freed(video),
    )
    context.update(extra)
    return context


def _montage_summary(video, kept):
    """Résumé du montage pour l'étape « Rendu » : durée de la piste, durée gardée, passages retirés."""
    total = sum(source.duration_seconds or 0.0 for source in kept)
    cuts = editing.clean_cuts(video.cuts, total)
    kept_length = editing.kept_length(editing.kept_ranges(total, video.trim_start, video.trim_end, cuts))
    return {"total": total, "kept": kept_length, "cuts": len(cuts),
            "edited": bool(cuts or video.trim_start or video.trim_end)}


PUBLISH_TRACK = [
    (Video.Status.RENDERING, "Rendu"),
    (Video.Status.TO_APPROVE, "À approuver"),
    (Video.Status.APPROVED, "Approuvée"),
    (Video.Status.PUBLISHED, "Publiée"),
]


def _publish_track(video):
    statuses = [status for status, _label in PUBLISH_TRACK]
    reached = statuses.index(video.status) if video.status in statuses else (0 if video.output else -1)
    if video.status in (Video.Status.TO_VALIDATE, Video.Status.SENT_BACK) and video.output:
        reached = 1  # rendue, à (re)soumettre
    track = []
    for i, (status, label) in enumerate(PUBLISH_TRACK):
        current = i == reached and video.status != Video.Status.PUBLISHED
        state = "done" if i < reached or video.status == Video.Status.PUBLISHED else "current" if current else "todo"
        track.append({"label": label, "state": state})
    return track


def _send_back_comment(video):
    if video.status != Video.Status.SENT_BACK:
        return ""
    event = video.events.filter(action=VideoEvent.Action.SENT_BACK).order_by("-created_at", "-pk").first()
    return event.comment if event else ""


def _to_video(request, video_id, step=None):
    """Retour à la page de la vidéo, sur l'étape d'où venait le formulaire."""
    step = step or request.POST.get("etape") or request.GET.get("etape")
    url = reverse("productions:video_detail", args=[video_id])
    return redirect(f"{url}?etape={step}" if step in steps.LABELS else url)


@login_required
def video_detail(request, pk):
    video = get_object_or_404(Video.objects.select_related("template", "speaker", "batch"), pk=pk)
    return render(request, "productions/video_detail.html", _video_context(request, video))


@login_required
@require_POST
def video_update(request, pk):
    video = get_object_or_404(Video, pk=pk)
    if not request.user.has_perm(workflow.EDIT_PERMISSION):
        raise PermissionDenied
    if not video.is_editable:
        messages.error(request, "Cette vidéo n'est plus modifiable.")
        return _to_video(request, video.pk)
    part = request.POST.get("partie")
    if part == "modele":
        return _change_template(request, video)
    trim = part == "coupe"
    form = (VideoTrimForm if trim else VideoInfoForm)(request.POST, instance=video)
    if form.is_valid():
        form.save()
        if form.changed_data:
            workflow.log(video, VideoEvent.Action.EDITED, user=request.user, comment=", ".join(form.changed_data))
        messages.success(request, "Coupe enregistrée." if trim else "Informations enregistrées.")
        return _to_video(request, video.pk, steps.RENDER if trim else None)
    extra = {"trim_form": form, "step": steps.RENDER} if trim else {"form": form, "step": steps.SHEET}
    return render(request, "productions/video_detail.html", _video_context(request, video, **extra), status=400)


def _change_template(request, video):
    """Change le modèle de la vidéo, à l'étape du rendu ; il s'applique au prochain rendu."""
    if not video.can_change_template:
        messages.error(request, "Le modèle ne peut plus être changé : la vidéo n'attend pas de rendu.")
        return _to_video(request, video.pk, steps.RENDER)
    previous = video.template
    form = VideoTemplateForm(request.POST, instance=video)
    if not form.is_valid():
        return render(request, "productions/video_detail.html",
                      _video_context(request, video, template_form=form, step=steps.RENDER), status=400)
    if form.has_changed():
        form.save()
        workflow.log(video, VideoEvent.Action.EDITED, user=request.user,
                     comment=f"modèle : « {previous} » → « {video.template} »")
        messages.success(request, f"Modèle « {video.template} » appliqué."
                         + (" Relancez le rendu pour mettre la vidéo à jour." if video.output else ""))
    return _to_video(request, video.pk, steps.RENDER)


@login_required
@require_POST
def gap_decide(request, pk):
    gap = get_object_or_404(Gap.objects.select_related("video", "covered_by"), pk=pk)
    error = ""
    try:
        workflow.decide_gap(gap, request.POST.get("decision", ""), user=request.user)
    except workflow.WorkflowError as exc:
        error = str(exc)
    gap.refresh_from_db()
    context = {
        "gap": gap,
        "gap_error": error,
        "can_edit": gap.video.is_editable,
        "pending_gaps": gap.video.pending_gaps().count(),
        "oob": True,
    }
    if _is_htmx(request):
        # La carte du trou, plus le compteur du bloc « Actions » (échange hors cible).
        html = render_to_string("productions/video_detail.html#gap", context, request) + render_to_string(
            "productions/video_detail.html#pending", context, request
        )
        return HttpResponse(html)
    if error:
        messages.error(request, error)
    return _to_video(request, gap.video_id)


@login_required
@require_POST
def video_action(request, pk, action):
    video = get_object_or_404(Video, pk=pk)
    try:
        if action == "approve":
            workflow.approve(video, user=request.user)
            messages.success(request, "Vidéo approuvée : elle peut être téléchargée et mise en ligne.")
        elif action == "send_back":
            form = SendBackForm(request.POST)
            workflow.send_back(video, user=request.user, comment=form.data.get("comment", ""))
            messages.success(request, "Vidéo renvoyée avec votre commentaire.")
        elif action == "resubmit":
            workflow.resubmit(video, user=request.user)
            messages.success(request, "Vidéo renvoyée en approbation.")
        elif action == "render":
            return _start_render(request, video)
        elif action == "publish":
            form = PublishForm(request.POST)
            url = form.cleaned_data["youtube_url"] if form.is_valid() else ""
            workflow.mark_published(video, user=request.user, youtube_url=url)
            messages.success(request, "Vidéo marquée comme publiée.")
        else:
            raise Http404
    except workflow.WorkflowError as exc:
        messages.error(request, str(exc))
    return _to_video(request, video.pk)


@login_required
@require_POST
def video_ai(request, pk, kind):
    video = get_object_or_404(Video, pk=pk)
    if not request.user.has_perm(workflow.EDIT_PERMISSION):
        raise PermissionDenied
    if kind == VideoEvent.Task.TRANSCRIPTION:
        return _retry_transcription(request, video)
    if kind == VideoEvent.Task.MASTER:
        return _build_master(request, video)
    if kind == VideoEvent.Task.RENDER:
        return _start_render(request, video)
    task = {"metadata": ai_tasks.generate_metadata, "shorts": ai_tasks.propose_shorts}.get(kind)
    if task is None:
        raise Http404
    if not video.transcript.strip():
        messages.error(request, "La transcription n'est pas encore disponible.")
    elif not video.is_editable:
        messages.error(request, "Cette vidéo n'est plus modifiable.")
    else:
        user_id = request.user.pk
        transaction.on_commit(lambda: task.delay(video.pk, user_id))
        messages.info(request, "L'IA travaille. Rechargez la page dans une minute ; l'historique indiquera le résultat.")
    return _to_video(request, video.pk)


def _retry_transcription(request, video):
    batch = video.batch
    if not settings.TRANSCRIPTION_ENABLED:
        messages.error(request, "La transcription est désactivée sur ce serveur.")
    elif not video.is_editable:
        messages.error(request, "Cette vidéo n'est plus modifiable.")
    elif batch.status != Batch.Status.ANALYZED:
        messages.error(request, "Le dépôt est encore en cours d'analyse : attendez la fin avant de relancer.")
    else:
        ai_tasks.retry_transcription(batch)
        messages.info(request, "Transcription relancée pour les fichiers en échec. Suivez l'avancement dans le journal du dépôt.")
        return redirect("productions:batch_detail", pk=batch.pk)
    return _to_video(request, video.pk)


RENDER_REFUSALS = {
    rendering.EMPTY: "Aucun fichier n'est gardé dans la vidéo.",
    rendering.MIXED: "Cette vidéo mêle des rushes et des audios : décochez les audios (case « dans la vidéo ») "
                  "ou déplacez-les dans une autre vidéo, puis relancez.",
}


def _start_render(request, video):
    """Lance le rendu de la vidéo (rushes, ou audios sur le fond du modèle)."""
    if not request.user.has_perm(workflow.EDIT_PERMISSION):
        raise PermissionDenied
    if journal.is_working(video.batch):
        messages.error(request, "Le dépôt est encore en cours d'analyse : attendez la fin.")
        return _to_video(request, video.pk)
    kind = rendering.kind_of(listening.kept_sources(video))
    if kind in RENDER_REFUSALS:
        messages.error(request, RENDER_REFUSALS[kind])
        return _to_video(request, video.pk)
    try:
        workflow.start_render(video, user=request.user)
    except workflow.WorkflowError as exc:
        messages.error(request, str(exc))
        return _to_video(request, video.pk)
    transaction.on_commit(lambda: render_video.delay(video.pk))
    return redirect("productions:video_render", pk=video.pk)


# Sans nouvelles du rendu depuis ce délai, la page prévient que le worker semble arrêté.
RENDER_SILENCE = datetime.timedelta(minutes=3)


@login_required
def video_render(request, pk):
    """Page de suivi du rendu : avancement, étape, temps écoulé et restant ; puis le résultat."""
    video = get_object_or_404(Video.objects.select_related("template"), pk=pk)
    context = _render_context(video)
    if _is_htmx(request):
        return render(request, "productions/video_render.html#status", context)
    return render(request, "productions/video_render.html", context)


def _render_steps(current, active):
    """Les étapes du rendu, chacune « faite », « en cours » ou « à venir »."""
    labels = [message for _low, _high, message in rendering.STEPS.values()]
    index = labels.index(current) if current in labels else (-1 if active else len(labels))
    return [{"label": label, "state": "done" if i < index else "active" if i == index else "todo"}
            for i, label in enumerate(labels)]


def _render_context(video):
    now = timezone.now()
    rendering = video.status == Video.Status.RENDERING
    progress = video.render_progress or 0.0
    elapsed = (now - video.render_started_at).total_seconds() if video.render_started_at else None
    remaining = None
    if rendering and elapsed and progress >= 0.12:  # avant, l'estimation n'a pas de sens
        remaining = elapsed * (1 - progress) / progress
    silent = bool(rendering and video.render_updated_at and now - video.render_updated_at > RENDER_SILENCE)
    last_event = video.events.filter(task=VideoEvent.Task.RENDER).order_by("-created_at", "-pk").first()
    return {
        "video": video,
        "rendering": rendering,
        "percent": int(progress * 100),
        "step": video.render_step,
        "elapsed": journal.format_seconds(elapsed) if elapsed is not None else "",
        "remaining": journal.format_seconds(remaining) if remaining is not None else "",
        "waiting": rendering and video.render_step == workflow.RENDER_WAITING,
        "steps": _render_steps(video.render_step, rendering),
        "silent": silent,
        "finished": video.status != Video.Status.RENDERING and last_event is not None
                    and last_event.action == VideoEvent.Action.RENDER_FINISHED,
        "last_event": last_event,
    }


def _build_master(request, video):
    if not video.is_editable:
        messages.error(request, "Cette vidéo n'est plus modifiable.")
    elif journal.is_working(video.batch):
        messages.error(request, "Le dépôt est encore en cours d'analyse : attendez la fin.")
    elif not listening.kept_sources(video):
        messages.error(request, "Aucun fichier n'est gardé dans la vidéo.")
    else:
        user_id = request.user.pk
        transaction.on_commit(lambda: build_master_audio.delay(video.pk, user_id))
        messages.info(request, "Construction de la piste maîtresse lancée. Rechargez la page dans quelques minutes : "
                               "l'historique indiquera le résultat.")
    return _to_video(request, video.pk)


@login_required
@require_POST
def video_order(request, pk):
    """L'équipe enregistre l'ordre des fichiers (glisser-déposer) et ceux gardés dans la vidéo."""
    video = get_object_or_404(Video.objects.select_related("batch"), pk=pk)
    if not request.user.has_perm(workflow.EDIT_PERMISSION):
        raise PermissionDenied
    try:
        moved, removed = grouping.set_order(video, request.POST.getlist("order"), request.POST.getlist("included"),
                                            user=request.user)
    except (grouping.MoveError, ValueError) as exc:
        messages.error(request, str(exc))
    else:
        notes = []
        if moved:
            notes.append(f"{moved} Short(s) déplacé(s) avec leur fichier")
        if removed:
            notes.append(f"{removed} Short(s) supprimé(s) avec leur fichier")
        detail = f" ({', '.join(notes)})" if notes else ""
        messages.success(request, f"Ordre enregistré{detail}. Construisez la piste maîtresse pour l'écouter.")
    return _to_video(request, video.pk)


def _order_rows(video):
    """Les fichiers de la vidéo pour l'écran d'ordre, avec la largeur de leur forme d'onde."""
    listening.ensure_timeline(video)
    sources = listening.in_video_order(listening.video_sources(video))
    longest = max((s.duration_seconds or 0 for s in sources), default=0) or 1
    return [
        {
            "source": source,
            "kept": source.timeline_offset is not None,
            "width": max(8, round(100 * (source.duration_seconds or 0) / longest)),
        }
        for source in sources
    ]


def _retryable_events(video):
    """Pour chaque tâche automatique, son dernier événement s'il s'agit d'un échec."""
    failures = {VideoEvent.Action.AI_FAILED, VideoEvent.Action.TRANSCRIPTION_FAILED,
                VideoEvent.Action.MASTER_FAILED, VideoEvent.Action.RENDER_FAILED}
    latest = {}
    for event in video.events.exclude(task="").only("pk", "task", "action"):  # du plus récent au plus ancien
        latest.setdefault(event.task, event)
    return {event.pk for event in latest.values() if event.action in failures}


@login_required
@require_POST
def short_update(request, pk):
    short = get_object_or_404(Short.objects.select_related("video"), pk=pk)
    if not request.user.has_perm("productions.change_short") or not short.video.is_editable:
        raise PermissionDenied
    status = request.POST.get("status")
    if short.status != Short.Status.RENDERING:
        if status in (Short.Status.ACCEPTED, Short.Status.REJECTED, Short.Status.PROPOSED):
            # Un Short déjà rendu et de nouveau retenu garde sa vidéo : « Refaire » la remplacera.
            keep_rendered = status == Short.Status.ACCEPTED and short.status == Short.Status.RENDERED
            short.status = Short.Status.RENDERED if keep_rendered and short.output else status
        if "subtitle_text" in request.POST:
            short.subtitle_text = request.POST["subtitle_text"].strip()
        short.save(update_fields=["status", "subtitle_text"])
    return _short_response(request, short)


def _can_render_shorts(user, video, kind=None):
    """Les Shorts retenus se rendent tant que la vidéo n'est pas en analyse, même approuvée."""
    if not user.has_perm(workflow.EDIT_PERMISSION) or video.status == Video.Status.ANALYZING:
        return False
    if kind is None:
        kind = rendering.kind_of(listening.kept_sources(video))
    return kind in (rendering.RUSH, rendering.AUDIO)


def _short_response(request, short):
    context = {
        "short": short,
        "can_edit": short.video.is_editable and request.user.has_perm("productions.change_short"),
        "can_render": _can_render_shorts(request.user, short.video),
    }
    if _is_htmx(request):
        return render(request, "productions/video_detail.html#short", context)
    return _to_video(request, short.video_id, steps.SHORTS)


@login_required
def short_state(request, pk):
    """L'état d'un Short (interrogé pendant son rendu)."""
    return _short_response(request, get_object_or_404(Short.objects.select_related("video__template"), pk=pk))


RENDERABLE_SHORTS = (Short.Status.ACCEPTED, Short.Status.RENDERED)


def _queue_short_renders(shorts):
    pks = [short.pk for short in shorts]
    Short.objects.filter(pk__in=pks).update(status=Short.Status.RENDERING, error_message="")
    for pk in pks:
        transaction.on_commit(lambda pk=pk: render_short.delay(pk))
    return len(pks)


@login_required
@require_POST
def short_render(request, pk):
    short = get_object_or_404(Short.objects.select_related("video__template"), pk=pk)
    if not _can_render_shorts(request.user, short.video):
        raise PermissionDenied
    if short.status in RENDERABLE_SHORTS:
        _queue_short_renders([short])
        short.refresh_from_db()
    return _short_response(request, short)


@login_required
@require_POST
def shorts_render_all(request, pk):
    """Rend d'un coup les Shorts retenus qui n'ont pas encore leur vidéo."""
    video = get_object_or_404(Video, pk=pk)
    if not _can_render_shorts(request.user, video):
        raise PermissionDenied
    count = _queue_short_renders(video.shorts.filter(status=Short.Status.ACCEPTED))
    if count:
        messages.success(request, f"{count} Short{'s' if count > 1 else ''} en cours de création. "
                                  "Chacun prend environ une minute.")
    else:
        messages.info(request, "Aucun Short retenu à créer.")
    return _to_video(request, video.pk, steps.SHORTS)


@login_required
def video_montage(request, pk):
    """Écran de montage : moniteur, frise des fichiers, début, fin et passages retirés à la souris."""
    video = get_object_or_404(Video.objects.select_related(
        "template__intro", "template__outro", "template__intro_audio", "template__outro_audio",
        "template__background", "template__logo", "speaker"), pk=pk)
    can_edit = video.is_editable and request.user.has_perm(workflow.EDIT_PERMISSION)
    kept = listening.kept_sources(video)
    if request.method == "POST":
        return _save_montage(request, video, kept, can_edit)
    # Fichiers supprimés pour libérer de la place (vidéo publiée) : plus rien à montrer.
    files_freed = storage.working_files_freed(video) or any(not s.file for s in kept)
    missing = [] if files_freed else [s.pk for s in kept if s.has_video and not s.filmstrip]
    for source_pk in missing:
        transaction.on_commit(lambda source_pk=source_pk: make_filmstrip.delay(source_pk))
    context = {
        "video": video,
        "can_edit": can_edit,
        "kind": rendering.kind_of(kept),
        "editor": None if files_freed else _montage_data(video, kept, can_edit),
        "files_freed": files_freed,
        "preparing_filmstrips": bool(missing),
    }
    return render(request, "productions/video_montage.html", context)


def _montage_data(video, kept, can_edit):
    template = video.template
    clips, offset = [], 0.0
    for source in kept:
        duration = source.duration_seconds or 0.0
        clips.append({
            "id": source.pk, "name": source.original_name, "url": source.file.url, "start": round(offset, 3),
            "duration": duration, "video": bool(source.has_video), "peaks": source.waveform or [],
            "filmstrip": source.filmstrip.url if source.filmstrip else "", "frames": source.filmstrip_frames,
        })
        offset += duration

    def bookend(asset, music):
        if not asset or not asset.file:
            return None
        try:
            info = rendering.clip_info(asset.file.path)
        except rendering.RenderError:
            return None
        return {"name": asset.name, "url": asset.file.url, "duration": info.duration,
                "music": {"name": music.name, "url": music.file.url} if music and music.file else None}

    background = media_type(template.background)
    return {
        "clips": clips,
        "total": round(offset, 3),
        "intro": bookend(template.intro, template.intro_audio),
        "outro": bookend(template.outro, template.outro_audio),
        "background": {"url": template.background.file.url, "type": background}
        if background in ("image", "video") else None,
        "waveform": template.visual_style == template.VisualStyle.WAVEFORM,
        "logo": {"url": template.logo.file.url, "position": template.logo_position}
        if template.logo and template.logo.file else None,
        "banner": {"name": video.speaker.name, "role": video.speaker.role} if video.speaker else None,
        "trim_start": video.trim_start or 0.0,
        "trim_end": video.trim_end,
        "cuts": editing.clean_cuts(video.cuts, offset),
        "can_edit": can_edit,
        "save_url": reverse("productions:video_montage", args=[video.pk]),
        "rendered": bool(video.output),
    }


def _save_montage(request, video, kept, can_edit):
    import json

    from django.http import JsonResponse

    if not can_edit:
        return JsonResponse({"error": "Cette vidéo n'est plus modifiable."}, status=403)
    try:
        data = json.loads(request.body or b"{}")
        if not isinstance(data, dict):
            raise ValueError("JSON inattendu")
        total = sum(s.duration_seconds or 0.0 for s in kept)
        trim_start, trim_end, cuts = editing.validate(total, data.get("trim_start"), data.get("trim_end"),
                                                      data.get("cuts"))
    except (ValueError, editing.EditError) as exc:
        return JsonResponse({"error": str(exc) if isinstance(exc, editing.EditError) else "Données illisibles."},
                            status=400)
    changed = (trim_start, trim_end, cuts) != (video.trim_start, video.trim_end, video.cuts)
    if changed:
        Video.objects.filter(pk=video.pk).update(trim_start=trim_start, trim_end=trim_end, cuts=cuts,
                                                 updated_at=timezone.now())
        length = editing.kept_length(editing.kept_ranges(total, trim_start, trim_end, cuts))
        workflow.log(video, VideoEvent.Action.EDITED, user=request.user,
                     comment=f"Montage : {len(cuts)} passage{'s' if len(cuts) > 1 else ''} retiré"
                             f"{'s' if len(cuts) > 1 else ''}, durée gardée {journal.format_seconds(length)}.")
    return JsonResponse({"trim_start": trim_start, "trim_end": trim_end, "cuts": cuts, "changed": changed})


MEDIA_PROXY_HEADER = "X-Kodesh-Proxy"  # posé par deploy/nginx.conf
RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")


@login_required
def protected_media(request, path):
    """Les fichiers déposés ne sont jamais publics : il faut être connecté pour les télécharger.

    Derrière nginx, Django ne fait que vérifier la connexion et nginx envoie le fichier
    (X-Accel-Redirect). Sans nginx (runserver), Django l'envoie lui-même, par plages :
    les lecteurs audio et vidéo en ont besoin pour avancer dans le fichier, et Safari
    refuse de lire sans elles.
    """
    try:
        full_path = Path(safe_join(settings.MEDIA_ROOT, path))
    except SuspiciousFileOperation as exc:  # chemin hors de MEDIA_ROOT
        raise Http404 from exc
    if not full_path.is_file():
        raise Http404
    content_type = mimetypes.guess_type(full_path.name)[0] or "application/octet-stream"
    if settings.MEDIA_USE_X_ACCEL and request.headers.get(MEDIA_PROXY_HEADER):
        response = HttpResponse()
        response["Content-Type"] = content_type
        response["X-Accel-Redirect"] = settings.MEDIA_X_ACCEL_PREFIX + quote(path)
        return response
    return _file_response(request, full_path, content_type)


def _file_response(request, full_path, content_type):
    size = full_path.stat().st_size
    match = RANGE_PATTERN.match(request.headers.get("Range", "").strip())
    if not match or match.groups() == ("", ""):
        response = FileResponse(full_path.open("rb"), content_type=content_type)
        response["Accept-Ranges"] = "bytes"
        return response
    first, last = match.groups()
    if first:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    else:  # « bytes=-500 » : les 500 derniers octets
        start, end = max(size - int(last), 0), size - 1
    if start >= size or start > end:
        response = HttpResponse(status=416)
        response["Content-Range"] = f"bytes */{size}"
        return response
    handle = full_path.open("rb")
    handle.seek(start)
    response = StreamingHttpResponse(_read_range(handle, end - start + 1), status=206, content_type=content_type)
    response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Content-Length"] = str(end - start + 1)
    response["Accept-Ranges"] = "bytes"
    return response


def _read_range(handle, remaining, chunk=1024 * 1024):
    with handle:
        while remaining > 0:
            data = handle.read(min(chunk, remaining))
            if not data:
                return
            remaining -= len(data)
            yield data
