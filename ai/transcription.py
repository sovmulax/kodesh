"""Transcription locale avec faster-whisper (installé seulement dans l'image du worker).

On transcrit chaque fichier déposé (pour en retrouver le thème), puis la piste
maîtresse, en français, avec un horodatage au mot : il sert aux sous-titres des Shorts.

Le moteur est choisi par le réglage TRANSCRIPTION_BACKEND (une fonction
`chemin -> (texte, segments)`, qui peut accepter `on_progress`) : les tests de bout en
bout en branchent un simulé. La transcription rapide par OpenRouter, au choix de
l'équipe lors du dépôt, est dans `ai.remote_transcription`.
"""
import inspect
import re

from django.conf import settings
from django.utils.module_loading import import_string

_model = None


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel  # import tardif : dépendance lourde

        _model = WhisperModel(
            settings.WHISPER_MODEL,
            device="cpu",
            compute_type=settings.WHISPER_COMPUTE_TYPE,
            cpu_threads=settings.WHISPER_CPU_THREADS,
        )
    return _model


def get_backend():
    return import_string(settings.TRANSCRIPTION_BACKEND)


def transcribe_file(path, on_progress=None):
    """Transcrit avec le moteur configuré, puis retire les phrases fantômes.

    `on_progress(fraction)` reçoit l'avancement (0 à 1), si le moteur sait le donner.
    """
    backend = get_backend()
    if on_progress is not None and "on_progress" in inspect.signature(backend).parameters:
        _text, segments = backend(path, on_progress=on_progress)
    else:
        _text, segments = backend(path)
    segments = clean_segments(segments)
    return join_segments(segments), segments


def join_segments(segments):
    return " ".join(s["text"].strip() for s in segments if s.get("text", "").strip())


# Phrases que Whisper « entend » dans la musique ou le silence : elles viennent des
# sous-titres de vidéos sur lesquels il a été entraîné.
_PHANTOM_RES = [
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"sous-titr(?:age|es|ée?s?)\b.*(?:st'? ?\d+|radio-canada|r[ée]alis[ée]s? par|fr\b)", re.IGNORECASE),
    re.compile(r"^\W*merci d'avoir regard[ée](?: cette vid[ée]o)?\W*$", re.IGNORECASE),
    re.compile(r"^\W*(?:abonnez-vous|n'oubliez pas de vous abonner)\b.*$", re.IGNORECASE),
    re.compile(r"^[\s♪♫.…*()-]*(?:musique|music)?[\s♪♫.…*()-]*$", re.IGNORECASE),
]


def clean_segments(segments):
    """Retire les phrases fantômes et les répétitions en boucle (même phrase 3 fois et plus)."""
    kept = []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text or any(regex.search(text) for regex in _PHANTOM_RES):
            continue
        if len(kept) >= 2 and kept[-1]["text"].strip() == text == kept[-2]["text"].strip():
            continue
        kept.append(seg)
    return kept


def transcribe(path, on_progress=None):
    """Moteur faster-whisper. Renvoie (texte complet, segments) ; chaque segment : start, end, text, words."""
    segments_iter, info = _get_model().transcribe(
        str(path), language="fr", word_timestamps=True, vad_filter=True
    )
    segments = []
    for seg in segments_iter:
        if on_progress and info.duration:
            on_progress(min(1.0, seg.end / info.duration))
        segments.append(
            {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": seg.text.strip(),
                "words": [
                    {"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word}
                    for w in (seg.words or [])
                ],
            }
        )
    text = " ".join(s["text"] for s in segments if s["text"])
    return text, segments
