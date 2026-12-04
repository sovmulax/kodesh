"""Transcription locale avec faster-whisper (installé seulement dans l'image du worker).

On transcrit la piste maîtresse, en français, avec un horodatage au mot :
il sert aux sous-titres des Shorts.
"""
from django.conf import settings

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


def transcribe(path):
    """Renvoie (texte complet, segments) ; chaque segment : start, end, text, words."""
    segments_iter, _info = _get_model().transcribe(
        str(path), language="fr", word_timestamps=True, vad_filter=True
    )
    segments = []
    for seg in segments_iter:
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
