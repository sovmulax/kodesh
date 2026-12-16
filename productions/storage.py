"""Espace disque : ce que Kodesh range sur le serveur, et ce qu'on peut supprimer sans gêner le travail.

Tout est sous MEDIA_ROOT :
- dossiers de travail : sources/ (fichiers déposés), filmstrips/ (vignettes des rushes),
  masters/ (pistes maîtresses), renders/ (vidéos rendues), shorts/ (Shorts rendus) ;
- bibliothèque : assets/ et speakers/, jamais supprimés ici.

Façons de libérer de la place, toutes définitives :
1. le travail des vidéos publiées : fichiers déposés, vignettes et piste maîtresse
   (la vidéo rendue et les Shorts restent téléchargeables) ;
2. les vidéos rendues anciennes : MP4 et Shorts des vidéos publiées depuis plus de N jours
   (elles sont sur YouTube) ;
3. les fichiers orphelins : fichiers des dossiers de travail que plus rien ne référence
   (rendu interrompu, ancien rendu resté là…), s'ils ont plus d'un jour ;
4. vidéo par vidéo, au choix.
Une vidéo qui n'est pas encore publiée garde toujours ses fichiers : elle en a encore besoin.

La base est mise à jour d'abord, les fichiers effacés ensuite (après validation) : un effacement
raté laisse au pire un orphelin, que le nettoyage 3 reprendra, jamais un lien cassé.
"""
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Max, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Batch, Short, SourceFile, StorageCleanup, Video, VideoEvent

logger = logging.getLogger(__name__)

FOLDERS = [
    ("sources", "Fichiers déposés", "Audios et rushes envoyés par l'équipe."),
    ("filmstrips", "Vignettes des rushes", "Images de la frise de montage."),
    ("masters", "Pistes maîtresses", "Son assemblé de chaque vidéo."),
    ("renders", "Vidéos rendues", "MP4 1080p prêts pour YouTube."),
    ("shorts", "Shorts", "Extraits verticaux rendus."),
    ("assets", "Bibliothèque", "Intros, outros, fonds, logos et musiques des modèles."),
    ("speakers", "Photos des orateurs", "Utilisées par les modèles."),
    ("telegram", "Reçus de Telegram", "Audios du canal en attente de leur dépôt."),
]
WORK_FOLDERS = ("sources", "filmstrips", "masters", "renders", "shorts")
ORPHAN_MIN_AGE = timedelta(days=1)  # un fichier plus récent est peut-être en cours d'écriture
LOW_SPACE_SHARE = 0.10
LOW_SPACE_BYTES = 10 * 1024 ** 3
OLD_RENDER_CHOICES = [(30, "1 mois"), (90, "3 mois"), (180, "6 mois"), (365, "1 an")]
DEFAULT_OLD_RENDER_DAYS = 90

# Ce qu'on peut supprimer d'une vidéo publiée (choix vidéo par vidéo)
VIDEO_PARTS = [
    ("working", "Fichiers de travail", "fichiers déposés, vignettes, piste maîtresse"),
    ("render", "Vidéo rendue", "le MP4 envoyé sur YouTube"),
    ("shorts", "Shorts", "les Shorts rendus"),
]


def human_size(value):
    """Taille lisible, en unités courantes : 820 o, 4,6 Ko, 1,2 Go (1 Ko = 1024 octets)."""
    try:
        size = float(value or 0)
    except (TypeError, ValueError):
        size = 0.0
    for unit in ("o", "Ko", "Mo", "Go"):
        if size < 1024:
            break
        size /= 1024
    else:
        unit = "To"
    if unit == "o":
        return f"{int(size)} o"
    text = f"{size:.1f}" if size < 100 else f"{size:.0f}"
    if text.endswith(".0"):
        text = text[:-2]
    return f"{text} {unit}".replace(".", ",")


class StorageError(Exception):
    """Suppression refusée (vidéo pas encore publiée, rien de choisi…)."""


def root():
    return Path(settings.MEDIA_ROOT)


