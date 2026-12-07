"""Regroupement des fichiers d'un dépôt en vidéos : un culte (ou un enseignement) = une vidéo.

Un dépôt peut contenir plusieurs cultes, et un culte plusieurs fichiers (deux téléphones,
enregistrements arrêtés puis relancés). Après l'écoute, les fichiers sont regroupés en trois
passes :

1. **Métadonnées** : les fichiers dont on connaît l'heure de début s'enchaînent en séances
   (ils se chevauchent, ou la pause entre eux dure moins de `MAX_PAUSE`). Deux fichiers
   enregistrés des jours différents ne vont jamais ensemble.
2. **Transcriptions** : un fichier sans heure rejoint la séance, compatible avec sa date, dont
   la transcription partage des références bibliques ou plusieurs mots-clés. Sinon, s'il est
   assez long pour être comparé, il forme sa propre vidéo ; s'il est trop court (un bout
   isolé), il rejoint la seule séance possible, ou reste « non classé ».
3. **IA** (si la tâche « Regroupement » est prête) : elle relit l'ensemble (métadonnées,
   indices, début et fin de chaque transcription, premier regroupement) et le corrige. Une
   réponse incohérente est ignorée : le premier regroupement est gardé.

Un fichier déjà rattaché à une vidéo ne bouge jamais : seuls les fichiers non classés sont
placés, si bien qu'une relance de la transcription ne défait pas le travail de l'équipe.
L'équipe corrige ensuite à la main avec `move_source`.
"""
import datetime
import logging
from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from processing.dating import guess_event_date, recorded_on
from productions import journal, workflow
from productions.models import SourceFile, Video, VideoEvent

from . import listening, prompts, services, themes
from .models import AITask

logger = logging.getLogger(__name__)

# Au-delà de cette pause entre deux fichiers, ce n'est plus la même séance.
MAX_PAUSE = datetime.timedelta(minutes=45)
# Longueur du début et de la fin de chaque transcription montrés à l'IA.
EXCERPT_CHARS = 400
NEW = "new"


class GroupingError(Exception):
    pass


@dataclass
class Group:
    sources: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    subject: str = ""
    end: datetime.datetime | None = None

    @property
    def day(self):
        return next((d for d in map(recorded_on, self.sources) if d is not None), None)

    @property
    def reason(self):
        return " ; ".join(r for r in self.reasons if r)

    def add(self, source, reason=""):
        self.sources.append(source)
        if reason:
            self.reasons.append(reason)


# --- Indices ----------------------------------------------------------------------------


def _start(source):
    return source.name_recorded_at or source.tag_creation_time


def _end(source):
    return _start(source) + datetime.timedelta(seconds=source.duration_seconds or 0)


def _families(source):
    return {themes._stem(themes.fold(word)) for word in source.hints.keywords}


def _references(source):
    return {ref for ref, _count in source.hints.references}


def _is_fragment(source):
    """Trop peu de texte pour comparer (bout isolé, louange, fichier non transcrit)."""
    return source.hints.word_count < listening.MIN_WORDS_TO_COMPARE


def _compatible(source, group):
    """Le fichier peut-il appartenir à ce groupe, d'après les dates ?"""
    day = group.day
    if day is None:
        return True
    own = recorded_on(source)
    if own is not None:
        return own == day
    received = source.name_received_on
    return received is None or day <= received  # reçu ce jour-là ou après


def _affinity(source, group):
    """(score, assez proche ?) : références et familles de mots-clés en commun."""
    words = _families(source) & set().union(*(_families(s) for s in group.sources))
    refs = _references(source) & set().union(*(_references(s) for s in group.sources))
    return len(words) + 2 * len(refs), bool(refs) or len(words) >= 2


def _local(moment):
    return timezone.localtime(moment) if timezone.is_aware(moment) else moment


# --- Passes 1 et 2 : métadonnées et transcriptions ----------------------------------------


