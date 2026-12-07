"""Test de bout en bout : deux dépôts réalistes traversent toute l'application.

Du dépôt des fichiers par un membre à la publication, en passant par l'analyse,
la transcription de chaque fichier, la recherche du thème, la rédaction par l'IA,
la relecture, le renvoi pour corrections et l'approbation par un administrateur.
Le scénario (e2e/scenario.py) décrit les fichiers ; e2e/audio.py les fabrique.

Par défaut, deux services sont remplacés par des doublures (e2e/fakes.py) :
- la transcription (Whisper) : elle rend ce que le scénario prévoit qu'on « entend » ;
- OpenRouter : un faux serveur HTTP qui rejoue une réponse type et garde les requêtes.
  Il transcrit aussi les morceaux d'audio envoyés quand l'équipe choisit, au dépôt, la
  transcription rapide par OpenRouter.

Avec les vrais services, les mêmes vérifications s'appliquent (elles portent sur le
sens, pas sur un texte exact) :
    KODESH_E2E_WHISPER=1      vraie transcription faster-whisper (modèle WHISPER_MODEL)
    KODESH_E2E_OPENROUTER=1   vraie IA (OPENROUTER_API_KEY et OPENROUTER_DEFAULT_MODEL)

Un compte rendu de ce que le système a retrouvé est écrit dans e2e/.cache/rapport.md.
"""
import datetime
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock, skipIf

from django.core.files import File
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import roles
from accounts.models import User
from ai.models import AIUsage
from ai.tasks import transcribe_video
from ai.themes import fold
from config.celery import app as celery_app
from library.models import Asset, ProductionTemplate, Speaker
from productions import journal, workflow
from productions.models import Batch, Short, Video, VideoEvent

from . import audio, fakes, report

REAL_WHISPER = os.environ.get("KODESH_E2E_WHISPER") == "1"
REAL_AI = os.environ.get("KODESH_E2E_OPENROUTER") == "1"
SKIP_REASON = audio.available()

CULTE = [
    "20261206_095812.m4a",
    "20261206_101640.m4a",
    "20261206_103955.m4a",
    "PTT-20261206-WA0007.opus",
    "AUD-20261206-WA0008.opus",
    "PTT-20261205-WA0003.opus",
]
ETUDE = ["Enregistrement 12.m4a", "Enregistrement 13.m4a"]
FOOTER = "Retrouvez tous nos cultes et enseignements sur notre chaîne. Église évangélique de la Grâce (fictive)."


