"""OpenRouter simulé : toute l'application sans clé, sans réseau et sans frais.

Avec OPENROUTER_SIMULATION=1, le client OpenRouter (ai.openrouter) remet ses requêtes à
ce module au lieu de les envoyer sur Internet. Les réponses ont la forme de celles
d'OpenRouter (identifiant de génération, fournisseur, raison de fin, usage et coût), et
leur contenu est tiré de la requête elle-même : la transcription est lue avec les outils
de l'écoute des fichiers (ai.themes), sans aucun modèle de langue. Le thème, le titre, la
description, les tags et les Shorts sont donc vraisemblables et fidèles au texte, mais
pas intelligents : de quoi développer, faire une démonstration ou tester le circuit,
jamais publier.

La transcription rapide (API /audio/transcriptions) ne se simule pas de façon
vraisemblable : chaque morceau d'audio reçoit une phrase qui donne sa durée et dit
qu'aucun modèle ne l'a écouté. Découpage, envois en parallèle, journal et coût fictif
fonctionnent comme avec le vrai service.

Pour essayer les messages d'erreur et les modèles de secours, un modèle nommé
« simulation/erreur-402 » (ou 401, 408, 429, 502, 503) répond par cette erreur. Comme sur
OpenRouter, le modèle de secours suivant prend alors le relais, sauf pour 401 et 402 qui
concernent le compte et arrêtent tout.
"""
import base64
import json
import re
import secrets
import subprocess
import tempfile
import time
from decimal import Decimal

import httpx

from . import themes

DEFAULT_MODEL = "simulation/redacteur"
PROVIDER = "Kodesh (simulation)"
# Tarif fictif, du même ordre qu'un petit modèle : 0,30 $ et 1,20 $ par million de jetons.
PROMPT_PRICE = Decimal("0.0000003")
COMPLETION_PRICE = Decimal("0.0000012")

ERRORS = {
    400: "Bad Request",
    401: "No auth credentials found",
    402: "Insufficient credits. Add more using https://openrouter.ai/settings/credits",
    404: "Not Found",
    408: "Request timed out",
    429: "Rate limit exceeded",
    500: "Internal Server Error",
    502: "Provider returned error",
    503: "No available model provider that meets your routing requirements",
}
_ACCOUNT_ERRORS = {401, 402}
_FORCED_ERROR_RE = re.compile(r"erreur-(\d{3})$")


# --- Transport -----------------------------------------------------------------------


def transport():
    """Transport httpx qui répond à la place d'OpenRouter, sans quitter le processus."""
    return httpx.MockTransport(handle)


def handle(request):
    status, body = respond(request.method, request.url.path, request.headers, request.content)
    return httpx.Response(status, json=body)


def respond(method, path, headers, body, *, write=None, hear=None):
    """Statut et corps JSON qu'OpenRouter renverrait à cette requête.

    `headers` : en-têtes (insensibles à la casse) ; `body` : octets de la requête.
    `write(payload)` peut fournir le contenu de la réponse (un dict) à la place du
    rédacteur simulé ; s'il renvoie None, le rédacteur simulé répond.
    `hear(audio)` peut fournir le texte d'un morceau d'audio à transcrire ; s'il
    renvoie None, la transcription simulée répond.
    """
    path = path.rstrip("/")
    if method != "POST" or not path.endswith(("/chat/completions", "/audio/transcriptions")):
        return _error(404)
    if not (headers.get("Authorization") or "").removeprefix("Bearer ").strip():
        return _error(401)
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        return _error(400, "Request body is not valid JSON")
    if path.endswith("/audio/transcriptions"):
        return _transcription(payload, hear)
    if not isinstance(payload, dict) or not payload.get("messages"):
        return _error(400, "Bad Request: 'messages' is required")

    models = [m for m in (payload.get("models") or []) if m]
    if payload.get("model") and payload["model"] not in models:
        models.insert(0, payload["model"])
    if not models:
        return _error(400, "No models provided")
    model, code = None, None
    for candidate in models:
        match = _FORCED_ERROR_RE.search(candidate)
        if not match:
            model = candidate
            break
        code = int(match.group(1))
        if code in _ACCOUNT_ERRORS:
            break
    if model is None:
        return _error(code)

    schema_name, schema = _requested_schema(payload)
    data = write(payload) if write else None
    if data is None:
        data = write_answer(schema_name, schema, _user_text(payload))
    problems = conformity_errors(data, schema) if schema else []
    if problems:
        return _error(500, "Simulation : réponse non conforme au schéma (" + "; ".join(problems) + ")")
    return 200, completion(payload, model, json.dumps(data, ensure_ascii=False))