def by_rules(sources):
    """Premier regroupement, sans IA. Renvoie (groupes, fichiers non classés)."""
    groups = []
    for source in sorted((s for s in sources if _start(s)), key=_start):
        last = groups[-1] if groups else None
        if last and last.end and recorded_on(source) == last.day and _start(source) <= last.end + MAX_PAUSE:
            last.add(source)
            last.end = max(last.end, _end(source))
        else:
            groups.append(Group([source], end=_end(source)))
    for group in groups:
        first, last = _local(_start(group.sources[0])), _local(group.end)
        count = len(group.sources)
        group.reasons.insert(0, f"{'enregistrés à la suite' if count > 1 else 'enregistré'} le {first:%d/%m/%Y}, "
                                f"de {first:%H:%M} à {last:%H:%M}")

    unclassified = []
    # Les fichiers sans heure : les plus longs d'abord, pour que les bouts isolés trouvent leur culte.
    for source in sorted((s for s in sources if not _start(s)), key=lambda s: -s.hints.word_count):
        candidates = [g for g in groups if _compatible(source, g)]
        scored = [(score, g) for g in candidates for score, close in [_affinity(source, g)] if close]
        if scored:
            _score, best = max(scored, key=lambda item: item[0])
            best.add(source, f"« {source.original_name} » : mêmes références ou mots-clés")
        elif not _is_fragment(source):
            groups.append(Group([source], reasons=[f"« {source.original_name} » : contenu distinct des autres fichiers"]))
        elif len(candidates) == 1:
            candidates[0].add(source, f"« {source.original_name} » : bout trop court pour être comparé, "
                                      "seule vidéo possible à cette date")
        else:
            unclassified.append(source)
    if not groups and unclassified:
        groups = [Group(unclassified, reasons=["aucun indice ne permet de les séparer"])]
        unclassified = []
    return groups, unclassified


# --- Passe 3 : IA ---------------------------------------------------------------------------


def _excerpts(text):
    text = " ".join(text.split())
    if len(text) <= 2 * EXCERPT_CHARS:
        return text, ""
    return text[:EXCERPT_CHARS] + "…", "…" + text[-EXCERPT_CHARS:]


def _describe(number, source):
    parts = [f"Fichier {number} : {source.original_name}", f"durée {journal.format_seconds(source.duration_seconds)}"]
    if _start(source):
        parts.append(f"début le {_local(_start(source)):%d/%m/%Y à %H:%M}")
    elif source.name_received_on:
        parts.append(f"reçu sur WhatsApp le {source.name_received_on:%d/%m/%Y} (enregistré ce jour-là ou avant)")
    else:
        parts.append("date inconnue")
    hints = source.hints
    if not source.transcript.strip():
        parts.append("transcription indisponible")
        return [" · ".join(parts)]
    parts.append(f"{hints.word_count} mots")
    lines = [" · ".join(parts)]
    if hints.announced_theme:
        lines.append(f"  Thème annoncé : {hints.announced_theme}")
    if hints.references:
        lines.append(f"  Références : {', '.join(hints.reference_list())}")
    if hints.keywords:
        lines.append(f"  Mots-clés : {', '.join(hints.keywords)}")
    start, end = _excerpts(source.transcript)
    lines.append(f"  Début : « {start} »")
    if end:
        lines.append(f"  Fin : « {end} »")
    return lines


def by_ai(sources, groups, unclassified, *, client=None):
    """L'IA corrige le premier regroupement. Renvoie (groupes, non classés) ; lève GroupingError
    si sa réponse est incohérente."""
    task = services._task(AITask.Key.GROUPING)
    numbers = {source.pk: n for n, source in enumerate(sources, 1)}
    by_number = {n: source for source in sources for n in [numbers[source.pk]]}
    lines = [f"{len(sources)} fichiers dans ce dépôt.", ""]
    for n, source in by_number.items():
        lines += _describe(n, source)
    lines += ["", "Premier regroupement, d'après les métadonnées :"]
    for i, group in enumerate(groups, 1):
        files = ", ".join(str(numbers[s.pk]) for s in group.sources)
        lines.append(f"- Vidéo {i} : fichiers {files} ({group.reason})")
    if unclassified:
        lines.append(f"- Non classés : fichiers {', '.join(str(numbers[s.pk]) for s in unclassified)}")

    data = services._call(
        task,
        video=None,
        messages=[{"role": "system", "content": task.system_prompt}, {"role": "user", "content": "\n".join(lines)}],
        schema_name="regroupement_audios",
        schema=prompts.GROUPING_SCHEMA,
        client=client,
    )
    seen, result = set(), []
    for item in data.get("videos") or []:
        files = item.get("fichiers") or []
        unknown = [n for n in files if n not in by_number or n in seen]
        if unknown:
            raise GroupingError(f"numéros de fichiers inconnus ou en double : {unknown}")
        seen.update(files)
        if files:
            result.append(Group([by_number[n] for n in files], reasons=[(item.get("raison") or "").strip()],
                                subject=(item.get("sujet") or "").strip()))
    left = data.get("non_classes") or []
    unknown = [n for n in left if n not in by_number or n in seen]
    if unknown:
        raise GroupingError(f"numéros de fichiers inconnus ou en double : {unknown}")
    seen.update(left)
    missing = sorted(set(by_number) - seen)
    if missing:
        raise GroupingError(f"fichiers oubliés : {missing}")
    return result, [by_number[n] for n in left]


# --- Application --------------------------------------------------------------------------


