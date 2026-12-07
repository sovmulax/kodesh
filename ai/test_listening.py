import datetime
import shutil
import tempfile
from decimal import Decimal
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.utils import timezone

from library.models import Speaker
from productions import journal
from productions.models import Batch, SourceFile, Video
from productions.tests import factories

from . import listening
from .models import AIUsage
from .remote_transcription import RemoteTranscription, Usage
from .tasks import transcribe_batch

TRANSCRIPTS = {
    "salle.m4a": "J'invite le pasteur Samuel Kouadio. Le thème de ce matin est : la grâce qui relève. "
    "Lisons Romains 5, verset 20. La grâce, encore la grâce, toujours la grâce.",
    "chorale.opus": "Bonsoir les choristes, la répétition de samedi est avancée, apportez vos partitions.",
}


def fake_backend(path):
    for name, text in TRANSCRIPTS.items():
        if name.split(".")[0] in path:
            return text, [{"start": 0.0, "end": 10.0, "text": text}]
    raise RuntimeError("moteur de transcription indisponible")


@override_settings(TRANSCRIPTION_BACKEND="ai.test_listening.fake_backend", OPENROUTER_API_KEY="")
class ListeningTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.pastor = Speaker.objects.create(name="Samuel Kouadio", role="Pasteur")
        user = factories.member()
        self.batch = Batch.objects.create(template=factories.template(), created_by=user, status=Batch.Status.TRANSCRIBING)
        self.video = Video.objects.create(
            batch=self.batch, template=self.batch.template, created_by=user, event_date=datetime.date(2026, 12, 6)
        )

    def add(self, name, **fields):
        source = SourceFile(batch=self.batch, original_name=name, duration_seconds=12, **fields)
        source.file.save(name, ContentFile(b"audio"), save=False)
        source.save()
        return source

    def test_listening_finds_theme_references_and_speaker(self):
        self.add("salle.m4a", name_recorded_at=timezone.make_aware(datetime.datetime(2026, 12, 6, 10, 0)))
        chorale = self.add("chorale.opus", name_received_on=datetime.date(2026, 12, 5))
        transcribe_batch(self.batch.pk)

        self.batch.refresh_from_db()
        self.video.refresh_from_db()
        chorale.refresh_from_db()
        self.assertEqual(self.batch.status, Batch.Status.ANALYZED)
        self.assertEqual(self.video.status, Video.Status.TO_VALIDATE)
        self.assertEqual(self.video.theme, "La grâce qui relève")
        self.assertEqual(self.video.bible_references, "Romains 5:20")
        self.assertEqual(self.video.speaker, self.pastor)
        self.assertIsNone(chorale.video_id, "reçu la veille : il ne fait pas partie de ce culte")
        self.assertNotIn("partitions", self.video.transcript)
        self.assertEqual(self.batch.videos.count(), 1)
        event = self.video.events.get(action="transcribed")
        self.assertIn("Thème repéré : La grâce qui relève", event.comment)
        self.assertFalse(self.video.events.filter(action="ai_generated").exists(), "IA non configurée")

    def test_a_theme_written_by_the_team_is_kept(self):
        self.add("salle.m4a")
        Video.objects.filter(pk=self.video.pk).update(theme="Relevés par la grâce")
        transcribe_batch(self.batch.pk)
        self.video.refresh_from_db()
        self.assertEqual(self.video.theme, "Relevés par la grâce")

    def test_transcription_failure_does_not_block_the_team(self):
        source = self.add("inconnu.m4a")
        with self.assertLogs("ai.listening", level="ERROR"):
            transcribe_batch(self.batch.pk)
        source.refresh_from_db()
        self.video.refresh_from_db()
        self.assertIn("indisponible", source.transcription_error)
        self.assertEqual(self.video.status, Video.Status.TO_VALIDATE)
        self.assertIn("inconnu.m4a", self.video.events.get(action="transcription_failed").comment)

    def test_off_topic_file_is_flagged(self):
        long_text = "La grâce de Dieu relève celui qui tombe. " * 12
        other = "Le parking sera fermé samedi pour travaux, merci de garer vos voitures rue voisine. " * 8
        first, second, third = self.add("a.m4a"), self.add("b.m4a"), self.add("c.m4a")
        for source, text in ((first, long_text), (second, long_text), (third, other)):
            source.video = self.video
            source.transcript = text
            source.theme_hints = listening.themes.analyze(text).to_dict()
            source.transcribed_at = timezone.now()
            source.save()
        listening.assemble_video(self.video)
        for source in (first, second, third):
            source.refresh_from_db()
        self.assertNotIn("hors_sujet", first.theme_hints)
        self.assertIn("hors_sujet", third.theme_hints)
        self.assertIn("parking", self.video.transcript, "signalé seulement : l'équipe décide")

    def test_the_video_gets_a_provisional_timeline_for_shorts(self):
        first = self.add("a.m4a", name_recorded_at=timezone.make_aware(datetime.datetime(2026, 12, 6, 10, 0)))
        second = self.add("b.m4a", name_recorded_at=timezone.make_aware(datetime.datetime(2026, 12, 6, 10, 30)))
        for source, text in ((first, "La grâce de Dieu relève."), (second, "Amen, que Dieu vous bénisse.")):
            source.video = self.video
            source.transcript = text
            source.transcript_segments = [{"start": 1.0, "end": 5.0, "text": text,
                                           "words": [{"start": 1.0, "end": 1.5, "word": text.split()[0]}]}]
            source.transcribed_at = timezone.now()
            source.save()
        listening.assemble_video(self.video)
        self.video.refresh_from_db()
        starts = [(seg["start"], seg["end"], seg["words"][0]["start"]) for seg in self.video.transcript_segments]
        self.assertEqual(starts, [(1.0, 5.0, 1.0), (13.0, 17.0, 13.0)], "le second fichier suit le premier (12 s)")

        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.TO_VALIDATE)
        self.client.force_login(self.video.created_by)
        page = self.client.get(f"/videos/{self.video.pk}/?etape=shorts")
        self.assertContains(page, "Proposer des extraits avec l'IA")

    def test_speaker_tie_gives_no_guess(self):
        Speaker.objects.create(name="Paul Mensah", role="Diacre")
        self.assertIsNone(listening.guess_speaker("Samuel Kouadio puis Paul Mensah"))
        self.assertEqual(listening.guess_speaker("Merci pasteur Kouadio. Samuel Kouadio, et Paul Mensah"), self.pastor)


