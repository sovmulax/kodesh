"""Mode manuel du dépôt des rushes : rien n'est transcrit, l'équipe remplit la fiche elle-même."""
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.files import File
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from productions.models import Batch, SourceFile, Video

from . import factories


@override_settings(TRANSCRIPTION_ENABLED=True, OPENROUTER_API_KEY="", OPENROUTER_SIMULATION=False)
class ManualModeTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.member = factories.member()
        self.template = factories.template()
        self.client.force_login(self.member)

    def upload(self, url, **extra):
        files = [SimpleUploadedFile("culte-1.mp4", b"a" * 2000, content_type="video/mp4"),
                 SimpleUploadedFile("culte-2.mp4", b"b" * 2000, content_type="video/mp4")]
        data = {"template": self.template.pk, "files": files, **extra}
        with mock.patch("productions.views.analyze_batch"), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url, data)
        return response, Batch.objects.order_by("-pk").first()

    def test_the_rushes_page_offers_the_manual_mode_and_remembers_it(self):
        page = self.client.get(reverse("productions:batch_create_rushes"))
        self.assertContains(page, "Manuel : je remplis la fiche moi-même")
        self.assertContains(page, "Automatique, sur le serveur")
        self.assertNotContains(self.client.get(reverse("productions:batch_create")), "Manuel",
                               msg_prefix="les audios gardent la transcription")

        _response, batch = self.upload(reverse("productions:batch_create_rushes"), transcription_engine="manual")
        self.assertTrue(batch.is_manual)
        self.assertIn("Transcription : manuelle (sans transcription).", batch.log_entries.first().message)
        page = self.client.get(reverse("productions:batch_create_rushes"))
        self.assertEqual(page.context["form"]["transcription_engine"].value(), "manual", "le choix est retenu")

    def test_the_manual_mode_is_refused_for_audios(self):
        files = [SimpleUploadedFile("culte.m4a", b"a" * 2000, content_type="audio/mp4")]
        with mock.patch("productions.views.analyze_batch"), self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:batch_create"),
                             {"template": self.template.pk, "files": files, "transcription_engine": "manual"})
        self.assertEqual(Batch.objects.get().transcription_engine, Batch.TranscriptionEngine.LOCAL)

    def test_analysis_puts_every_rush_in_one_video_without_listening(self):
        from processing.tasks import analyze_batch
        from processing.test_render import make_rush

        batch = Batch.objects.create(template=self.template, created_by=self.member,
                                     transcription_engine=Batch.TranscriptionEngine.MANUAL)
        for name, seconds in (("20261201_093512.mp4", 1), ("20261208_100000.mp4", 2)):
            make_rush(Path(self.media) / f"tmp-{name}", seconds)
            with (Path(self.media) / f"tmp-{name}").open("rb") as fh:
                SourceFile.objects.create(batch=batch, file=File(fh, name=name), original_name=name)

        with mock.patch("ai.tasks.transcribe_batch") as transcribe, \
                mock.patch("processing.tasks.filmstrip_of"), self.captureOnCommitCallbacks(execute=True):
            analyze_batch(batch.pk)

        transcribe.apply_async.assert_not_called()
        batch.refresh_from_db()
        self.assertEqual(batch.status, Batch.Status.ANALYZED)
        video = Video.objects.get(batch=batch)
        self.assertEqual(video.status, Video.Status.TO_VALIDATE, "prête aussitôt, sans écoute")
        self.assertEqual(video.sources.count(), 2, "même à une semaine d'écart : une seule vidéo")
        self.assertIn("Mode manuel", batch.log_entries.last().message)

    def test_the_sheet_takes_a_typed_transcript(self):
        video = factories.video(user=self.member, tpl=self.template)
        Batch.objects.filter(pk=video.batch_id).update(transcription_engine=Batch.TranscriptionEngine.MANUAL)
        url = reverse("productions:video_detail", args=[video.pk]) + "?etape=fiche"
        page = self.client.get(url)
        self.assertContains(page, "Mode manuel : rien n'a été transcrit")
        self.assertContains(page, "Transcription (facultatif)")
        self.assertNotContains(page, "Rédiger avec l'IA")

        self.client.post(reverse("productions:video_update", args=[video.pk]),
                         {"etape": "fiche", "title": "La foi qui agit", "transcript": "  Frères et sœurs…  "})
        video.refresh_from_db()
        self.assertEqual((video.title, video.transcript), ("La foi qui agit", "Frères et sœurs…"))
        self.assertContains(self.client.get(url), "Rédiger avec l'IA")

        shorts = self.client.get(reverse("productions:video_detail", args=[video.pk]) + "?etape=shorts")
        self.assertContains(shorts, "l'IA ne peut pas proposer d'extraits")

    def test_an_automatic_video_has_no_transcript_field(self):
        video = factories.video(user=self.member, tpl=self.template)
        page = self.client.get(reverse("productions:video_detail", args=[video.pk]) + "?etape=fiche")
        self.assertNotContains(page, "Transcription (facultatif)")
