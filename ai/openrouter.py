"""Client minimal pour OpenRouter : Chat Completions (compatible OpenAI) et transcription.

Rédaction (`chat_json`) : seul du texte est envoyé. Chaque requête demande :
- une réponse JSON conforme à un schéma (`response_format`) ;
- des fournisseurs qui ne conservent pas les données (`provider.data_collection = deny`)
  et qui gèrent les réponses structurées (`provider.require_parameters`) ;
- des modèles de secours éventuels (`models`), essayés si le premier échoue.

Transcription (`transcribe_audio`, API /audio/transcriptions) : un morceau d'audio
encodé en base64, transcrit en texte brut, sans horodatage. Elle n'a lieu que si
l'équipe l'a choisie au dépôt ; les fournisseurs ne doivent pas conserver l'audio.
"""
import base64
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class OpenRouterError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status  # code HTTP, None si OpenRouter n'a pas répondu

    @property
    def retryable(self):
        """Vaut-il la peine de réessayer ? (réseau, délai, trop de requêtes, panne du fournisseur)"""
        return self.status is None or self.status in (408, 429) or self.status >= 500


@dataclass(frozen=True)
class ChatResult:
    data: dict
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal | None


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    model: str
    seconds: float  # durée facturée, pour les fournisseurs payés à la seconde
    input_tokens: int  # pour les fournisseurs payés au token
    output_tokens: int
    cost: Decimal | None


class OpenRouterClient:
    def __init__(self, api_key, *, base_url, app_url="", app_name="", timeout=180.0, transport=None):
        if not api_key:
            raise ImproperlyConfigured("OPENROUTER_API_KEY n'est pas défini.")
        headers = {"Authorization": f"Bearer {api_key}"}
        if app_url:
            headers["HTTP-Referer"] = app_url
        if app_name:
            headers["X-Title"] = app_name
        self._http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport)

    def close(self):
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def chat_json(self, *, model, messages, schema_name, schema, fallback_models=(), temperature=None, max_tokens=None):
        if not model:
            raise ImproperlyConfigured(
                "Aucun modèle d'IA choisi : renseignez OPENROUTER_DEFAULT_MODEL ou le modèle de la tâche dans l'admin."
            )
        payload = {
            "model": model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
            "provider": {"data_collection": "deny", "require_parameters": True},
        }
        fallbacks = [m for m in fallback_models if m and m != model]
        if fallbacks:
            payload["models"] = [model, *fallbacks]
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        body = self._post("/chat/completions", payload)
        if not body.get("choices"):
            raise OpenRouterError("Réponse vide d'OpenRouter.")

        content = body["choices"][0].get("message", {}).get("content") or ""
        usage = body.get("usage") or {}
        return ChatResult(
            data=_parse_json_content(content),
            model=body.get("model", model),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            cost=_to_decimal(usage.get("cost")),
        )

    def transcribe_audio(self, *, model, audio, audio_format, language="fr", temperature=None):
        """Transcrit un morceau d'audio (octets) ; texte brut, sans horodatage."""
        if not model:
            raise ImproperlyConfigured("Aucun modèle de transcription choisi (OPENROUTER_TRANSCRIPTION_MODEL).")
        payload = {
            "model": model,
            "input_audio": {"data": base64.b64encode(audio).decode("ascii"), "format": audio_format},
            "language": language,
            "provider": {"data_collection": "deny"},
        }
        if temperature is not None:
            payload["temperature"] = temperature
        body = self._post("/audio/transcriptions", payload)
        if not isinstance(body.get("text"), str):
            raise OpenRouterError("Réponse de transcription sans texte.")
        usage = body.get("usage") or {}
        return TranscriptionResult(
            text=body["text"].strip(),
            model=body.get("model") or model,
            seconds=float(usage.get("seconds") or 0),
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cost=_to_decimal(usage.get("cost")),
        )

    def _post(self, path, payload):
        try:
            response = self._http.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise OpenRouterError(f"OpenRouter injoignable : {exc}") from exc
        body = _json_or_none(response)
        if response.status_code >= 400 or (body and body.get("error")):
            raise OpenRouterError(_error_message(response, body), status=response.status_code)
        if not isinstance(body, dict):
            raise OpenRouterError("Réponse vide d'OpenRouter.", status=response.status_code)
        return body


def get_client(**overrides):
    options = {
        "base_url": settings.OPENROUTER_BASE_URL,
        "app_url": settings.OPENROUTER_APP_URL,
        "app_name": settings.OPENROUTER_APP_NAME,
        "timeout": settings.OPENROUTER_TIMEOUT_SECONDS,
    }
    api_key = settings.OPENROUTER_API_KEY
    if settings.OPENROUTER_SIMULATION:
        from . import simulation

        # Rien ne sort du processus, et la vraie clé éventuelle n'est pas utilisée.
        options["transport"] = simulation.transport()
        api_key = "simulation"
    options.update(overrides)
    return OpenRouterClient(api_key, **options)


def _json_or_none(response):
    try:
        return response.json()
    except ValueError:
        return None


def _error_message(response, body):
    detail = ""
    if body and isinstance(body.get("error"), dict):
        detail = body["error"].get("message", "")
    return f"Erreur OpenRouter ({response.status_code}) : {detail or response.text[:300]}"


def _parse_json_content(content):
    text = content.strip()
    if text.startswith("```"):
        # Certains modèles entourent le JSON d'un bloc de code malgré le schéma.
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OpenRouterError("La réponse de l'IA n'est pas un JSON valide.") from exc
    if not isinstance(data, dict):
        raise OpenRouterError("La réponse de l'IA n'a pas la forme attendue.")
    return data


def _to_decimal(value):
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
