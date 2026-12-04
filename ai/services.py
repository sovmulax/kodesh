"""Rédaction assistée : titre, description, tags et propositions de Shorts.

L'IA propose, l'équipe relit : rien n'est approuvé automatiquement.
"""
from django.conf import settings
from django.db import transaction

from library.patterns import truncate
from productions import workflow
from productions.models import (
    SHORT_MAX_SECONDS,
    YOUTUBE_DESCRIPTION_MAX,
    YOUTUBE_TAGS_MAX,
    Short,
    VideoEvent,
)

from . import prompts
from .models import AITask, AIUsage
from .openrouter import get_client


class AIServiceError(Exception):
    pass


def _task(key):
    task = AITask.objects.filter(key=key).first()
    if task is None or not task.is_enabled:
        raise AIServiceError("Cette tâche d'IA est désactivée dans l'administration.")
    return task


def _call(task, *, video, messages, schema_name, schema, client=None):
    own_client = client is None
    client = client or get_client()
    try:
        result = client.chat_json(
            model=task.effective_model,
            fallback_models=task.fallback_model_list(),
            messages=messages,
            schema_name=schema_name,
            schema=schema,
            temperature=task.temperature,
            max_tokens=task.max_output_tokens,
        )
    finally:
        if own_client:
            client.close()
    AIUsage.objects.create(
        video=video,
        task_key=task.key,
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cost=result.cost,
    )
    return result.data


def _context_lines(video):
    lines = []
    if video.speaker:
        lines.append(f"Orateur : {video.speaker}")
    if video.event_date:
        lines.append(f"Date : {video.event_date:%d/%m/%Y}")
    if video.subject:
        lines.append(f"Sujet indiqué par l'équipe : {video.subject}")
    return lines


def _limited_transcript(text):
    limit = settings.AI_MAX_TRANSCRIPT_CHARS
    return text if len(text) <= limit else text[:limit] + "\n[…transcription tronquée…]"


def generate_metadata(video, *, user=None, client=None):
    """Remplit titre, description et tags de la vidéo à partir de sa transcription."""
    if not video.transcript.strip():
        raise AIServiceError("La vidéo n'a pas encore de transcription.")
    if not video.is_editable:
        raise AIServiceError("Les informations de cette vidéo ne sont plus modifiables.")
    task = _task(AITask.Key.METADATA)

    user_message = "\n".join([*_context_lines(video), "", "Transcription :", _limited_transcript(video.transcript)])
    data = _call(
        task,
        video=video,
        messages=[{"role": "system", "content": task.system_prompt}, {"role": "user", "content": user_message}],
        schema_name="metadonnees_video",
        schema=prompts.METADATA_SCHEMA,
        client=client,
    )

    template = video.template
    short_title = (data.get("titre") or "").strip() or video.subject
    title = template.render_title(
        titre=short_title,
        orateur=video.speaker.name if video.speaker else "",
        date=video.event_date,
    )
    parts = [(data.get("resume") or "").strip()]
    if template.description_footer and template.description_footer.content.strip():
        parts.append(template.description_footer.content.strip())
    description = truncate("\n\n".join(p for p in parts if p), YOUTUBE_DESCRIPTION_MAX)
    tags = _merge_tags(data.get("tags") or [], template.fixed_tag_list())

    with transaction.atomic():
        video.subject = video.subject or short_title[:150]
        video.title = title
        video.description = description
        video.tags = tags
        video.save(update_fields=["subject", "title", "description", "tags", "updated_at"])
        workflow.log(video, VideoEvent.Action.AI_GENERATED, user=user, comment="Titre, description et tags proposés.")
    return video


def propose_shorts(video, *, user=None, client=None):
    """Remplace les propositions de Shorts encore « proposées » par de nouvelles."""
    segments = video.transcript_segments or []
    if not segments:
        raise AIServiceError("La vidéo n'a pas de transcription horodatée.")
    if not video.is_editable:
        raise AIServiceError("Cette vidéo n'est plus modifiable.")
    task = _task(AITask.Key.SHORTS)
    template = video.template

    request = (
        f"Propose entre {template.shorts_count_min} et {template.shorts_count_max} passages, "
        f"chacun de {template.shorts_duration_min} à {template.shorts_duration_max} secondes."
    )
    user_message = "\n".join(
        [*_context_lines(video), request, "", "Segments :", _limited_transcript(_format_segments(segments))]
    )
    data = _call(
        task,
        video=video,
        messages=[{"role": "system", "content": task.system_prompt}, {"role": "user", "content": user_message}],
        schema_name="extraits_shorts",
        schema=prompts.SHORTS_SCHEMA,
        client=client,
    )

    max_duration = min(template.shorts_duration_max, SHORT_MAX_SECONDS)
    # Un peu de souplesse : l'IA s'aligne sur des segments, la durée n'est jamais exacte.
    min_duration = template.shorts_duration_min * 0.8
    candidates = []
    for item in data.get("extraits") or []:
        try:
            start, end = float(item["debut"]), float(item["fin"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (min_duration <= end - start <= max_duration):
            continue
        if any(start < c_end and end > c_start for c_start, c_end, _ in candidates):
            continue  # chevauche un extrait déjà retenu
        candidates.append((start, end, item))
    candidates = candidates[: template.shorts_count_max]

    with transaction.atomic():
        video.shorts.filter(status=Short.Status.PROPOSED).delete()
        created = [
            Short.objects.create(
                video=video,
                start=start,
                end=end,
                title=truncate((item.get("titre") or "").strip(), 100),
                reason=(item.get("raison") or "").strip(),
                subtitle_text=text_between(segments, start, end),
            )
            for start, end, item in candidates
        ]
        workflow.log(
            video, VideoEvent.Action.AI_GENERATED, user=user, comment=f"{len(created)} Short(s) proposé(s)."
        )
    return created


def text_between(segments, start, end):
    """Texte des segments qui chevauchent [start, end] (base des sous-titres du Short)."""
    return " ".join(
        seg["text"].strip() for seg in segments if seg["end"] > start and seg["start"] < end and seg.get("text")
    ).strip()


def _format_segments(segments):
    return "\n".join(f"[{seg['start']:.1f}–{seg['end']:.1f}] {seg['text'].strip()}" for seg in segments)


def _merge_tags(ai_tags, fixed_tags):
    seen, merged = set(), []
    for tag in [*fixed_tags, *ai_tags]:
        clean = str(tag).strip().replace(",", " ")
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            merged.append(clean)
    result = ""
    for tag in merged:
        candidate = f"{result}, {tag}" if result else tag
        if len(candidate) > YOUTUBE_TAGS_MAX:
            break
        result = candidate
    return result