def completion(payload, model, content):
    """Corps d'une réponse réussie d'OpenRouter, usage et coût compris."""
    prompt_tokens = _tokens(" ".join(str(m.get("content", "")) for m in payload.get("messages", [])))
    completion_tokens = _tokens(content)
    finish_reason = "stop"
    max_tokens = payload.get("max_tokens")
    if max_tokens and completion_tokens > max_tokens:
        content = content[: max_tokens * 4]  # coupé net, comme un vrai modèle à court de jetons
        completion_tokens, finish_reason = max_tokens, "length"
    cost = prompt_tokens * PROMPT_PRICE + completion_tokens * COMPLETION_PRICE
    return {
        "id": f"gen-{int(time.time())}-{secrets.token_urlsafe(15)}",
        "provider": PROVIDER,
        "model": model if model.startswith("simulation/") else f"simulation/{model}",
        "object": "chat.completion",
        "created": int(time.time()),
        "choices": [
            {
                "index": 0,
                "logprobs": None,
                "finish_reason": finish_reason,
                "native_finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, "refusal": None, "reasoning": None},
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "cost": float(cost),
            "is_byok": False,
            "prompt_tokens_details": {"cached_tokens": 0},
            "completion_tokens_details": {"reasoning_tokens": 0},
        },
    }


AUDIO_FORMATS = {"wav", "mp3", "flac", "m4a", "ogg", "webm", "aac"}
# Tarif fictif de la transcription : 0,006 $ la minute.
TRANSCRIPTION_PRICE_PER_SECOND = Decimal("0.0001")


def _transcription(payload, hear):
    """API /audio/transcriptions : texte brut et usage, sans horodatage."""
    model = payload.get("model") if isinstance(payload, dict) else None
    audio = (payload.get("input_audio") or {}) if isinstance(payload, dict) else {}
    if not model:
        return _error(400, "[ZodError] model: Required")
    if audio.get("format") not in AUDIO_FORMATS:
        return _error(400, "[ZodError] input_audio.format: Invalid enum value")
    try:
        data = base64.b64decode(audio.get("data") or "", validate=True)
    except ValueError:
        return _error(400, "Invalid base64")
    if not data:
        return _error(400, "[ZodError] input_audio.data: Required")
    match = _FORCED_ERROR_RE.search(model)
    if match:
        return _error(int(match.group(1)))
    seconds = _audio_seconds(data, audio["format"])
    text = hear(data) if hear else None
    if text is None:
        length = f"{seconds:.1f}".replace(".", ",")
        text = f"Transcription simulée d'un passage de {length} secondes : aucun modèle n'a écouté l'audio."
    cost = Decimal(str(round(seconds, 3))) * TRANSCRIPTION_PRICE_PER_SECOND
    return 200, {
        "text": text,
        "model": model if model.startswith("simulation/") else f"simulation/{model}",
        "usage": {"seconds": round(seconds), "cost": float(cost)},
    }


def _audio_seconds(data, audio_format):
    """Durée d'un morceau d'audio, lue par ffprobe (0 si illisible)."""
    with tempfile.NamedTemporaryFile(suffix=f".{audio_format}") as fh:
        fh.write(data)
        fh.flush()
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", fh.name],
            capture_output=True, text=True,
        )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def _error(code, message=None):
    return code, {"error": {"code": code, "message": message or ERRORS.get(code, "Error")}}


def _tokens(text):
    return max(1, round(len(text) / 4))  # environ quatre caractères par jeton