def size_of(name):
    if not name:
        return 0
    try:
        return (root() / name).stat().st_size
    except OSError:
        return 0


def _walk(folder):
    """(nombre de fichiers, octets) sous un dossier, sans suivre les liens symboliques."""
    count = total = 0
    stack = [folder]
    while stack:
        try:
            entries = os.scandir(stack.pop())
        except OSError:
            continue
        with entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        count += 1
                        total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    return count, total


# --- Mesure -------------------------------------------------------------------------------

@dataclass
class Disk:
    total: int
    used: int
    free: int

    @property
    def used_percent(self):
        return round(self.used / self.total * 100, 1) if self.total else 0

    @property
    def low(self):
        return bool(self.total) and (self.free < LOW_SPACE_BYTES or self.free / self.total < LOW_SPACE_SHARE)


def disk():
    """Le disque qui porte les médias (None s'il est illisible)."""
    folder = root()
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        info = shutil.disk_usage(folder)
    except OSError:
        return None
    return Disk(total=info.total, used=info.total - info.free, free=info.free)


def usage():
    """Place prise par dossier des médias : [{key, label, help, files, bytes, share}], puis le total."""
    base = root()
    rows = []
    for key, label, help_text in FOLDERS:
        files, size = _walk(base / key)
        rows.append({"key": key, "label": label, "help": help_text, "files": files, "bytes": size})
    other_files = other_bytes = 0
    known = {key for key, _label, _help in FOLDERS}
    try:
        entries = list(os.scandir(base))
    except OSError:
        entries = []
    for entry in entries:
        if entry.name in known:
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                files, size = _walk(entry.path)
            elif entry.is_file(follow_symlinks=False):
                files, size = 1, entry.stat(follow_symlinks=False).st_size
            else:
                continue
        except OSError:
            continue
        other_files, other_bytes = other_files + files, other_bytes + size
    if other_files:
        rows.append({"key": "other", "label": "Autres", "help": "Rangés ailleurs dans le dossier des médias.",
                     "files": other_files, "bytes": other_bytes})
    total = sum(row["bytes"] for row in rows)
    for row in rows:
        row["share"] = round(row["bytes"] / total * 100, 1) if total else 0
        row["work"] = row["key"] in WORK_FOLDERS
    return rows, total


# --- Sélection de fichiers à supprimer ------------------------------------------------------

@dataclass
class Selection:
    """Des fichiers à supprimer, et ce qu'il faudra vider en base pour ne plus y renvoyer."""

    names: list = field(default_factory=list)
    bytes: int = 0
    per_video: dict = field(default_factory=dict)  # id de vidéo -> [fichiers, octets]
    source_files: list = field(default_factory=list)
    filmstrips: list = field(default_factory=list)
    masters: list = field(default_factory=list)
    renders: list = field(default_factory=list)
    shorts: list = field(default_factory=list)
    seen: set = field(default_factory=set, repr=False)

    @property
    def count(self):
        return len(self.names)

    def __bool__(self):
        return bool(self.names)

    def add(self, name, video_id=None):
        """Retient un fichier, s'il est bien dans un dossier de travail (jamais la bibliothèque)."""
        name = str(name or "")
        parts = Path(name).parts
        if not parts or parts[0] not in WORK_FOLDERS or ".." in parts or name in self.seen:
            return False
        size = size_of(name)
        self.seen.add(name)
        self.names.append(name)
        self.bytes += size
        if video_id:
            files, total = self.per_video.get(video_id, (0, 0))
            self.per_video[video_id] = (files + 1, total + size)
        return True

    def add_source(self, source):
        if source.file and self.add(source.file.name, source.video_id):
            self.source_files.append(source.pk)
        if source.filmstrip and self.add(source.filmstrip.name, source.video_id):
            self.filmstrips.append(source.pk)

    def add_master(self, video):
        if video.master_audio and self.add(video.master_audio.name, video.pk):
            self.masters.append(video.pk)

    def add_render(self, video):
        if video.output and self.add(video.output.name, video.pk):
            self.renders.append(video.pk)

    def add_short(self, short):
        if short.output and self.add(short.output.name, short.video_id):
            self.shorts.append(short.pk)

    @property
    def summary(self):
        return f"{self.count} fichier{'s' if self.count > 1 else ''}, {human_size(self.bytes)}"


