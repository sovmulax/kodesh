import datetime
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import skipUnless

from unittest import mock

from django.core.files import File
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.models import User
from library.models import ProductionTemplate
from productions.models import Batch, SourceFile, Video

from . import filename_hints
from .probe import probe
from .tasks import analyze_batch

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_wav(path, seconds=1.0, frequency=440):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={frequency}:duration={seconds}",
         "-ar", "48000", "-ac", "1", str(path)],
        check=True,
    )


class FilenameHintsTests(SimpleTestCase):
    def test_android_datetime(self):
        hints = filename_hints.parse("20261201_093512.m4a")
        self.assertEqual(hints.pattern, filename_hints.DATETIME)
        self.assertEqual(hints.recorded_at, datetime.datetime(2026, 12, 1, 9, 35, 12))

    def test_prefixed_datetime(self):
        hints = filename_hints.parse("Recording_2026-12-01 09-35-12.m4a")
        self.assertEqual(hints.recorded_at, datetime.datetime(2026, 12, 1, 9, 35, 12))

    def test_whatsapp_is_reception_not_recording(self):
        hints = filename_hints.parse("AUD-20261201-WA0003.mp3")
        self.assertEqual(hints.pattern, filename_hints.WHATSAPP)
        self.assertEqual(hints.received_on, datetime.date(2026, 12, 1))
        self.assertEqual(hints.sequence, 3)
        self.assertIsNone(hints.recorded_at)
        self.assertEqual(filename_hints.parse("PTT-20261201-WA0012.opus").sequence, 12)

    def test_numbered(self):
        self.assertEqual(filename_hints.parse("Voice 001.m4a").sequence, 1)
        self.assertEqual(filename_hints.parse("Enregistrement 12.m4a").sequence, 12)
        self.assertEqual(filename_hints.parse("New Recording 7.m4a").pattern, filename_hints.NUMBERED)

    def test_manual(self):
        hints = filename_hints.parse("culte dimanche.mp3")
        self.assertEqual(hints.pattern, filename_hints.MANUAL)
        self.assertIsNone(hints.sequence)

    def test_invalid_date_is_ignored(self):
        self.assertEqual(filename_hints.parse("20261399_999999.m4a").pattern, filename_hints.MANUAL)


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class ProbeTests(SimpleTestCase):
    def test_reads_audio_properties(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            make_wav(path, seconds=1.5)
            info = probe(path)
        self.assertAlmostEqual(info.duration_seconds, 1.5, places=1)
        self.assertEqual(info.sample_rate, 48000)
        self.assertEqual(info.channels, 1)
        self.assertEqual(info.codec, "pcm_s16le")


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class AnalyzeBatchTests(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.user = User.objects.create_user("membre", password="x")
        self.template = ProductionTemplate.objects.create(name="Culte du dimanche")
        self.batch = Batch.objects.create(template=self.template, created_by=self.user)

    def add_source(self, name, frequency=440):
        tmp = Path(self.media.name) / f"tmp-{name}"
        make_wav(tmp, seconds=1, frequency=frequency)
        with tmp.open("rb") as fh:
            return SourceFile.objects.create(batch=self.batch, file=File(fh, name=name), original_name=name)

    def test_reads_hints_flags_duplicates_and_starts_listening(self):
        first = self.add_source("20261201_093512.wav", frequency=440)
        second = self.add_source("Voice 002.wav", frequency=440)  # même contenu : doublon
        third = self.add_source("AUD-20261201-WA0003.wav", frequency=880)

        with mock.patch("ai.tasks.transcribe_batch") as transcribe, self.captureOnCommitCallbacks(execute=True):
            analyze_batch(self.batch.pk)

        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, Batch.Status.TRANSCRIBING)
        transcribe.apply_async.assert_called_once_with(args=[self.batch.pk], queue="transcription")
        log = list(self.batch.log_entries.values_list("message", flat=True))
        self.assertTrue(log[0].startswith("Lecture de 3 fichier(s)"), log)
        self.assertIn("Voice 002.wav : même contenu que 20261201_093512.wav, il ne sera pas transcrit une seconde fois.", log)
        self.assertIn("Date du culte déduite des fichiers : 01/12/2026.", log)
        first.refresh_from_db(); second.refresh_from_db(); third.refresh_from_db()
        self.assertEqual(first.name_pattern, filename_hints.DATETIME)
        self.assertIsNotNone(first.name_recorded_at)
        self.assertEqual(second.name_sequence, 2)
        self.assertEqual(third.name_received_on, datetime.date(2026, 12, 1))
        self.assertAlmostEqual(first.duration_seconds, 1.0, places=1)
        self.assertEqual(second.duplicate_of, first)
        self.assertIsNone(third.duplicate_of)

        video = Video.objects.get(batch=self.batch)
        self.assertEqual(video.status, Video.Status.ANALYZING, "la vidéo attend la fin de l'écoute")
        self.assertEqual(video.event_date, datetime.date(2026, 12, 1), "date du culte tirée du nom des fichiers")

        with mock.patch("ai.tasks.transcribe_batch"):
            analyze_batch(self.batch.pk)  # relancer l'analyse ne crée pas de seconde vidéo
        self.assertEqual(Video.objects.filter(batch=self.batch).count(), 1)

    def test_fast_transcription_goes_to_the_ai_queue(self):
        self.batch.transcription_engine = Batch.TranscriptionEngine.OPENROUTER
        self.batch.save()
        self.add_source("20261201_093512.wav")
        with mock.patch("ai.tasks.transcribe_batch") as transcribe, self.captureOnCommitCallbacks(execute=True):
            analyze_batch(self.batch.pk)
        transcribe.apply_async.assert_called_once_with(args=[self.batch.pk], queue="ai")

    @override_settings(TRANSCRIPTION_ENABLED=False)
    def test_without_transcription_the_video_is_ready_to_validate(self):
        self.add_source("20261201_093512.wav")
        analyze_batch(self.batch.pk)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, Batch.Status.ANALYZED)
        video = Video.objects.get(batch=self.batch)
        self.assertEqual(video.status, Video.Status.TO_VALIDATE)
        self.assertTrue(video.events.filter(action="created").exists())

    def test_unreadable_file_marks_batch_in_error(self):
        bad = Path(self.media.name) / "bad.m4a"
        bad.write_bytes(b"pas un fichier audio")
        with bad.open("rb") as fh:
            SourceFile.objects.create(batch=self.batch, file=File(fh, name="bad.m4a"), original_name="bad.m4a")
        analyze_batch(self.batch.pk)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, Batch.Status.ERROR)
        self.assertIn("bad.m4a", self.batch.error_message)
        self.assertFalse(Video.objects.filter(batch=self.batch).exists())
