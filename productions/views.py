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
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils._os import safe_join
from django.views.decorators.http import require_POST

from ai import grouping, listening
from ai import services as ai_services
from ai import tasks as ai_tasks
from ai.models import AITask
from library.preview import preview_context
from processing import render as rendering
from processing.tasks import analyze_batch, build_master_audio, render_video

from . import journal, workflow
from .forms import BatchUploadForm, PublishForm, SendBackForm, VideoInfoForm
from .models import Batch, Gap, Short, SourceFile, Video, VideoEvent

DASHBOARD_COLUMNS = [
    (Video.Status.TO_VALIDATE, "Les trous et l'ordre sont à vérifier."),
    (Video.Status.SENT_BACK, "L'administrateur a demandé des corrections."),
    (Video.Status.TO_APPROVE, "En attente de relecture par un administrateur."),
    (Video.Status.APPROVED, "Prêtes à être mises en ligne dans YouTube Studio."),
    (Video.Status.ANALYZING, ""),
    (Video.Status.RENDERING, ""),
    (Video.Status.ERROR, ""),
]


def _is_htmx(request):
    return request.headers.get("HX-Request") == "true"


@login_required
def dashboard(request):
    videos = Video.objects.select_related("template", "speaker").exclude(status=Video.Status.PUBLISHED)
    by_status = {}
    for video in videos:
        by_status.setdefault(video.status, []).append(video)
    columns = [
        {"status": status, "label": Video.Status(status).label, "help": help_text, "videos": by_status.get(status, [])}
        for status, help_text in DASHBOARD_COLUMNS
        if by_status.get(status) or help_text
    ]
    context = {
        "columns": columns,
        "batches": Batch.objects.exclude(status=Batch.Status.ANALYZED).select_related("template")[:10],
        "published": Video.objects.filter(status=Video.Status.PUBLISHED).order_by("-updated_at")[:10],
    }
    return render(request, "productions/dashboard.html", context)


@login_required
@permission_required("productions.add_batch", raise_exception=True)
def batch_create(request):
    fast = ai_services.is_ready(AITask.Key.TRANSCRIPTION)
    initial = {"transcription_engine": request.session.get("transcription_engine", Batch.TranscriptionEngine.LOCAL)}
    form = BatchUploadForm(request.POST or None, request.FILES or None, fast_transcription=fast, initial=initial)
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
        if fast:
            request.session["transcription_engine"] = engine
        messages.success(request, f"{batch.sources.count()} fichier(s) déposé(s). L'analyse démarre.")
        return redirect("productions:batch_detail", pk=batch.pk)
    return render(request, "productions/batch_form.html", {"form": form})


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
        "render_kind": rendering.kind_of(listening.kept_sources(video)),
    }
    context.update(extra)
    return context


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
        return redirect("productions:video_detail", pk=video.pk)
    form = VideoInfoForm(request.POST, instance=video)
    if form.is_valid():
        form.save()
        if form.changed_data:
            workflow.log(video, VideoEvent.Action.EDITED, user=request.user, comment=", ".join(form.changed_data))
        messages.success(request, "Informations enregistrées.")
        return redirect("productions:video_detail", pk=video.pk)
    return render(request, "productions/video_detail.html", _video_context(request, video, form=form), status=400)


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
    return redirect("productions:video_detail", pk=gap.video_id)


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
    return redirect("productions:video_detail", pk=video.pk)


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
    return redirect("productions:video_detail", pk=video.pk)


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
    return redirect("productions:video_detail", pk=video.pk)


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
        return redirect("productions:video_detail", pk=video.pk)
    kind = rendering.kind_of(listening.kept_sources(video))
    if kind in RENDER_REFUSALS:
        messages.error(request, RENDER_REFUSALS[kind])
        return redirect("productions:video_detail", pk=video.pk)
    try:
        workflow.start_render(video, user=request.user)
    except workflow.WorkflowError as exc:
        messages.error(request, str(exc))
        return redirect("productions:video_detail", pk=video.pk)
    transaction.on_commit(lambda: render_video.delay(video.pk))
    messages.info(request, "Rendu lancé. Il dure à peu près la durée de la vidéo, parfois plus. Une fois fini, "
                           "la vidéo passe « À approuver » ; en cas d'échec, l'historique l'indique.")
    return redirect("productions:video_detail", pk=video.pk)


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
    return redirect("productions:video_detail", pk=video.pk)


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
    return redirect("productions:video_detail", pk=video.pk)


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
    if status in (Short.Status.ACCEPTED, Short.Status.REJECTED, Short.Status.PROPOSED):
        short.status = status
    if "subtitle_text" in request.POST:
        short.subtitle_text = request.POST["subtitle_text"].strip()
    short.save(update_fields=["status", "subtitle_text"])
    context = {"short": short, "can_edit": True}
    if _is_htmx(request):
        return render(request, "productions/video_detail.html#short", context)
    return redirect("productions:video_detail", pk=short.video_id)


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