def _requested_schema(payload):
    fmt = payload.get("response_format") or {}
    spec = fmt.get("json_schema") or {}
    if fmt.get("type") != "json_schema" or not isinstance(spec.get("schema"), dict):
        return "", None
    return spec.get("name", ""), spec["schema"]


def _user_text(payload):
    return "\n".join(str(m.get("content", "")) for m in payload["messages"] if m.get("role") == "user")


# --- Rédacteur simulé --------------------------------------------------------------


def write_answer(schema_name, schema, prompt):
    if schema_name == "metadonnees_video":
        return write_metadata(prompt)
    if schema_name == "extraits_shorts":
        return write_shorts(prompt)
    if schema_name == "regroupement_audios":
        return write_grouping(prompt)
    return _placeholder(schema or {"type": "object"})


# « - Vidéo 1 : fichiers 1, 3 » : le premier regroupement, d'après les métadonnées (ai.grouping).
_PROPOSED_GROUP_RE = re.compile(r"^- Vidéo \d+ : fichiers? ([\d, ]+)", re.MULTILINE)
_FILE_COUNT_RE = re.compile(r"^Fichier (\d+) :", re.MULTILINE)


def write_grouping(prompt):
    """Garde le premier regroupement ; un fichier qu'il ne mentionne pas reste non classé."""
    groups = [[int(n) for n in re.findall(r"\d+", match)] for match in _PROPOSED_GROUP_RE.findall(prompt)]
    placed = {n for group in groups for n in group}
    unclassified = [int(n) for n in _FILE_COUNT_RE.findall(prompt) if int(n) not in placed]
    return {
        "videos": [
            {"fichiers": group, "sujet": "", "raison": "Regroupement simulé : celui des métadonnées, sans modèle de langue."}
            for group in groups
        ],
        "non_classes": unclassified,
    }


# Thèmes courants des prédications, reconnus aux mots qui les portent (texte replié, sans accents).
THEMES = [
    ("Le pardon", r"pardon\w*|rancune\w*"),
    ("La prière", r"pri(?:e|er|ere|eres|es|ez|ons|ait|aient|ant)"),
    ("La foi", r"foi|croire|croyez|croyons|confiance"),
    ("L'amour de Dieu", r"amour|aimer|aimez|aimons|aimait|charite"),
    ("La grâce", r"grace|graces|gratuit\w*"),
    ("L'espérance", r"esperance|espoir|esperer|esperez"),
    ("La paix", r"paix"),
    ("La joie", r"joie|joyeu\w*|rejoui\w*"),
    ("Le salut", r"salut|sauve|sauver|sauves|sauveur|redemption"),
    ("Servir", r"servir|servez|service|servante?s?"),
    ("La persévérance", r"persever\w*|endurance|patience"),
    ("La guérison", r"gueri\w*|maladie\w*|malades?"),
    ("Le Saint-Esprit", r"esprit"),
    ("La repentance", r"repent\w*|conversion|convertir"),
    ("L'obéissance", r"obei\w*|obeissance"),
    ("La générosité", r"genero\w*|offrandes?|dimes?|partager|partage"),
    ("L'humilité", r"humilite|humble\w*|orgueil\w*"),
    ("La sagesse", r"sagesse|sages?"),
    ("Vaincre la peur", r"peurs?|craintes?|craindre|crains|angoiss\w*"),
    ("La famille", r"familles?|mariages?|epoux|epouse"),
    ("Témoigner de sa foi", r"temoign\w*|evangelis\w*|missions?"),
    ("La croix et la résurrection", r"croix|crucifi\w*|resurrection|ressuscit\w*"),
    ("Noël", r"noel|bethleem|bergers?|creche"),
]
_THEME_RES = [(label, re.compile(rf"(?<![a-z]){pattern}(?![a-z])")) for label, pattern in THEMES]
_MIN_THEME_HITS = 3
_NOISE_RE = re.compile(
    r"annonce|bienvenu|merci|offrande|chantons|levons|louange|applaudi|repetition|reunion|rendez-vous"
)
_FILE_HEADER_RE = re.compile(r"^\[[^\]\n]+\]$", re.MULTILINE)
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")


