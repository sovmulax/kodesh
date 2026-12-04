"""Doublures des deux services lourds ou payants, pour le test de bout en bout.

- `transcribe` : moteur de transcription simulé (réglage TRANSCRIPTION_BACKEND). Il
  reconnaît un fichier du scénario à son empreinte et renvoie ce qu'une transcription
  automatique en rend, phrase par phrase, avec des horodatages réels.
- `FakeOpenRouter` : un faux OpenRouter servi en HTTP local, pour que le vrai client
  (`ai.openrouter`) passe par le réseau comme en production. Il garde les requêtes pour
  que le test les inspecte, vérifie l'engagement de Kodesh (fournisseurs sans conservation
  des données), rejoue pour les métadonnées du scénario la réponse qu'un bon modèle
  donnerait, et laisse l'OpenRouter simulé de l'application (ai.simulation) répondre au
  reste, Shorts compris.

Pour cliquer dans l'application sans clé, pas besoin de ce serveur : OPENROUTER_SIMULATION=1.
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ai import simulation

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
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, answer = fake.answer(self.path, self.headers, body)
                data = json.dumps(answer).encode()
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

    def answer(self, path, headers, body):
        payload = json.loads(body or b"{}")
        self.requests.append({"path": path, "headers": dict(headers), "payload": payload})
        if (payload.get("provider") or {}).get("data_collection") != "deny":
            return 400, {"error": {"code": 400, "message": "Kodesh doit demander data_collection=deny"}}
        return simulation.respond("POST", path, headers, body, write=self._scripted)

    @staticmethod
    def _scripted(payload):
        """Réponse écrite à la main pour les métadonnées du scénario, sinon None (rédacteur simulé)."""
        if payload["response_format"]["json_schema"].get("name") != "metadonnees_video":
            return None
        prompt = "\n".join(m.get("content", "") for m in payload["messages"] if m.get("role") == "user")
        key = scenario.answer_key(prompt)
        return scenario.AI_ANSWERS[key] if key else None
