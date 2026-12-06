"""Journal d'un dépôt, option de transcription rapide et écran d'attente."""
import datetime
import shutil
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ai.models import AITask
from productions import journal
from productions.models import Batch, BatchLogEntry, SourceFile

from . import factories


def forget_recent_writes(test):
    """Les numéros de dépôt reviennent d'un test à l'autre : on oublie les écritures récentes."""
    journal._last_write.clear()
    test.addCleanup(journal._last_write.clear)


class JournalTests(TestCase):
    def setUp(self):
        forget_recent_writes(self)
        self.batch = Batch.objects.create(template=factories.template(), created_by=factories.member())

    def test_note_adds_a_line(self):
        journal.note(self.batch, "3 fichier(s) reçu(s).")
        journal.note(self.batch.pk, "Doublon repéré.", journal.Level.WARNING)
        self.assertEqual(
            list(self.batch.log_entries.values_list("message", "level")),
            [("3 fichier(s) reçu(s).", "info"), ("Doublon repéré.", "warning")],
        )

    def test_progress_updates_its_own_line(self):
        def message():
            return self.batch.log_entries.get().message

        line = "transcription:1"
        with mock.patch("productions.journal.time.monotonic", side_effect=[100.0, 101.2, 101.6, 102.5, 102.6]):
            journal.progress(self.batch, line, "salle.m4a : transcription…", 0, weight=600)
            journal.progress(self.batch, line, "salle.m4a : 20 % écouté", 0.2)
            self.assertEqual(message(), "salle.m4a : 20 % écouté")
            skipped = journal.progress(self.batch, line, "salle.m4a : 25 % écouté", 0.25)
            self.assertIsNone(skipped, "pas plus d'une écriture par seconde pour une même ligne")
            self.assertEqual(message(), "salle.m4a : 20 % écouté")
            journal.progress(self.batch, line, "salle.m4a : 60 % écouté", 0.6)
            self.assertEqual(message(), "salle.m4a : 60 % écouté")
            journal.progress(self.batch, line, "salle.m4a : transcrit", 1, level=journal.Level.SUCCESS)
        entry = self.batch.log_entries.get()
        self.assertEqual((entry.message, entry.progress, entry.weight, entry.level),
                         ("salle.m4a : transcrit", 1.0, 600, "success"), "la fin s'écrit toujours")

    def test_progress_without_filter(self):
        journal.progress(self.batch, "k", "1 sur 3", 1 / 3, min_interval=0)
        journal.progress(self.batch, "k", "2 sur 3", 2 / 3, min_interval=0)
        self.assertEqual(self.batch.log_entries.get().message, "2 sur 3")

    def test_progress_of_a_finished_step_is_always_written(self):
        journal.progress(self.batch, "k", "début", 0)
        journal.progress(self.batch, "k", "fin", 1)
        self.assertEqual(self.batch.log_entries.get().message, "fin")

    def test_is_working(self):
        for status in Batch.BUSY_STATUSES:
            self.batch.status = status
            self.assertTrue(journal.is_working(self.batch), status)
        self.batch.status = Batch.Status.ANALYZED
        self.assertFalse(journal.is_working(self.batch))
        journal.progress(self.batch, "ia:metadata:1", "L'IA rédige…", 0)
        self.assertTrue(journal.is_working(self.batch), "la rédaction par l'IA n'est pas finie")
        self.batch.log_entries.update(updated_at=timezone.now() - datetime.timedelta(hours=1))
        self.assertFalse(journal.is_working(self.batch), "une étape sans nouvelles depuis longtemps est abandonnée")

    def test_overall_progress_follows_the_steps(self):
        self.batch.status = Batch.Status.UPLOADED
        self.assertEqual(journal.overall_progress(self.batch), 0.02)
        self.batch.status = Batch.Status.ANALYZING
        self.assertEqual(journal.overall_progress(self.batch, sources=[]), 0.02)
        self.batch.status = Batch.Status.TRANSCRIBING
        journal.progress(self.batch, "transcription:1", "long", 0.5, weight=300)
        journal.progress(self.batch, "transcription:2", "court", 1, weight=100)
        # (300 × 0,5 + 100 × 1) / 400 = 62,5 % de la transcription
        self.assertAlmostEqual(journal.overall_progress(self.batch), 0.1 + 0.85 * 0.625)
        self.batch.status = Batch.Status.ERROR
        self.assertEqual(journal.overall_progress(self.batch), 1.0)

    def test_current_step_is_the_latest_unfinished_line(self):
        journal.note(self.batch, "Lecture de 2 fichier(s).")
        journal.progress(self.batch, "transcription:1", "salle.m4a : 3 passage(s) transcrit(s) sur 9", 0.33)
        journal.progress(self.batch, "transcription:0", "pupitre.opus : transcrit", 1)
        self.assertEqual(journal.current_step(self.batch), "salle.m4a : 3 passage(s) transcrit(s) sur 9")

    def test_format_seconds(self):
        self.assertEqual(journal.format_seconds(7.4), "7 s")
        self.assertEqual(journal.format_seconds(125), "2 min 05 s")
        self.assertEqual(journal.format_seconds(3725), "1 h 02 min")


class UploadOptionTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media, TRANSCRIPTION_ENABLED=True)
        override.enable()
        self.addCleanup(override.disable)
        self.member = factories.member()
        self.template = factories.template()
        self.client.force_login(self.member)

    def post(self, **extra):
        files = [SimpleUploadedFile("20261206_095812.m4a", b"a" * 2000, content_type="audio/mp4")]
        data = {"template": self.template.pk, "label": "Culte", "files": files, **extra}
        with mock.patch("productions.views.analyze_batch"), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("productions:batch_create"), data)
        return response, Batch.objects.order_by("-pk").first()

    @override_settings(OPENROUTER_API_KEY="", OPENROUTER_SIMULATION=False)
    def test_no_option_without_openrouter(self):
        page = self.client.get(reverse("productions:batch_create"))
        self.assertNotContains(page, "Rapide, avec OpenRouter")
        _response, batch = self.post(transcription_engine="openrouter")
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.LOCAL, "choix impossible : ignoré")

    @override_settings(OPENROUTER_API_KEY="cle-de-test")
    def test_no_option_when_disabled_in_the_admin(self):
        AITask.objects.filter(key=AITask.Key.TRANSCRIPTION).update(is_enabled=False)
        self.assertNotContains(self.client.get(reverse("productions:batch_create")), "Rapide, avec OpenRouter")

    @override_settings(OPENROUTER_API_KEY="cle-de-test")
    def test_fast_transcription_is_chosen_and_remembered(self):
        page = self.client.get(reverse("productions:batch_create"))
        self.assertContains(page, "Rapide, avec OpenRouter")
        self.assertContains(page, "Sur le serveur")
        self.assertEqual(page.context["form"]["transcription_engine"].value(), "local", "par défaut : sur le serveur")

        response, batch = self.post(transcription_engine="openrouter")
        self.assertRedirects(response, reverse("productions:batch_detail", args=[batch.pk]))
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.OPENROUTER)
        first = batch.log_entries.first()
        self.assertIn("1 fichier(s) reçu(s), 0,0 Mo", first.message)
        self.assertIn("Transcription : rapide, avec OpenRouter.", first.message)

        page = self.client.get(reverse("productions:batch_create"))
        self.assertEqual(page.context["form"]["transcription_engine"].value(), "openrouter", "le choix est retenu")

    @override_settings(OPENROUTER_API_KEY="cle-de-test")
    def test_missing_choice_means_on_the_server(self):
        _response, batch = self.post()
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.LOCAL)


class WaitingScreenTests(TestCase):
    def setUp(self):
        forget_recent_writes(self)
        self.member = factories.member()
        self.batch = Batch.objects.create(
            template=factories.template(), created_by=self.member, status=Batch.Status.TRANSCRIBING,
            transcription_engine=Batch.TranscriptionEngine.OPENROUTER,
        )
        SourceFile.objects.create(batch=self.batch, file="sources/salle.m4a", original_name="salle.m4a",
                                  duration_seconds=600)
        journal.note(self.batch, "1 fichier(s) reçu(s), 9,8 Mo, déposé(s) par membre.")
        journal.progress(self.batch, "transcription:1", "salle.m4a : 4 passage(s) transcrit(s) sur 20", 0.2,
                         weight=600)
        self.client.force_login(self.member)
        self.url = reverse("productions:batch_detail", args=[self.batch.pk])

    def test_waiting_screen_with_the_journal(self):
        page = self.client.get(self.url)
        self.assertContains(page, 'hx-trigger="every 2s"')
        self.assertContains(page, "1 fichier(s) reçu(s), 9,8 Mo")
        self.assertContains(page, "salle.m4a : 4 passage(s) transcrit(s) sur 20")
        self.assertContains(page, "journal-running")
        self.assertContains(page, 'aria-valuenow="27"')  # 10 % + 85 % × 20 %

    def test_htmx_refresh_sends_only_the_status(self):
        journal.progress(self.batch, "transcription:1", "salle.m4a : 12 passage(s) transcrit(s) sur 20", 0.6,
                         min_interval=0)
        part = self.client.get(self.url, headers={"HX-Request": "true"})
        self.assertContains(part, "12 passage(s) transcrit(s) sur 20")
        self.assertNotContains(part, "<html")

    def test_journal_stays_available_once_done(self):
        journal.progress(self.batch, "transcription:1", "salle.m4a : transcrit en 41 s · 1 520 mots", 1,
                         level=BatchLogEntry.Level.SUCCESS)
        self.batch.status = Batch.Status.ANALYZED
        self.batch.save()
        page = self.client.get(self.url)
        self.assertNotContains(page, 'hx-trigger="every 2s"')
        self.assertContains(page, "Journal de l'analyse")
        self.assertContains(page, "transcrit en 41 s")
