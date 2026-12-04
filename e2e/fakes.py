"""Doublures des deux services lourds ou payants, pour le test de bout en bout.

- `transcribe` : moteur de transcription simulé (réglage TRANSCRIPTION_BACKEND). Il
  reconnaît un fichier du scénario à son empreinte et renvoie ce qu'une transcription
  automatique en rend, phrase par phrase, avec des horodatages réels.
- `FakeOpenRouter` : un faux OpenRouter servi en HTTP local. Le vrai client
  (`ai.openrouter`) lui envoie ses requêtes ; il vérifie leur forme comme le ferait
  l'API (schéma de réponse, fournisseurs sans conservation des données), les garde pour
  que le test les inspecte, et rejoue la réponse prévue par le scénario.

Lancement autonome, pour essayer l'application à la main :
    python -m e2e.fakes --port 8799
puis OPENROUTER_BASE_URL=http://127.0.0.1:8799/api/v1 et OPENROUTER_API_KEY=cle-de-test.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import scenario

_manifest = None


def use_manifest(manifest):
    global _manifest
    _manifest = manifest


def _load_manifest():
    if _manifest is None:
        path = os.environ.get("KODESH_E2E_MANIFEST")
        if not path:
            raise RuntimeError("Transcription simulée : aucun manifeste (KODESH_E2E_MANIFEST).")
        use_manifest(json.loads(Path(path).read_text(encoding="utf-8")))
    return _manifest


def transcribe(path):
    """Même contrat que ai.transcription.transcribe : (texte, segments)."""
    from .audio import sha256_of

    entry = _load_manifest()["files"].get(sha256_of(path))
    if entry is None:
        raise RuntimeError("Transcription simulée : fichier inconnu du scénario.")
    segments = []
    for seg in entry["segments"]:
        words = seg["text"].split()
        step = (seg["end"] - seg["start"]) / max(1, len(words))
        segments.append(
            {
                "start": seg["start"],
                "end": seg["end"],
                "text": seg["text"],
                "words": [
                    {"start": round(seg["start"] + i * step, 2), "end": round(seg["start"] + (i + 1) * step, 2),
                     "word": " " + word}
                    for i, word in enumerate(words)
                ],
            }
        )
    return " ".join(s["text"] for s in segments), segments


class FakeOpenRouter:
    """Faux OpenRouter : POST /api/v1/chat/completions, réponses rejouées depuis le scénario."""

    def __init__(self, port=0):
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                status, body = fake.answer(self.path, dict(self.headers), payload)
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/v1"

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, path, headers, payload):
        self.requests.append({"path": path, "headers": headers, "payload": payload})
        if path != "/api/v1/chat/completions":
            return 404, {"error": {"code": 404, "message": "Not found"}}
        if not headers.get("Authorization", "").startswith("Bearer "):
            return 401, {"error": {"code": 401, "message": "No auth credentials found"}}
        fmt = payload.get("response_format") or {}
        if fmt.get("type") != "json_schema" or not fmt.get("json_schema", {}).get("strict"):
            return 400, {"error": {"code": 400, "message": "response_format json_schema attendu"}}
        if (payload.get("provider") or {}).get("data_collection") != "deny":
            return 400, {"error": {"code": 400, "message": "data_collection=deny attendu"}}
        prompt = "\n".join(m.get("content", "") for m in payload.get("messages", []) if m.get("role") == "user")
        key = scenario.answer_key(prompt)
        schema_name = fmt["json_schema"].get("name")
        if key is None or schema_name != "metadonnees_video":
            return 400, {"error": {"code": 400, "message": "Requête imprévue par le scénario"}}
        answer = scenario.AI_ANSWERS[key]
        required = set(fmt["json_schema"]["schema"].get("required", []))
        if not required <= set(answer):
            return 400, {"error": {"code": 400, "message": f"Champs manquants : {required - set(answer)}"}}
        return 200, {
            "id": f"gen-simulee-{len(self.requests)}",
            "model": payload.get("model"),
            "choices": [{"message": {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": len(prompt) // 4, "completion_tokens": 350, "cost": 0.0021},
        }


if __name__ == "__main__":
    import argparse
    import time

    parser = argparse.ArgumentParser(description="Faux OpenRouter pour essayer Kodesh sans clé.")
    parser.add_argument("--port", type=int, default=8799)
    port = parser.parse_args().port
    fake = FakeOpenRouter(port).start()
    print(f"Faux OpenRouter : {fake.base_url}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        fake.stop()
