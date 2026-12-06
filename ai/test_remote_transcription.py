"""Transcription rapide par OpenRouter : découpage aux silences, envois, reprises, secours."""
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path
from unittest import mock, skipUnless

import httpx
from django.test import SimpleTestCase, TestCase, override_settings

from . import remote_transcription
from .models import AITask
from .openrouter import OpenRouterClient, OpenRouterError, TranscriptionResult
from .remote_transcription import plan_chunks
from .transcription import clean_segments

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class PlanTests(SimpleTestCase):
    def test_short_audio_is_one_chunk(self):
        self.assertEqual(plan_chunks(20.0, [(5.0, 6.0)], 30), [(0.0, 20.0)])

    def test_cut_in_the_middle_of_the_longest_pause(self):
        silences = [(9.0, 9.3), (14.0, 15.5), (22.0, 22.4), (41.0, 42.0)]
        plan = plan_chunks(50.0, silences, 30)
        self.assertEqual(plan, [(0.0, 14.75), (14.75, 41.5), (41.5, 50.0)])

    def test_pause_too_early_is_ignored(self):
        # Une pause 3 s après le début ferait un morceau minuscule : on coupe plus loin.
        plan = plan_chunks(40.0, [(2.5, 3.5), (20.0, 20.4)], 30)
        self.assertEqual(plan, [(0.0, 20.2), (20.2, 40.0)])

    def test_equal_pauses_prefer_the_later_one(self):
        plan = plan_chunks(40.0, [(10.0, 10.5), (25.0, 25.5)], 30)
        self.assertEqual(plan[0], (0.0, 25.25))

    def test_hard_cut_without_any_pause(self):
        self.assertEqual(plan_chunks(70.0, [], 30), [(0.0, 30.0), (30.0, 60.0), (60.0, 70.0)])

    def test_chunks_never_exceed_the_maximum(self):
        silences = [(t, t + 0.3) for t in range(3, 600, 7)]
        plan = plan_chunks(600.0, silences, 30)
        self.assertEqual(plan[0][0], 0.0)
        self.assertEqual(plan[-1][1], 600.0)
        for (start, end), (next_start, _end) in zip(plan, plan[1:]):
            self.assertEqual(end, next_start)
        self.assertTrue(all(end - start <= 30.0001 for start, end in plan))


def recording_client(handler):
    """Client OpenRouter dont les requêtes passent par `handler(request) -> httpx.Response`."""
    return OpenRouterClient("cle-de-test", base_url="https://openrouter.test/api/v1", transport=httpx.MockTransport(handler))


class ClientTests(SimpleTestCase):
    def test_request_and_answer(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json={
                "text": "  Bonjour à tous.  ", "model": "openai/whisper-large-v3",
                "usage": {"seconds": 28, "cost": 0.0028},
            })

        with recording_client(handler) as client:
            result = client.transcribe_audio(model="openai/whisper-large-v3", audio=b"ID3audio", audio_format="mp3",
                                             temperature=0.0)
        [request] = seen
        self.assertEqual(request.url.path, "/api/v1/audio/transcriptions")
        self.assertEqual(request.headers["Authorization"], "Bearer cle-de-test")
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "openai/whisper-large-v3")
        self.assertEqual(base64.b64decode(payload["input_audio"]["data"]), b"ID3audio")
        self.assertEqual(payload["input_audio"]["format"], "mp3")
        self.assertEqual(payload["language"], "fr")
        self.assertEqual(payload["temperature"], 0.0)
        self.assertEqual(payload["provider"], {"data_collection": "deny"})
        self.assertEqual(result, TranscriptionResult(
            text="Bonjour à tous.", model="openai/whisper-large-v3", seconds=28.0, input_tokens=0, output_tokens=0,
            cost=Decimal("0.0028"),
        ))

    def test_token_billed_models(self):
        seen = []

        def handler(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={"text": "Amen.", "usage": {"input_tokens": 410, "output_tokens": 3}})

        with recording_client(handler) as client:
            result = client.transcribe_audio(model="openai/gpt-4o-transcribe", audio=b"x", audio_format="mp3")
        self.assertEqual((result.model, result.input_tokens, result.output_tokens, result.cost),
                         ("openai/gpt-4o-transcribe", 410, 3, None))
        self.assertNotIn("temperature", seen[0], "pas de température imposée si la tâche n'en fixe pas")

    def test_errors_say_whether_to_retry(self):
        cases = {429: True, 502: True, 408: True, 400: False, 401: False, 402: False}
        for status, retryable in cases.items():
            with self.subTest(status=status), recording_client(
                lambda request, status=status: httpx.Response(status, json={"error": {"code": status, "message": "Non."}})
            ) as client:
                with self.assertRaises(OpenRouterError) as caught:
                    client.transcribe_audio(model="m", audio=b"x", audio_format="mp3")
                self.assertEqual(caught.exception.status, status)
                self.assertEqual(caught.exception.retryable, retryable)
                self.assertIn("Non.", str(caught.exception))

    def test_network_error_is_retryable(self):
        def handler(request):
            raise httpx.ConnectError("connexion refusée", request=request)

        with recording_client(handler) as client, self.assertRaises(OpenRouterError) as caught:
            client.transcribe_audio(model="m", audio=b"x", audio_format="mp3")
        self.assertIsNone(caught.exception.status)
        self.assertTrue(caught.exception.retryable)

    def test_answer_without_text(self):
        with recording_client(lambda request: httpx.Response(200, json={"usage": {}})) as client:
            with self.assertRaisesMessage(OpenRouterError, "sans texte"):
                client.transcribe_audio(model="m", audio=b"x", audio_format="mp3")


class FakeClient:
    """Faux client : reconnaît chaque morceau à son empreinte et suit un scénario.

    `script(index, model, attempt)` renvoie le texte du morceau ou lève une OpenRouterError.
    """

    def __init__(self, script, delay=0.0):
        self.script = script
        self.delay = delay
        self.by_hash = {}
        self.calls = []
        self.in_flight = self.most_in_flight = 0
        self._lock = threading.Lock()

    def learn(self, chunks):
        self.by_hash.update({hashlib.sha256(c.path.read_bytes()).hexdigest(): c.index for c in chunks})

    def transcribe_audio(self, *, model, audio, audio_format, language, temperature):
        index = self.by_hash[hashlib.sha256(audio).hexdigest()]
        with self._lock:
            attempt = sum(1 for i, m, _f, _l in self.calls if (i, m) == (index, model)) + 1
            self.calls.append((index, model, audio_format, language))
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            # Le premier morceau revient en dernier : l'ordre doit tenir quand même.
            time.sleep(self.delay + (0.05 if index == 0 else 0))
            text = self.script(index, model, attempt)
        finally:
            with self._lock:
                self.in_flight -= 1
        return TranscriptionResult(text=text, model=model, seconds=10.0, input_tokens=0, output_tokens=0,
                                   cost=Decimal("0.001"))

    def close(self):
        pass