def published_videos():
    """Vidéos publiées, avec leur date de publication (`published_at`)."""
    return Video.objects.filter(status=Video.Status.PUBLISHED).annotate(published_at=Coalesce(
        Max("events__created_at", filter=Q(events__action=VideoEvent.Action.PUBLISHED)), "updated_at"))


def _working(selection, video_ids):
    for source in SourceFile.objects.filter(video_id__in=video_ids).exclude(file="", filmstrip=""):
        selection.add_source(source)
    for video in Video.objects.filter(pk__in=video_ids).exclude(master_audio=""):
        selection.add_master(video)


def working_files():
    """Le travail des vidéos publiées, et les fichiers écartés des dépôts dont tout est publié."""
    selection = Selection()
    _working(selection, list(published_videos().values_list("pk", flat=True)))
    finished = Batch.objects.annotate(
        n=Count("videos", distinct=True),
        done=Count("videos", filter=Q(videos__status=Video.Status.PUBLISHED), distinct=True),
    ).filter(n__gt=0, n=F("done"))
    for source in SourceFile.objects.filter(batch__in=finished, video__isnull=True).exclude(file="", filmstrip=""):
        selection.add_source(source)
    return selection


def old_renders(days):
    """MP4 et Shorts des vidéos publiées depuis plus de `days` jours."""
    selection = Selection()
    limit = timezone.now() - timedelta(days=days)
    ids = list(published_videos().filter(published_at__lt=limit).values_list("pk", flat=True))
    for video in Video.objects.filter(pk__in=ids).exclude(output=""):
        selection.add_render(video)
    for short in Short.objects.filter(video_id__in=ids).exclude(output=""):
        selection.add_short(short)
    return selection


def referenced_names():
    names = set()
    for model, fields in ((SourceFile, ("file", "filmstrip")), (Video, ("master_audio", "output")),
                          (Short, ("output",))):
        for field_name in fields:
            names.update(model.objects.exclude(**{field_name: ""}).values_list(field_name, flat=True))
    return names


def orphans(now=None):
    """Fichiers des dossiers de travail que rien ne référence : rendus interrompus (.part), anciens rendus…"""
    selection = Selection()
    known = referenced_names()
    limit = (now or timezone.now()).timestamp() - ORPHAN_MIN_AGE.total_seconds()
    base = root()
    for folder in WORK_FOLDERS:
        stack = [base / folder]
        while stack:
            try:
                entries = os.scandir(stack.pop())
            except OSError:
                continue
            with entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                            continue
                        if not entry.is_file(follow_symlinks=False) or entry.stat().st_mtime > limit:
                            continue
                    except OSError:
                        continue
                    name = Path(entry.path).relative_to(base).as_posix()
                    if name not in known:
                        selection.add(name)
    selection.names.sort()
    return selection


def video_files(video, parts):
    """Les fichiers choisis d'une vidéo publiée : parties parmi working, render et shorts."""
    if video.status != Video.Status.PUBLISHED:
        raise StorageError("Seule une vidéo publiée peut perdre ses fichiers : les autres en ont encore besoin.")
    parts = set(parts) & {key for key, _label, _help in VIDEO_PARTS}
    if not parts:
        raise StorageError("Cochez au moins un type de fichier à supprimer.")
    selection = Selection()
    if "working" in parts:
        _working(selection, [video.pk])
    if "render" in parts:
        selection.add_render(video)
    if "shorts" in parts:
        for short in video.shorts.exclude(output=""):
            selection.add_short(short)
    return selection


