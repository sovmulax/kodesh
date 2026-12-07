"""Étape « écouter » d'un dépôt : transcrire chaque fichier et retrouver de quoi il parle.

Pour chaque fichier (hors doublons) : transcription, puis indices de thème
(`ai.themes`). Les fichiers sont ensuite regroupés en vidéos (`ai.grouping`). Pour
chaque vidéo : transcription provisoire (ses fichiers retenus, dans l'ordre
chronologique) en attendant la piste maîtresse de l'étape 0, indices de thème de
l'ensemble, et premières propositions sans IA :
- le thème, quand l'orateur l'annonce ;
- les références bibliques citées ;
- l'orateur, quand un intervenant de la bibliothèque est nommé.

Un fichier enregistré (ou reçu) avant le jour du culte ne peut pas en faire partie :
il est écarté de la vidéo et signalé. Un fichier qui ne partage aucun mot-clé ni
aucune référence avec les autres est seulement signalé : c'est à l'équipe de juger.
"""
import datetime
import logging
import re
import time
from collections import Counter

from django.utils import timezone

from library.models import Speaker
from processing.dating import source_date
from productions import journal
from productions.models import SourceFile

from . import remote_transcription, themes, transcription
from .models import AITask, AIUsage

logger = logging.getLogger(__name__)

# Sous ce nombre de mots, un fichier (louange, court message) n'a pas assez de texte
# pour qu'on le compare aux autres.
MIN_WORDS_TO_COMPARE = 80


def sources_to_listen(batch):
    return [s for s in batch.sources.order_by("created_at", "pk") if s.duplicate_of_id is None]


def video_sources(video):
    return [s for s in video.sources.order_by("created_at", "pk") if s.duplicate_of_id is None]


def _line(source):
    """Clé de la ligne du journal qui suit la transcription d'un fichier."""
    return f"transcription:{source.pk}"


def announce(sources):
    """Une ligne « en attente » par fichier à transcrire : l'équipe voit d'emblée ce qui vient."""
    for source in sources:
        journal.progress(source.batch_id, _line(source), f"{source.original_name} : en attente", 0,
                         weight=source.duration_seconds or 0)


def transcribe_source(source):
    """Transcrit un fichier sur le serveur (faster-whisper) et calcule ses indices de thème.

    Une erreur est notée, pas levée. L'avancement et le résultat s'écrivent dans le journal.
    """
    name = source.original_name
    journal.progress(source.batch_id, _line(source), f"{name} : transcription…", 0,
                     weight=source.duration_seconds or 0)
    started = time.monotonic()

    def advanced(fraction):
        journal.progress(source.batch_id, _line(source), f"{name} : {fraction:.0%} écouté", fraction)

    try:
        text, segments = transcription.transcribe_file(source.file.path, on_progress=advanced)
    except Exception as exc:  # moteur absent, fichier illisible…
        logger.exception("Transcription impossible : %s", source)
        _failed(source, exc)
        return False
    _save(source, text, segments, started=started)
    return True


def transcribe_with_openrouter(sources):
    """Transcription rapide de plusieurs fichiers à la fois, par OpenRouter.

    Les morceaux de tous les fichiers se partagent les envois simultanés ; chaque fichier
    est enregistré, avec ses indices de thème et sa consommation, dès qu'il est fini.
    Une erreur est notée, pas levée. Renvoie {fichier : consommation} : la consommation
    est rattachée à la vidéo une fois les fichiers regroupés (`attach_usages`).
    """
    waiting = {source.pk: source for source in sources}
    started = {}
    usages = {}

    def advanced(pk, done, total):
        source = waiting[pk]
        started.setdefault(pk, time.monotonic())
        # Une écriture par passage, sans filtre : un passage peut se faire attendre.
        journal.progress(source.batch_id, _line(source),
                         f"{source.original_name} : {done} passage(s) transcrit(s) sur {total}",
                         done / total if total else 1, min_interval=0)

    def finished(pk, result, error):
        source = waiting.pop(pk)
        if error is not None:
            logger.warning("Transcription impossible : %s (%s)", source, error)
            _failed(source, error)
            return
        usage = _record_usage(source.video_id, result.usage, source.duration_seconds)
        if usage is not None:
            usages[source.pk] = usage.pk
        segments = transcription.clean_segments(result.segments)
        _save(source, transcription.join_segments(segments), segments, note=result.failure_note,
              started=started.get(pk))

    try:
        remote_transcription.transcribe_many(
            [(source.pk, source.file.path, source.duration_seconds or 0) for source in sources],
            on_progress=advanced, on_done=finished,
        )
    except Exception as exc:  # tâche désactivée, clé refusée, crédit épuisé…
        logger.exception("Transcription rapide interrompue")
        for source in list(waiting.values()):
            _failed(source, exc)
    return usages


