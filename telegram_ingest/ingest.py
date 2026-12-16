"""Du canal Telegram au dépôt Kodesh, en trois temps :

1. `record_updates` : chaque audio posté dans le canal (fichier audio, note vocale ou
   document audio) est noté, une seule fois même si Telegram le renvoie ;
2. `download_pending` : les audios notés sont copiés dans le dossier des médias ;
3. `close_idle` : quand plus rien n'est arrivé depuis le délai choisi, les audios
   téléchargés deviennent un dépôt, analysé comme un dépôt fait à la main (les deux
   téléphones peuvent donc poster l'un après l'autre).
"""
import datetime
import logging
import mimetypes
import os
from pathlib import Path, PurePath

from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from ai import services as ai_services
from ai.models import AITask
from processing.tasks import analyze_batch
from productions import journal
from productions.forms import AUDIO_EXTENSIONS
from productions.models import Batch, SourceFile, source_upload_to

from .client import TelegramError
from .models import TelegramFile, TelegramSettings, telegram_upload_to

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
_MIME_EXTENSIONS = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
                    "audio/aac": ".aac", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/flac": ".flac",
                    "audio/opus": ".opus", "audio/amr": ".amr"}


def matches_channel(chat, channel):
    """Le message vient-il du canal réglé (identifiant numérique ou @nom) ?"""
    channel = (channel or "").strip()
    if not channel or not chat:
        return False
    if channel.startswith("@"):
        return (chat.get("username") or "").lower() == channel[1:].lower()
    try:
        return int(channel) == chat.get("id")
    except ValueError:
        return False


def _extension(mime_type):
    return _MIME_EXTENSIONS.get(mime_type or "") or mimetypes.guess_extension(mime_type or "") or ".audio"


def extract_audio(post):
    """L'audio d'une publication (dict prêt pour TelegramFile), ou None s'il n'y en a pas."""
    message_id = post["message_id"]
    if post.get("audio"):
        media = post["audio"]
        name = media.get("file_name") or f"Telegram {message_id}{_extension(media.get('mime_type'))}"
    elif post.get("voice"):
        media = post["voice"]
        name = f"Telegram {message_id}{_extension(media.get('mime_type') or 'audio/ogg')}"
    elif post.get("document"):
        media = post["document"]
        name = media.get("file_name") or ""
        mime = media.get("mime_type") or ""
        if PurePath(name.lower()).suffix not in AUDIO_EXTENSIONS and not mime.startswith("audio/"):
            return None
        name = name or f"Telegram {message_id}{_extension(mime)}"
    else:
        return None
    return {
        "chat_id": post["chat"]["id"],
        "message_id": message_id,
        "file_id": media["file_id"],
        "file_unique_id": media["file_unique_id"],
        "file_name": PurePath(name).name[:200],
        "mime_type": (media.get("mime_type") or "")[:100],
        "size_bytes": media.get("file_size") or 0,
        "caption": post.get("caption") or "",
        "author": (post.get("author_signature") or "")[:255],
        "posted_at": datetime.datetime.fromtimestamp(post["date"], tz=datetime.timezone.utc),
    }


def record_updates(updates, config):
    """Note les audios des mises à jour reçues et avance le curseur. Renvoie les fichiers notés."""
    created = []
    for update in updates:
        config.last_update_id = max(config.last_update_id, update["update_id"] + 1)
        post = update.get("channel_post")
        if not post or not matches_channel(post.get("chat"), config.channel):
            continue
        values = extract_audio(post)
        if values is None:
            continue
        item, is_new = TelegramFile.objects.get_or_create(file_unique_id=values.pop("file_unique_id"),
                                                          defaults=values)
        if is_new:
            created.append(item)
            logger.info("Telegram : audio reçu, %s (message %s).", item.file_name, item.message_id)
    config.save(update_fields=["last_update_id"])
    return created


