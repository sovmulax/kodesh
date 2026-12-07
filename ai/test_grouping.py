import datetime
import shutil
import tempfile
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.utils import timezone

from productions.models import Batch, SourceFile, Video
from productions.tests import factories

from . import grouping, themes
from .openrouter import ChatResult
from .tasks import transcribe_batch

PARDON = ("Le thème de ce matin est le pardon. Lisons Matthieu 18, verset 21. Pierre demande combien de fois "
          "pardonner à son frère. Le pardon libère celui qui pardonne et celui qui est pardonné. ") * 4
PRIERE = ("Ce soir nous parlons de la prière dans le secret. Lisons Matthieu 6, verset 6. Entre dans ta chambre, "
          "ferme la porte et prie ton Père qui est là dans le secret. La prière secrète change le cœur. ") * 4
PARKING = "Le parking sera fermé samedi pour travaux, merci de garer vos voitures dans la rue voisine. " * 8


def moment(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime(2026, 12, day, hour, minute))


@override_settings(OPENROUTER_API_KEY="", OPENROUTER_SIMULATION=False)
class GroupingTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = factories.member()
        self.batch = Batch.objects.create(template=factories.template(), created_by=self.user,
                                          status=Batch.Status.TRANSCRIBING)

    def add(self, name, text="", *, duration=600, **fields):
        source = SourceFile(batch=self.batch, original_name=name, duration_seconds=duration, **fields)
        source.file.save(name, ContentFile(b"audio"), save=False)
        if text:
            source.transcript = text
            source.theme_hints = themes.analyze(text).to_dict()
            source.transcribed_at = timezone.now()
        source.save()
        return source

    def names(self, groups):
        return [sorted(s.original_name for s in g.sources) for g in groups]

    # --- Règles --------------------------------------------------------------------------

    def test_files_that_follow_each_other_form_one_video(self):
        a = self.add("a.m4a", name_recorded_at=moment(6, 10, 0), duration=1200)
        b = self.add("b.m4a", name_recorded_at=moment(6, 10, 30), duration=1200)  # 10 min de pause
        c = self.add("c.m4a", tag_creation_time=moment(6, 10, 25), duration=600)  # l'autre téléphone
        groups, unclassified = grouping.by_rules([a, b, c])
        self.assertEqual(self.names(groups), [["a.m4a", "b.m4a", "c.m4a"]])
        self.assertEqual(unclassified, [])
        self.assertIn("enregistrés à la suite le 06/12/2026", groups[0].reason)

    def test_a_long_pause_or_another_day_separates_videos(self):
        morning = self.add("matin.m4a", name_recorded_at=moment(6, 10, 0), duration=3600)
        evening = self.add("soir.m4a", name_recorded_at=moment(6, 18, 0), duration=3600)
        next_day = self.add("lundi.m4a", name_recorded_at=moment(7, 10, 0), duration=600)
        groups, _ = grouping.by_rules([morning, evening, next_day])
        self.assertEqual(self.names(groups), [["matin.m4a"], ["soir.m4a"], ["lundi.m4a"]])

    def test_a_file_without_time_joins_the_culte_it_talks_about(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        etude = self.add("etude.m4a", PRIERE, name_recorded_at=moment(6, 19))
        whatsapp = self.add("PTT-20261206-WA0001.opus", PARDON, name_received_on=datetime.date(2026, 12, 6))
        groups, _ = grouping.by_rules([culte, etude, whatsapp])
        self.assertEqual(self.names(groups), [["PTT-20261206-WA0001.opus", "culte.m4a"], ["etude.m4a"]])
        self.assertIn("mêmes références ou mots-clés", groups[0].reason)

    def test_a_distinct_message_without_time_gets_its_own_video(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        other = self.add("Voice 003.m4a", PARKING)
        groups, unclassified = grouping.by_rules([culte, other])
        self.assertEqual(self.names(groups), [["culte.m4a"], ["Voice 003.m4a"]])
        self.assertEqual(unclassified, [])

    def test_an_isolated_fragment_joins_the_only_possible_culte(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        fragment = self.add("Voice 004.m4a", "Amen. Que Dieu vous bénisse.", duration=40)
        groups, unclassified = grouping.by_rules([culte, fragment])
        self.assertEqual(self.names(groups), [["Voice 004.m4a", "culte.m4a"]])
        self.assertIn("bout trop court", groups[0].reason)

    def test_a_fragment_that_fits_nowhere_stays_unclassified(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        etude = self.add("etude.m4a", PRIERE, name_recorded_at=moment(6, 19))
        fragment = self.add("Voice 004.m4a", "Amen.", duration=10)
        early = self.add("PTT-20261205-WA0003.opus", "Bonsoir les choristes.", name_received_on=datetime.date(2026, 12, 5))
        groups, unclassified = grouping.by_rules([culte, etude, fragment, early])
        self.assertEqual(self.names(groups), [["culte.m4a"], ["etude.m4a"]])
        self.assertEqual(sorted(s.original_name for s in unclassified), ["PTT-20261205-WA0003.opus", "Voice 004.m4a"])

    def test_without_any_clue_everything_stays_together(self):
        a, b = self.add("Voice 001.m4a"), self.add("Voice 002.m4a")  # ni date ni transcription
        groups, unclassified = grouping.by_rules([a, b])
        self.assertEqual(self.names(groups), [["Voice 001.m4a", "Voice 002.m4a"]])
        self.assertEqual(unclassified, [])

    # --- IA ---------------------------------------------------------------------------------

    def ai_client(self, data):
        client = mock.Mock()
        client.chat_json.return_value = ChatResult(data=data, model="test/modele", prompt_tokens=10,
                                                   completion_tokens=5, cost=None)
        return client

    @override_settings(OPENROUTER_API_KEY="cle", OPENROUTER_DEFAULT_MODEL="test/modele")
    def test_the_ai_corrects_the_first_grouping(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        louange = self.add("louange.m4a", "Levons-nous et chantons. Alléluia, gloire à Dieu.", name_recorded_at=moment(6, 18))
        groups, unclassified = grouping.by_rules([culte, louange])
        client = self.ai_client({
            "videos": [{"fichiers": [1, 2], "sujet": "Le pardon", "raison": "La louange ouvre ce culte."}],
            "non_classes": [],
        })
        groups, unclassified = grouping.by_ai([culte, louange], groups, unclassified, client=client)
        self.assertEqual(self.names(groups), [["culte.m4a", "louange.m4a"]])
        self.assertEqual(groups[0].subject, "Le pardon")
        prompt = client.chat_json.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Fichier 1 : culte.m4a", prompt)
        self.assertIn("Références : Matthieu 18:21", prompt)
        self.assertIn("- Vidéo 2 : fichiers 2", prompt)

    @override_settings(OPENROUTER_API_KEY="cle", OPENROUTER_DEFAULT_MODEL="test/modele")
    def test_an_inconsistent_ai_answer_is_refused(self):
        a = self.add("a.m4a", PARDON, name_recorded_at=moment(6, 10))
        b = self.add("b.m4a", PRIERE, name_recorded_at=moment(6, 19))
        groups, unclassified = grouping.by_rules([a, b])
        for data in ({"videos": [{"fichiers": [1], "sujet": "", "raison": ""}], "non_classes": []},
                     {"videos": [{"fichiers": [1, 2, 3], "sujet": "", "raison": ""}], "non_classes": []},
                     {"videos": [{"fichiers": [1, 2], "sujet": "", "raison": ""}], "non_classes": [2]}):
            with self.assertRaises(grouping.GroupingError):
                grouping.by_ai([a, b], groups, unclassified, client=self.ai_client(data))

    @override_settings(OPENROUTER_API_KEY="cle", OPENROUTER_DEFAULT_MODEL="test/modele")
    def test_when_the_ai_fails_the_first_grouping_is_kept(self):
        self.add("a.m4a", PARDON, name_recorded_at=moment(6, 10))
        self.add("b.m4a", PRIERE, name_recorded_at=moment(6, 19))
        with mock.patch.object(grouping, "by_ai", side_effect=grouping.GroupingError("fichiers oubliés : [2]")), \
                self.assertLogs("ai.grouping", "WARNING"):
            videos = grouping.group_batch(self.batch)
        self.assertEqual(len(videos), 2)
        line = self.batch.log_entries.get(key="regroupement")
        self.assertIn("celui des dates et des transcriptions est gardé", line.message)

    # --- Application ---------------------------------------------------------------------------

    def test_a_deposit_with_two_cultes_gives_two_videos(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        copy = self.add("copie.m4a", duplicate_of=culte)
        etude = self.add("etude.m4a", PRIERE, name_recorded_at=moment(9, 19))
        with mock.patch("ai.tasks.listening.transcribe_source"):
            transcribe_batch(self.batch.pk)
        for source in (culte, copy, etude):
            source.refresh_from_db()
        videos = list(self.batch.videos.order_by("pk"))
        self.assertEqual(len(videos), 2)
        self.assertEqual([culte.video, copy.video, etude.video], [videos[0], videos[0], videos[1]])
        self.assertEqual([v.event_date for v in videos], [datetime.date(2026, 12, 6), datetime.date(2026, 12, 9)])
        self.assertEqual({v.status for v in videos}, {Video.Status.TO_VALIDATE})
        self.assertIn("pardon", videos[0].transcript.lower())
        self.assertNotIn("secret", videos[0].transcript)
        log = list(self.batch.log_entries.values_list("message", flat=True))
        self.assertIn("2 fichier(s) regroupé(s) d'après les dates et les transcriptions : 2 vidéo(s).", log)
        self.assertTrue(any(m.startswith(f"Vidéo n° {videos[1].pk} prête à relire.") for m in log), log)

    def test_files_already_in_a_video_never_move(self):
        culte = self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        video = Video.objects.create(batch=self.batch, template=self.batch.template, status=Video.Status.TO_VALIDATE)
        SourceFile.objects.filter(pk=culte.pk).update(video=video)
        late = self.add("suite.m4a", PARDON, name_recorded_at=moment(6, 10, 50))
        placed = grouping.group_batch(self.batch)
        late.refresh_from_db()
        self.assertEqual(placed, [video])
        self.assertEqual(late.video, video, "le fichier relancé rejoint la vidéo déjà faite")
        self.assertEqual(self.batch.videos.count(), 1)

    # --- Correction par l'équipe ---------------------------------------------------------------

    def two_videos(self):
        self.add("culte.m4a", PARDON, name_recorded_at=moment(6, 10))
        self.add("etude.m4a", PRIERE, name_recorded_at=moment(9, 19))
        with mock.patch("ai.tasks.listening.transcribe_source"):
            transcribe_batch(self.batch.pk)
        return list(self.batch.videos.order_by("pk"))

    def test_moving_a_file_recomposes_both_videos(self):
        culte, etude = self.two_videos()
        extra = self.add("Voice 009.m4a", PRIERE)
        SourceFile.objects.filter(pk=extra.pk).update(video=culte)
        extra.refresh_from_db()
        old, new, deleted = grouping.move_source(extra, etude, user=self.user)
        self.assertEqual((old, new, deleted), (culte, etude, False))
        culte.refresh_from_db()
        etude.refresh_from_db()
        self.assertIn("[Voice 009.m4a]", etude.transcript)
        self.assertNotIn("Voice 009", culte.transcript)
        self.assertIn("Voice 009.m4a", etude.events.get(action="edited").comment)

    def test_moving_the_last_file_out_deletes_the_empty_video(self):
        culte, etude = self.two_videos()
        source = etude.sources.get()
        _old, new, deleted = grouping.move_source(source, grouping.NEW, user=self.user)
        self.assertTrue(deleted)
        self.assertFalse(Video.objects.filter(pk=etude.pk).exists())
        self.assertEqual(new.status, Video.Status.TO_VALIDATE)
        self.assertEqual(new.event_date, datetime.date(2026, 12, 9))

        _old, new, _deleted = grouping.move_source(culte.sources.get(), None, user=self.user)
        self.assertIsNone(new)
        self.assertFalse(Video.objects.filter(pk=culte.pk).exists())

    def test_no_move_while_the_deposit_is_working(self):
        culte, _etude = self.two_videos()
        Batch.objects.filter(pk=self.batch.pk).update(status=Batch.Status.TRANSCRIBING)
        source = SourceFile.objects.select_related("batch").get(video=culte)
        with self.assertRaises(grouping.MoveError):
            grouping.move_source(source, grouping.NEW, user=self.user)


@override_settings(OPENROUTER_API_KEY="", OPENROUTER_SIMULATION=False)
class OrderTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = factories.member()
        self.video = factories.video(user=self.user)
        self.files = [self.add(name, 100) for name in ("a.m4a", "b.m4a", "c.m4a")]
        from . import listening

        listening.assemble_video(self.video)

    def add(self, name, duration):
        source = SourceFile(batch=self.video.batch, video=self.video, original_name=name, duration_seconds=duration,
                            name_recorded_at=moment(6, 10, len(name) + ord(name[0]) % 10))
        source.file.save(name, ContentFile(b"audio"), save=False)
        source.save()
        return source

    def test_video_assembled_before_the_order_screen_gets_its_timeline_back(self):
        from . import listening

        for source in self.files:
            SourceFile.objects.filter(pk=source.pk).update(
                transcript="Parole.", transcript_segments=[{"start": 0.0, "end": 5.0, "text": "Parole."}])
        listening.assemble_video(self.video)
        SourceFile.objects.filter(video=self.video).update(timeline_offset=None)   # comme avant la migration 0006
        self.video.refresh_from_db()

        kept = listening.kept_sources(self.video)
        self.assertEqual([s.original_name for s in kept], ["a.m4a", "b.m4a", "c.m4a"])
        self.assertEqual([s.timeline_offset for s in kept], [0, 100, 200])

    def test_new_order_shifts_shorts_and_drops_those_of_a_removed_file(self):
        from productions.models import Short

        a, b, c = self.files
        in_b = Short.objects.create(video=self.video, start=110, end=150)   # dans b (100 → 200)
        in_c = Short.objects.create(video=self.video, start=210, end=250)   # dans c (200 → 300)
        moved, removed = grouping.set_order(self.video, [b.pk, a.pk, c.pk], [b.pk, a.pk], user=self.user)
        self.assertEqual((moved, removed), (1, 1))
        in_b.refresh_from_db()
        self.assertEqual((in_b.start, in_b.end), (10, 50), "b passe en tête : son Short le suit")
        self.assertFalse(Short.objects.filter(pk=in_c.pk).exists(), "c est retiré de la vidéo")
        for source in self.files:
            source.refresh_from_db()
        self.assertEqual([(s.position, s.included, s.timeline_offset) for s in (a, b, c)],
                         [(2, True, 100.0), (1, True, 0.0), (3, False, None)])
        self.assertIn("b.m4a → a.m4a → c.m4a (retiré)", self.video.events.get(action="ordered").comment)

    def test_the_list_must_match_the_video(self):
        a, b, _c = self.files
        with self.assertRaises(grouping.MoveError):
            grouping.set_order(self.video, [a.pk, b.pk], [a.pk], user=self.user)
        with self.assertRaises(grouping.MoveError):
            grouping.set_order(self.video, [f.pk for f in self.files], [], user=self.user)

    def test_order_page_and_save(self):
        from django.urls import reverse

        a, b, c = self.files
        self.client.force_login(self.user)
        page = self.client.get(reverse("productions:video_detail", args=[self.video.pk]))
        self.assertContains(page, 'id="order-list"')
        self.assertContains(page, "Construire la piste maîtresse")
        response = self.client.post(reverse("productions:video_order", args=[self.video.pk]),
                                    {"order": [c.pk, a.pk, b.pk], "included": [c.pk, a.pk, b.pk]})
        self.assertRedirects(response, reverse("productions:video_detail", args=[self.video.pk]),
                             fetch_redirect_response=False)
        from . import listening

        self.assertEqual([s.pk for s in listening.kept_sources(self.video)], [c.pk, a.pk, b.pk])

        with mock.patch("productions.views.build_master_audio") as task, self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:video_ai", args=[self.video.pk, "master"]))
        task.delay.assert_called_once_with(self.video.pk, self.user.pk)
