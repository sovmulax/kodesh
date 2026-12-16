"""Réception depuis Telegram, avec un faux serveur Bot API (httpx.MockTransport)."""
import datetime
import json
import shutil
import tempfile
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

import httpx
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import roles
from productions.models import Batch, BatchLogEntry, SourceFile
from productions.tests import factories

from . import ingest
from .client import TelegramClient, TelegramError
from .models import TelegramFile, TelegramSettings

CHANNEL_ID = -1001234567890
POSTED = 1_765_000_000  # horodatage Unix des publications


def post(message_id, *, chat_id=CHANNEL_ID, username="cultes", **media):
    return {"message_id": message_id, "date": POSTED + message_id, "author_signature": "Paul",
            "chat": {"id": chat_id, "type": "channel", "title": "Cultes", "username": username}, **media}


def audio(unique, name="Voice 001.m4a", size=6, mime="audio/mp4"):
    return {"file_id": f"id-{unique}", "file_unique_id": unique, "file_name": name, "mime_type": mime,
            "file_size": size}


class FakeBotAPI:
    """Répond comme le serveur Bot API : mises à jour, getFile, téléchargement, sendMessage."""

    def __init__(self, files_dir=None):
        self.updates = []
        self.contents = {}  # file_id -> octets
        self.files_dir = files_dir  # mode --local : getFile renvoie un chemin absolu
        self.sent = []
        self.calls = []

    def handler(self, request):
        path = request.url.path
        if "/file/bot" in path:
            file_id = path.rsplit("/", 1)[-1]
            return httpx.Response(200, content=self.contents[file_id])
        method = path.rsplit("/", 1)[-1]
        params = json.loads(request.content or b"{}")
        self.calls.append((method, params))
        if method == "getUpdates":
            offset = params.get("offset") or 0
            return self.ok([u for u in self.updates if u["update_id"] >= offset])
        if method == "getFile":
            file_id = params["file_id"]
            if file_id not in self.contents:
                return httpx.Response(400, json={"ok": False, "description": "Bad Request: file not found"})
            if self.files_dir:
                local = Path(self.files_dir) / file_id
                local.write_bytes(self.contents[file_id])
                return self.ok({"file_id": file_id, "file_path": str(local)})
            return self.ok({"file_id": file_id, "file_path": file_id})
        if method == "sendMessage":
            self.sent.append(params)
            return self.ok({"message_id": 999})
        if method == "getMe":
            return self.ok({"id": 42, "username": "kodesh_bot"})
        return httpx.Response(404, json={"ok": False, "description": "Not Found"})

    @staticmethod
    def ok(result):
        return httpx.Response(200, json={"ok": True, "result": result})

    def add(self, update_id, message):
        self.updates.append({"update_id": update_id, "channel_post": message})

    def client(self):
        return TelegramClient("123:secret", "http://bot-api:8081", transport=httpx.MockTransport(self.handler))


