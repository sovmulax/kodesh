"""Rendu des Shorts : sous-titres calés sur la transcription, rendu vertical réel, boutons de la page."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.core.files import File
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ai import listening
from library.models import Asset, ProductionTemplate
from productions.models import Short, SourceFile, Video

from . import render, shorts
from .probe import probe
from .test_render import ffmpeg, make_logo, make_rush
from .tests import HAS_FFMPEG, make_wav


class SubtitleTests(SimpleTestCase):
    def test_corrected_text_is_cut_into_short_lines_timed_on_the_spoken_words(self):
        # 12 mots prononcés de 100 s à 112 s, un par seconde.
        words = [{"start": 100.0 + i, "end": 100.8 + i, "word": f"m{i}"} for i in range(12)]
        segments = [{"start": 100.0, "end": 112.0, "text": "", "words": words}]
        text = "Dieu est fidèle. Il ne nous abandonne jamais, même dans la tempête la plus forte"
        cues = shorts.subtitle_cues(text, segments, 100.0, 112.0)
        self.assertEqual(cues[0].text, "Dieu est fidèle.", "coupure après la ponctuation")
        self.assertTrue(all(len(c.text.split()) <= shorts.SUBTITLE_WORDS for c in cues))
        self.assertEqual(" ".join(c.text for c in cues), text, "rien n'est perdu ni ajouté")
        self.assertEqual(cues[0].start, 0.0)
        starts = [c.start for c in cues]
        self.assertEqual(starts, sorted(starts))
        for cue, following in zip(cues, cues[1:]):
            self.assertEqual(cue.end, following.start, "chaque sous-titre reste jusqu'au suivant")
        self.assertLessEqual(cues[-1].end, 12.0)

    def test_without_word_timings_the_text_is_spread_over_the_extract(self):
        cues = shorts.subtitle_cues("un deux trois quatre cinq six sept huit neuf dix", [], 0, 20)
        self.assertEqual([round(c.start) for c in cues], [0, 14])

    def test_pieces_cross_from_one_file_to_the_next(self):
        a = SimpleNamespace(file=SimpleNamespace(path="/a.mp4"), timeline_offset=0.0, duration_seconds=30, has_video=True)
        b = SimpleNamespace(file=SimpleNamespace(path="/b.mp4"), timeline_offset=30.0, duration_seconds=30,
                            has_video=True)
        pieces = shorts.pieces_for([a, b], 25, 40)
        self.assertEqual([(p.path, p.start, p.length) for p in pieces], [("/a.mp4", 25, 5), ("/b.mp4", 0, 10)])

    def test_long_titles_wrap_on_whole_words(self):
        self.assertEqual(shorts.wrap("Vaincre la négligence par la discipline", 18),
                         ["Vaincre la", "négligence par la", "discipline"])


class TextLayoutTests(SimpleTestCase):
    """Où vont le titre et les sous-titres, selon la vidéo et son fond (drawtext supposé présent)."""

    def command(self, kind, *, background=None, is_video=False):
        workdir = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, workdir, ignore_errors=True)
        plan = shorts.ShortPlan(
            pieces=[shorts.Piece(path="/a.mp4" if kind == render.RUSH else "/a.wav", start=0.0, length=4.0,
                                 has_video=kind == render.RUSH)],
            length=4.0, kind=kind, title="Dieu est fidèle", workdir=workdir,
            cues=[shorts.Cue(0.0, 4.0, "Il ne nous abandonne jamais")],
            background_path=background, background_is_video=is_video)
        with mock.patch.object(render, "has_filter", return_value=True):
            args = shorts.command(plan, workdir / "out.mp4")
        graph = args[args.index("-filter_complex") + 1]
        return plan, graph, sorted(f.name for f in workdir.glob("*.txt"))

    def subtitle_top(self, graph):
        return int(graph.split("st0-0.txt")[1].split(":y=")[1].split(":")[0])

    def test_an_audio_on_a_still_background_has_no_title_and_centered_subtitles(self):
        plan, graph, files = self.command(render.AUDIO, background="/fond.png")
        self.assertTrue(plan.centered_subtitles)
        self.assertNotIn("titre-0.txt", files)
        lines_height = int(shorts.SUBTITLE_SIZE * 1.25)
        self.assertEqual(self.subtitle_top(graph), (shorts.HEIGHT - 2 * lines_height) // 2)

    def test_rushes_and_video_backgrounds_keep_the_title_and_subtitles_below(self):
        below = (shorts.HEIGHT - shorts.FRAME_HEIGHT) // 2 + shorts.FRAME_HEIGHT + 90
        for kind, background, is_video in ((render.RUSH, None, False), (render.AUDIO, "/fond.mp4", True)):
            with self.subTest(kind=kind, video_background=is_video):
                plan, graph, files = self.command(kind, background=background, is_video=is_video)
                self.assertFalse(plan.centered_subtitles)
                self.assertIn("titre-0.txt", files)
                self.assertEqual(self.subtitle_top(graph), below)


@skipUnless(HAS_FFMPEG, "ffmpeg n'est pas installé")
class ShortRenderTests(TestCase):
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
        make_logo(self.tmp / "logo.png")
        with (self.tmp / "logo.png").open("rb") as fh:
            logo = Asset.objects.create(kind=Asset.Kind.LOGO, name="logo", file=File(fh, name="logo.png"))
        self.template = factories.template(logo=logo)
        self.video = factories.video(user=self.member, tpl=self.template)

    def add(self, name, seconds, make):
        make(self.tmp / name, seconds)
        info = probe(self.tmp / name)
        with (self.tmp / name).open("rb") as fh:
            return SourceFile.objects.create(
                batch=self.video.batch, video=self.video, file=File(fh, name=name), original_name=name,
                duration_seconds=info.duration_seconds, has_video=info.has_video, width=info.width,
                height=info.height)

    def short(self, start, end):
        return Short.objects.create(video=self.video, start=start, end=end, title="Dieu est fidèle",
                                    subtitle_text="Il ne nous abandonne jamais.", status=Short.Status.RENDERING)

    def test_a_short_spanning_two_rushes_is_rendered_vertically(self):
        from .tasks import render_short

        self.add("partie-1.mp4", 3, make_rush)
        self.add("partie-2.mp4", 3, lambda p, s: make_rush(p, s, size="1280x720", frequency=600))
        listening.assemble_video(self.video)
        short = self.short(2.0, 5.0)

        render_short(short.pk)

        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.RENDERED, short.error_message)
        self.assertTrue(short.output.name.startswith("shorts/"))
        info = probe(short.output.path)
        self.assertEqual((info.width, info.height), (1080, 1920))
        self.assertAlmostEqual(info.duration_seconds, 3.0, delta=0.15)
        if not render.has_filter("drawtext"):
            self.assertIn("sous-titres omis", short.error_message)

    def test_an_audio_short_shows_the_template_background_and_its_waveform(self):
        from .tasks import render_short

        ProductionTemplate.objects.filter(pk=self.template.pk).update(
            visual_style=ProductionTemplate.VisualStyle.WAVEFORM)
        self.add("culte.wav", 6, lambda p, s: make_wav(p, seconds=s, frequency=220))
        listening.assemble_video(self.video)
        short = self.short(1.0, 5.0)

        render_short(short.pk)

        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.RENDERED, short.error_message)
        info = probe(short.output.path)
        self.assertEqual((info.has_video, info.width, info.height), (True, 1080, 1920))
        self.assertAlmostEqual(info.duration_seconds, 4.0, delta=0.15)

    def use_backgrounds(self, *, horizontal=True, vertical=True):
        """Fonds du modèle : horizontal rouge (16:9), vertical bleu (9:16)."""
        updates = {}
        for wanted, kind, name, size, color in (
                (horizontal, Asset.Kind.BACKGROUND, "fond.png", "1920x1080", "red"),
                (vertical, Asset.Kind.BACKGROUND_VERTICAL, "fond-vertical.png", "1080x1920", "blue")):
            if not wanted:
                continue
            ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s={size}", "-frames:v", "1", str(self.tmp / name))
            with (self.tmp / name).open("rb") as fh:
                asset = Asset.objects.create(kind=kind, name=name, file=File(fh, name=name))
            updates["background" if kind == Asset.Kind.BACKGROUND else "background_vertical"] = asset
        ProductionTemplate.objects.filter(pk=self.template.pk).update(**updates)
        self.template.refresh_from_db()

    def corner_color(self, path):
        """Couleur (R, G, B) d'un pixel près du coin en bas à gauche de la première image."""
        out = self.tmp / "pixel.rgb"
        ffmpeg("-i", str(path), "-vf", "crop=2:2:20:1880", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
               str(out))
        return tuple(out.read_bytes()[:3])

    def test_an_audio_short_uses_the_vertical_background_of_the_template(self):
        from .tasks import render_short

        self.use_backgrounds()
        ProductionTemplate.objects.filter(pk=self.template.pk).update(
            visual_style=ProductionTemplate.VisualStyle.WAVEFORM)
        self.add("culte.wav", 6, lambda p, s: make_wav(p, seconds=s, frequency=220))
        listening.assemble_video(self.video)
        plan = shorts.plan_for(self.short(1.0, 5.0), list(self.video.sources.all()), self.tmp)
        self.assertTrue(plan.vertical_background)
        self.assertEqual(Path(plan.background_path).name, self.template.background_vertical.file.name.split("/")[-1])

        short = self.short(1.0, 5.0)
        render_short(short.pk)
        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.RENDERED, short.error_message)
        red, green, blue = self.corner_color(short.output.path)
        self.assertGreater(blue, 150, "le bas de l'écran est le fond vertical bleu, pas le fond horizontal flouté")
        self.assertLess(red, 80)

    def test_without_a_vertical_background_the_horizontal_one_is_blurred_behind(self):
        from .tasks import render_short

        self.use_backgrounds(vertical=False)
        self.add("culte.wav", 6, lambda p, s: make_wav(p, seconds=s))
        listening.assemble_video(self.video)
        short = self.short(1.0, 5.0)
        render_short(short.pk)
        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.RENDERED, short.error_message)
        red, green, blue = self.corner_color(short.output.path)
        self.assertGreater(red, blue, "fond horizontal rouge, flouté et assombri")

    def test_a_short_outside_the_kept_files_fails_and_can_be_retried(self):
        from .tasks import render_short

        self.add("culte.wav", 4, lambda p, s: make_wav(p, seconds=s))
        listening.assemble_video(self.video)
        short = self.short(30.0, 60.0)
        with self.assertLogs("processing.tasks", "WARNING"):
            render_short(short.pk)
        short.refresh_from_db()
        self.assertEqual(short.status, Short.Status.ACCEPTED)
        self.assertIn("hors des fichiers", short.error_message)


