import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from productions import workflow
from productions.models import Batch, Gap, Short, Video, VideoEvent

from . import factories


class ViewTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.member = factories.member()
        self.admin = factories.administrator()
        self.template = factories.template()

    def test_login_required(self):
        response = self.client.get(reverse("productions:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_dashboard(self):
        factories.video(user=self.member, subject="La foi qui agit")
        self.client.force_login(self.member)
        response = self.client.get(reverse("productions:dashboard"))
        self.assertContains(response, "La foi qui agit")
        self.assertContains(response, "À valider")

    def test_upload_creates_batch_and_starts_analysis(self):
        self.client.force_login(self.member)
        files = [
            SimpleUploadedFile("Voice 001.m4a", b"a" * 10, content_type="audio/mp4"),
            SimpleUploadedFile("20261201_093512.m4a", b"b" * 10, content_type="audio/mp4"),
        ]
        with mock.patch("productions.views.analyze_batch") as task, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("productions:batch_create"), {"template": self.template.pk, "label": "Culte", "files": files}
            )
        batch = Batch.objects.get()
        self.assertRedirects(response, reverse("productions:batch_detail", args=[batch.pk]))
        self.assertEqual(sorted(batch.sources.values_list("original_name", flat=True)), ["20261201_093512.m4a", "Voice 001.m4a"])
        task.delay.assert_called_once_with(batch.pk)

    def test_upload_rejects_unknown_formats(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("productions:batch_create"),
            {"template": self.template.pk, "files": [SimpleUploadedFile("notes.pdf", b"x")]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Formats non pris en charge")
        self.assertFalse(Batch.objects.exists())

    def test_rushes_have_their_own_upload_page(self):
        self.client.force_login(self.member)
        page = self.client.get(reverse("productions:batch_create_rushes"))
        self.assertContains(page, "Déposer des rushes")
        self.assertContains(page, 'accept=".avi,.m4v,.mkv,.mov,.mp4,.mts,.webm"')
        rush = SimpleUploadedFile("camera-1.mp4", b"v" * 10, content_type="video/mp4")
        with mock.patch("productions.views.analyze_batch"), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("productions:batch_create_rushes"),
                                        {"template": self.template.pk, "files": [rush]})
        batch = Batch.objects.get()
        self.assertRedirects(response, reverse("productions:batch_detail", args=[batch.pk]))

    def test_each_upload_page_points_to_the_other_for_the_wrong_files(self):
        self.client.force_login(self.member)
        response = self.client.post(reverse("productions:batch_create"), {
            "template": self.template.pk, "files": [SimpleUploadedFile("camera.mov", b"v")]})
        self.assertContains(response, "utilisez « Déposer des rushes »")
        response = self.client.post(reverse("productions:batch_create_rushes"), {
            "template": self.template.pk, "files": [SimpleUploadedFile("tel.m4a", b"a")]})
        self.assertContains(response, "utilisez « Déposer des audios »")
        self.assertFalse(Batch.objects.exists())

    def test_video_page_opens_on_the_first_step_to_do_and_forms_come_back_to_their_step(self):
        video = factories.video(user=self.member, title="", description="")
        self.client.force_login(self.member)
        page = self.client.get(reverse("productions:video_detail", args=[video.pk]))
        self.assertContains(page, 'class="stepper-step stepper-todo is-active" href="?etape=fichiers"')
        page = self.client.get(reverse("productions:video_detail", args=[video.pk]) + "?etape=fiche")
        self.assertContains(page, "Informations YouTube")
        response = self.client.post(reverse("productions:video_update", args=[video.pk]), {
            "etape": "fiche", "title": "Le pardon", "description": "Une prédication.", "tags": ""})
        self.assertRedirects(response, reverse("productions:video_detail", args=[video.pk]) + "?etape=fiche")
        response = self.client.post(reverse("productions:video_update", args=[video.pk]), {
            "etape": "rendu", "partie": "coupe", "trim_start": "12.5", "trim_end": ""})
        self.assertRedirects(response, reverse("productions:video_detail", args=[video.pk]) + "?etape=rendu")
        video.refresh_from_db()
        self.assertEqual((video.title, video.trim_start), ("Le pardon", 12.5))

    def test_template_can_be_changed_at_the_render_step(self):
        video = factories.video(user=self.member)
        other = factories.template(name="Conférence")
        factories.template(name="Ancien", is_active=False)
        self.client.force_login(self.member)
        page = self.client.get(reverse("productions:video_detail", args=[video.pk]) + "?etape=rendu")
        self.assertContains(page, "Changer de modèle")
        self.assertContains(page, "Conférence")
        self.assertNotContains(page, "Ancien")
        url = reverse("productions:video_update", args=[video.pk])
        response = self.client.post(url, {"etape": "rendu", "partie": "modele", "template": other.pk})
        self.assertRedirects(response, reverse("productions:video_detail", args=[video.pk]) + "?etape=rendu")
        video.refresh_from_db()
        self.assertEqual(video.template, other)
        self.assertTrue(video.events.filter(action="edited", comment__contains="Conférence").exists())

        # Une fois rendue (à approuver), le modèle ne bouge plus : il faudrait d'abord la renvoyer.
        Video.objects.filter(pk=video.pk).update(status=Video.Status.TO_APPROVE)
        self.client.post(url, {"etape": "rendu", "partie": "modele", "template": self.template.pk})
        video.refresh_from_db()
        self.assertEqual(video.template, other)

    def test_batch_status_partial_for_htmx(self):
        video = factories.video(user=self.member)
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("productions:batch_detail", args=[video.batch_id]), headers={"HX-Request": "true"}
        )
        self.assertContains(response, 'id="batch-status"')
        self.assertNotContains(response, "<html")

    def test_video_detail_and_update(self):
        video = factories.video(user=self.member)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse("productions:video_detail", args=[video.pk])).status_code, 200)
        response = self.client.post(
            reverse("productions:video_update", args=[video.pk]),
            {"subject": "Marcher par la foi", "title": "Marcher par la foi | Culte", "description": "", "tags": "foi",
             "trim_start": "0", "trim_end": ""},
        )
        self.assertRedirects(response, reverse("productions:video_detail", args=[video.pk]))
        video.refresh_from_db()
        self.assertEqual(video.subject, "Marcher par la foi")
        self.assertTrue(video.events.filter(action="edited").exists())

    def test_gap_decision_with_htmx(self):
        video = factories.video(user=self.member)
        gap = Gap.objects.create(video=video, start=60, end=120, covered_by=factories.source(video))
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("productions:gap_decide", args=[gap.pk]), {"decision": "fill"}, headers={"HX-Request": "true"}
        )
        self.assertContains(response, f'id="gap-{gap.pk}"')
        self.assertContains(response, "Combler")
        self.assertContains(response, 'id="pending-gaps" class="small" hx-swap-oob="true"')
        self.assertContains(response, "Tous les trous sont décidés.")
        gap.refresh_from_db()
        self.assertEqual(gap.decision, Gap.Decision.FILL)

    def test_member_cannot_approve_but_admin_can(self):
        video = factories.video(user=self.member, status=Video.Status.TO_APPROVE, title="Titre")
        url = reverse("productions:video_action", args=[video.pk, "approve"])
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(url)
        video.refresh_from_db()
        self.assertEqual(video.status, Video.Status.APPROVED)

    def test_ai_button_needs_transcript(self):
        video = factories.video(user=self.member)
        self.client.force_login(self.member)
        with mock.patch("productions.views.ai_tasks") as tasks:
            self.client.post(reverse("productions:video_ai", args=[video.pk, "metadata"]))
            tasks.generate_metadata.delay.assert_not_called()
        Video.objects.filter(pk=video.pk).update(transcript="Bonjour à tous")
        with mock.patch("productions.views.ai_tasks") as tasks, self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:video_ai", args=[video.pk, "metadata"]))
        tasks.generate_metadata.delay.assert_called_once_with(video.pk, self.member.pk)

    def test_retry_button_only_on_latest_failure(self):
        video = factories.video(user=self.member, transcript="Bonjour à tous")
        failed = workflow.log(video, VideoEvent.Action.AI_FAILED, comment="Erreur 404", task=VideoEvent.Task.METADATA)
        retry_url = reverse("productions:video_ai", args=[video.pk, "metadata"])
        self.client.force_login(self.member)
        response = self.client.get(reverse("productions:video_detail", args=[video.pk]))
        self.assertEqual(response.context["retryable_events"], {failed.pk})
        self.assertContains(response, "Relancer")

        workflow.log(video, VideoEvent.Action.AI_GENERATED, comment="Titre proposé.", task=VideoEvent.Task.METADATA)
        response = self.client.get(reverse("productions:video_detail", args=[video.pk]))
        self.assertEqual(response.context["retryable_events"], set())
        self.assertNotContains(response, "Relancer")

        with mock.patch("productions.views.ai_tasks") as tasks, self.captureOnCommitCallbacks(execute=True):
            self.client.post(retry_url)
        tasks.generate_metadata.delay.assert_called_once_with(video.pk, self.member.pk)

    def test_retry_transcription(self):
        video = factories.video(user=self.member)
        failed = factories.source(video, "Voice 001.m4a")
        done = factories.source(video, "Voice 002.m4a")
        SourceFile = type(failed)
        SourceFile.objects.filter(pk=failed.pk).update(transcription_error="Fichier illisible")
        SourceFile.objects.filter(pk=done.pk).update(transcribed_at="2026-12-06T20:00:00Z", transcript="ok")
        workflow.log(video, VideoEvent.Action.TRANSCRIPTION_FAILED, comment="Fichiers non transcrits : Voice 001.m4a.",
                     task=VideoEvent.Task.TRANSCRIPTION)
        self.client.force_login(self.member)
        url = reverse("productions:video_ai", args=[video.pk, "transcription"])
        with mock.patch("ai.tasks.transcribe_batch") as task, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url)
        self.assertRedirects(response, reverse("productions:batch_detail", args=[video.batch_id]),
                             fetch_redirect_response=False)
        task.apply_async.assert_called_once_with(args=[video.batch_id], queue="transcription")
        video.batch.refresh_from_db()
        self.assertEqual(video.batch.status, Batch.Status.TRANSCRIBING)
        done.refresh_from_db()
        self.assertIsNotNone(done.transcribed_at)  # les fichiers réussis ne sont pas réécoutés

        # Pas de seconde relance tant que le dépôt est en cours.
        with mock.patch("ai.tasks.transcribe_batch") as task:
            self.client.post(url)
        task.apply_async.assert_not_called()

    def test_move_a_file_to_another_video(self):
        video = factories.video(user=self.member)
        other = factories.video(user=self.member)
        Video.objects.filter(pk=other.pk).update(batch=video.batch)
        source = factories.source(video)
        source.video = video
        source.save()
        self.client.force_login(self.member)
        page = self.client.get(reverse("productions:batch_detail", args=[video.batch_id]))
        self.assertContains(page, reverse("productions:source_move", args=[source.pk]))
        self.assertContains(page, "Nouvelle vidéo")

        response = self.client.post(reverse("productions:source_move", args=[source.pk]), {"video": other.pk})
        self.assertRedirects(response, reverse("productions:batch_detail", args=[video.batch_id]),
                             fetch_redirect_response=False)
        source.refresh_from_db()
        self.assertEqual(source.video_id, other.pk)
        self.assertFalse(Video.objects.filter(pk=video.pk).exists(), "vidéo vide supprimée")

        response = self.client.post(reverse("productions:source_move", args=[source.pk]), {"video": ""})
        source.refresh_from_db()
        self.assertIsNone(source.video_id)

    def test_move_needs_edit_permission(self):
        video = factories.video(user=self.member)
        source = factories.source(video)
        viewer = factories.member("lecteur")
        viewer.groups.clear()
        self.client.force_login(viewer)
        response = self.client.post(reverse("productions:source_move", args=[source.pk]), {"video": "new"})
        self.assertEqual(response.status_code, 403)

    def test_short_update(self):
        video = factories.video(user=self.member)
        short = Short.objects.create(video=video, start=10, end=50, subtitle_text="texte")
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("productions:short_update", args=[short.pk]),
            {"status": "accepted", "subtitle_text": "texte corrigé"},
            headers={"HX-Request": "true"},
        )
        self.assertContains(response, f'id="short-{short.pk}"')
        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.ACCEPTED)
        self.assertEqual(short.subtitle_text, "texte corrigé")

    def test_media_is_protected(self):
        path = Path(self.media) / "renders"
        path.mkdir()
        (path / "v.mp4").write_bytes(b"video")
        url = "/media/renders/v.mp4"
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.member)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"video")
        self.assertEqual(self.client.get("/media/../settings.py").status_code, 404)

    @override_settings(MEDIA_USE_X_ACCEL=True)
    def test_media_uses_x_accel_redirect(self):
        path = Path(self.media) / "renders"
        path.mkdir()
        (path / "culte 1.mp4").write_bytes(b"video")
        self.client.force_login(self.member)
        response = self.client.get("/media/renders/culte%201.mp4", headers={"X-Kodesh-Proxy": "nginx"})
        self.assertEqual(response["X-Accel-Redirect"], "/protected-media/renders/culte%201.mp4")

    @override_settings(MEDIA_USE_X_ACCEL=True)
    def test_media_is_sent_by_django_without_nginx_in_front(self):
        # .env copié depuis .env.example puis runserver : sans nginx, la réponse X-Accel serait vide.
        path = Path(self.media) / "renders"
        path.mkdir()
        (path / "v.mp4").write_bytes(b"video")
        self.client.force_login(self.member)
        response = self.client.get("/media/renders/v.mp4")
        self.assertNotIn("X-Accel-Redirect", response)
        self.assertEqual(b"".join(response.streaming_content), b"video")

    def test_media_answers_byte_ranges(self):
        path = Path(self.media) / "renders"
        path.mkdir()
        (path / "v.mp4").write_bytes(b"0123456789")
        self.client.force_login(self.member)
        url = "/media/renders/v.mp4"
        whole = self.client.get(url)
        self.assertEqual(whole["Accept-Ranges"], "bytes")
        cases = {"bytes=0-1": (b"01", "bytes 0-1/10"), "bytes=7-": (b"789", "bytes 7-9/10"),
                 "bytes=-2": (b"89", "bytes 8-9/10"), "bytes=5-99": (b"56789", "bytes 5-9/10")}
        for header, (body, content_range) in cases.items():
            with self.subTest(header):
                response = self.client.get(url, headers={"Range": header})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response["Content-Range"], content_range)
                self.assertEqual(b"".join(response.streaming_content), body)
        self.assertEqual(self.client.get(url, headers={"Range": "bytes=20-"}).status_code, 416)
