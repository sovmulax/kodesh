"""Compte rendu lisible du test de bout en bout (e2e/.cache/rapport.md)."""
import os
from pathlib import Path

from django.conf import settings

REPORT = Path(__file__).resolve().parent / ".cache" / "rapport.md"
_sections = []


def _mode():
    whisper = "faster-whisper (" + settings.WHISPER_MODEL + ")" if os.environ.get("KODESH_E2E_WHISPER") == "1" else "simulée"
    ai = "OpenRouter (" + settings.OPENROUTER_DEFAULT_MODEL + ")" if os.environ.get("KODESH_E2E_OPENROUTER") == "1" else "simulée (faux serveur OpenRouter et ai.simulation)"
    return f"Transcription : {whisper} · IA : {ai}"


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ") or "—"


def record(title, batch, video, ai_requests):
    lines = [f"## {title}", "", "| Fichier | Durée | Parole | Thème annoncé | Références | Mots-clés | Remarque |",
             "|---|---|---|---|---|---|---|"]
    for source in batch.sources.order_by("created_at", "pk"):
        hints = source.hints
        share = source.speech_share
        remark = []
        if source.duplicate_of_id:
            remark.append(f"doublon de {source.duplicate_of}")
        for key in ("ecarte", "hors_sujet"):
            if (source.theme_hints or {}).get(key):
                remark.append(source.theme_hints[key])
        lines.append(
            "| " + " | ".join(
                _cell(v) for v in (
                    source.original_name,
                    f"{source.duration_seconds:.0f} s" if source.duration_seconds else "",
                    f"{share * 100:.0f} %" if share is not None else "",
                    hints.announced_theme,
                    ", ".join(hints.reference_list()),
                    ", ".join(hints.keywords),
                    " ; ".join(remark),
                )
            ) + " |"
        )
    lines += [
        "",
        f"- **Thème** : {video.theme or '—'}",
        f"- **Références** : {video.bible_references or '—'}",
        f"- **Orateur** : {video.speaker or '—'} · **date** : {video.event_date or '—'}",
        f"- **Titre** : {video.title or '—'}",
        f"- **Tags** : {video.tags or '—'}",
        f"- **Statut final** : {video.get_status_display()}",
        "",
        "**Description**",
        "",
        "> " + (video.description or "—").replace("\n", "\n> "),
        "",
    ]
    shorts = list(video.shorts.order_by("start"))
    if shorts:
        lines += ["**Shorts proposés**", ""]
        lines += [
            f"- {short.start:.0f}–{short.end:.0f} s · « {short.title} » ({short.get_status_display().lower()}) : {short.reason}"
            for short in shorts
        ]
        lines.append("")
    if ai_requests:
        prompt = "\n".join(m["content"] for m in ai_requests[0]["messages"] if m["role"] == "user")
        head = prompt.split("Transcription :")[0].strip()
        lines += ["**Ce que Kodesh envoie à l'IA, avant la transcription**", "", "```", head, "```", ""]
    _sections.append("\n".join(lines))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("# Test de bout en bout : ce que Kodesh a retrouvé\n\n" + _mode() + "\n\n" + "\n".join(_sections),
                      encoding="utf-8")