def _new_video(batch):
    return Video.objects.create(batch=batch, template=batch.template, created_by=batch.created_by)


def _attach_duplicates(batch):
    """Un doublon suit son original."""
    for source in batch.sources.filter(duplicate_of__isnull=False).select_related("duplicate_of"):
        if source.video_id != source.duplicate_of.video_id:
            SourceFile.objects.filter(pk=source.pk).update(video_id=source.duplicate_of.video_id)


def _set_event_date(video):
    if video.event_date is None:
        video.event_date = guess_event_date(video.sources.all())
        if video.event_date:
            video.save(update_fields=["event_date", "updated_at"])


def _apply(batch, groups):
    """Rattache les fichiers non classés de chaque groupe à une vidéo. Renvoie [(vidéo, groupe)]."""
    # Vidéos créées d'avance et encore vides (dépôts d'avant le regroupement) : réutilisées d'abord.
    spare = list(batch.videos.filter(sources__isnull=True, status=Video.Status.ANALYZING).order_by("pk"))
    placed = []
    for group in groups:
        newcomers = [s for s in group.sources if s.video_id is None]
        if not newcomers:
            continue
        owners = Counter(s.video_id for s in group.sources if s.video_id)
        if owners:
            video = Video.objects.get(pk=owners.most_common(1)[0][0])
        else:
            video = spare.pop(0) if spare else _new_video(batch)
        SourceFile.objects.filter(pk__in=[s.pk for s in newcomers]).update(video=video)
        for source in newcomers:
            source.video = video
        _set_event_date(video)
        placed.append((video, group))
    return placed


def group_batch(batch, *, use_ai=True):
    """Place les fichiers non classés du dépôt dans des vidéos (créées au besoin)."""
    sources = listening.sources_to_listen(batch)
    if not any(s.video_id is None for s in sources):
        _attach_duplicates(batch)
        return []
    groups, unclassified = by_rules(sources)
    method = "d'après les dates et les transcriptions"
    if use_ai and len(sources) > 1 and services.is_ready(AITask.Key.GROUPING):
        key = "regroupement"
        journal.progress(batch, key, "L'IA vérifie le regroupement des fichiers en vidéos…", 0)
        try:
            groups, unclassified = by_ai(sources, groups, unclassified)
        except Exception as exc:  # réponse incohérente, clé refusée, réseau…
            logger.warning("Regroupement par l'IA impossible pour le dépôt %s : %s", batch.pk, exc)
            journal.progress(batch, key, f"Regroupement par l'IA impossible ({str(exc)[:200]}) : "
                                         "celui des dates et des transcriptions est gardé.", 1,
                             level=journal.Level.WARNING)
        else:
            method = "par l'IA"
            journal.progress(batch, key, "L'IA a vérifié le regroupement des fichiers.", 1,
                             level=journal.Level.SUCCESS)

    with transaction.atomic():
        placed = _apply(batch, groups)
        _attach_duplicates(batch)

    total = len(batch.videos.all())
    journal.note(batch, f"{len(sources)} fichier(s) regroupé(s) {method} : {total} vidéo(s).")
    for video, group in placed:
        names = ", ".join(s.original_name for s in group.sources)
        date = f", culte du {video.event_date:%d/%m/%Y}" if video.event_date else ""
        reason = f" ({group.reason})" if group.reason else ""
        journal.note(batch, f"Vidéo n° {video.pk}{date} : {names}{reason}.")
    if unclassified:
        names = ", ".join(s.original_name for s in unclassified)
        journal.note(batch, f"Non classé(s) : {names}. Rien ne permet de les rattacher à une vidéo : "
                            "choisissez-la dans la liste des fichiers.", journal.Level.WARNING)
    return [video for video, _group in placed]


def group_together(batch):
    """Mode manuel : tous les fichiers du dépôt forment une seule vidéo (les rushes d'un culte)."""
    sources = [s for s in listening.sources_to_listen(batch) if s.video_id is None]
    if sources:
        with transaction.atomic():
            spare = batch.videos.filter(sources__isnull=True, status=Video.Status.ANALYZING).order_by("pk").first()
            video = spare or _new_video(batch)
            SourceFile.objects.filter(pk__in=[s.pk for s in sources]).update(video=video)
            _set_event_date(video)
            _attach_duplicates(batch)
        names = ", ".join(s.original_name for s in sources)
        date = f", culte du {video.event_date:%d/%m/%Y}" if video.event_date else ""
        journal.note(batch, f"Vidéo n° {video.pk}{date} : {names} (mode manuel, tous les fichiers ensemble).")
    else:
        _attach_duplicates(batch)


# --- Correction par l'équipe -----------------------------------------------------------------


