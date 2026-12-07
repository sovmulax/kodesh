"""OpenRouter simulé : forme des réponses, erreurs, rédaction tirée de la transcription."""
import base64
import json
import shutil
import subprocess
from decimal import Decimal
from unittest import skipUnless

from django.test import SimpleTestCase, TestCase, override_settings

from library.models import Speaker
from productions.tests import factories

from . import prompts, services, simulation
from .models import AIUsage
from .openrouter import OpenRouterClient, OpenRouterError, get_client

SERMON = """[culte-salle.m4a]
Bienvenue à tous, merci d'être là ce matin. Levons-nous et chantons.
[culte-pupitre.opus]
Le thème de ce matin, c'est pardonner comme Dieu nous a pardonné.
Ouvrons nos bibles dans Matthieu chapitre dix-huit, à partir du verset vingt et un.
Pierre demande combien de fois il faut pardonner à son frère. Jésus répond que le pardon ne se compte pas.
Le serviteur avait une dette immense, et le roi lui a remis toute sa dette par pure grâce.
Celui qui a été pardonné est appelé à pardonner à son tour, de tout son cœur.
Pardonner ne veut pas dire oublier : c'est remettre la dette entre les mains de Dieu.
L'apôtre Paul le dit dans Éphésiens 4 verset 32 : pardonnez-vous réciproquement."""

PRAYER = """Ce soir, ouvrons Matthieu chapitre 6 verset 5. Quand tu pries, entre dans ta chambre et ferme la porte.
Prier, ce n'est pas réciter des formules : c'est parler au Père qui est là dans le secret.
Jésus lui-même se retirait pour prier, nous dit Luc 5 verset 16. Prions avec des mots simples.
Celui qui prie dans le secret apprend à faire confiance au Père pour chaque besoin de la journée."""


def metadata_prompt(transcript, **context):
    lines = [f"{key} : {value}" for key, value in context.items()]
    return "\n".join([*lines, "", "Transcription :", transcript])


def payload(user_text, *, schema_name="metadonnees_video", schema=prompts.METADATA_SCHEMA, **extra):
    data = {
        "model": "simulation/redacteur",
        "messages": [{"role": "system", "content": "Consignes."}, {"role": "user", "content": user_text}],
        "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
        "provider": {"data_collection": "deny", "require_parameters": True},
    }
    data.update(extra)
    return data


def post(data, headers=None):
    headers = {"Authorization": "Bearer simulation"} if headers is None else headers
    return simulation.respond("POST", "/api/v1/chat/completions", headers, json.dumps(data).encode())


class ResponseShapeTests(SimpleTestCase):
    def test_answer_has_the_shape_of_openrouter(self):
        status, body = post(payload(metadata_prompt(SERMON)))
        self.assertEqual(status, 200)
        self.assertTrue(body["id"].startswith("gen-"))
        self.assertEqual(body["object"], "chat.completion")
        self.assertEqual(body["model"], "simulation/redacteur")
        self.assertEqual(body["choices"][0]["finish_reason"], "stop")
        usage = body["usage"]
        self.assertEqual(usage["total_tokens"], usage["prompt_tokens"] + usage["completion_tokens"])
        self.assertGreater(usage["cost"], 0)
        data = json.loads(body["choices"][0]["message"]["content"])
        self.assertEqual(simulation.conformity_errors(data, prompts.METADATA_SCHEMA), [])

    def test_real_model_names_are_marked_as_simulated(self):
        _status, body = post(payload("Transcription :\nBonjour.", model="fournisseur/grand-modele"))
        self.assertEqual(body["model"], "simulation/fournisseur/grand-modele")

    def test_errors(self):
        self.assertEqual(post(payload("x"), headers={})[0], 401)
        self.assertEqual(simulation.respond("POST", "/api/v1/models", {"Authorization": "Bearer k"}, b"{}")[0], 404)
        self.assertEqual(post({"model": "simulation/redacteur"})[0], 400)
        status, body = post(payload("x", model="simulation/erreur-402"))
        self.assertEqual((status, body["error"]["code"]), (402, 402))
        self.assertIn("credits", body["error"]["message"])

    def test_fallback_model_takes_over_except_for_account_errors(self):
        status, body = post(payload("Transcription :\nBonjour.", model="simulation/erreur-429",
                                    models=["simulation/erreur-429", "simulation/secours"]))
        self.assertEqual((status, body["model"]), (200, "simulation/secours"))
        status, _body = post(payload("x", model="simulation/erreur-402", models=["simulation/erreur-402", "simulation/secours"]))
        self.assertEqual(status, 402)
        status, _body = post(payload("x", model="simulation/erreur-503"))
        self.assertEqual(status, 503)

    def test_too_few_tokens_cuts_the_answer(self):
        status, body = post(payload(metadata_prompt(SERMON), max_tokens=20))
        self.assertEqual((status, body["choices"][0]["finish_reason"]), (200, "length"))
        with self.assertRaises(json.JSONDecodeError):
            json.loads(body["choices"][0]["message"]["content"])

    def test_scripted_answer_is_checked_against_the_schema(self):
        status, body = simulation.respond(
            "POST", "/api/v1/chat/completions", {"Authorization": "Bearer k"},
            json.dumps(payload("x")).encode(), write=lambda _p: {"titre": "Sans le reste"},
        )
        self.assertEqual(status, 500)
        self.assertIn("theme manquant", body["error"]["message"])

    def test_unknown_schema_gets_a_conforming_placeholder(self):
        schema = {"type": "object", "properties": {"n": {"type": "number"}, "l": {"type": "array", "items": {"type": "string"}}},
                  "required": ["n", "l"], "additionalProperties": False}
        status, body = post(payload("x", schema_name="autre", schema=schema))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body["choices"][0]["message"]["content"]), {"n": 0, "l": []})