class ShortButtonTests(TestCase):
    def setUp(self):
        from productions.tests import factories

        self.member = factories.member()
        self.video = factories.video(user=self.member)
        SourceFile.objects.create(batch=self.video.batch, video=self.video, file="sources/culte.m4a",
                                  original_name="culte.m4a", duration_seconds=600)
        listening.assemble_video(self.video)
        self.client.force_login(self.member)
        self.accepted = Short.objects.create(video=self.video, start=10, end=50, title="A",
                                             status=Short.Status.ACCEPTED)
        self.proposed = Short.objects.create(video=self.video, start=100, end=140, title="B")

    def test_one_short_is_queued_and_its_card_polls_until_ready(self):
        with mock.patch("productions.views.render_short") as task, self.captureOnCommitCallbacks(execute=True):
            card = self.client.post(reverse("productions:short_render", args=[self.accepted.pk]),
                                    headers={"HX-Request": "true"})
        task.delay.assert_called_once_with(self.accepted.pk)
        self.assertContains(card, "Création du Short en cours")
        self.assertContains(card, 'hx-trigger="every 3s"')
        Short.objects.filter(pk=self.accepted.pk).update(status=Short.Status.RENDERED, output="shorts/a.mp4")
        card = self.client.get(reverse("productions:short_state", args=[self.accepted.pk]),
                               headers={"HX-Request": "true"})
        self.assertContains(card, "/media/shorts/a.mp4")
        self.assertContains(card, "Refaire le Short")
        self.assertNotContains(card, "hx-trigger")

    def test_all_accepted_shorts_are_queued_even_once_the_video_is_approved(self):
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.APPROVED)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]) + "?etape=shorts")
        self.assertContains(page, "Créer les 1 Short retenu")
        with mock.patch("productions.views.render_short") as task, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("productions:shorts_render_all", args=[self.video.pk]))
        self.assertRedirects(response, reverse("productions:video_detail", args=[self.video.pk]) + "?etape=shorts",
                             fetch_redirect_response=False)
        task.delay.assert_called_once_with(self.accepted.pk)
        self.proposed.refresh_from_db()
        self.assertEqual(self.proposed.status, Short.Status.PROPOSED, "un extrait non retenu n'est pas rendu")

    def test_a_proposed_short_cannot_be_rendered(self):
        with mock.patch("productions.views.render_short") as task, self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:short_render", args=[self.proposed.pk]))
        task.delay.assert_not_called()