class TelegramTestCase(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media, TELEGRAM_BOT_TOKEN="123:secret",
                                     OPENROUTER_API_KEY="", OPENROUTER_SIMULATION=False)
        override.enable()
        self.addCleanup(override.disable)
        self.user = factories.member("telegram")
        self.template = factories.template()
        self.config = TelegramSettings.load()
        self.config.is_enabled = True
        self.config.channel = str(CHANNEL_ID)
        self.config.template = self.template
        self.config.deposit_user = self.user
        self.config.save()
        self.api = FakeBotAPI()
        self.bot = self.api.client()
        self.addCleanup(self.bot.close)
        patcher = mock.patch("telegram_ingest.ingest.analyze_batch")
        self.analyze = patcher.start()
        self.addCleanup(patcher.stop)

    def poll(self, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            return ingest.poll_once(self.bot, self.config, wait=0, **kwargs)

    def later(self, minutes):
        return timezone.now() + datetime.timedelta(minutes=minutes)


class ExtractTests(TestCase):
    def test_audio_voice_and_audio_documents_are_kept(self):
        self.assertEqual(ingest.extract_audio(post(1, audio=audio("a")))["file_name"], "Voice 001.m4a")
        voice = ingest.extract_audio(post(2, voice={"file_id": "v", "file_unique_id": "v", "mime_type": "audio/ogg"}))
        self.assertEqual(voice["file_name"], "Telegram 2.ogg")
        document = ingest.extract_audio(post(3, document={"file_id": "d", "file_unique_id": "d",
                                                          "file_name": "culte.MP3"}))
        self.assertEqual(document["file_name"], "culte.MP3")

    def test_other_publications_are_ignored(self):
        self.assertIsNone(ingest.extract_audio(post(1, text="Bonjour")))
        self.assertIsNone(ingest.extract_audio(post(2, document={"file_id": "d", "file_unique_id": "d",
                                                                 "file_name": "programme.pdf",
                                                                 "mime_type": "application/pdf"})))
        self.assertIsNone(ingest.extract_audio(post(3, photo=[{"file_id": "p", "file_unique_id": "p"}])))

    def test_a_file_name_cannot_climb_out_of_its_folder(self):
        item = ingest.extract_audio(post(1, audio=audio("a", name="../../etc/passwd.mp3")))
        self.assertEqual(item["file_name"], "passwd.mp3")

    def test_the_channel_is_matched_by_id_or_public_name(self):
        chat = {"id": CHANNEL_ID, "username": "Cultes"}
        self.assertTrue(ingest.matches_channel(chat, str(CHANNEL_ID)))
        self.assertTrue(ingest.matches_channel(chat, "@cultes"))
        self.assertFalse(ingest.matches_channel(chat, "@autre"))
        self.assertFalse(ingest.matches_channel(chat, "-100999"))
        self.assertFalse(ingest.matches_channel(chat, ""))


class ReceptionTests(TelegramTestCase):
    def test_audios_of_the_channel_are_downloaded_and_wait_for_the_deposit(self):
        self.api.contents = {"id-a": b"audio-a", "id-b": b"audio-b"}
        self.api.add(10, post(1, audio=audio("a", "Voice 001.m4a")))
        self.api.add(11, post(2, audio=audio("b", "Voice 002.m4a")))
        self.api.add(12, post(3, chat_id=-100555, audio=audio("c")))  # un autre canal
        self.api.add(13, post(4, text="Le culte commence à 10 h"))

        self.assertIsNone(self.poll())

        files = TelegramFile.objects.order_by("message_id")
        self.assertEqual([f.file_name for f in files], ["Voice 001.m4a", "Voice 002.m4a"])
        self.assertTrue(all(f.status == TelegramFile.Status.DOWNLOADED for f in files))
        self.assertEqual(Path(files[0].file.path).read_bytes(), b"audio-a")
        self.assertEqual(TelegramSettings.load().last_update_id, 14)
        self.assertFalse(Batch.objects.exists())

    def test_the_cursor_moves_on_so_telegram_does_not_resend_the_same_posts(self):
        self.api.contents = {"id-a": b"a"}
        self.api.add(10, post(1, audio=audio("a")))
        self.poll()
        self.poll()
        offsets = [params.get("offset") for method, params in self.api.calls if method == "getUpdates"]
        self.assertEqual(offsets, [None, 11])
        self.assertEqual(TelegramFile.objects.count(), 1)

    def test_a_file_posted_twice_is_received_once(self):
        self.api.contents = {"id-a": b"a"}
        self.api.add(10, post(1, audio=audio("a")))
        self.api.add(11, post(2, audio=audio("a")))
        self.poll()
        self.assertEqual(TelegramFile.objects.count(), 1)

    def test_with_the_local_server_the_shared_file_is_copied_then_removed(self):
        shared = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, shared, ignore_errors=True)
        self.api.files_dir = shared
        self.api.contents = {"id-a": b"gros-audio"}
        self.api.add(10, post(1, audio=audio("a")))
        self.poll()
        item = TelegramFile.objects.get()
        self.assertEqual(Path(item.file.path).read_bytes(), b"gros-audio")
        self.assertFalse((Path(shared) / "id-a").exists())

    def test_a_failed_download_is_retried_then_given_up(self):
        self.api.add(10, post(1, audio=audio("a")))  # aucun contenu : getFile échoue
        for _ in range(ingest.MAX_ATTEMPTS):
            self.poll()
        item = TelegramFile.objects.get()
        self.assertEqual(item.status, TelegramFile.Status.ERROR)
        self.assertIn("file not found", item.error)
        self.assertEqual(item.attempts, ingest.MAX_ATTEMPTS)


