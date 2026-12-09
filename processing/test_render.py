"""Rendu des vidéos : rushes reconnus au dépôt, rendu 1080p habillé (rushes ou audios), lancement depuis la page."""
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.core.files import File
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ai import listening
from library.models import Asset, Speaker
from productions.models import SourceFile, Video, VideoEvent

from . import render
from .probe import probe
from .tests import HAS_FFMPEG, make_wav


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def make_rush(path, seconds, size="640x360", frequency=300):
    ffmpeg("-f", "lavfi", "-i", f"testsrc=size={size}:rate=25:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency={frequency}:duration={seconds}",
           "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path))


def make_clip(path, seconds, color, with_audio):
    audio = ["-f", "lavfi", "-i", f"sine=frequency=800:duration={seconds}", "-c:a", "aac"] if with_audio else []
    ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=1280x720:d={seconds}", *audio, "-shortest",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path))


def make_logo(path):
    ffmpeg("-f", "lavfi", "-i", "color=c=white@0.8:s=300x120,format=rgba", "-frames:v", "1", str(path))


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class RushProbeTests(SimpleTestCase):
    def test_a_rush_has_an_image_track_an_audio_with_a_cover_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            make_rush(folder / "rush.mp4", 1, size="1920x1080")
            info = probe(folder / "rush.mp4")
            self.assertEqual((info.has_video, info.width, info.height), (True, 1920, 1080))

            make_wav(folder / "son.wav")
            make_logo(folder / "pochette.png")
            ffmpeg("-i", str(folder / "son.wav"), "-i", str(folder / "pochette.png"), "-map", "0", "-map", "1",
                   "-c:a", "aac", "-c:v", "png", "-disposition:v", "attached_pic", str(folder / "chant.m4a"))
            self.assertFalse(probe(folder / "chant.m4a").has_video, "une pochette n'est pas un rush")


class RenderPlanTests(SimpleTestCase):
    def test_kind_of_the_kept_files(self):
        rush, audio = SimpleNamespace(has_video=True), SimpleNamespace(has_video=False)
        self.assertEqual(render.kind_of([rush, rush]), render.RUSH)
        self.assertEqual(render.kind_of([audio]), render.AUDIO)
        self.assertEqual(render.kind_of([rush, audio]), render.MIXED)
        self.assertEqual(render.kind_of([]), render.EMPTY)

    def test_banner_shows_name_and_role_with_a_fade(self):
        with tempfile.TemporaryDirectory() as folder:
            source = SimpleNamespace(duration_seconds=60, has_video=True)
            plan = render.Plan(sources=[source], audio_path="son.flac", workdir=Path(folder),
                               banner_name="Pasteur Jean-Marc N'Guessan", banner_role="Pasteur principal",
                               font_path=f"{folder}/police.ttf")
            filters = render.banner_filters(plan)
            self.assertEqual(len(filters), 3, "barre d'accent, nom, fonction")
            self.assertTrue(filters[0].startswith("drawbox=x=96:y=ih-270:w=8:h=163"), filters[0])
            self.assertIn("enable='between(t,5,15)'", filters[1])
            self.assertIn("expansion=none", filters[1])
            self.assertEqual((Path(folder) / "bandeau-0.txt").read_text(), "Pasteur Jean-Marc N'Guessan",
                             "le texte passe par un fichier : pas d'échappement à faire")

            plan.trim_end = 8
            self.assertEqual(render.banner_filters(plan), [], "trop courte pour un bandeau")


def pixel(path, x, y):
    """La couleur (r, g, b) d'un point d'une image."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"crop=1:1:{x}:{y},format=rgb24",
                          "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return tuple(out[:3])


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class BakeLogoTests(SimpleTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        # Fond plus petit que 1080p (mis au format avec des bandes noires) et logo blanc.
        ffmpeg("-f", "lavfi", "-i", "color=c=0x2f5d8a:s=1280x720", "-frames:v", "1", str(self.dir / "fond.png"))
        make_logo(self.dir / "logo.png")

    def plan(self, **kwargs):
        values = dict(sources=[], audio_path=str(self.dir / "son.flac"), workdir=self.dir, kind=render.AUDIO,
                      background_path=str(self.dir / "fond.png"), logo_path=str(self.dir / "logo.png"),
                      logo_position="top_right")
        values.update(kwargs)
        return render.Plan(**values)

    def test_the_logo_is_drawn_once_into_the_background_image(self):
        plan = render.bake_logo(self.plan())
        self.assertIsNone(plan.logo_path)
        size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                               plan.background_path], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(size, "1920,1080")
        corner = pixel(plan.background_path, 1920 - 48 - 120, 48 + 20)  # dans le logo, en haut à droite
        middle = pixel(plan.background_path, 960, 540)
        background = (0x2f, 0x5d, 0x8a)
        self.assertTrue(all(abs(c - b) <= 3 for c, b in zip(middle, background)), middle)
        # Logo blanc à 80 %, en filigrane (opacité 0,85) : nettement plus clair que le fond, pas tout blanc.
        self.assertTrue(all(c > b + 50 and c < 250 for c, b in zip(corner, background)), corner)
        # L'encodage ne superpose plus le logo à chaque image.
        args = render.command(plan, self.dir / "sortie.mp4")
        self.assertNotIn(str(self.dir / "logo.png"), args)
        self.assertNotIn("colorchannelmixer", args[args.index("-filter_complex") + 1])

    def test_nothing_is_baked_when_the_picture_moves_or_there_is_no_logo(self):
        for plan in (self.plan(kind=render.RUSH), self.plan(background_is_video=True), self.plan(logo_path=None),
                     self.plan(background_path=None)):
            self.assertIs(render.bake_logo(plan), plan)

    def test_an_unreadable_logo_keeps_the_logo_over_each_frame(self):
        (self.dir / "abime.png").write_bytes(b"pas une image")
        plan = self.plan(logo_path=str(self.dir / "abime.png"))
        self.assertIs(render.bake_logo(plan), plan)


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class RenderTests(TestCase):
    def setUp(self):
        from productions.tests import factories

        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        override = override_settings(MEDIA_ROOT=self.folder.name)
        override.enable()
        self.addCleanup(override.disable)
        self.tmp = Path(self.folder.name) / "fabrique"
        self.tmp.mkdir()
        self.member = factories.member()
        self.template = factories.template(
            intro=self.asset(Asset.Kind.INTRO, "intro.mp4", lambda p: make_clip(p, 1, "blue", with_audio=False)),
            outro=self.asset(Asset.Kind.OUTRO, "outro.mp4", lambda p: make_clip(p, 1, "green", with_audio=True)),
            logo=self.asset(Asset.Kind.LOGO, "logo.png", make_logo),
        )
        speaker = Speaker.objects.create(name="Jean Dupont", role="Pasteur")
        self.video = factories.video(user=self.member, tpl=self.template, speaker=speaker,
                                     trim_start=0.5, trim_end=4.5)

    def asset(self, kind, name, make):
        make(self.tmp / name)
        with (self.tmp / name).open("rb") as fh:
            return Asset.objects.create(kind=kind, name=name, file=File(fh, name=name))

    def add(self, name, seconds, make):
        make(self.tmp / name, seconds)
        info = probe(self.tmp / name)
        with (self.tmp / name).open("rb") as fh:
            return SourceFile.objects.create(
                batch=self.video.batch, video=self.video, file=File(fh, name=name), original_name=name,
                duration_seconds=info.duration_seconds, has_video=info.has_video, width=info.width,
                height=info.height)

    def test_rushes_are_assembled_trimmed_dressed_and_ready_to_approve(self):
        from .tasks import render_video

        self.add("partie-1.mp4", 3, make_rush)
        self.add("partie-2.mov", 2, lambda p, s: make_rush(p, s, size="1280x720", frequency=600))
        listening.assemble_video(self.video)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.RENDERING)

        render_video(self.video.pk)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_APPROVE)
        self.assertTrue(self.video.output.name.startswith("renders/") and self.video.output.name.endswith(".mp4"))
        info = probe(self.video.output.path)
        self.assertEqual((info.width, info.height), (1920, 1080))
        self.assertEqual(info.sample_rate, 48000)
        self.assertAlmostEqual(info.duration_seconds, 6.0, delta=0.1,
                               msg="intro 1 s + rushes 5 s coupés de 0,5 s au début et à la fin + outro 1 s")
        event = self.video.events.get(action=VideoEvent.Action.RENDER_FINISHED)
        self.assertEqual(event.task, VideoEvent.Task.RENDER)
        self.assertIn("1080p", event.comment)
        if not render.has_filter("drawtext"):
            self.assertIn("bandeau de l'orateur omis", event.comment)
        self.assertEqual(list(Path(self.folder.name, "renders").glob("*.part.mp4")), [])

    def test_passages_removed_in_the_montage_are_left_out(self):
        from .tasks import render_video

        self.add("partie-1.mp4", 3, make_rush)
        self.add("partie-2.mov", 2, lambda p, s: make_rush(p, s, size="1280x720", frequency=600))
        listening.assemble_video(self.video)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.RENDERING,
                                                      cuts=[{"start": 1.5, "end": 2.5}, {"start": 3.2, "end": 3.7}])

        render_video(self.video.pk)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_APPROVE, self.video.error_message)
        info = probe(self.video.output.path)
        self.assertAlmostEqual(info.duration_seconds, 4.5, delta=0.12,
                               msg="intro 1 s + (4 s gardés − 1,5 s retirés au milieu) + outro 1 s")

    def test_the_template_audio_plays_over_the_silent_intro(self):
        from library.models import ProductionTemplate

        from .tasks import render_video

        def loudness(path, start, end):
            result = subprocess.run(
                ["ffmpeg", "-v", "info", "-ss", str(start), "-to", str(end), "-i", str(path), "-af", "volumedetect",
                 "-f", "null", "-"], capture_output=True, text=True, check=True)
            return float(result.stderr.split("mean_volume:")[1].split("dB")[0])

        jingle = self.asset(Asset.Kind.JINGLE, "jingle.wav", lambda p: make_wav(p, seconds=4, frequency=660))
        ProductionTemplate.objects.filter(pk=self.template.pk).update(intro_audio=jingle)
        self.add("partie-1.mp4", 5, make_rush)
        listening.assemble_video(self.video)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.RENDERING)

        render_video(self.video.pk)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_APPROVE, self.video.error_message)
        self.assertAlmostEqual(probe(self.video.output.path).duration_seconds, 6.0, delta=0.1,
                               msg="le jingle de 4 s est coupé à la seconde de l'intro")
        self.assertGreater(loudness(self.video.output.path, 0.1, 0.6), -40, "l'intro muette a le son du jingle")

    def test_audios_are_rendered_on_the_template_background_with_a_waveform(self):
        from library.models import ProductionTemplate

        from .tasks import render_video

        ProductionTemplate.objects.filter(pk=self.template.pk).update(
            visual_style=ProductionTemplate.VisualStyle.WAVEFORM,
            background=self.asset(Asset.Kind.BACKGROUND, "fond.png", lambda p: ffmpeg(
                "-f", "lavfi", "-i", "color=c=0x2f5d8a:s=1920x1080", "-frames:v", "1", str(p))),
        )
        self.add("culte-1.wav", 3, lambda p, s: make_wav(p, seconds=s, frequency=220))
        self.add("culte-2.wav", 2, lambda p, s: make_wav(p, seconds=s, frequency=440))
        listening.assemble_video(self.video)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.RENDERING)

        render_video(self.video.pk)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_APPROVE, self.video.error_message)
        info = probe(self.video.output.path)
        self.assertEqual((info.has_video, info.width, info.height), (True, 1920, 1080))
        self.assertAlmostEqual(info.duration_seconds, 6.0, delta=0.1, msg="intro 1 s + 5 s coupés de 1 s + outro 1 s")
        event = self.video.events.get(action=VideoEvent.Action.RENDER_FINISHED)
        self.assertIn("image fixe et forme d'onde", event.comment)
        self.assertEqual(self.video.render_step, "Assemblage et encodage de la vidéo")
        self.assertGreaterEqual(self.video.render_progress, 0.1)

    def test_a_failed_render_comes_back_to_validate_with_a_retry(self):
        from productions.views import _retryable_events

        from .tasks import render_video

        self.add("partie-1.mp4", 3, make_rush)
        self.add("chant.wav", 1, lambda p, s: make_wav(p, seconds=s))
        listening.assemble_video(self.video)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.RENDERING)

        with self.assertLogs("processing.tasks", "WARNING"):
            render_video(self.video.pk)

        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_VALIDATE)
        self.assertIn("mêle des rushes et des audios", self.video.error_message)
        event = self.video.events.get(action=VideoEvent.Action.RENDER_FAILED)
        self.assertEqual(event.task, VideoEvent.Task.RENDER)
        self.assertIn(event.pk, _retryable_events(self.video))


class RenderButtonTests(TestCase):
    def setUp(self):
        from productions.tests import factories

        self.member = factories.member()
        self.video = factories.video(user=self.member)
        self.client.force_login(self.member)
        self.url = reverse("productions:video_action", args=[self.video.pk, "render"])

    def add(self, name, has_video):
        source = SourceFile.objects.create(batch=self.video.batch, video=self.video, file=f"sources/{name}",
                                           original_name=name, duration_seconds=60, has_video=has_video)
        listening.assemble_video(self.video)
        return source

    def test_a_video_mixing_rushes_and_audios_is_refused(self):
        self.add("culte.mp4", has_video=True)
        self.add("chant.m4a", has_video=False)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]) + "?etape=rendu")
        self.assertContains(page, "mêle des rushes et des audios")
        with mock.patch("productions.views.render_video") as task, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, follow=True)
        task.delay.assert_not_called()
        self.assertContains(response, "décochez les audios")
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.TO_VALIDATE)

    def test_audio_videos_can_be_rendered(self):
        self.add("culte.m4a", has_video=False)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]) + "?etape=rendu")
        self.assertContains(page, "piste maîtresse sur le fond du modèle")
        with mock.patch("productions.views.render_video") as task, self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url)
        task.delay.assert_called_once_with(self.video.pk)
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.RENDERING)

    def test_rushes_can_be_rendered(self):
        self.add("culte.mp4", has_video=True)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]) + "?etape=rendu")
        self.assertContains(page, "rush")
        self.assertContains(page, f'action="{self.url}"')
        with mock.patch("productions.views.render_video") as task, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, follow=True)
        task.delay.assert_called_once_with(self.video.pk)
        self.assertRedirects(response, reverse("productions:video_render", args=[self.video.pk]))
        self.assertContains(response, "Le rendu va commencer")
        self.video.refresh_from_db()
        self.assertEqual(self.video.status, Video.Status.RENDERING)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]))
        self.assertContains(page, "Suivre le rendu (0 %)")


class RenderProgressPageTests(TestCase):
    """La page de suivi : en attente, en cours (anneau, étapes, temps restant), puis le résultat."""

    def setUp(self):
        from productions.tests import factories

        self.member = factories.member()
        self.video = factories.video(user=self.member)
        self.client.force_login(self.member)
        self.url = reverse("productions:video_render", args=[self.video.pk])

    def rendering(self, **fields):
        from django.utils import timezone

        now = timezone.now()
        defaults = {"status": Video.Status.RENDERING, "render_started_at": now, "render_updated_at": now}
        Video.objects.filter(pk=self.video.pk).update(**{**defaults, **fields})

    def test_a_render_in_progress_shows_its_step_percent_and_remaining_time(self):
        import datetime

        from django.utils import timezone

        self.rendering(render_progress=0.55, render_step="Assemblage et encodage de la vidéo",
                       render_started_at=timezone.now() - datetime.timedelta(minutes=11))
        page = self.client.get(self.url)
        self.assertContains(page, "La vidéo est en cours de création")
        self.assertContains(page, "55 %")
        self.assertContains(page, 'hx-trigger="every 2s"')
        self.assertContains(page, "render-step-done", count=2)
        self.assertContains(page, "render-step-active", count=1)
        self.assertContains(page, "9 min", msg_prefix="11 min pour 55 % : environ 9 min restantes")
        partial = self.client.get(self.url, headers={"HX-Request": "true"})
        self.assertNotContains(partial, "<html")
        self.assertContains(partial, 'id="render-status"')

    def test_a_render_nobody_picked_up_says_to_start_a_worker(self):
        import datetime

        from django.utils import timezone

        from productions.workflow import RENDER_WAITING

        old = timezone.now() - datetime.timedelta(minutes=10)
        self.rendering(render_progress=0, render_step=RENDER_WAITING, render_started_at=old, render_updated_at=old)
        page = self.client.get(self.url)
        self.assertContains(page, "Le rendu va commencer")
        self.assertContains(page, "Aucun worker n'a pris la tâche")

    def test_a_finished_render_shows_the_video_and_stops_polling(self):
        from productions import workflow

        self.rendering(output="renders/v.mp4")
        workflow.render_finished(self.video, comment="Vidéo de 1 h 02 min, 1080p, image fixe.")
        page = self.client.get(self.url, headers={"HX-Request": "true"})
        self.assertContains(page, "La vidéo est prête")
        self.assertContains(page, "1 h 02 min")
        self.assertContains(page, "/media/renders/v.mp4")
        self.assertNotContains(page, "hx-trigger")

    def test_a_failed_render_shows_why(self):
        from productions import workflow

        self.rendering()
        workflow.render_failed(self.video, "La coupe du début dépasse la durée de la vidéo.")
        page = self.client.get(self.url)
        self.assertContains(page, "Le rendu n'a pas abouti")
        self.assertContains(page, "La coupe du début dépasse")
        self.assertNotContains(page, "hx-trigger")


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class FfmpegProgressTests(SimpleTestCase):
    def test_progress_is_reported_from_ffmpeg_while_it_works(self):
        from . import master

        fractions = []
        master.run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:duration=20", "-f", "null", "-"], 60,
                          on_progress=fractions.append, duration=20)
        self.assertTrue(fractions)
        self.assertEqual(fractions, sorted(fractions))
        self.assertGreater(fractions[-1], 0.9)

    def test_an_ffmpeg_failure_with_progress_keeps_its_message(self):
        from . import master

        with self.assertRaises(master.MasterError) as error:
            master.run_ffmpeg(["-i", "/nulle/part.wav", "-f", "null", "-"], 60, on_progress=lambda f: None,
                              duration=5)
        self.assertIn("No such file", str(error.exception))