def download_pending(client):
    """Copie dans les médias les audios notés et pas encore téléchargés."""
    done = []
    for item in TelegramFile.objects.filter(status=TelegramFile.Status.PENDING).order_by("posted_at"):
        name = default_storage.get_available_name(telegram_upload_to(item, item.file_name))
        full_path = Path(default_storage.path(name))
        full_path.parent.mkdir(parents=True, exist_ok=True)
        item.attempts += 1
        try:
            with full_path.open("wb") as destination:
                shared = client.download(item.file_id, destination)
        except (TelegramError, OSError) as exc:
            full_path.unlink(missing_ok=True)
            item.error = str(exc)
            if item.attempts >= MAX_ATTEMPTS:
                item.status = TelegramFile.Status.ERROR
            item.save(update_fields=["attempts", "error", "status"])
            logger.warning("Telegram : échec du téléchargement de %s (%s).", item.file_name, exc)
            continue
        if shared is not None:
            # Le serveur Bot API garde sinon chaque fichier sur son disque.
            try:
                shared.unlink()
            except OSError:
                pass
        item.file.name = name
        item.size_bytes = full_path.stat().st_size
        item.status = TelegramFile.Status.DOWNLOADED
        item.error = ""
        item.save(update_fields=["file", "size_bytes", "status", "error", "attempts"])
        done.append(item)
    return done


def _engine(config):
    engine = config.transcription_engine
    if engine == Batch.TranscriptionEngine.OPENROUTER and not ai_services.is_ready(AITask.Key.TRANSCRIPTION):
        return Batch.TranscriptionEngine.LOCAL
    return engine


def close_idle(config, client=None, *, now=None, force=False):
    """Réunit en un dépôt les audios téléchargés, si le canal est calme depuis le délai réglé.

    `force` crée le dépôt sans attendre (action de l'admin). Renvoie le dépôt créé, ou None.
    """
    waiting = TelegramFile.objects.filter(status=TelegramFile.Status.DOWNLOADED, batch__isnull=True)
    if not waiting.exists() or not config.template_id or not config.deposit_user_id:
        return None
    if not force:
        if TelegramFile.objects.filter(status=TelegramFile.Status.PENDING).exists():
            return None  # un téléchargement est en cours : il rejoindra ce dépôt
        last = TelegramFile.objects.order_by("-received_at").values_list("received_at", flat=True).first()
        if last and (now or timezone.now()) - last < datetime.timedelta(minutes=config.idle_minutes):
            return None

    items = list(waiting.order_by("posted_at", "message_id"))
    first_post = timezone.localtime(items[0].posted_at)
    with transaction.atomic():
        batch = Batch.objects.create(
            template_id=config.template_id, created_by_id=config.deposit_user_id, transcription_engine=_engine(config),
            label=f"Telegram · {first_post:%d/%m/%Y}",
        )
        total = 0
        for item in items:
            source = SourceFile.objects.create(batch=batch, original_name=item.file_name, size_bytes=item.size_bytes)
            name = default_storage.get_available_name(source_upload_to(source, item.file_name))
            target = Path(default_storage.path(name))
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(default_storage.path(item.file.name), target)  # même disque : déplacé, pas recopié
            source.file.name = name
            source.save(update_fields=["file"])
            item.batch, item.source, item.status, item.file = batch, source, TelegramFile.Status.DEPOSITED, ""
            item.save(update_fields=["batch", "source", "status", "file"])
            total += item.size_bytes
        authors = sorted({item.author for item in items if item.author})
        size = f"{total / 1_000_000:.1f}".replace(".", ",")
        journal.note(batch, f"{len(items)} fichier(s) reçu(s) depuis le canal Telegram, {size} Mo"
                            f"{', postés par ' + ', '.join(authors) if authors else ''}. "
                            f"Transcription : {batch.engine_phrase}.")
        transaction.on_commit(lambda: analyze_batch.delay(batch.pk))
    logger.info("Telegram : dépôt %s créé avec %s fichier(s).", batch.pk, len(items))

    if config.announce_in_channel and client is not None:
        try:
            client.send_message(items[0].chat_id,
                                f"{len(items)} audio(s) reçu(s) : le dépôt est créé dans Kodesh, l'analyse démarre.")
        except TelegramError as exc:
            logger.warning("Telegram : annonce impossible dans le canal (%s).", exc)
    return batch


def poll_once(client, config, wait=50):
    """Un tour d'écoute : nouvelles publications, téléchargements, puis dépôt si le canal est calme."""
    updates = client.get_updates(config.last_update_id or None, wait=wait)
    record_updates(updates, config)
    download_pending(client)
    TelegramSettings.objects.filter(pk=config.pk).update(last_poll_at=timezone.now(), last_error="")
    return close_idle(config, client)
