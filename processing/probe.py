"""Lecture des caractéristiques techniques d'un fichier avec ffprobe."""
import datetime
import json
import subprocess
from dataclasses import dataclass


class ProbeError(Exception):
    pass


@dataclass(frozen=True)
class AudioInfo:
    duration_seconds: float | None
    codec: str
    sample_rate: int | None
    channels: int | None
    bit_rate: int | None
    creation_time: datetime.datetime | None
    # Piste image (rushes) : absente pour un audio, même s'il porte une pochette.
    has_video: bool = False
    width: int | None = None
    height: int | None = None


def probe(path, *, timeout=60):
    try:
        completed = subprocess.run(
            [
                "ffprobe", "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path),
            ],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise ProbeError("ffprobe est introuvable : installez ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("ffprobe n'a pas répondu à temps.") from exc
    if completed.returncode != 0:
        raise ProbeError(completed.stderr.strip() or "Fichier illisible.")

    data = json.loads(completed.stdout or "{}")
    streams = data.get("streams") or []
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if not audio:
        raise ProbeError("Aucune piste audio dans ce fichier.")
    images = [s for s in streams if _is_moving_picture(s)]
    stream, fmt = audio[0], data.get("format") or {}
    image = images[0] if images else {}
    tags = {**(fmt.get("tags") or {}), **(stream.get("tags") or {})}

    return AudioInfo(
        duration_seconds=_to_float(stream.get("duration") or fmt.get("duration")),
        codec=stream.get("codec_name", ""),
        sample_rate=_to_int(stream.get("sample_rate")),
        channels=_to_int(stream.get("channels")),
        bit_rate=_to_int(stream.get("bit_rate") or fmt.get("bit_rate")),
        creation_time=_to_datetime(tags.get("creation_time")),
        has_video=bool(images),
        width=_to_int(image.get("width")),
        height=_to_int(image.get("height")),
    )


def _is_moving_picture(stream):
    """Une vraie piste vidéo, pas la pochette d'un MP3 ou d'un M4A (image jointe)."""
    if stream.get("codec_type") != "video":
        return False
    return not (stream.get("disposition") or {}).get("attached_pic")


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed
