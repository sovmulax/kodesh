"""Transcription rapide par OpenRouter, au choix de l'équipe lors du dépôt.

L'API de transcription d'OpenRouter rend du texte brut, sans horodatage. Kodesh :
1. repère les silences du fichier (ffmpeg, filtre silencedetect) ;
2. le découpe aux silences en morceaux de 30 s au plus, en un seul passage d'ffmpeg,
   en MP3 mono 16 kHz : léger à envoyer, suffisant pour la parole ;
3. envoie les morceaux en parallèle (OPENROUTER_TRANSCRIPTION_CONCURRENCY à la fois,
   tous fichiers du dépôt confondus), avec reprises et modèles de secours ;
4. recolle les textes dans l'ordre. Chaque phrase d'un morceau devient un segment :
   le morceau est daté par ses bornes (sans les silences du début et de la fin), ses
   phrases et leurs mots s'y partagent le temps à proportion de leur longueur.

Les morceaux sont donc datés aux pauses de l'orateur, à quelques dixièmes de seconde
près, les phrases et les mots approximativement : assez pour la part de parole, le
thème et le choix des Shorts. Découper en phrases permet aussi de retirer une phrase
fantôme (entendue dans la musique) sans perdre le reste du morceau. Les sous-titres au
mot d'un Short pourront être recalculés en local sur l'extrait, court donc rapide.
"""
import hashlib
import logging
import re
import subprocess
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from django.conf import settings

from .models import AITask
from .openrouter import OpenRouterError, get_client

logger = logging.getLogger(__name__)

AUDIO_FORMAT = "mp3"
SILENCE_NOISE_DB = -35
SILENCE_MIN_SECONDS = 0.25
MIN_CHUNK_SECONDS = 8.0
RETRY_DELAYS = (2.0, 6.0)  # attente avant la 2e puis la 3e tentative d'un même modèle
_ACCOUNT_ERRORS = {401, 402}  # clé refusée, crédit épuisé : inutile de continuer


@dataclass
class Chunk:
    index: int
    start: float
    end: float
    path: Path
    speech_start: float  # début de la parole (silence de tête retiré)
    speech_end: float


@dataclass
class Usage:
    models: Counter = field(default_factory=Counter)
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal | None = None

    @property
    def model(self):
        return self.models.most_common(1)[0][0] if self.models else ""

    def add(self, result):
        self.models[result.model] += 1
        self.seconds += result.seconds
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        if result.cost is not None:
            self.cost = (self.cost or Decimal("0")) + result.cost


@dataclass
class RemoteTranscription:
    text: str
    segments: list
    usage: Usage
    chunk_count: int
    failed: list  # [(début, fin, message)] des morceaux restés sans texte

    @property
    def failure_note(self):
        if not self.failed:
            return ""
        spans = ", ".join(f"{_clock(start)}–{_clock(end)}" for start, end, _msg in self.failed[:5])
        more = "…" if len(self.failed) > 5 else ""
        return (
            f"{len(self.failed)} passage(s) sur {self.chunk_count} non transcrit(s) ({spans}{more}) : "
            f"{self.failed[0][2]}"
        )


# --- Découpage ---------------------------------------------------------------------


_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([\d.]+)")


def find_silences(path, duration):
    """Intervalles de silence (début, fin) du fichier, en secondes."""
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
         "-af", f"silencedetect=noise={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_SECONDS}", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    silences, start = [], None
    for line in result.stderr.splitlines():
        if (match := _SILENCE_START_RE.search(line)):
            start = max(0.0, float(match.group(1)))
        elif (match := _SILENCE_END_RE.search(line)) and start is not None:
            silences.append((start, float(match.group(1))))
            start = None
    if start is not None:
        silences.append((start, duration))
    return silences


def plan_chunks(duration, silences, max_seconds, min_seconds=MIN_CHUNK_SECONDS):
    """Bornes (début, fin) des morceaux : coupés au milieu du silence le plus marqué
    entre min_seconds et max_seconds après le début du morceau, sinon net à max_seconds."""
    bounds, position = [0.0], 0.0
    while duration - position > max_seconds:
        candidates = [
            (end - start, (start + end) / 2)
            for start, end in silences
            if position + min_seconds <= (start + end) / 2 <= position + max_seconds
        ]
        if candidates:
            # Le silence le plus long (une fin de phrase plutôt qu'une respiration),
            # et à longueur égale le plus tardif : moins de morceaux.
            _length, cut = max(candidates, key=lambda c: (round(c[0], 1), c[1]))
        else:
            cut = position + max_seconds  # musique continue : coupe nette
        bounds.append(round(cut, 3))
        position = cut
    bounds.append(round(duration, 3))
    return [(a, b) for a, b in zip(bounds, bounds[1:]) if b - a > 0.05]


