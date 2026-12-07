"""Espace disque : mesure de ce que Kodesh occupe, et libération de place sans gêner le travail."""
import os
import shutil
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from productions import storage
from productions.models import Short, SourceFile, StorageCleanup, Video, VideoEvent

from . import factories


class StorageTestCase(TestCase):
    def setUp(self):
        self.media = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.admin = factories.administrator()

    def put(self, name, size=1000, age_days=2):
        path = self.media / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        then = time.time() - age_days * 86400
        os.utime(path, (then, then))
        return name

    def published(self, days_ago=10, title="La foi", youtube_url=""):
        video = factories.video(user=self.admin, status=Video.Status.PUBLISHED, title=title, youtube_url=youtube_url)
        event = VideoEvent.objects.create(video=video, action=VideoEvent.Action.PUBLISHED)
        VideoEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        return video

    def equip(self, video, prefix):
        """Donne à la vidéo un fichier déposé, ses vignettes, une piste maîtresse, un rendu et un Short."""
        source = SourceFile.objects.create(
            batch=video.batch, video=video, original_name=f"{prefix}.mp4", has_video=True,
            file=self.put(f"sources/{video.batch_id}/{prefix}.mp4", 5000),
            filmstrip=self.put(f"filmstrips/{prefix}.jpg", 300), filmstrip_frames=12)
        Video.objects.filter(pk=video.pk).update(master_audio=self.put(f"masters/{prefix}.wav", 2000),
                                                 output=self.put(f"renders/{prefix}.mp4", 4000))
        short = Short.objects.create(video=video, start=0, end=30, status=Short.Status.RENDERED,
                                     output=self.put(f"shorts/{prefix}.mp4", 700))
        video.refresh_from_db()
        return source, short


class MeasureTests(StorageTestCase):
    def test_usage_by_folder_and_the_disk(self):
        self.put("sources/1/a.m4a", 3000)
        self.put("renders/v.mp4", 1000)
        self.put("assets/2026/intro.mp4", 500)
        self.put("divers/note.txt", 10)
        rows, total = storage.usage()
        by_key = {row["key"]: row for row in rows}
        self.assertEqual((by_key["sources"]["bytes"], by_key["sources"]["files"]), (3000, 1))
        self.assertEqual(by_key["other"]["bytes"], 10)
        self.assertEqual(total, 4510)
        self.assertTrue(by_key["renders"]["work"])
        self.assertFalse(by_key["assets"]["work"], "la bibliothèque n'est pas un dossier de travail")
        self.assertGreater(storage.disk().total, 0)

    def test_sizes_are_written_in_usual_units(self):
        self.assertEqual([storage.human_size(v) for v in (0, 820, 1024, 4710, 1536 * 1024, 1288490188,
                                                         150 * 1024 ** 3, 3 * 1024 ** 4)],
                         ["0 o", "820 o", "1 Ko", "4,6 Ko", "1,5 Mo", "1,2 Go", "150 Go", "3 To"])

    def test_low_space(self):
        gb = 1024 ** 3
        self.assertTrue(storage.Disk(total=500 * gb, used=495 * gb, free=5 * gb).low)
        self.assertTrue(storage.Disk(total=50 * gb, used=46 * gb, free=4 * gb).low)
        self.assertFalse(storage.Disk(total=500 * gb, used=300 * gb, free=200 * gb).low)

    def test_a_selection_never_takes_the_library(self):
        selection = storage.Selection()
        self.assertFalse(selection.add("assets/2026/intro.mp4"))
        self.assertFalse(selection.add("sources/../assets/intro.mp4"))
        self.assertFalse(selection.add(""))
        self.assertTrue(selection.add(self.put("renders/v.mp4", 10)))
        self.assertFalse(selection.add("renders/v.mp4"), "pas deux fois le même fichier")
        self.assertEqual((selection.count, selection.bytes), (1, 10))