class DepositTests(TelegramTestCase):
    def receive(self, *names):
        for number, name in enumerate(names, start=1):
            self.api.contents[f"id-{number}"] = f"audio-{number}".encode()
            self.api.add(100 + number, post(number, audio=audio(str(number), name)))
        self.poll()

    def test_the_deposit_waits_until_the_channel_is_quiet(self):
        self.receive("Voice 001.m4a")
        self.assertIsNone(ingest.close_idle(self.config, now=self.later(29)))
        self.assertFalse(Batch.objects.exists())

    def test_after_the_delay_the_audios_become_one_analyzed_deposit(self):
        self.receive("Voice 001.m4a", "Voice 002.m4a")
        with self.captureOnCommitCallbacks(execute=True):
            batch = ingest.close_idle(self.config, now=self.later(31))

        self.assertEqual(batch.template, self.template)
        self.assertEqual(batch.created_by, self.user)
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.LOCAL)
        self.assertTrue(batch.label.startswith("Telegram · "))
        sources = list(batch.sources.order_by("original_name"))
        self.assertEqual([s.original_name for s in sources], ["Voice 001.m4a", "Voice 002.m4a"])
        self.assertEqual(Path(sources[0].file.path).read_bytes(), b"audio-1")
        self.assertTrue(sources[0].file.name.startswith(f"sources/{batch.pk}/"))
        self.analyze.delay.assert_called_once_with(batch.pk)
        self.assertTrue(BatchLogEntry.objects.filter(batch=batch, message__contains="canal Telegram").exists())
        self.assertTrue(all(f.status == TelegramFile.Status.DEPOSITED and f.batch == batch
                            for f in TelegramFile.objects.all()))
        self.assertFalse(any(Path(self.media, "telegram").rglob("*.m4a")))

    def test_files_posted_after_a_deposit_start_a_new_one(self):
        self.receive("Voice 001.m4a")
        first = ingest.close_idle(self.config, now=self.later(31))
        self.api.contents["id-9"] = b"x"
        self.api.add(200, post(9, audio=audio("9", "Voice 003.m4a")))
        self.poll()
        second = ingest.close_idle(self.config, now=self.later(31))
        self.assertNotEqual(first, second)
        self.assertEqual(second.sources.get().original_name, "Voice 003.m4a")

    def test_fast_transcription_falls_back_to_the_server_when_openrouter_is_not_ready(self):
        self.config.transcription_engine = Batch.TranscriptionEngine.OPENROUTER
        self.config.save()
        self.receive("Voice 001.m4a")
        batch = ingest.close_idle(self.config, now=self.later(31))
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.LOCAL)

    def test_the_bot_can_announce_the_deposit_in_the_channel(self):
        self.config.announce_in_channel = True
        self.config.save()
        self.receive("Voice 001.m4a")
        ingest.close_idle(self.config, self.bot, now=self.later(31))
        self.assertEqual(self.api.sent[0]["chat_id"], CHANNEL_ID)
        self.assertIn("1 audio(s) reçu(s)", self.api.sent[0]["text"])

    def test_an_administrator_can_deposit_without_waiting(self):
        self.receive("Voice 001.m4a")
        self.client.force_login(factories.administrator())
        item = TelegramFile.objects.get()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("admin:telegram_ingest_telegramfile_changelist"),
                                        {"action": "deposit_now", "_selected_action": [item.pk]}, follow=True)
        self.assertContains(response, "créé, l&#x27;analyse démarre")
        self.assertEqual(SourceFile.objects.count(), 1)


class SettingsTests(TestCase):
    def test_the_settings_say_what_is_missing(self):
        with override_settings(TELEGRAM_BOT_TOKEN=""):
            missing = TelegramSettings.load().missing
        self.assertEqual(missing, ["TELEGRAM_BOT_TOKEN n'est pas défini", "aucun canal", "aucun modèle",
                                   "aucun compte de dépôt"])

    def test_there_is_only_one_settings_row(self):
        TelegramSettings(channel="@a").save()
        TelegramSettings(channel="@b").save()
        self.assertEqual(TelegramSettings.objects.get().channel, "@b")

    def test_administrators_manage_telegram_members_do_not(self):
        admin = Group.objects.get(name=roles.ADMIN)
        member = Group.objects.get(name=roles.MEMBER)
        self.assertTrue(admin.permissions.filter(content_type__app_label="telegram_ingest").exists())
        self.assertFalse(member.permissions.filter(content_type__app_label="telegram_ingest").exists())


class ClientTests(TestCase):
    def test_an_api_refusal_raises_without_leaking_the_token(self):
        api = FakeBotAPI()
        client = api.client()
        with self.assertRaises(TelegramError) as caught:
            client.call("unknownMethod")
        self.assertNotIn("secret", str(caught.exception))

    def test_an_unreachable_server_raises_without_leaking_the_token(self):
        def refuse(request):
            raise httpx.ConnectError(f"cannot reach {request.url}")

        client = TelegramClient("123:secret", "http://bot-api:8081", transport=httpx.MockTransport(refuse))
        with self.assertRaises(TelegramError) as caught:
            client.get_me()
        self.assertNotIn("secret", str(caught.exception))

    def test_download_over_http_with_the_public_api(self):
        api = FakeBotAPI()
        api.contents = {"f": b"contenu"}
        out = BytesIO()
        self.assertIsNone(api.client().download("f", out))
        self.assertEqual(out.getvalue(), b"contenu")


class CommandTests(TestCase):
    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_check_without_token_fails_clearly(self):
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, "TELEGRAM_BOT_TOKEN"):
            call_command("telegram_listen", "--check")

    @override_settings(TELEGRAM_BOT_TOKEN="123:secret")
    def test_check_reports_what_is_left_to_set(self):
        api = FakeBotAPI()
        out, err = StringIO(), StringIO()
        with mock.patch("telegram_ingest.management.commands.telegram_listen.TelegramClient",
                        return_value=api.client()):
            call_command("telegram_listen", "--check", stdout=out, stderr=err)
        self.assertIn("@kodesh_bot", out.getvalue())
        self.assertIn("À régler : aucun canal.", err.getvalue())
