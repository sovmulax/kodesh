"""Client minimal pour l'API Chat Completions d'OpenRouter (compatible OpenAI).

Seul du texte est envoyé (jamais l'audio). Chaque requête demande :
- une réponse JSON conforme à un schéma (`response_format`) ;
- des fournisseurs qui ne conservent pas les données (`provider.data_collection = deny`)
  et qui gèrent les réponses structurées (`provider.require_parameters`) ;
- des modèles de secours éventuels (`models`), essayés si le premier échoue.
"""
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class OpenRouterError(Exception):
    pass


@dataclass(frozen=True)
class ChatResult:
    data: dict
    model: str
    prompt_tokens: int
    completion_tokens: int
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

        try:
            response = self._http.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise OpenRouterError(f"OpenRouter injoignable : {exc}") from exc

        body = _json_or_none(response)
        if response.status_code >= 400 or (body and body.get("error")):
            raise OpenRouterError(_error_message(response, body))
        if not body or not body.get("choices"):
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