@skipIf(SKIP_REASON, SKIP_REASON)
class BoutEnBoutTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.audio_dir, cls.manifest = audio.build()
        fakes.use_manifest(cls.manifest)
        cls.media = tempfile.mkdtemp(prefix="kodesh-e2e-media-")
        overrides = {
            "MEDIA_ROOT": cls.media,
            "MEDIA_USE_X_ACCEL": False,
            "TRANSCRIPTION_ENABLED": True,
            "AI_AUTO_METADATA": True,
        }
        if not REAL_WHISPER:
            overrides["TRANSCRIPTION_BACKEND"] = "e2e.fakes.transcribe"
        cls.fake_ai = None
        if not REAL_AI:
            cls.fake_ai = fakes.FakeOpenRouter().start()
            overrides.update(
                OPENROUTER_API_KEY="cle-de-test",
                OPENROUTER_BASE_URL=cls.fake_ai.base_url,
                OPENROUTER_DEFAULT_MODEL="simulation/redacteur",
            )
        cls._settings = override_settings(**overrides)
        cls._settings.enable()
        # Les tâches Celery s'exécutent sur place, et leurs erreurs remontent au test.
        cls._celery = (celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates)
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

    @classmethod
    def tearDownClass(cls):
        celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates = cls._celery
        cls._settings.disable()
        if cls.fake_ai:
            cls.fake_ai.stop()
        shutil.rmtree(cls.media, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create_user("grace", password="x", first_name="Grâce", last_name="Adjoua")
        roles.set_role(cls.member, roles.MEMBER)
        cls.admin = User.objects.create_user("daniel", password="x", first_name="Daniel", last_name="Koffi")
        roles.set_role(cls.admin, roles.ADMIN)
        cls.pastor = Speaker.objects.create(name="Samuel Kouadio", role="Pasteur")
        cls.deacon = Speaker.objects.create(name="Paul Mensah", role="Diacre")
        Speaker.objects.create(name="Marthe Yao", role="Évangéliste")
        footer = Asset.objects.create(name="Pied de description", kind=Asset.Kind.TEXT, content=FOOTER)
        cls.culte_template = ProductionTemplate.objects.create(
            name="Culte du dimanche", description_footer=footer, fixed_tags="Église de la Grâce, culte"
        )
        cls.etude_template = ProductionTemplate.objects.create(
            name="Étude biblique",
            title_pattern="{titre} | {orateur} | Étude biblique du {date}",
            description_footer=footer,
            fixed_tags="Église de la Grâce, étude biblique",
        )

    def setUp(self):
        if self.fake_ai:
            self.fake_ai.requests.clear()

    # --- Outils -----------------------------------------------------------------------

    def upload(self, template, names, label, engine=None):
        """Le membre dépose les fichiers par le formulaire ; analyse, écoute et IA s'enchaînent.

        `engine` : « openrouter » pour cocher la transcription rapide (sinon, sur le serveur).
        """
        self.client.force_login(self.member)
        handles = [open(self.audio_dir / name, "rb") for name in names]
        data = {"template": template.pk, "label": label, "files": handles}
        if engine:
            data["transcription_engine"] = engine
        try:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("productions:batch_create"), data)
        finally:
            for handle in handles:
                handle.close()
        batch = Batch.objects.get(label=label)
        self.assertRedirects(response, reverse("productions:batch_detail", args=[batch.pk]))
        return batch

    def form_data(self, video, **changes):
        data = {
            "speaker": video.speaker_id or "",
            "event_date": video.event_date.isoformat() if video.event_date else "",
            "theme": video.theme,
            "bible_references": video.bible_references,
            "subject": video.subject,
            "title": video.title,
            "description": video.description,
            "tags": video.tags,
            "trim_start": video.trim_start,
            "trim_end": video.trim_end if video.trim_end is not None else "",
        }
        data.update(changes)
        return data

    def ai_requests(self, path="/chat/completions", *, grouping=False):
        """Requêtes reçues par le faux OpenRouter : la rédaction (ou, avec `grouping`, le
        regroupement des fichiers en vidéos), ou `path` (/audio/transcriptions)."""
        if not self.fake_ai:
            return []
        payloads = [r["payload"] for r in self.fake_ai.requests if r["path"].endswith(path)]
        if path != "/chat/completions":
            return payloads
        return [p for p in payloads
                if (p["response_format"]["json_schema"]["name"] == "regroupement_audios") == grouping]

    @staticmethod
    def user_prompt(payload):
        return "\n".join(m["content"] for m in payload["messages"] if m["role"] == "user")

    def simulate_render(self, video):
        """Le rendu vidéo arrive après l'étape 0 : on le simule avec un vrai fichier MP4."""
        video = workflow.start_render(video, user=self.member)
        target = Path(tempfile.mkdtemp(dir=self.media)) / f"video-{video.pk}.mp4"
        source = video.batch.sources.order_by("created_at").first().file.path
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x2f5d8a:s=320x180:d=4",
             "-i", source, "-t", "4", "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(target)],
            check=True,
        )
        with target.open("rb") as fh:
            video.output.save(target.name, File(fh), save=False)
        video.save(update_fields=["output"])
        workflow.render_finished(video)
        video.refresh_from_db()
        return video

    # --- Le culte du dimanche --------------------------------------------------------

    def test_culte_du_dimanche(self):
        batch = self.upload(self.culte_template, CULTE, "Culte du 6 décembre")

        # 1. Analyse et écoute de chaque fichier
        batch.refresh_from_db()
        self.assertEqual(batch.status, Batch.Status.ANALYZED, batch.error_message)
        sources = {s.original_name: s for s in batch.sources.all()}
        self.assertEqual(set(sources), set(CULTE))

        duplicate = sources["AUD-20261206-WA0008.opus"]
        self.assertEqual(duplicate.duplicate_of, sources["PTT-20261206-WA0007.opus"])
        self.assertIsNone(duplicate.transcribed_at, "un doublon n'est pas transcrit une seconde fois")
        for name, source in sources.items():
            if name != duplicate.original_name:
                self.assertIsNotNone(source.transcribed_at, name)
                self.assertEqual(source.transcription_error, "", name)

        louange = sources["20261206_095812.m4a"]
        self.assertNotIn("amara", louange.transcript.lower(), "la phrase fantôme entendue dans la musique est retirée")
        self.assertLess(louange.speech_share, 0.6, "l'accueil est surtout de la louange")

        partie_1 = sources["20261206_101640.m4a"].hints
        self.assertIn("pardonner comme dieu nous a pardonne", fold(partie_1.announced_theme))
        self.assertIn("Matthieu 18:21-35", partie_1.reference_list())
        partie_2 = sources["20261206_103955.m4a"].hints
        self.assertIn("Éphésiens 4:32", partie_2.reference_list())
        self.assertIn("Colossiens 3:13", partie_2.reference_list())
        pupitre = sources["PTT-20261206-WA0007.opus"].hints
        self.assertTrue({"Matthieu 18:21-35", "Éphésiens 4:32", "Colossiens 3:13"} <= set(pupitre.reference_list()))
        self.assertTrue(any(fold(word).startswith("pardon") for word in pupitre.keywords[:3]), pupitre.keywords)

        chorale = sources["PTT-20261205-WA0003.opus"]
        self.assertIsNone(chorale.video_id, "reçu la veille du culte : il n'en fait pas partie, l'équipe décidera")
        self.assertEqual(sources["AUD-20261206-WA0008.opus"].video_id, sources["PTT-20261206-WA0007.opus"].video_id,
                         "un doublon suit son original")
        self.assertTrue(any(fold(word).startswith("repetition") for word in chorale.hints.keywords))
        for name in ("20261206_101640.m4a", "20261206_103955.m4a", "PTT-20261206-WA0007.opus"):
            self.assertNotIn("hors_sujet", sources[name].theme_hints, name)

        # 2. La vidéo : thème, références, orateur, date, puis rédaction par l'IA
        video = batch.videos.get()
        self.assertEqual(video.status, Video.Status.TO_VALIDATE)
        self.assertEqual(video.event_date, datetime.date(2026, 12, 6))
        self.assertEqual(video.speaker, self.pastor)
        self.assertIn("pardon", fold(video.theme))
        for ref in ("Matthieu 18:21-35", "Éphésiens 4:32", "Colossiens 3:13"):
            self.assertIn(ref, video.bible_references)
        self.assertNotIn("partitions", video.transcript, "le message de la chorale n'entre pas dans la vidéo")
        if self.fake_ai:
            [grouping] = self.ai_requests(grouping=True)
            prompt = self.user_prompt(grouping)
            self.assertIn("reçu sur WhatsApp le 05/12/2026", prompt)
            self.assertIn("Premier regroupement, d'après les métadonnées :", prompt)
        salle = [video.transcript.index(f"[{name}]") for name in ("20261206_095812.m4a", "20261206_101640.m4a", "20261206_103955.m4a")]
        self.assertEqual(salle, sorted(salle), "les fichiers de la salle sont assemblés dans l'ordre de l'enregistrement")
        self.assertTrue(video.title.endswith(" | Samuel Kouadio | Culte du 6 décembre 2026"), video.title)
        self.assertLessEqual(len(video.title), 100)
        self.assertTrue(video.description.endswith(FOOTER))
        self.assertTrue(video.tags.startswith("Église de la Grâce, culte"))
        actions = list(video.events.values_list("action", flat=True))
        self.assertIn(VideoEvent.Action.TRANSCRIBED, actions)
        self.assertIn(VideoEvent.Action.AI_GENERATED, actions)
        self.assertEqual(AIUsage.objects.filter(video=video, task_key="metadata").count(), 1)

        if self.fake_ai:
            [payload] = self.ai_requests()
            self.assertEqual(payload["model"], "simulation/redacteur")
            self.assertEqual(payload["provider"]["data_collection"], "deny")
            self.assertIn("theme", payload["response_format"]["json_schema"]["schema"]["required"])
            prompt = self.user_prompt(payload)
            self.assertIn("Orateur : Samuel Kouadio (Pasteur)", prompt)
            self.assertIn("Indices repérés automatiquement", prompt)
            self.assertIn("Thème qui semble annoncé par l'orateur : Pardonner comme Dieu nous a pardonné", prompt)
            self.assertIn("Matthieu 18:21-35", prompt)
            self.assertIn("serviteur impitoyable", prompt)
            self.assertNotIn("partitions", prompt)

        # 3. Ce que voit l'équipe
        page = self.client.get(reverse("productions:batch_detail", args=[batch.pk]))
        self.assertContains(page, "Thème annoncé")
        self.assertContains(page, "Pardonner comme Dieu nous a pardonné")
        self.assertContains(page, "Non classé")
        self.assertContains(page, "surtout de la musique")
        page = self.client.get(reverse("productions:video_detail", args=[video.pk]) + "?etape=fiche")
        self.assertContains(page, "Ce que dit la transcription")
        self.assertContains(page, "Matthieu 18:21-35")

        # 3 bis. Shorts. La piste maîtresse viendra de l'alignement des téléphones (étape 0) ;
        # en attendant, c'est le message vocal du pupitre, qui contient toute la prédication.
        with sources["PTT-20261206-WA0007.opus"].file.open("rb") as fh:
            video.master_audio.save("piste-maitresse.opus", File(fh), save=False)
        video.save(update_fields=["master_audio"])
        transcribe_video(video.pk)
        video.refresh_from_db()
        self.assertTrue(video.transcript_segments)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:video_ai", args=[video.pk, "shorts"]))
        shorts = list(video.shorts.order_by("start"))
        template = self.culte_template
        self.assertTrue(template.shorts_count_min <= len(shorts) <= template.shorts_count_max, len(shorts))
        for short, following in zip(shorts, shorts[1:] + [None]):
            self.assertTrue(template.shorts_duration_min * 0.8 <= short.duration <= template.shorts_duration_max)
            self.assertTrue(short.title and short.subtitle_text, short)
            if following:
                self.assertLessEqual(short.end, following.start, "les extraits ne se chevauchent pas")
        self.assertTrue(any("pardon" in fold(s.subtitle_text) for s in shorts), "au moins un extrait parle du pardon")
        self.assertEqual(AIUsage.objects.filter(video=video, task_key="shorts").count(), 1)
        self.client.post(reverse("productions:short_update", args=[shorts[0].pk]), {"status": Short.Status.ACCEPTED})
        shorts[0].refresh_from_db()
        self.assertEqual(shorts[0].status, Short.Status.ACCEPTED)

        # 4. Relecture par le membre, rendu (simulé), renvoi, correction, approbation
        description = video.description.replace(FOOTER, "Culte présidé par sœur Esther.\n\n" + FOOTER)
        response = self.client.post(
            reverse("productions:video_update", args=[video.pk]), self.form_data(video, description=description)
        )
        self.assertRedirects(response, reverse("productions:video_detail", args=[video.pk]))
        video.refresh_from_db()
        video = self.simulate_render(video)
        self.assertEqual(video.status, Video.Status.TO_APPROVE)

        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("productions:video_action", args=[video.pk, "send_back"]),
            {"comment": "Mentionner la parabole dans le titre."},
        )
        video.refresh_from_db()
        self.assertEqual(video.status, Video.Status.SENT_BACK)

        self.client.force_login(self.member)
        new_title = "La parabole du serviteur impitoyable | Samuel Kouadio | Culte du 6 décembre 2026"
        self.client.post(reverse("productions:video_update", args=[video.pk]), self.form_data(video, title=new_title))
        self.client.post(reverse("productions:video_action", args=[video.pk, "resubmit"]))
        video.refresh_from_db()
        self.assertEqual((video.status, video.title), (Video.Status.TO_APPROVE, new_title))

        self.client.force_login(self.admin)
        self.client.post(reverse("productions:video_action", args=[video.pk, "approve"]))
        video.refresh_from_db()
        self.assertEqual((video.status, video.approved_by), (Video.Status.APPROVED, self.admin))

        # 5. Téléchargement et publication
        self.client.force_login(self.member)
        download = self.client.get(video.output.url)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "video/mp4")
        self.assertIn(b"ftyp", b"".join(download.streaming_content)[:32])
        self.client.post(
            reverse("productions:video_action", args=[video.pk, "publish"]),
            {"youtube_url": "https://www.youtube.com/watch?v=exemple"},
        )
        video.refresh_from_db()
        self.assertEqual(video.status, Video.Status.PUBLISHED)
        self.assertEqual(
            list(video.events.order_by("created_at", "pk").values_list("action", flat=True)),
            ["transcribed", "created", "ai_generated", "ai_generated", "edited", "render_started", "render_finished", "sent_back",
             "edited", "submitted", "approved", "published"],
        )
        report.record("Culte du dimanche 6 décembre", batch, video, self.ai_requests())

    # --- L'étude biblique : un thème jamais annoncé ----------------------------------

    def test_etude_biblique_theme_non_annonce(self):
        batch = self.upload(self.etude_template, ETUDE, "Étude biblique du 9 décembre")
        batch.refresh_from_db()
        self.assertEqual(batch.status, Batch.Status.ANALYZED, batch.error_message)
        sources = {s.original_name: s for s in batch.sources.all()}
        self.assertIn("Matthieu 6:5", sources["Enregistrement 12.m4a"].hints.reference_list())
        self.assertIn("Luc 5:16", sources["Enregistrement 13.m4a"].hints.reference_list())

        video = batch.videos.get()
        hints = video.hints
        self.assertEqual(hints.announcements, [], "l'orateur n'annonce pas son thème")
        self.assertTrue(any(fold(word).startswith("pri") for word in hints.keywords[:3]), hints.keywords)
        self.assertEqual(video.event_date, datetime.date(2026, 12, 9), "date lue dans les métadonnées des fichiers")
        self.assertIsNone(video.speaker, "personne n'est nommé : l'orateur reste à choisir")
        self.assertIn("pri", fold(video.theme), "l'IA retrouve le thème : la prière")
        self.assertIn("Matthieu 6:5", video.bible_references)
        self.assertIn("Luc 5:16", video.bible_references)

        if self.fake_ai:
            [payload] = self.ai_requests()
            prompt = self.user_prompt(payload)
            self.assertNotIn("Thème qui semble annoncé", prompt)
            self.assertIn("Mots qui reviennent le plus :", prompt)
            self.assertIn("Matthieu 6:5", prompt)
            self.assertIn("Notre Père", prompt)
            self.assertEqual(
                video.bible_references, "Matthieu 6:5-13, Luc 5:16", "la référence précise de l'IA remplace l'autre"
            )

        # Le membre choisit l'orateur, puis redemande une proposition à l'IA.
        self.client.force_login(self.member)
        self.client.post(
            reverse("productions:video_update", args=[video.pk]), self.form_data(video, speaker=self.deacon.pk)
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("productions:video_ai", args=[video.pk, "metadata"]))
        video.refresh_from_db()
        self.assertTrue(video.title.endswith(" | Paul Mensah | Étude biblique du 9 décembre 2026"), video.title)
        if self.fake_ai:
            self.assertEqual(len(self.ai_requests()), 2)
            self.assertIn("Orateur : Paul Mensah (Diacre)", self.user_prompt(self.ai_requests()[-1]))
        report.record("Étude biblique du mercredi 9 décembre", batch, video, self.ai_requests())

    # --- Transcription rapide par OpenRouter, choisie au dépôt -------------------------

    def test_transcription_rapide_par_openrouter(self):
        if self.fake_ai:
            self.fake_ai.learn_chunks(self.audio_dir, self.manifest)
        with mock.patch("ai.transcription.transcribe_file") as local:
            batch = self.upload(self.culte_template, CULTE, "Culte du 6 décembre (rapide)", engine="openrouter")
        local.assert_not_called()

        # 1. Les mêmes fichiers, transcrits par morceaux : le thème est retrouvé de la même façon.
        batch.refresh_from_db()
        self.assertEqual(batch.status, Batch.Status.ANALYZED, batch.error_message)
        self.assertEqual(batch.transcription_engine, Batch.TranscriptionEngine.OPENROUTER)
        sources = {s.original_name: s for s in batch.sources.all()}
        self.assertIsNone(sources["AUD-20261206-WA0008.opus"].transcribed_at, "un doublon n'est pas envoyé")
        for name, source in sources.items():
            if source.duplicate_of_id:
                continue
            self.assertIsNotNone(source.transcribed_at, name)
            self.assertEqual(source.transcription_error, "", name)
            ends = [seg["end"] for seg in source.transcript_segments]
            self.assertEqual(ends, sorted(ends), f"{name} : segments dans l'ordre")
            self.assertLessEqual(ends[-1], source.duration_seconds + 0.05, name)
        self.assertNotIn("amara", sources["20261206_095812.m4a"].transcript.lower(),
                         "la phrase fantôme est retirée sans emporter la parole du même morceau")
        self.assertIn("Levons-nous et chantons", sources["20261206_095812.m4a"].transcript)
        partie_1 = sources["20261206_101640.m4a"].hints
        self.assertIn("pardonner comme dieu nous a pardonne", fold(partie_1.announced_theme))
        self.assertIsNone(sources["PTT-20261205-WA0003.opus"].video_id, "reçu la veille du culte : non classé")

        video = batch.videos.get()
        self.assertEqual(video.status, Video.Status.TO_VALIDATE)
        self.assertEqual(video.speaker, self.pastor)
        self.assertIn("pardon", fold(video.theme))
        for ref in ("Matthieu 18:21-35", "Éphésiens 4:32", "Colossiens 3:13"):
            self.assertIn(ref, video.bible_references)
        self.assertNotIn("partitions", video.transcript)
        self.assertTrue(video.title, "l'IA a rédigé le titre")

        # 2. Ce qui a été envoyé, et ce que cela coûte
        usages = AIUsage.objects.filter(task_key="transcription")
        self.assertEqual(usages.count(), 5, "une ligne de consommation par fichier transcrit")
        self.assertEqual(usages.filter(video=video).count(), 4, "celle du fichier non classé n'a pas de vidéo")
        self.assertTrue(all(u.audio_seconds for u in usages))
        if self.fake_ai:
            sent = self.ai_requests("/audio/transcriptions")
            self.assertGreater(len(sent), 5, "les fichiers longs sont envoyés en plusieurs morceaux")
            self.assertEqual(self.fake_ai.unknown_chunks, 0, "chaque morceau envoyé est découpé comme prévu")
            for payload in sent:
                self.assertEqual(payload["input_audio"]["format"], "mp3")
                self.assertEqual(payload["language"], "fr")
                self.assertEqual(payload["provider"]["data_collection"], "deny")
            self.assertEqual(len(self.ai_requests()), 1, "puis une seule demande de rédaction")

        # 3. Le journal raconte toute l'analyse ; il reste lisible une fois l'analyse finie.
        messages = list(batch.log_entries.values_list("message", flat=True))
        self.assertIn("Transcription : rapide, avec OpenRouter.", messages[0])
        self.assertTrue(any(m.startswith("Lecture de 6 fichier(s)") for m in messages), messages)
        self.assertTrue(any("même contenu que PTT-20261206-WA0007.opus" in m for m in messages), messages)
        self.assertTrue(any(m.startswith("Transcription de 5 fichier(s)") and "avec OpenRouter" in m
                            for m in messages), messages)
        self.assertEqual(sum(" : transcrit en " in m for m in messages), 5, messages)
        self.assertTrue(any(m.startswith("Vidéo prête à relire.") for m in messages), messages)
        self.assertTrue(any(m.startswith("L'IA propose le titre") for m in messages), messages)
        self.assertFalse(journal.is_working(batch))
        page = self.client.get(reverse("productions:batch_detail", args=[batch.pk]))
        self.assertContains(page, "Journal de l'analyse")
        self.assertNotContains(page, 'hx-trigger="every 2s"')
        report.record("Culte du 6 décembre, transcription rapide par OpenRouter", batch, video, self.ai_requests())

    # --- Sans IA configurée : le thème annoncé est quand même retrouvé ----------------

    def test_sans_ia_le_theme_annonce_est_retrouve(self):
        with override_settings(OPENROUTER_API_KEY=""):
            batch = self.upload(self.culte_template, CULTE[:3], "Culte sans IA")
        video = batch.videos.get()
        self.assertEqual(video.status, Video.Status.TO_VALIDATE)
        self.assertEqual(fold(video.theme), "pardonner comme dieu nous a pardonne")
        self.assertIn("Matthieu 18:21-35", video.bible_references)
        self.assertEqual(video.title, "", "sans IA, le titre reste à écrire")
        self.assertFalse(AIUsage.objects.filter(video=video).exists())
        self.assertEqual(self.ai_requests(), [])