class WriterTests(SimpleTestCase):
    def test_announced_theme_references_and_quote(self):
        data = simulation.write_metadata(metadata_prompt(SERMON, Orateur="Samuel Kouadio (Pasteur)"))
        self.assertEqual(data["theme"], "Pardonner comme Dieu nous a pardonné")
        self.assertEqual(data["references"], ["Matthieu 18:21", "Éphésiens 4:32"])
        self.assertEqual(data["titre"], "Pardonner comme Dieu nous a pardonné")
        self.assertIn("de Samuel Kouadio.", data["resume"])
        self.assertIn("Matthieu 18:21 et Éphésiens 4:32", data["resume"])
        self.assertNotIn("Bienvenue", data["resume"], "les mots d'accueil ne sont pas cités")
        self.assertNotIn("culte-salle", data["resume"])
        self.assertIn("pardon", data["tags"])
        self.assertIn("Matthieu 18", data["tags"])
        self.assertIn("Samuel Kouadio", data["tags"])
        self.assertLessEqual(len(data["tags"]), 12)

    def test_theme_found_when_not_announced(self):
        data = simulation.write_metadata(metadata_prompt(PRAYER))
        self.assertEqual(data["theme"], "La prière")
        self.assertEqual(data["titre"], "La prière selon Matthieu 6")
        self.assertTrue(data["resume"].startswith("Ce message parle de la prière."))

    def test_team_subject_comes_before_guesses(self):
        data = simulation.write_metadata(metadata_prompt(PRAYER, **{"Sujet indiqué par l'équipe": "Le Notre Père"}))
        self.assertEqual((data["theme"], data["titre"]), ("Le Notre Père", "Le Notre Père"))

    def test_shorts_follow_the_request(self):
        segments, t = [], 0.0
        sentences = [
            "Bienvenue à tous, merci pour votre présence et vos offrandes.",
            "Pierre demande combien de fois il faut pardonner à son frère qui l'a offensé.",
            "Jésus répond que le pardon ne se compte pas, il se donne sans mesure.",
            "Le serviteur avait une dette immense que le roi lui a remise.",
            "Souvenez-vous : celui qui a été pardonné est appelé à pardonner à son tour.",
            "Pardonner ne veut pas dire oublier, c'est remettre la dette à Dieu.",
            "Les annonces de la semaine : réunion des responsables mardi.",
        ]
        for sentence in sentences:
            segments.append(f"[{t:.1f}–{t + 15:.1f}] {sentence}")
            t += 15.4
        prompt = "Propose entre 1 et 2 passages, chacun de 25 à 40 secondes.\n\nSegments :\n" + "\n".join(segments)
        extraits = simulation.write_shorts(prompt)["extraits"]
        self.assertEqual(simulation.conformity_errors({"extraits": extraits}, prompts.SHORTS_SCHEMA), [])
        self.assertTrue(1 <= len(extraits) <= 2)
        for extrait in extraits:
            self.assertTrue(25 <= extrait["fin"] - extrait["debut"] <= 40)
            self.assertLess(len(extrait["titre"]), 70)
            self.assertGreater(extrait["debut"], 0, "l'accueil n'est pas proposé")
            self.assertLess(extrait["fin"], 15.4 * 6, "les annonces ne sont pas proposées")
        ordered = sorted((e["debut"], e["fin"]) for e in extraits)
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(ordered, ordered[1:])))