class FreeTests(StorageTestCase):
    def test_the_working_files_of_published_videos_only(self):
        done = self.published()
        source, short = self.equip(done, "publiee")
        busy = factories.video(user=self.admin)
        busy_source, _ = self.equip(busy, "en-cours")
        loose = SourceFile.objects.create(batch=done.batch, original_name="ecarte.m4a",
                                          file=self.put(f"sources/{done.batch_id}/ecarte.m4a", 100))

        selection = storage.working_files()
        self.assertEqual(sorted(selection.names), sorted([
            f"sources/{done.batch_id}/publiee.mp4", "filmstrips/publiee.jpg", "masters/publiee.wav",
            f"sources/{done.batch_id}/ecarte.m4a"]))
        self.assertEqual(selection.bytes, 5000 + 300 + 2000 + 100)

        with self.captureOnCommitCallbacks(execute=True):
            cleanup = storage.free(selection, user=self.admin, kind=StorageCleanup.Kind.WORKING)

        self.assertEqual((cleanup.files, cleanup.bytes, cleanup.user), (4, 7400, self.admin))
        source.refresh_from_db()
        loose.refresh_from_db()
        done.refresh_from_db()
        self.assertEqual((source.file.name, source.filmstrip.name, source.filmstrip_frames), ("", "", 0))
        self.assertEqual((loose.file.name, done.master_audio.name), ("", ""))
        self.assertEqual(done.output.name, "renders/publiee.mp4", "la vidéo rendue reste")
        self.assertTrue((self.media / "renders/publiee.mp4").exists())
        self.assertFalse((self.media / f"sources/{done.batch_id}").exists(), "le dossier vidé du dépôt est rangé")
        self.assertTrue((self.media / "sources").is_dir())
        busy_source.refresh_from_db()
        self.assertTrue(busy_source.file and (self.media / busy_source.file.name).exists(), "vidéo en cours intacte")
        event = done.events.get(action=VideoEvent.Action.FILES_FREED)
        self.assertIn("Fichiers de travail supprimés du serveur : 3 fichiers", event.comment)
        self.assertTrue(storage.working_files_freed(done))
        self.assertFalse(storage.working_files(), "plus rien à supprimer")

    def test_old_renders_after_the_chosen_delay(self):
        old, recent = self.published(days_ago=200), self.published(days_ago=10)
        _source, old_short = self.equip(old, "ancienne")
        self.equip(recent, "recente")

        selection = storage.old_renders(90)
        self.assertEqual(sorted(selection.names), ["renders/ancienne.mp4", "shorts/ancienne.mp4"])
        with self.captureOnCommitCallbacks(execute=True):
            storage.free(selection, user=self.admin, kind=StorageCleanup.Kind.OLD_RENDERS)
        old.refresh_from_db()
        old_short.refresh_from_db()
        self.assertEqual((old.output.name, old_short.output.name), ("", ""))
        self.assertFalse((self.media / "renders/ancienne.mp4").exists())
        self.assertTrue((self.media / "renders/recente.mp4").exists())
        self.assertEqual(len(storage.old_renders(7).names), 2, "la récente, avec un délai plus court")

    def test_orphans_are_old_files_that_nothing_uses(self):
        video = factories.video(user=self.admin)
        self.equip(video, "utilisee")
        self.put("renders/video-3-20261101.part.mp4", 900)
        self.put("renders/video-3-ancien.mp4", 800)
        self.put("renders/en-ecriture.part.mp4", 900, age_days=0)
        self.put("assets/2026/sans-modele.mp4", 900)

        selection = storage.orphans()
        self.assertEqual(selection.names, ["renders/video-3-20261101.part.mp4", "renders/video-3-ancien.mp4"])
        with self.captureOnCommitCallbacks(execute=True):
            storage.free(selection, user=self.admin, kind=StorageCleanup.Kind.ORPHANS)
        self.assertFalse((self.media / "renders/video-3-ancien.mp4").exists())
        self.assertTrue((self.media / "renders/en-ecriture.part.mp4").exists(), "trop récent : peut-être en cours")
        self.assertTrue((self.media / "assets/2026/sans-modele.mp4").exists(), "la bibliothèque n'est jamais touchée")
        self.assertTrue((self.media / "renders/utilisee.mp4").exists())

    def test_one_video_by_choice(self):
        video = self.published()
        self.equip(video, "choix")
        with self.assertRaisesMessage(storage.StorageError, "au moins un type"):
            storage.video_files(video, [])
        selection = storage.video_files(video, ["shorts", "inconnu"])
        self.assertEqual(selection.names, ["shorts/choix.mp4"])

        busy = factories.video(user=self.admin)
        with self.assertRaisesMessage(storage.StorageError, "Seule une vidéo publiée"):
            storage.video_files(busy, ["render"])

    def test_the_heaviest_videos_first(self):
        light, heavy = self.published(title="Légère"), self.published(title="Lourde")
        self.equip(light, "legere")
        self.equip(heavy, "lourde")
        Video.objects.filter(pk=heavy.pk).update(output=self.put("renders/lourde-1080p.mp4", 90000))
        rows, count = storage.video_rows()
        self.assertEqual(count, 2)
        self.assertEqual([row["video"].title for row in rows], ["Lourde", "Légère"])
        self.assertEqual([part["bytes"] for part in rows[0]["parts"]], [7300, 90000, 700])


