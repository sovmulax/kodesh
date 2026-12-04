import json
from decimal import Decimal

import httpx
from django.test import SimpleTestCase, TestCase, override_settings

from library.models import Asset, Speaker
from productions.models import Short
from productions.tests import factories

from . import services
from .models import AITask, AIUsage
from .openrouter import ChatResult, OpenRouterClient, OpenRouterError


def completion(content, *, model="fournisseur/modele", cost=0.0123):
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": json.dumps(content)}}],
        "usage": {"prompt_tokens": 1200, "completion_tokens": 300, "cost": cost},
    }


class OpenRouterClientTests(SimpleTestCase):
    def client_with(self, handler):
        return OpenRouterClient(
            "sk-test", base_url="https://openrouter.test/api/v1", app_url="https://kodesh.example",
            app_name="Kodesh", transport=httpx.MockTransport(handler),
        )

    def test_request_payload_and_result(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["headers"] = request.headers
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=completion({"titre": "Grâce"}))

        with self.client_with(handler) as client:
            result = client.chat_json(
                model="a/premier", fallback_models=["b/secours", "a/premier", ""],
                messages=[{"role": "user", "content": "x"}], schema_name="s", schema={"type": "object"},
                temperature=0.2, max_tokens=500,
            )

        self.assertEqual(seen["url"], "https://openrouter.test/api/v1/chat/completions")
        self.assertEqual(seen["headers"]["authorization"], "Bearer sk-test")
        self.assertEqual(seen["headers"]["x-title"], "Kodesh")
        body = seen["body"]
        self.assertEqual(body["model"], "a/premier")
        self.assertEqual(body["models"], ["a/premier", "b/secours"])
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertEqual(body["provider"], {"data_collection": "deny", "require_parameters": True})
        self.assertEqual(body["max_tokens"], 500)
        self.assertEqual(result.data, {"titre": "Grâce"})
        self.assertEqual(result.cost, Decimal("0.0123"))
        self.assertEqual(result.prompt_tokens, 1200)

    def test_no_fallback_key_without_fallbacks(self):
        def handler(request):
            self.assertNotIn("models", json.loads(request.content))
            return httpx.Response(200, json=completion({}))

        with self.client_with(handler) as client:
            client.chat_json(model="a/b", messages=[], schema_name="s", schema={})

    def test_http_error_is_explained(self):
        handler = lambda request: httpx.Response(401, json={"error": {"message": "Clé invalide"}})  # noqa: E731
        with self.client_with(handler) as client, self.assertRaisesMessage(OpenRouterError, "Clé invalide"):
            client.chat_json(model="a/b", messages=[], schema_name="s", schema={})

    def test_json_in_code_fence_is_accepted(self):
        def handler(request):
            body = completion({})
            body["choices"][0]["message"]["content"] = '```json\n{"titre": "Paix"}\n```'
            return httpx.Response(200, json=body)

        with self.client_with(handler) as client:
            self.assertEqual(client.chat_json(model="a/b", messages=[], schema_name="s", schema={}).data, {"titre": "Paix"})

    def test_invalid_json_raises(self):
        def handler(request):
            body = completion({})
            body["choices"][0]["message"]["content"] = "Voici le titre : Paix"
            return httpx.Response(200, json=body)

        with self.client_with(handler) as client, self.assertRaises(OpenRouterError):
            client.chat_json(model="a/b", messages=[], schema_name="s", schema={})

    def test_missing_model_is_a_configuration_error(self):
        from django.core.exceptions import ImproperlyConfigured

        with self.client_with(lambda r: httpx.Response(200)) as client, self.assertRaises(ImproperlyConfigured):
            client.chat_json(model="", messages=[], schema_name="s", schema={})


class FakeClient:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def chat_json(self, **kwargs):
        self.calls.append(kwargs)
        return ChatResult(data=self.data, model="fournisseur/modele", prompt_tokens=10, completion_tokens=5, cost=Decimal("0.001"))


@override_settings(OPENROUTER_DEFAULT_MODEL="fournisseur/modele")
class ServicesTests(TestCase):
    def setUp(self):
        footer = Asset.objects.create(name="Pied", kind=Asset.Kind.TEXT, content="Abonnez-vous à la chaîne.")
        self.template = factories.template(fixed_tags="église, culte", description_footer=footer)
        self.user = factories.member()
        self.video = factories.video(
            user=self.user, tpl=self.template, transcript="Bonjour à tous, aujourd'hui nous parlons de la foi.",
            speaker=Speaker.objects.create(name="Pasteur Jean"),
        )

    def test_metadata_fills_video_from_pattern(self):
        client = FakeClient({"titre": "La foi qui agit", "resume": "Un message sur la foi.", "tags": ["foi", "Église", "espérance"]})
        services.generate_metadata(self.video, user=self.user, client=client)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, "La foi qui agit | Pasteur Jean")
        self.assertEqual(self.video.description, "Un message sur la foi.\n\nAbonnez-vous à la chaîne.")
        self.assertEqual(self.video.tags, "église, culte, foi, espérance")
        self.assertEqual(self.video.subject, "La foi qui agit")
        call = client.calls[0]
        self.assertEqual(call["model"], "fournisseur/modele")
        self.assertIn("Orateur : Pasteur Jean", call["messages"][1]["content"])
        self.assertEqual(AIUsage.objects.get().cost, Decimal("0.001"))
        self.assertTrue(self.video.events.filter(action="ai_generated").exists())

    def test_metadata_requires_transcript(self):
        self.video.transcript = ""
        with self.assertRaises(services.AIServiceError):
            services.generate_metadata(self.video, client=FakeClient({}))

    def test_disabled_task(self):
        AITask.objects.filter(key="metadata").update(is_enabled=False)
        with self.assertRaises(services.AIServiceError):
            services.generate_metadata(self.video, client=FakeClient({}))

    def test_task_model_overrides_default(self):
        AITask.objects.filter(key="metadata").update(model="autre/modele", fallback_models="x/secours\n\n")
        client = FakeClient({"titre": "T", "resume": "R", "tags": []})
        services.generate_metadata(self.video, client=client)
        self.assertEqual(client.calls[0]["model"], "autre/modele")
        self.assertEqual(client.calls[0]["fallback_models"], ["x/secours"])

    def test_shorts_are_filtered_and_get_subtitles(self):
        self.video.transcript_segments = [
            {"start": 0, "end": 20, "text": "Bienvenue."},
            {"start": 20, "end": 50, "text": "La foi déplace les montagnes."},
            {"start": 50, "end": 80, "text": "Croyez et vous verrez."},
            {"start": 80, "end": 300, "text": "Annonces."},
        ]
        self.video.save()
        Short.objects.create(video=self.video, start=1, end=2)  # ancienne proposition, remplacée
        client = FakeClient({"extraits": [
            {"debut": 20, "fin": 80, "titre": "La foi", "raison": "Idée forte"},
            {"debut": 30, "fin": 70, "titre": "Chevauche", "raison": "doublon"},
            {"debut": 80, "fin": 300, "titre": "Trop long", "raison": "x"},
            {"debut": 0, "fin": 5, "titre": "Trop court", "raison": "x"},
        ]})
        shorts = services.propose_shorts(self.video, client=client)
        self.assertEqual([s.title for s in shorts], ["La foi"])
        self.assertEqual(shorts[0].subtitle_text, "La foi déplace les montagnes. Croyez et vous verrez.")
        self.assertEqual(self.video.shorts.count(), 1)
        self.assertIn("entre 3 et 5 passages", client.calls[0]["messages"][1]["content"])