def split(path, plan, folder):
    """Écrit les morceaux en MP3 mono 16 kHz (un seul passage d'ffmpeg) ; renvoie leurs chemins."""
    folder = Path(folder)
    cuts = ",".join(f"{end:.3f}" for _start, end in plan[:-1])
    command = ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vn", "-map_metadata", "-1",
               "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", "-fflags", "+bitexact",
               "-f", "segment", "-reset_timestamps", "1"]
    if cuts:
        command += ["-segment_times", cuts]
    subprocess.run([*command, str(folder / "morceau-%05d.mp3")], check=True)
    return sorted(folder.glob("morceau-*.mp3"))


def prepare_chunks(path, duration, folder):
    """Silences, plan et fichiers des morceaux d'un audio."""
    silences = find_silences(path, duration)
    plan = plan_chunks(duration, silences, settings.OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS)
    files = split(path, plan, folder)
    chunks = []
    for index, ((start, end), chunk_path) in enumerate(zip(plan, files)):
        speech_start, speech_end = start, end
        for s_start, s_end in silences:
            if s_start <= start + 0.05 < s_end:
                speech_start = min(s_end, end)
            if s_start < end - 0.05 <= s_end:
                speech_end = max(s_start, speech_start)
        chunks.append(Chunk(index, start, end, chunk_path, round(speech_start, 2), round(speech_end, 2)))
    return chunks


def chunk_fingerprint(chunk):
    return hashlib.sha256(chunk.path.read_bytes()).hexdigest()


# --- Transcription -----------------------------------------------------------------


def transcribe(path, duration, *, on_progress=None, client=None):
    """Transcrit un fichier par morceaux. Renvoie une RemoteTranscription.

    `on_progress(fait, total)` est appelé dans le fil principal à chaque morceau terminé.
    Lève OpenRouterError si aucun morceau n'a pu être transcrit, ou si la clé ou le
    crédit sont refusés.
    """
    outcome = {}
    transcribe_many(
        [(None, path, duration)],
        on_progress=(lambda _key, done, total: on_progress(done, total)) if on_progress else None,
        on_done=lambda _key, result, error: outcome.update(result=result, error=error),
        client=client,
    )
    if outcome["error"] is not None:
        raise outcome["error"]
    return outcome["result"]


@dataclass
class _Job:
    """Un fichier en cours : ses morceaux et ce qu'ils ont donné."""

    key: object
    chunks: list = field(default_factory=list)
    texts: dict = field(default_factory=dict)
    failed: list = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    done: int = 0

    def outcome(self):
        if self.chunks and len(self.failed) == len(self.chunks):
            return None, OpenRouterError(f"Aucun passage n'a pu être transcrit : {self.failed[0][2]}")
        segments = [s for c in self.chunks if self.texts.get(c.index) for s in _segments(self.texts[c.index], c)]
        return RemoteTranscription(
            text=" ".join(s["text"] for s in segments), segments=segments, usage=self.usage,
            chunk_count=len(self.chunks), failed=sorted(self.failed),
        ), None


