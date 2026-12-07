"""Page « Espace disque » : ce que Kodesh occupe sur le serveur, et de quoi libérer de la place."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import storage
from .models import StorageCleanup, Video

PERMISSION = "productions.manage_storage"


def _days(value):
    try:
        days = int(value)
    except (TypeError, ValueError):
        return storage.DEFAULT_OLD_RENDER_DAYS
    return days if days in dict(storage.OLD_RENDER_CHOICES) else storage.DEFAULT_OLD_RENDER_DAYS


def _days_label(days):
    return dict(storage.OLD_RENDER_CHOICES)[days]


@login_required
@permission_required(PERMISSION, raise_exception=True)
def storage_overview(request):
    if request.method == "POST":
        return _free(request)
    days = _days(request.GET.get("jours"))
    rows, media_total = storage.usage()
    videos, videos_count = storage.video_rows()
    context = {
        "disk": storage.disk(),
        "folders": rows,
        "media_total": media_total,
        "working": storage.working_files(),
        "old_renders": storage.old_renders(days),
        "orphans": storage.orphans(),
        "days": days,
        "days_label": _days_label(days),
        "day_choices": storage.OLD_RENDER_CHOICES,
        "videos": videos,
        "videos_count": videos_count,
        "cleanups": StorageCleanup.objects.select_related("user")[:10],
    }
    return render(request, "productions/storage.html", context)


def _free(request):
    action = request.POST.get("action")
    days = _days(request.POST.get("jours"))
    back = reverse("productions:storage")
    if action == "old_renders":
        back += f"?jours={days}"
    if request.POST.get("confirme") != "1":
        messages.error(request, "Cochez la case de confirmation : la suppression est définitive.")
        return redirect(back)
    try:
        if action == "working":
            selection, kind, detail = storage.working_files(), StorageCleanup.Kind.WORKING, ""
        elif action == "old_renders":
            selection, kind = storage.old_renders(days), StorageCleanup.Kind.OLD_RENDERS
            detail = f"publiées depuis plus de {_days_label(days)}"
        elif action == "orphans":
            selection, kind, detail = storage.orphans(), StorageCleanup.Kind.ORPHANS, ""
        elif action == "video":
            video = get_object_or_404(Video, pk=request.POST.get("video"))
            selection = storage.video_files(video, request.POST.getlist("parts"))
            kind, detail = StorageCleanup.Kind.VIDEO, (video.title or f"vidéo n° {video.pk}")
        else:
            messages.error(request, "Action inconnue.")
            return redirect(back)
        if not selection:
            messages.info(request, "Il n'y avait plus rien à supprimer.")
            return redirect(back)
        cleanup = storage.free(selection, user=request.user, kind=kind, detail=detail)
    except storage.StorageError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    messages.success(request, f"{cleanup.files} fichier{'s' if cleanup.files > 1 else ''} supprimé"
                              f"{'s' if cleanup.files > 1 else ''} : {storage.human_size(cleanup.bytes)} libérés.")
    return redirect(back)
