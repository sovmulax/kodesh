"""Aperçu visuel d'un modèle : ses assets mis en scène (déroulé, écran 16:9, Short 9:16, YouTube).

Sans vidéo, l'aperçu prend un exemple de titre, d'orateur et de date ; avec une vidéo, ses
vraies informations. Ce n'est pas le rendu final (il viendra avec l'étape 0) : c'est ce que
le modèle mettra en place, pour vérifier d'un coup d'œil les assets choisis.
"""
from pathlib import PurePosixPath

from django.utils import timezone

from .models import Asset, Speaker
from .patterns import truncate

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v", ".mkv"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".flac"}

SAMPLE_TITLE = "La grâce qui relève"
SAMPLE_SUMMARY = (
    "Exemple de description : l'IA résume ici le message en quelques phrases, à partir de la transcription, "
    "et cite les références bibliques principales."
)
SAMPLE_SUBTITLE = "La grâce de Dieu relève celui qui tombe."
SAMPLE_TAGS = ["prédication", "grâce", "foi"]


def media_type(asset):
    if asset is None or not asset.file:
        return ""
    suffix = PurePosixPath(asset.file.name).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    return "file"


def _asset(asset, label, help_text=""):
    return {
        "label": label,
        "asset": asset,
        "url": asset.file.url if asset is not None and asset.file else "",
        "media": media_type(asset),
        "help": help_text,
    }


def _content_seconds(video):
    if video is None:
        return None
    sources = [s for s in video.sources.all() if s.duplicate_of_id is None]
    total = sum(s.duration_seconds or 0 for s in sources)
    return total or None


def preview_context(template, video=None):
    sample = video is None
    if sample:
        speaker = Speaker.objects.filter(is_active=True).first()
        speaker_name, date = (speaker.name if speaker else "Samuel Kouadio"), timezone.localdate()
    else:
        speaker_name, date = (video.speaker.name if video.speaker else ""), video.event_date

    if not sample and video.title:
        title = video.title
    else:
        title = template.render_title(
            titre=(video.subject if not sample else "") or SAMPLE_TITLE, orateur=speaker_name, date=date
        )
    footer = template.description_footer.content.strip() if template.description_footer else ""
    if video is not None and video.description:
        description = video.description
    else:
        description = truncate("\n\n".join(p for p in [SAMPLE_SUMMARY, footer] if p), 5000)
    if video is not None and video.tags:
        tags = video.tag_list()
    else:
        tags = SAMPLE_TAGS + template.fixed_tag_list()
    short = video.shorts.exclude(subtitle_text="").first() if video is not None else None

    library = Asset.objects.filter(kind__in=[Asset.Kind.MUSIC, Asset.Kind.JINGLE, Asset.Kind.FONT])
    return {
        "template": template,
        "video": video,
        "sample": sample,
        "timeline": [
            {**_asset(template.intro, "Intro", "Vidéo jouée avant le culte."),
             "music": _asset(template.intro_audio, "Audio de l'intro")},
            {"label": "Culte", "content": True, "seconds": _content_seconds(video)},
            {**_asset(template.outro, "Outro", "Vidéo jouée après le culte."),
             "music": _asset(template.outro_audio, "Audio de l'outro")},
        ],
        "visuals": [
            _asset(template.background, "Fond horizontal (16:9)"),
            _asset(template.background_vertical, "Fond vertical des Shorts (9:16)"),
            _asset(template.logo, "Logo", f"Position : {template.get_logo_position_display().lower()}."),
        ],
        "background": _asset(template.background, "Fond"),
        "background_vertical": _asset(template.background_vertical, "Fond vertical"),
        "logo": _asset(template.logo, "Logo"),
        "title": title,
        "title_length": len(title),
        "description": description,
        "footer": footer,
        "tags": tags,
        "subtitle": short.subtitle_text if short else SAMPLE_SUBTITLE,
        "short_title": short.title if short else "",
        "library_assets": [_asset(asset, asset.get_kind_display()) for asset in library],
    }