def transcribe_many(files, *, on_progress=None, on_done=None, client=None):
    """Transcrit plusieurs fichiers : les morceaux de tous les fichiers se partagent les
    OPENROUTER_TRANSCRIPTION_CONCURRENCY envois simultanés. Un dépôt de nombreux petits
    fichiers (messages vocaux) va ainsi aussi vite qu'un seul long fichier.

    `files` : [(clé, chemin, durée)]. Appelés dans le fil principal :
    - `on_progress(clé, fait, total)` quand un fichier est découpé (fait = 0), puis à
      chacun de ses morceaux terminés ;
    - `on_done(clé, transcription, erreur)` dès qu'un fichier est fini : une
      RemoteTranscription et None, ou None et l'erreur (découpage impossible, aucun
      passage transcrit).
    Lève OpenRouterError si la tâche est désactivée, ou si la clé ou le crédit sont
    refusés : tout s'arrête, les fichiers déjà finis restent acquis.
    """
    models, temperature = _models()
    own_client = client is None
    client = client or get_client()
    stop = threading.Event()
    futures = {}
    workers = max(1, settings.OPENROUTER_TRANSCRIPTION_CONCURRENCY)
    try:
        with tempfile.TemporaryDirectory(prefix="kodesh-morceaux-") as folder, \
                ThreadPoolExecutor(max_workers=workers, thread_name_prefix="transcription") as pool:
            try:
                # Le découpage d'un fichier se fait pendant l'envoi des morceaux des précédents.
                for number, (key, path, duration) in enumerate(files):
                    job = _Job(key)
                    target = Path(folder) / str(number)
                    target.mkdir()
                    try:
                        job.chunks = prepare_chunks(path, duration, target)
                    except (OSError, subprocess.SubprocessError) as exc:
                        if on_done:
                            on_done(key, None, OpenRouterError(f"Découpage de l'audio impossible : {exc}"))
                        continue
                    if on_progress:
                        on_progress(key, 0, len(job.chunks))
                    if not job.chunks and on_done:
                        on_done(key, *job.outcome())
                    for chunk in job.chunks:
                        future = pool.submit(_transcribe_chunk, client, chunk, models, temperature, stop)
                        futures[future] = (job, chunk)
                for future in as_completed(futures):
                    job, chunk = futures[future]
                    try:
                        result = future.result()
                    except OpenRouterError as exc:
                        if exc.status in _ACCOUNT_ERRORS:
                            raise
                        job.failed.append((chunk.start, chunk.end, str(exc)))
                    else:
                        if result is not None:
                            job.usage.add(result)
                            job.texts[chunk.index] = result.text
                    job.done += 1
                    if on_progress:
                        on_progress(job.key, job.done, len(job.chunks))
                    if job.done == len(job.chunks) and on_done:
                        on_done(job.key, *job.outcome())
            except BaseException:
                stop.set()
                for future in futures:
                    future.cancel()
                raise
    finally:
        if own_client:
            client.close()


def _models():
    """Modèle de la tâche (ou du réglage), puis ses modèles de secours ; et la température."""
    task = AITask.objects.filter(key=AITask.Key.TRANSCRIPTION).first()
    if task is not None and not task.is_enabled:
        raise OpenRouterError("La transcription par OpenRouter est désactivée dans l'administration.")
    models = [task.effective_model if task else settings.OPENROUTER_TRANSCRIPTION_MODEL]
    if task:
        models += [m for m in task.fallback_model_list() if m not in models]
    return models, task.temperature if task else None


def _transcribe_chunk(client, chunk, models, temperature, stop):
    """Un morceau : chaque modèle à son tour, avec reprises si l'erreur est passagère."""
    audio = chunk.path.read_bytes()
    last_error = None
    for model in models:
        for attempt in range(len(RETRY_DELAYS) + 1):
            if stop.is_set():
                return None
            try:
                return client.transcribe_audio(
                    model=model, audio=audio, audio_format=AUDIO_FORMAT, language="fr", temperature=temperature
                )
            except OpenRouterError as exc:
                last_error = exc
                if exc.status in _ACCOUNT_ERRORS:
                    raise
                if not exc.retryable or attempt == len(RETRY_DELAYS):
                    break  # modèle suivant
                logger.info("Morceau %s : nouvelle tentative (%s).", chunk.index, exc)
                time.sleep(RETRY_DELAYS[attempt])
    raise last_error


_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")


def _segments(text, chunk):
    """Un segment par phrase, sur la durée de parole du morceau, avec ses mots."""
    sentences = [part.strip() for part in _SENTENCE_END_RE.split(text) if part.strip()]
    return [
        {"start": start, "end": end, "text": sentence, "words": [
            {"start": w_start, "end": w_end, "word": " " + word}
            for word, w_start, w_end in _share(sentence.split(), start, end)
        ]}
        for sentence, start, end in _share(sentences, chunk.speech_start, chunk.speech_end)
    ]


def _share(parts, start, end):
    """Partage [start, end] entre les textes, à proportion de leur longueur : (texte, début, fin)."""
    total = sum(len(part) + 1 for part in parts)
    span = max(0.0, end - start)
    position, result = start, []
    for part in parts:
        length = span * (len(part) + 1) / total
        result.append((part, round(position, 2), round(position + length, 2)))
        position += length
    return result


def _clock(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"