def video_rows(limit=50):
    """Vidéos publiées qui ont encore des fichiers sur le serveur, les plus lourdes d'abord."""
    rows = []
    videos = published_videos().prefetch_related("sources", "shorts").order_by("-published_at")
    for video in videos:
        working = sum(size_of(s.file.name) + size_of(s.filmstrip.name) for s in video.sources.all())
        working_files_left = any(s.file or s.filmstrip for s in video.sources.all()) or bool(video.master_audio)
        working += size_of(video.master_audio.name)
        render = size_of(video.output.name)
        shorts_list = [s for s in video.shorts.all() if s.output]
        shorts = sum(size_of(s.output.name) for s in shorts_list)
        if not (working_files_left or video.output or shorts_list):
            continue
        parts = [
            {"key": "working", "label": "Fichiers de travail", "bytes": working, "present": working_files_left},
            {"key": "render", "label": "Vidéo rendue", "bytes": render, "present": bool(video.output)},
            {"key": "shorts", "label": f"Shorts ({len(shorts_list)})", "bytes": shorts, "present": bool(shorts_list)},
        ]
        rows.append({"video": video, "parts": parts, "total": working + render + shorts})
    rows.sort(key=lambda row: row["total"], reverse=True)
    return rows[:limit], len(rows)


# --- Suppression --------------------------------------------------------------------------

def _delete_files(names):
    base = root().resolve()
    for name in names:
        path = (base / name).resolve()
        try:
            relative = path.relative_to(base)
        except ValueError:
            logger.warning("Suppression refusée hors du dossier des médias : %s", name)
            continue
        if relative.parts[0] not in WORK_FOLDERS:
            logger.warning("Suppression refusée hors des dossiers de travail : %s", name)
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Impossible de supprimer %s : %s", name, exc)
            continue
        # Range les dossiers vidés (un dossier par dépôt dans sources/), sans toucher aux dossiers de premier niveau.
        folder = path.parent
        while folder != base and folder.parent != base:
            try:
                folder.rmdir()
            except OSError:
                break
            folder = folder.parent


EVENT_LABELS = {
    StorageCleanup.Kind.WORKING: "Fichiers de travail supprimés du serveur",
    StorageCleanup.Kind.OLD_RENDERS: "Vidéo rendue et Shorts supprimés du serveur (vidéo publiée)",
    StorageCleanup.Kind.ORPHANS: "Fichiers supprimés du serveur",
    StorageCleanup.Kind.VIDEO: "Fichiers supprimés du serveur",
}


def free(selection, *, user, kind, detail=""):
    """Vide les champs en base puis, une fois validé, efface les fichiers. Rend le StorageCleanup créé."""
    if not selection:
        raise StorageError("Rien à supprimer.")
    with transaction.atomic():
        SourceFile.objects.filter(pk__in=selection.source_files).update(file="")
        SourceFile.objects.filter(pk__in=selection.filmstrips).update(filmstrip="", filmstrip_frames=0)
        Video.objects.filter(pk__in=selection.masters).update(master_audio="")
        Video.objects.filter(pk__in=selection.renders).update(output="")
        Short.objects.filter(pk__in=selection.shorts).update(output="")
        label = EVENT_LABELS[kind]
        VideoEvent.objects.bulk_create([
            VideoEvent(video_id=video_id, user=user, action=VideoEvent.Action.FILES_FREED,
                       comment=f"{label}{f' ({detail})' if detail else ''} : {files} fichier{'s' if files > 1 else ''}, "
                               f"{human_size(size)}.")
            for video_id, (files, size) in selection.per_video.items()
        ])
        cleanup = StorageCleanup.objects.create(kind=kind, user=user, files=selection.count, bytes=selection.bytes,
                                                detail=detail[:255])
        names = list(selection.names)
        transaction.on_commit(lambda: _delete_files(names))
    logger.info("Espace libéré (%s) par %s : %s", kind, user, selection.summary)
    return cleanup


def working_files_freed(video):
    """Vrai si les fichiers déposés de la vidéo ont été supprimés pour libérer de la place."""
    return video.status == Video.Status.PUBLISHED and video.sources.filter(file="").exists()
