"""Étape « écouter » d'un dépôt : transcrire chaque fichier et retrouver de quoi il parle.

Pour chaque fichier (hors doublons) : transcription, puis indices de thème
(`ai.themes`). Pour la vidéo : transcription provisoire (les fichiers retenus, dans
l'ordre chronologique) en attendant la piste maîtresse de l'étape 0, indices de
thème de l'ensemble, et premières propositions sans IA :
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
from collections import Counter

from django.utils import timezone

from library.models import Speaker
from processing.dating import source_date

from . import themes, transcription

logger = logging.getLogger(__name__)

# Sous ce nombre de mots, un fichier (louange, court message) n'a pas assez de texte
# pour qu'on le compare aux autres.
MIN_WORDS_TO_COMPARE = 80


def sources_to_listen(batch):
    return [s for s in batch.sources.order_by("created_at", "pk") if s.duplicate_of_id is None]


def transcribe_source(source):
    """Transcrit un fichier et calcule ses indices de thème. Une erreur est notée, pas levée."""
    try:
        text, segments = transcription.transcribe_file(source.file.path)
    except Exception as exc:  # moteur absent, fichier illisible…
        logger.exception("Transcription impossible : %s", source)
        source.transcription_error = str(exc)[:1000] or exc.__class__.__name__
        source.save(update_fields=["transcription_error"])
        return False
    source.transcript = text
    source.transcript_segments = segments
    source.theme_hints = themes.analyze(text, segments).to_dict()
    source.transcription_error = ""
    source.transcribed_at = timezone.now()
    source.save(
        update_fields=["transcript", "transcript_segments", "theme_hints", "transcription_error", "transcribed_at"]
    )
    return True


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


def _families(hints):
    return {themes._stem(themes.fold(word)) for word in hints.keywords}


def flag_sources(video, sources):
    """Écarte les fichiers antérieurs au culte, signale ceux qui parlent d'autre chose.

    Renvoie les fichiers retenus pour la vidéo.
    """
    kept = []
    for source in sources:
        flags = {}
        day = source_date(source)
        if video.event_date and day and day < video.event_date:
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


def assemble_video(video):
    """Transcription provisoire, indices et premières propositions pour la vidéo."""
    sources = chronological([s for s in sources_to_listen(video.batch) if s.transcribed_at])
    kept = flag_sources(video, sources)
    texts = [s.transcript for s in kept if s.transcript.strip()]
    segments = [seg for s in kept for seg in s.transcript_segments]
    text = "\n".join(texts)
    hints = themes.analyze(text, segments)

    video.transcript = "\n\n".join(f"[{s.original_name}]\n{s.transcript}" for s in kept if s.transcript.strip())
    video.theme_hints = hints.to_dict()
    fields = ["transcript", "theme_hints"]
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