class StoragePageTests(StorageTestCase):
    url = reverse("productions:storage")

    def test_only_for_administrators(self):
        self.client.force_login(factories.member())
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(reverse("productions:dashboard")), "Espace disque")

    def test_the_page_shows_the_space_and_what_can_be_freed(self):
        video = self.published(title="Le bon berger")
        self.equip(video, "berger")
        self.client.force_login(self.admin)
        page = self.client.get(self.url)
        self.assertContains(page, "Disque du serveur")
        self.assertContains(page, "Travail des vidéos publiées")
        self.assertContains(page, "Le bon berger")
        self.assertContains(page, 'href="/espace-disque/"')
        self.assertEqual(page.context["working"].count, 3)

    def test_nothing_is_deleted_without_the_confirmation(self):
        video = self.published()
        self.equip(video, "garde")
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {"action": "working"}, follow=True)
        self.assertContains(response, "Cochez la case de confirmation")
        self.assertTrue((self.media / "masters/garde.wav").exists())
        self.assertFalse(StorageCleanup.objects.exists())

    def test_freeing_from_the_page(self):
        video = self.published(days_ago=400)
        self.equip(video, "page")
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, {"action": "old_renders", "jours": "365", "confirme": "1"},
                                        follow=True)
        self.assertRedirects(response, self.url + "?jours=365")
        self.assertContains(response, "2 fichiers supprimés")
        self.assertFalse((self.media / "renders/page.mp4").exists())
        cleanup = StorageCleanup.objects.get()
        self.assertEqual((cleanup.kind, cleanup.detail), ("old_renders", "publiées depuis plus de 1 an"))
        self.assertContains(response, "Dernières libérations")

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {"action": "video", "video": video.pk, "parts": ["working"], "confirme": "1"})
        self.assertFalse((self.media / "masters/page.wav").exists())

    def test_the_dashboard_warns_when_space_runs_low(self):
        self.client.force_login(self.admin)
        gb = 1024 ** 3
        with mock.patch("productions.storage.disk", return_value=storage.Disk(500 * gb, 497 * gb, 3 * gb)):
            page = self.client.get(reverse("productions:dashboard"))
        self.assertContains(page, "Libérer de la place")


class FreedVideoPagesTests(StorageTestCase):
    def test_the_video_pages_say_the_files_were_freed(self):
        video = self.published(youtube_url="https://youtu.be/abc")
        self.equip(video, "liberee")
        with self.captureOnCommitCallbacks(execute=True):
            storage.free(storage.video_files(video, ["working", "render", "shorts"]), user=self.admin,
                         kind=StorageCleanup.Kind.VIDEO)
        self.client.force_login(self.admin)
        detail = reverse("productions:video_detail", args=[video.pk])

        files = self.client.get(detail + "?etape=fichiers")
        self.assertContains(files, "Fichier supprimé du serveur pour libérer de la place.")
        self.assertContains(files, "Supprimée du serveur pour libérer de la place")
        rendu = self.client.get(detail + "?etape=rendu")
        self.assertContains(rendu, "Le MP4 a été supprimé du serveur")
        self.assertContains(rendu, "https://youtu.be/abc")
        self.assertNotContains(rendu, "Ouvrir le montage")
        shorts = self.client.get(detail + "?etape=shorts")
        self.assertContains(shorts, "Fichier supprimé du serveur pour libérer de la place.")
        with mock.patch("productions.views.make_filmstrip") as task:
            montage = self.client.get(reverse("productions:video_montage", args=[video.pk]))
        self.assertContains(montage, "le montage ne peut plus être affiché")
        task.delay.assert_not_called()


class HealthTests(TestCase):
    def test_health_checks_the_database(self):
        with override_settings(CELERY_TASK_ALWAYS_EAGER=True):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["database"], "ok")

    def test_health_fails_without_redis(self):
        with override_settings(CELERY_TASK_ALWAYS_EAGER=False, CELERY_BROKER_URL="redis://127.0.0.1:1/0"):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "erreur")