def make_speech_like_audio(path):
    """32,4 s : trois « phrases » de 10 s séparées par des pauses de 1,2 s (à 10 s et 21,2 s)."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "aevalsrc='if(lt(mod(t,11.2),10),0.3*sin(2*PI*440*t),0)':s=16000:d=32.4", str(path)],
        check=True,
    )


@skipUnless(HAS_FFMPEG, "ffmpeg et ffprobe sont nécessaires.")
@override_settings(OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS=15, OPENROUTER_TRANSCRIPTION_CONCURRENCY=3)
class TranscribeTests(TestCase):
    TEXTS = ["Bonjour à tous.", "Ouvrons nos bibles.", "Amen."]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = Path(tempfile.mkdtemp(prefix="kodesh-test-stt-"))
        cls.audio = cls.folder / "culte.wav"
        make_speech_like_audio(cls.audio)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        patcher = mock.patch.object(remote_transcription, "RETRY_DELAYS", (0.0, 0.0))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.task = AITask.objects.get(key=AITask.Key.TRANSCRIPTION)

    def spying(self, client):
        """Le faux client apprend l'empreinte des morceaux au moment du découpage."""
        original = remote_transcription.prepare_chunks

        def spy(*args):
            chunks = original(*args)
            client.learn(chunks)
            return chunks

        return mock.patch.object(remote_transcription, "prepare_chunks", spy)

    def run_with(self, script, **options):
        client = FakeClient(script)
        with self.spying(client):
            result = remote_transcription.transcribe(self.audio, 32.4, client=client, **options)
        return result, client

    def short_audio(self):
        path = self.folder / "court.wav"
        if not path.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "aevalsrc='0.3*sin(2*PI*330*t)':s=16000:d=6", str(path)], check=True)
        return path

    @override_settings(OPENROUTER_TRANSCRIPTION_CONCURRENCY=6)
    def test_pieces_of_all_files_are_sent_together(self):
        client = FakeClient(lambda index, model, attempt: f"Morceau {index}.", delay=0.2)
        progress, done = [], {}
        files = [("long", self.audio, 32.4), ("court", self.short_audio(), 6.0)]
        with self.spying(client):
            remote_transcription.transcribe_many(
                files, client=client, on_progress=lambda key, n, total: progress.append((key, n, total)),
                on_done=lambda key, result, error: done.update({key: (result, error)}),
            )
        self.assertEqual(client.most_in_flight, 4, "les 3 morceaux du long fichier et celui du court, ensemble")
        self.assertEqual(done["long"][0].text, "Morceau 0. Morceau 1. Morceau 2.")
        self.assertEqual(done["court"][0].text, "Morceau 0.")
        self.assertEqual([e for _r, e in done.values()], [None, None])
        self.assertEqual([p for p in progress if p[0] == "court"], [("court", 0, 1), ("court", 1, 1)])
        self.assertEqual([p for p in progress if p[0] == "long"][-1], ("long", 3, 3))

    def test_one_unreadable_file_does_not_stop_the_others(self):
        client = FakeClient(lambda index, model, attempt: self.TEXTS[index])
        done = {}
        files = [("illisible", self.folder / "absent.m4a", 30.0), ("culte", self.audio, 32.4)]
        with self.spying(client):
            remote_transcription.transcribe_many(
                files, client=client, on_done=lambda key, result, error: done.update({key: (result, error)})
            )
        result, error = done["illisible"]
        self.assertIsNone(result)
        self.assertIn("Découpage de l'audio impossible", str(error))
        self.assertEqual(done["culte"][0].text, "Bonjour à tous. Ouvrons nos bibles. Amen.")

    def test_pieces_follow_the_pauses_and_come_back_in_order(self):
        progress = []
        result, client = self.run_with(lambda index, model, attempt: self.TEXTS[index],
                                       on_progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(result.chunk_count, 3)
        self.assertEqual(result.text, "Bonjour à tous. Ouvrons nos bibles. Amen.")
        bounds = [(s["start"], s["end"]) for s in result.segments]
        self.assertEqual(len(bounds), 3)
        for (start, end), (expected_start, expected_end) in zip(bounds, [(0, 10), (11.2, 21.2), (22.4, 32.4)]):
            self.assertAlmostEqual(start, expected_start, delta=0.15)
            self.assertAlmostEqual(end, expected_end, delta=0.15)
        for segment in result.segments:
            words = segment["words"]
            self.assertEqual("".join(w["word"] for w in words).strip(), segment["text"])
            self.assertGreaterEqual(words[0]["start"], segment["start"])
            self.assertLessEqual(words[-1]["end"], segment["end"] + 0.01)
        self.assertEqual(progress, [(0, 3), (1, 3), (2, 3), (3, 3)])
        self.assertEqual({(m, f, lang) for _i, m, f, lang in client.calls},
                         {("openai/whisper-large-v3", "mp3", "fr")})
        self.assertEqual((result.usage.model, result.usage.seconds, result.usage.cost),
                         ("openai/whisper-large-v3", 30.0, Decimal("0.003")))
        self.assertEqual(result.failed, [])
        self.assertEqual(result.failure_note, "")

    def test_one_segment_per_sentence_so_a_phantom_does_not_take_the_speech_with_it(self):
        texts = ["Sous-titres réalisés par la communauté d'Amara.org. Bienvenue à tous ! Asseyez-vous.",
                 "Ouvrons nos bibles.", "Amen."]
        result, _client = self.run_with(lambda index, model, attempt: texts[index])
        first = [s for s in result.segments if s["end"] <= 10.2]
        self.assertEqual([s["text"] for s in first],
                         ["Sous-titres réalisés par la communauté d'Amara.org.", "Bienvenue à tous !", "Asseyez-vous."])
        self.assertAlmostEqual(first[0]["start"], 0, delta=0.15)
        self.assertAlmostEqual(first[-1]["end"], 10, delta=0.15)
        for segment, following in zip(first, first[1:]):
            self.assertEqual(segment["end"], following["start"])
        kept = [s["text"] for s in clean_segments(result.segments)]
        self.assertEqual(kept, ["Bienvenue à tous !", "Asseyez-vous.", "Ouvrons nos bibles.", "Amen."])

    def test_model_chosen_in_the_admin(self):
        self.task.model = "mistralai/voxtral-small"
        self.task.save()
        _result, client = self.run_with(lambda index, model, attempt: self.TEXTS[index])
        self.assertEqual({m for _i, m, _f, _l in client.calls}, {"mistralai/voxtral-small"})

    def test_passing_errors_are_retried(self):
        def script(index, model, attempt):
            if index == 1 and attempt < 3:
                raise OpenRouterError("Trop de requêtes", status=429)
            return self.TEXTS[index]

        with self.assertLogs("ai.remote_transcription", "INFO") as logs:
            result, client = self.run_with(script)
        self.assertEqual(result.text, "Bonjour à tous. Ouvrons nos bibles. Amen.")
        self.assertEqual(sum(1 for i, *_rest in client.calls if i == 1), 3)
        self.assertEqual(len(logs.records), 2)

    def test_fallback_model_after_repeated_failures(self):
        self.task.fallback_models = "openai/gpt-4o-mini-transcribe"
        self.task.save()

        def script(index, model, attempt):
            if index == 2 and model == "openai/whisper-large-v3":
                raise OpenRouterError("Fournisseur en panne", status=503)
            return self.TEXTS[index]

        with self.assertLogs("ai.remote_transcription", "INFO"):
            result, client = self.run_with(script)
        self.assertEqual(result.text, "Bonjour à tous. Ouvrons nos bibles. Amen.")
        tries = [m for i, m, *_rest in client.calls if i == 2]
        self.assertEqual(tries, ["openai/whisper-large-v3"] * 3 + ["openai/gpt-4o-mini-transcribe"])
        self.assertEqual(result.usage.models["openai/gpt-4o-mini-transcribe"], 1)

    def test_a_lost_piece_is_reported_not_fatal(self):
        def script(index, model, attempt):
            if index == 1:
                raise OpenRouterError("Erreur OpenRouter (400) : audio illisible", status=400)
            return self.TEXTS[index]

        result, client = self.run_with(script)
        self.assertEqual(result.text, "Bonjour à tous. Amen.")
        self.assertEqual(len(result.segments), 2)
        self.assertEqual(sum(1 for i, *_rest in client.calls if i == 1), 1, "une erreur définitive n'est pas réessayée")
        self.assertIn("1 passage(s) sur 3 non transcrit(s) (0:10–0:21)", result.failure_note)
        self.assertIn("audio illisible", result.failure_note)

    def test_nothing_transcribed_is_an_error(self):
        def script(index, model, attempt):
            raise OpenRouterError("Erreur OpenRouter (400) : modèle inconnu", status=400)

        with self.assertRaisesMessage(OpenRouterError, "Aucun passage n'a pu être transcrit"):
            self.run_with(script)

    def test_refused_key_or_credit_stops_everything(self):
        def script(index, model, attempt):
            raise OpenRouterError("Erreur OpenRouter (402) : crédit insuffisant", status=402)

        with self.assertRaises(OpenRouterError) as caught:
            self.run_with(script)
        self.assertEqual(caught.exception.status, 402)

    def test_disabled_in_the_admin(self):
        self.task.is_enabled = False
        self.task.save()
        with self.assertRaisesMessage(OpenRouterError, "désactivée"):
            self.run_with(lambda index, model, attempt: "")

    def test_silent_edges_are_trimmed_from_the_segments(self):
        padded = self.folder / "avec-silences.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             "aevalsrc='if(between(t,2,8),0.3*sin(2*PI*440*t),0)':s=16000:d=10", str(padded)],
            check=True,
        )
        with tempfile.TemporaryDirectory() as folder:
            [chunk] = remote_transcription.prepare_chunks(padded, 10.0, folder)
            self.assertEqual((chunk.start, chunk.end), (0.0, 10.0))
            self.assertAlmostEqual(chunk.speech_start, 2.0, delta=0.15)
            self.assertAlmostEqual(chunk.speech_end, 8.0, delta=0.15)
            self.assertEqual(chunk.path.suffix, ".mp3")