def attach_usages(usages):
    """Rattache la consommation de chaque fichier transcrit à la vidéo du fichier."""
    for source_pk, video_id in SourceFile.objects.filter(pk__in=usages).values_list("pk", "video_id"):
        AIUsage.objects.filter(pk=usages[source_pk]).update(video_id=video_id)


def _failed(source, exc):
    source.transcription_error = str(exc)[:1000] or exc.__class__.__name__
    source.save(update_fields=["transcription_error"])
    journal.progress(source.batch_id, _line(source),
                     f"{source.original_name} : transcription impossible. {source.transcription_error}", 1,
                     level=journal.Level.ERROR)


def _save(source, text, segments, *, note="", started=None):
    """Enregistre la transcription d'un fichier et ses indices de thème ; l'annonce au journal."""
    hints = themes.analyze(text, segments)
    source.transcript = text
    source.transcript_segments = segments
    source.theme_hints = hints.to_dict()
    source.transcription_error = note[:1000]
    source.transcribed_at = timezone.now()
    source.save(
        update_fields=["transcript", "transcript_segments", "theme_hints", "transcription_error", "transcribed_at"]
    )
    found = [f"{hints.word_count} mots"]
    if hints.announced_theme:
        found.append(f"thème annoncé « {hints.announced_theme} »")
    if hints.references:
        found.append("références : " + ", ".join(hints.reference_list(3)))
    took = f" en {journal.format_seconds(time.monotonic() - started)}" if started is not None else ""
    message = f"{source.original_name} : transcrit{took} · " + " · ".join(found)
    if note:
        message += f". Attention : {note}"
    journal.progress(source.batch_id, _line(source), message, 1,
                     level=journal.Level.WARNING if note else journal.Level.SUCCESS)


def _record_usage(video_id, usage, duration):
    """Une ligne de consommation par fichier transcrit par OpenRouter (et non par morceau)."""
    if not usage.models:
        return None
    return AIUsage.objects.create(
        video_id=video_id,
        task_key=AITask.Key.TRANSCRIPTION,
        model=usage.model,
        prompt_tokens=usage.input_tokens,
        completion_tokens=usage.output_tokens,
        audio_seconds=usage.seconds or duration,
        cost=usage.cost,
    )


def chronological(sources):
    def key(source):
        moment = source.name_recorded_at or source.tag_creation_time
        received = source.name_received_on
        return (
            moment or timezone.make_aware(datetime.datetime.combine(received or datetime.date.max, datetime.time())),
            source.name_sequence or 0,
            source.created_at,
        )

    return sorted(sources, key=key)


def in_video_order(sources):
    """L'ordre choisi par l'équipe s'il existe (les fichiers sans place à la fin), sinon chronologique."""
    sources = chronological(sources)
    if all(s.position is None for s in sources):
        return sources
    rank = {s.pk: i for i, s in enumerate(sources)}
    return sorted(sources, key=lambda s: (s.position is None, s.position or 0, rank[s.pk]))


def _families(hints):
    return {themes._stem(themes.fold(word)) for word in hints.keywords}


def flag_sources(video, sources):
    """Écarte les fichiers antérieurs au culte, signale ceux qui parlent d'autre chose.

    Le choix de l'équipe (case « dans la vidéo ») l'emporte sur ces règles. Renvoie les
    fichiers retenus pour la vidéo.
    """
    kept = []
    for source in sources:
        flags = {}
        day = source_date(source)
        if source.included is False:
            flags["ecarte"] = "Retiré de la vidéo par l'équipe."
        elif source.included:
            kept.append(source)
        elif video.event_date and day and day < video.event_date:
            flags["ecarte"] = (
                f"Daté du {day:%d/%m/%Y}, avant le culte du {video.event_date:%d/%m/%Y} : "
                "sans doute un autre enregistrement. Écarté de la vidéo."
            )
        else:
            kept.append(source)
        _store_flags(source, flags)

    talkative = [s for s in kept if s.hints.word_count >= MIN_WORDS_TO_COMPARE]
    if len(talkative) >= 2:
        for source in talkative:
            others = [o for o in talkative if o.pk != source.pk]
            own = source.hints
            shared_words = _families(own) & set().union(*(_families(o.hints) for o in others))
            shared_refs = {r for r, _ in own.references} & {r for o in others for r, _ in o.hints.references}
            if not shared_words and not shared_refs:
                _store_flags(
                    source,
                    {
                        "hors_sujet": "Ne partage ni mot-clé ni référence avec les autres fichiers : "
                        "vérifiez qu'il fait bien partie de ce culte."
                    },
                    keep=True,
                )
    return kept