def write_metadata(prompt):
    context, transcript = _read_prompt(prompt)
    hints = themes.analyze(transcript)
    speaker = re.sub(r"\s*\(.*\)$", "", context.get("Orateur", "")).strip()
    subject = context.get("Sujet indiqué par l'équipe", "").strip()
    found_theme = _theme_of(transcript)

    theme = _capitalize(hints.announced_theme) or subject or found_theme or _capitalize(
        hints.keywords[0] if hints.keywords else ""
    )
    references = hints.reference_list()
    title = _title(hints.announced_theme or subject, found_theme, references, hints.keywords)

    sentences = []
    by = f" de {speaker}" if speaker else ""
    if hints.announced_theme:
        sentences.append(f"« {_capitalize(hints.announced_theme)} » : c'est le thème de ce message{by}.")
    elif theme:
        sentences.append(f"Ce message{by} parle de {_lower_first(theme)}.")
    if references:
        sentences.append(f"Il s'appuie sur {_join(references)}.")
    quote = _key_sentence(transcript, hints.keywords)
    if quote:
        sentences.append(f"« {quote} »")
    sentences.append("Un message à écouter et à partager.")

    tags = []
    for tag in (
        _tag_from_theme(found_theme),
        *[_book_and_chapter(ref) for ref in references[:2]],
        *hints.keywords[:4],
        speaker,
    ):
        if tag and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return {"theme": theme, "references": references, "titre": title, "resume": " ".join(sentences),
            "tags": tags[:12]}


_SHORTS_REQUEST_RE = re.compile(r"entre (\d+) et (\d+) passages, chacun de (\d+) à (\d+) secondes")
_SEGMENT_RE = re.compile(r"^\[(\d+(?:\.\d+)?)[–-](\d+(?:\.\d+)?)\]\s*(.*)$", re.MULTILINE)
_EMPHASIS_RE = re.compile(r"!|souvenez|rappelez|n'oubliez|retenez|imaginez|voici|aujourd'hui")


def write_shorts(prompt):
    request = _SHORTS_REQUEST_RE.search(prompt)
    count_min, count_max, duration_min, duration_max = (int(v) for v in request.groups()) if request else (3, 5, 30, 60)
    segments = [(float(s), float(e), text.strip()) for s, e, text in _SEGMENT_RE.findall(prompt)]
    keywords = [themes.fold(k) for k in themes.analyze(" ".join(t for _s, _e, t in segments)).keywords]

    def score(text):
        folded = themes.fold(text)
        words = re.findall(r"[a-zœæ]+", folded)
        hits = sum(1 for w in words if any(w.startswith(k[:5]) for k in keywords))
        return hits * 2 + len(_EMPHASIS_RE.findall(folded)) - 5 * len(_NOISE_RE.findall(folded))

    windows = []
    for i, (start, _end, _text) in enumerate(segments):
        starts_sentence = i == 0 or segments[i - 1][2].endswith((".", "!", "?", "…")) or start - segments[i - 1][1] > 0.7
        if not starts_sentence:
            continue
        for j in range(i, len(segments)):
            duration = segments[j][1] - start
            if duration > duration_max:
                break
            if duration >= duration_min and segments[j][2].endswith((".", "!", "?", "…")):
                texts = [t for _s, _e, t in segments[i : j + 1]]
                windows.append((sum(score(t) for t in texts) / duration, start, segments[j][1], texts))
                break

    chosen = []
    for value, start, end, texts in sorted(windows, key=lambda w: -w[0]):
        if len(chosen) >= count_max or (value <= 0 and len(chosen) >= count_min):
            break
        if any(start < c_end and end > c_start for _v, c_start, c_end, _t in chosen):
            continue
        chosen.append((value, start, end, texts))

    extraits = []
    for _value, start, end, texts in sorted(chosen, key=lambda w: w[1]):
        sentences = [x.strip() for t in texts for x in _SENTENCE_RE.split(t) if len(x.split()) >= 4]
        short_ones = [x for x in sentences if len(x) <= 68] or sentences or texts
        best = max(short_ones, key=score)
        present = [k for k in keywords if k[:5] in themes.fold(" ".join(texts))][:2]
        reason = (
            f"Idée complète sur {_join(present)}, compréhensible sans le reste du message."
            if present else "Passage d'un seul tenant, compréhensible sans le reste du message."
        )
        extraits.append({"debut": start, "fin": end, "titre": _shorten(best.rstrip(".!?… "), 68), "raison": reason})
    return {"extraits": extraits}