class MoveError(Exception):
    pass


@transaction.atomic
def move_source(source, target, *, user):
    """Rattache un fichier (et ses doublons) à une autre vidéo du dépôt.

    `target` : une vidéo du dépôt, `NEW` pour une nouvelle vidéo, ou None (non classé).
    Les deux vidéos sont recomposées (transcription, indices) ; une vidéo qui n'a plus aucun
    fichier est supprimée. Renvoie (ancienne vidéo, nouvelle vidéo, ancienne supprimée ?).
    """
    batch = source.batch
    if journal.is_working(batch):
        raise MoveError("Le dépôt est encore en cours d'analyse : attendez la fin avant de déplacer un fichier.")
    if source.duplicate_of_id:
        raise MoveError("Un doublon suit son original : déplacez plutôt l'original.")
    old = source.video
    if old is not None and not old.is_editable:
        raise MoveError(f"« {old} » n'est plus modifiable : ses fichiers ne peuvent plus changer de vidéo.")
    if target == NEW:
        target = _new_video(batch)
    elif target is not None:
        if target.batch_id != batch.pk:
            raise MoveError("Cette vidéo n'appartient pas au même dépôt.")
        if not target.is_editable and target.status != Video.Status.ANALYZING:
            raise MoveError(f"« {target} » n'est plus modifiable.")
    if old == target:
        return old, target, False

    SourceFile.objects.filter(pk=source.pk).update(video=target, position=None, included=None)
    SourceFile.objects.filter(duplicate_of=source).update(video=target)
    name = source.original_name
    old_deleted = False
    if old is not None:
        if old.sources.exists():
            listening.assemble_video(old)
            workflow.log(old, VideoEvent.Action.EDITED, user=user, comment=f"Fichier « {name} » retiré de la vidéo.")
        elif not old.output:
            old.delete()
            old_deleted = True
    if target is not None:
        _set_event_date(target)
        listening.assemble_video(target)
        target.refresh_from_db()
        if target.status == Video.Status.ANALYZING:
            workflow.analysis_finished(target)
        workflow.log(target, VideoEvent.Action.EDITED, user=user, comment=f"Fichier « {name} » ajouté à la vidéo.")
        target.refresh_from_db()
    return old, target, old_deleted


# --- Ordre des fichiers dans une vidéo ------------------------------------------------------------


@transaction.atomic
def set_order(video, ordered_pks, included_pks, *, user):
    """Enregistre l'ordre choisi par l'équipe et les fichiers gardés dans la vidéo.

    La vidéo est recomposée dans ce nouvel ordre. Les Shorts suivent leur fichier sur la frise ;
    ceux d'un fichier retiré sont supprimés. Une piste maîtresse déjà construite ne correspond
    plus : elle est retirée. Renvoie (Shorts déplacés, Shorts supprimés).
    """
    if not video.is_editable:
        raise MoveError("Cette vidéo n'est plus modifiable.")
    if journal.is_working(video.batch):
        raise MoveError("Le dépôt est encore en cours d'analyse : attendez la fin avant de changer l'ordre.")
    listening.ensure_timeline(video)
    sources = {s.pk: s for s in listening.video_sources(video)}
    ordered_pks = [int(pk) for pk in ordered_pks]
    if sorted(ordered_pks) != sorted(sources):
        raise MoveError("La liste des fichiers a changé entre-temps : rechargez la page.")
    included_pks = {int(pk) for pk in included_pks}
    if not included_pks:
        raise MoveError("Gardez au moins un fichier dans la vidéo.")

    before = {s.pk: (s.timeline_offset, s.duration_seconds or 0) for s in sources.values()}
    for position, pk in enumerate(ordered_pks, 1):
        SourceFile.objects.filter(pk=pk).update(position=position, included=pk in included_pks)
    listening.assemble_video(video)
    after = {s.pk: s.timeline_offset for s in SourceFile.objects.filter(pk__in=sources)}

    moved = removed = 0
    for short in video.shorts.all():
        home = next((pk for pk, (offset, duration) in before.items()
                     if offset is not None and offset <= short.start < offset + duration), None)
        if home is None or after.get(home) is None:
            short.delete()
            removed += 1
            continue
        delta = after[home] - before[home][0]
        if delta:
            short.start += delta
            short.end += delta
            short.save(update_fields=["start", "end"])
            moved += 1

    if video.master_audio:
        video.master_audio.delete(save=False)
        Video.objects.filter(pk=video.pk).update(master_audio="")
    names = [sources[pk].original_name + ("" if pk in included_pks else " (retiré)") for pk in ordered_pks]
    workflow.log(video, VideoEvent.Action.ORDERED, user=user, comment=" → ".join(names))
    return moved, removed