def _store_flags(source, flags, keep=False):
    hints = dict(source.theme_hints or {})
    if not keep:
        hints.pop("ecarte", None)
        hints.pop("hors_sujet", None)
    hints.update(flags)
    if hints != source.theme_hints:
        source.theme_hints = hints
        source.save(update_fields=["theme_hints"])


def guess_speaker(text):
    """Intervenant actif le plus souvent nommé dans la transcription (nom complet, ou fonction + nom)."""
    folded = themes.fold(text)
    counts = Counter()
    for speaker in Speaker.objects.filter(is_active=True):
        name = themes.fold(speaker.name).strip()
        if not name:
            continue
        variants = {name}
        last_name = name.split()[-1]
        if speaker.role and len(last_name) >= 3:
            variants.add(f"{themes.fold(speaker.role).strip()} {last_name}")
        for variant in variants:
            counts[speaker] += len(re.findall(rf"(?<![a-z]){re.escape(variant)}(?![a-z])", folded))
    ranked = counts.most_common(2)
    if not ranked or ranked[0][1] == 0 or (len(ranked) > 1 and ranked[1][1] == ranked[0][1]):
        return None
    return ranked[0][0]


def _shifted(segment, offset):
    """Un segment (et ses mots) décalé de `offset` secondes."""
    moved = {**segment, "start": segment["start"] + offset, "end": segment["end"] + offset}
    if segment.get("words"):
        moved["words"] = [
            {**word, "start": word["start"] + offset, "end": word["end"] + offset}
            if "start" in word and "end" in word else word
            for word in segment["words"]
        ]
    return moved


def provisional_segments(sources):
    """Frise provisoire : les fichiers mis bout à bout, chacun décalé de la durée des précédents.

    En attendant la piste maîtresse (étape 0), c'est sur cette frise que se placent les Shorts.
    """
    segments, offset = [], 0.0
    for source in sources:
        source.timeline_offset = offset
        segments += [_shifted(seg, offset) for seg in source.transcript_segments]
        last_end = max((seg["end"] for seg in source.transcript_segments), default=0.0)
        offset += max(source.duration_seconds or 0.0, last_end)
    return segments


def _store_offsets(sources, kept):
    kept_pks = {s.pk for s in kept}
    for source in sources:
        offset = source.timeline_offset if source.pk in kept_pks else None
        SourceFile.objects.filter(pk=source.pk).update(timeline_offset=offset)


def ensure_timeline(video):
    """Place sur la frise les fichiers d'une vidéo assemblée avant l'écran d'ordre (aucun décalage
    enregistré alors que la vidéo a une transcription) ; ne fait rien dans les autres cas."""
    sources = video_sources(video)
    if video.transcript_segments and sources and all(s.timeline_offset is None for s in sources):
        assemble_video(video)


def kept_sources(video):
    """Les fichiers qui composent la vidéo, dans l'ordre (ceux de la frise et de la piste maîtresse)."""
    ensure_timeline(video)
    return [s for s in in_video_order(video_sources(video)) if s.timeline_offset is not None]


def assemble_video(video):
    """Transcription provisoire, frise provisoire, indices et premières propositions pour la vidéo."""
    sources = in_video_order(video_sources(video))
    kept = flag_sources(video, sources)
    texts = [s.transcript for s in kept if s.transcript.strip()]
    segments = provisional_segments(kept)
    _store_offsets(sources, kept)
    text = "\n".join(texts)
    hints = themes.analyze(text, segments)

    video.transcript = "\n\n".join(f"[{s.original_name}]\n{s.transcript}" for s in kept if s.transcript.strip())
    video.transcript_segments = segments
    video.theme_hints = hints.to_dict()
    fields = ["transcript", "transcript_segments", "theme_hints"]
    if not video.theme and hints.announced_theme:
        video.theme = hints.announced_theme[:150]
        fields.append("theme")
    if not video.bible_references and hints.references:
        video.bible_references = ", ".join(hints.reference_list())[:255]
        fields.append("bible_references")
    if video.speaker_id is None and text:
        speaker = guess_speaker(text)
        if speaker is not None:
            video.speaker = speaker
            fields.append("speaker")
    video.save(update_fields=[*fields, "updated_at"])
    return hints
