"""Écran de montage : début, fin et passages retirés, réglés à la souris sur une frise."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock, skipUnless

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ai import listening
from productions import editing
from productions.models import SourceFile, Video, VideoEvent

from . import factories


class EditingTests(SimpleTestCase):
    def test_cuts_are_sorted_merged_and_kept_inside_the_track(self):
        cuts = [{"start": 50, "end": 40}, {"start": 10, "end": 20}, {"start": 15, "end": 25},
                {"start": 95, "end": 130}, {"start": 60, "end": 60.05}]
        self.assertEqual(editing.clean_cuts(cuts, 100), [
            {"start": 10.0, "end": 25.0}, {"start": 40.0, "end": 50.0}, {"start": 95.0, "end": 100.0},
        ], "fusionnées, remises dans l'ordre, ramenées à la piste ; une coupe de 0,05 s est ignorée")

    def test_kept_ranges_follow_the_start_the_end_and_the_cuts(self):
        ranges = editing.kept_ranges(100, 5, 90, [{"start": 20, "end": 30}, {"start": 0, "end": 8},
                                                  {"start": 85, "end": 99}])
        self.assertEqual(ranges, [(8.0, 20.0), (30.0, 85.0)])
        self.assertEqual(editing.kept_length(ranges), 67)
        self.assertEqual(editing.kept_ranges(100), [(0.0, 100.0)], "sans montage : toute la piste")

    def test_validate_cleans_and_refuses_what_makes_no_sense(self):
        self.assertEqual(editing.validate(100, "2", 99.98, [{"start": 50, "end": 40}]),
                         (2.0, None, [{"start": 40.0, "end": 50.0}]), "une fin au bout de la piste = jusqu'au bout")
        with self.assertRaisesMessage(editing.EditError, "après le début"):
            editing.validate(100, 30, 20, [])
        with self.assertRaisesMessage(editing.EditError, "presque rien"):
            editing.validate(100, 0, None, [{"start": 0, "end": 99.5}])
        with self.assertRaisesMessage(editing.EditError, "illisible"):
            editing.validate(100, 0, None, [{"debut": 3}])


class MontagePageTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.member = factories.member()
        self.video = factories.video(user=self.member)
        self.url = reverse("productions:video_montage", args=[self.video.pk])
        self.client.force_login(self.member)

    def add(self, name, seconds, has_video=True):
        source = SourceFile.objects.create(batch=self.video.batch, video=self.video, file=f"sources/{name}",
                                           original_name=name, duration_seconds=seconds, has_video=has_video,
                                           waveform=[0.1, 0.5, 0.9])
        listening.assemble_video(self.video)
        return source

    def save(self, payload):
        return self.client.post(self.url, json.dumps(payload), content_type="application/json")

    def test_the_page_lays_the_kept_files_end_to_end_and_prepares_the_thumbnails(self):
        first, second = self.add("partie-1.mp4", 60), self.add("partie-2.mp4", 30)
        Video.objects.filter(pk=self.video.pk).update(trim_start=4, cuts=[{"start": 20, "end": 25}])

        with mock.patch("productions.views.make_filmstrip") as task, self.captureOnCommitCallbacks(execute=True):
            page = self.client.get(self.url)

        self.assertContains(page, 'id="montage-data"')
        self.assertContains(page, "Enregistrer le montage")
        self.assertContains(page, "vignettes des rushes sont en préparation")
        self.assertEqual(sorted(c.args[0] for c in task.delay.call_args_list), [first.pk, second.pk])
        data = page.context["editor"]
        self.assertEqual([(c["name"], c["start"], c["duration"]) for c in data["clips"]],
                         [("partie-1.mp4", 0.0, 60), ("partie-2.mp4", 60.0, 30)])
        self.assertEqual((data["total"], data["trim_start"], data["cuts"]), (90.0, 4, [{"start": 20.0, "end": 25.0}]))
        self.assertTrue(data["can_edit"])

        detail = self.client.get(reverse("productions:video_detail", args=[self.video.pk]) + "?etape=rendu")
        self.assertContains(detail, "Ouvrir le montage")
        self.assertContains(detail, "Durée gardée 1:21 sur 1:30 · 1 passage retiré · commence à 0:04.")

    def test_the_intro_audio_is_given_to_the_monitor(self):
        from library.models import Asset

        self.add("partie-1.mp4", 60)
        intro = Asset.objects.create(name="Intro", kind=Asset.Kind.INTRO, file="assets/intro.mp4")
        jingle = Asset.objects.create(name="Jingle", kind=Asset.Kind.JINGLE, file="assets/jingle.mp3")
        self.video.template.intro, self.video.template.intro_audio = intro, jingle
        self.video.template.save()
        with mock.patch("productions.views.make_filmstrip"), \
                mock.patch("processing.render.clip_info", return_value=mock.Mock(duration=8.0)):
            data = self.client.get(self.url).context["editor"]
        self.assertEqual(data["intro"]["music"], {"name": "Jingle", "url": "/media/assets/jingle.mp3"})
        self.assertEqual(data["intro"]["duration"], 8.0)
        self.assertIsNone(data["outro"])

    def test_saving_the_montage(self):
        self.add("partie-1.mp4", 60)
        response = self.save({"trim_start": 2, "trim_end": 58, "cuts": [{"start": 30, "end": 20}]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"trim_start": 2.0, "trim_end": 58.0,
                                           "cuts": [{"start": 20.0, "end": 30.0}], "changed": True})
        self.video.refresh_from_db()
        self.assertEqual((self.video.trim_start, self.video.trim_end, self.video.cuts),
                         (2.0, 58.0, [{"start": 20.0, "end": 30.0}]))
        event = self.video.events.get(action=VideoEvent.Action.EDITED)
        self.assertIn("Montage : 1 passage retiré, durée gardée 46 s", event.comment)

        again = self.save({"trim_start": 2, "trim_end": 58, "cuts": [{"start": 20, "end": 30}]})
        self.assertFalse(again.json()["changed"])
        self.assertEqual(self.video.events.filter(action=VideoEvent.Action.EDITED).count(), 1)

    def test_a_wrong_montage_is_refused(self):
        self.add("partie-1.mp4", 60)
        response = self.save({"trim_start": 40, "trim_end": 10, "cuts": []})
        self.assertEqual(response.status_code, 400)
        self.assertIn("après le début", response.json()["error"])
        self.assertEqual(self.client.post(self.url, "[1, 2]", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(self.url, "pas du json", content_type="application/json").status_code, 400)

    def test_read_only_once_the_video_is_no_longer_editable(self):
        self.add("partie-1.mp4", 60)
        Video.objects.filter(pk=self.video.pk).update(status=Video.Status.APPROVED)
        with mock.patch("productions.views.make_filmstrip"):
            page = self.client.get(self.url)
        self.assertContains(page, "Lecture seule")
        self.assertNotContains(page, "Enregistrer le montage")
        response = self.save({"trim_start": 2, "cuts": []})
        self.assertEqual(response.status_code, 403)

    def test_without_files_the_page_says_where_to_choose_them(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Aucun fichier n'est gardé")
        self.assertNotContains(page, 'id="montage-data"')


@skipUnless(shutil.which("ffmpeg"), "ffmpeg n'est pas installé")
class FilmstripTests(SimpleTestCase):
    def test_a_strip_of_thumbnails_side_by_side(self):
        from processing import filmstrip
        from processing.test_render import make_rush

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            make_rush(folder / "rush.mp4", 3)
            frames = filmstrip.make(folder / "rush.mp4", 3, folder / "bande" / "rush.jpg")
            self.assertEqual(frames, filmstrip.MIN_FRAMES)
            size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                   str(folder / "bande" / "rush.jpg")], capture_output=True, text=True, check=True)
            self.assertEqual(size.stdout.strip(), f"{160 * frames},90")
        self.assertEqual(filmstrip.frame_count(3600), 90)
        with self.assertRaises(filmstrip.FilmstripError):
            filmstrip.make("rush.mp4", 0, "bande.jpg")