def remote_result(text, *, failed=()):
    """Ce que rend ai.remote_transcription.transcribe pour un fichier de 3 passages."""
    usage = Usage()
    usage.models["openai/whisper-large-v3"] = 3
    usage.seconds, usage.cost = 36.0, Decimal("0.0036")
    segments = [{"start": 0.4, "end": 11.8, "text": text, "words": []}]
    return RemoteTranscription(text=text, segments=segments, usage=usage, chunk_count=3, failed=list(failed))


def answer(result):
    """Doublure de remote_transcription.transcribe_many : chaque fichier rend `result`."""
    def transcribe_many(files, *, on_progress=None, on_done=None):
        for key, _path, _duration in files:
            on_progress(key, 0, result.chunk_count)
            on_progress(key, result.chunk_count, result.chunk_count)
            on_done(key, result, None)
    return transcribe_many


@override_settings(TRANSCRIPTION_BACKEND="ai.test_listening.fake_backend", OPENROUTER_API_KEY="cle-de-test")
class FastTranscriptionTests(TestCase):
    """Dépôt avec la transcription rapide : OpenRouter remplace faster-whisper."""

    def setUp(self):
        journal._last_write.clear()
        self.addCleanup(journal._last_write.clear)
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        Speaker.objects.create(name="Samuel Kouadio", role="Pasteur")
        user = factories.member()
        self.batch = Batch.objects.create(
            template=factories.template(), created_by=user, status=Batch.Status.TRANSCRIBING,
            transcription_engine=Batch.TranscriptionEngine.OPENROUTER,
        )
        self.video = Video.objects.create(batch=self.batch, template=self.batch.template, created_by=user)
        self.source = SourceFile(batch=self.batch, original_name="salle.m4a", duration_seconds=36)
        self.source.file.save("salle.m4a", ContentFile(b"audio"), save=False)
        self.source.save()

    def test_transcribed_by_openrouter_and_counted(self):
        with mock.patch.object(listening.remote_transcription, "transcribe_many",
                               side_effect=answer(remote_result(TRANSCRIPTS["salle.m4a"]))) as remote, \
                mock.patch.object(listening.transcription, "transcribe_file") as local:
            transcribe_batch(self.batch.pk)
        [files] = remote.call_args.args
        self.assertEqual(files, [(self.source.pk, self.source.file.path, 36)])
        local.assert_not_called()
        self.source.refresh_from_db()
        self.assertEqual(self.source.transcription_error, "")
        self.assertIn("Romains 5:20", self.source.hints.reference_list())

        usage = AIUsage.objects.get(task_key="transcription")
        self.assertEqual((usage.video, usage.model, usage.audio_seconds), (self.video, "openai/whisper-large-v3", 36.0))
        self.assertEqual(str(usage.cost), "0.003600")

        messages = list(self.batch.log_entries.values_list("message", flat=True))
        self.assertTrue(messages[0].startswith("Transcription de 1 fichier(s), 36 s d'audio, avec OpenRouter"), messages)
        self.assertTrue(any(m.startswith("salle.m4a : transcrit en ") and "Romains 5:20" in m for m in messages),
                        messages)
        self.assertTrue(any(m.startswith("Vidéo prête à relire.") for m in messages), messages)

    def test_lost_passages_are_reported(self):
        result = remote_result(TRANSCRIPTS["salle.m4a"], failed=[(24.1, 36.0, "Erreur OpenRouter (400) : illisible")])
        with mock.patch.object(listening.remote_transcription, "transcribe_many", side_effect=answer(result)):
            transcribe_batch(self.batch.pk)
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.transcribed_at, "le reste du fichier est gardé")
        self.assertIn("1 passage(s) sur 3 non transcrit(s) (0:24–0:36)", self.source.transcription_error)
        self.assertIn("Transcription incomplète", self.video.events.get(action="transcription_failed").comment)
        line = self.batch.log_entries.get(key=f"transcription:{self.source.pk}")
        self.assertEqual(line.level, "warning")

    def test_refused_key_marks_the_remaining_files(self):
        error = listening.remote_transcription.OpenRouterError("Erreur OpenRouter (402) : crédit insuffisant", status=402)
        with mock.patch.object(listening.remote_transcription, "transcribe_many", side_effect=error), \
                self.assertLogs("ai.listening", "ERROR"):
            transcribe_batch(self.batch.pk)
        self.source.refresh_from_db()
        self.assertIsNone(self.source.transcribed_at)
        self.assertIn("crédit insuffisant", self.source.transcription_error)
        line = self.batch.log_entries.get(key=f"transcription:{self.source.pk}")
        self.assertEqual((line.level, line.progress), ("error", 1.0))
        self.assertFalse(AIUsage.objects.exists())