def mp3(seconds):
    """Un passage d'audio en MP3 (une note), tel que Kodesh l'envoie à transcrire."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}",
         "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "-"],
        capture_output=True, check=True,
    ).stdout


def hear_request(audio, *, model="openai/whisper-large-v3", audio_format="mp3", hear=None, headers=None):
    data = {
        "model": model,
        "input_audio": {"data": base64.b64encode(audio).decode(), "format": audio_format},
        "language": "fr",
        "provider": {"data_collection": "deny"},
    }
    headers = {"Authorization": "Bearer simulation"} if headers is None else headers
    return simulation.respond("POST", "/api/v1/audio/transcriptions", headers, json.dumps(data).encode(), hear=hear)


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg et ffprobe sont nécessaires.")
class TranscriptionSimulationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.audio = mp3(4)

    def test_placeholder_says_nobody_listened(self):
        status, body = hear_request(self.audio)
        self.assertEqual(status, 200)
        self.assertRegex(body["text"], r"^Transcription simulée d'un passage de 4,\d secondes")
        self.assertEqual(body["model"], "simulation/openai/whisper-large-v3")
        self.assertEqual(body["usage"]["seconds"], 4)
        self.assertGreater(body["usage"]["cost"], 0)

    def test_hear_supplies_the_text(self):
        heard = []
        status, body = hear_request(self.audio, hear=lambda audio: heard.append(audio) or "Bonjour à tous.")
        self.assertEqual((status, body["text"]), (200, "Bonjour à tous."))
        self.assertEqual(heard, [self.audio])

    def test_errors(self):
        self.assertEqual(hear_request(self.audio, headers={})[0], 401)
        self.assertEqual(hear_request(self.audio, model="")[0], 400)
        self.assertEqual(hear_request(self.audio, audio_format="opus")[0], 400)
        self.assertEqual(hear_request(b"")[0], 400)
        status, body = hear_request(self.audio, model="simulation/erreur-503")
        self.assertEqual((status, body["error"]["code"]), (503, 503))

    @override_settings(OPENROUTER_SIMULATION=True, OPENROUTER_API_KEY="")
    def test_through_the_client(self):
        with get_client() as client:
            result = client.transcribe_audio(model="simulation/whisper", audio=self.audio, audio_format="mp3")
            self.assertEqual(result.model, "simulation/whisper")
            self.assertEqual(result.seconds, 4.0)
            self.assertIsInstance(result.cost, Decimal)
            with self.assertRaises(OpenRouterError) as caught:
                client.transcribe_audio(model="simulation/erreur-429", audio=self.audio, audio_format="mp3")
            self.assertTrue(caught.exception.retryable)


@override_settings(OPENROUTER_SIMULATION=True, OPENROUTER_API_KEY="", OPENROUTER_DEFAULT_MODEL="simulation/redacteur")
class SimulatedApplicationTests(TestCase):
    def setUp(self):
        self.video = factories.video(transcript=SERMON, speaker=Speaker.objects.create(name="Samuel Kouadio"))

    def test_client_never_leaves_the_process(self):
        client = get_client(base_url="https://openrouter.invalid/api/v1")
        self.assertIsInstance(client, OpenRouterClient)
        result = client.chat_json(model="simulation/redacteur", messages=[{"role": "user", "content": "Transcription :\nBonjour."}],
                                  schema_name="metadonnees_video", schema=prompts.METADATA_SCHEMA)
        self.assertEqual(result.model, "simulation/redacteur")
        self.assertIsInstance(result.cost, Decimal)
        with self.assertRaises(OpenRouterError):
            client.chat_json(model="simulation/erreur-429", messages=[{"role": "user", "content": "x"}],
                             schema_name="metadonnees_video", schema=prompts.METADATA_SCHEMA)

    def test_ai_is_ready_without_a_key_and_fills_the_video(self):
        self.assertTrue(services.is_ready("metadata"))
        services.generate_metadata(self.video)
        self.video.refresh_from_db()
        self.assertEqual(self.video.theme, "Pardonner comme Dieu nous a pardonné")
        self.assertIn("Matthieu 18:21", self.video.bible_references)
        self.assertTrue(self.video.title.startswith("Pardonner comme Dieu nous a pardonné"))
        self.assertTrue(self.video.description)
        self.assertEqual(AIUsage.objects.get().model, "simulation/redacteur")

    def test_shorts_from_timed_segments(self):
        self.video.transcript_segments = [
            {"start": i * 12.0, "end": i * 12.0 + 11.5, "text": line}
            for i, line in enumerate(SERMON.splitlines()[3:])
        ]
        self.video.save()
        shorts = services.propose_shorts(self.video)
        self.assertTrue(shorts)
        for short in shorts:
            self.assertTrue(short.subtitle_text)
            self.assertTrue(short.title)

    def test_video_page_says_the_ai_is_simulated(self):
        self.client.force_login(self.video.created_by)
        page = self.client.get(f"/videos/{self.video.pk}/?etape=fiche")
        self.assertContains(page, "IA simulée")

    @override_settings(DEBUG=False)
    def test_warning_outside_development(self):
        from .checks import simulation_hors_developpement

        [warning] = simulation_hors_developpement(None)
        self.assertEqual(warning.id, "ai.W001")