# --- Outils de rédaction -----------------------------------------------------------


def _read_prompt(prompt):
    head, separator, transcript = prompt.partition("Transcription :\n")
    if not separator:
        head, transcript = "", prompt
    context = {}
    for line in head.splitlines():
        key, sep, value = line.partition(" : ")
        if sep:
            context[key.strip()] = value.strip()
    transcript = _FILE_HEADER_RE.sub("", transcript).replace("[…transcription tronquée…]", "")
    return context, transcript.strip()


def _theme_of(text):
    folded = themes.fold(text)
    counts = [(len(pattern.findall(folded)), -index, label) for index, (label, pattern) in enumerate(_THEME_RES)]
    hits, _order, label = max(counts)
    return label if hits >= _MIN_THEME_HITS else ""


def _title(announced, found_theme, references, keywords):
    if announced:
        return _shorten(_capitalize(announced), 60, words=8)
    if found_theme and references:
        return f"{found_theme} selon {_book_and_chapter(references[0])}"
    if found_theme:
        return found_theme
    return _capitalize(" et ".join(keywords[:2])) or "Message du jour"


def _key_sentence(text, keywords):
    """La phrase la plus chargée en mots du thème, à citer dans la description."""
    stems = [themes.fold(k)[:5] for k in keywords]
    best, best_score = "", 0
    for sentence in _SENTENCE_RE.split(" ".join(text.split())):
        words = re.findall(r"[a-zœæ]+", themes.fold(sentence))
        if not 8 <= len(words) <= 35 or _NOISE_RE.search(themes.fold(sentence)):
            continue
        value = sum(1 for w in words if any(w.startswith(s) for s in stems)) / len(words)
        if value > best_score:
            best, best_score = sentence.strip(), value
    return best


def _tag_from_theme(theme):
    return re.sub(r"^(?:le |la |les |l')", "", theme, flags=re.IGNORECASE).lower() if theme else ""


def _book_and_chapter(reference):
    return reference.split(":", 1)[0]


def _join(items):
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " et " + items[-1]


def _capitalize(text):
    text = text.strip()
    return text[:1].upper() + text[1:]


def _lower_first(text):
    return text[:1].lower() + text[1:] if not text[1:2].isupper() else text


def _shorten(text, limit, words=None):
    parts = text.split()
    if words:
        parts = parts[:words]
    result = " ".join(parts)
    while len(result) > limit and " " in result:
        result = result.rsplit(" ", 1)[0]
    return result if len(result) == len(" ".join(text.split())) else result.rstrip(",;:") + "…"


def _placeholder(schema):
    kind = schema.get("type")
    if kind == "object":
        return {key: _placeholder(sub) for key, sub in (schema.get("properties") or {}).items()}
    if kind == "array":
        return []
    if kind in ("number", "integer"):
        return 0
    if kind == "boolean":
        return False
    return "texte simulé"


# --- Contrôle du schéma ------------------------------------------------------------


def conformity_errors(value, schema, path="réponse"):
    """Écarts entre une valeur et un schéma JSON (le sous-ensemble utilisé par Kodesh)."""
    kind = schema.get("type")
    checks = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
    }
    if kind in checks and not checks[kind](value):
        return [f"{path} : {kind} attendu"]
    errors = []
    if kind == "object":
        properties = schema.get("properties") or {}
        errors += [f"{path}.{key} manquant" for key in schema.get("required", []) if key not in value]
        if schema.get("additionalProperties") is False:
            errors += [f"{path}.{key} en trop" for key in value if key not in properties]
        for key, sub in properties.items():
            if key in value:
                errors += conformity_errors(value[key], sub, f"{path}.{key}")
    elif kind == "array" and "items" in schema:
        for index, item in enumerate(value):
            errors += conformity_errors(item, schema["items"], f"{path}[{index}]")
    return errors
