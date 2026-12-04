"""Fabrique les fichiers audio du scénario : voix de synthèse (eSpeak NG), musique,
acoustique de salle et formats de téléphone.

Le téléphone de salle enregistre en AAC (.m4a) avec de la réverbération, du bruit de
fond et la date d'enregistrement dans les métadonnées ; le téléphone pupitre envoie des
messages vocaux WhatsApp (Opus 16 kHz, sans date). Chaque phrase est synthétisée à
part : on connaît ainsi ses instants de début et de fin, qui servent à la transcription
simulée. Les fichiers sont gardés en cache (e2e/.cache) : la synthèse ne refait que si
le scénario change.
"""
import array
import ctypes
import hashlib
import json
import math
import random
import shutil
import subprocess
import tempfile
import wave
from dataclasses import asdict, is_dataclass
from pathlib import Path

from . import scenario

RATE = 22050  # fréquence de travail (celle d'eSpeak NG)
GENERATOR_VERSION = "3"
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
SENTENCE_GAP = 0.35  # silence entre deux phrases d'un même orateur
SPEAKER_GAP = 0.9  # silence quand l'orateur change


def available():
    """Raison pour laquelle on ne peut pas fabriquer l'audio, ou chaîne vide."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return "ffmpeg et ffprobe sont nécessaires."
    try:
        import espeakng_loader  # noqa: F401
    except ImportError:
        return "Le paquet espeakng-loader est nécessaire (requirements-dev.txt)."
    return ""


# --- Synthèse vocale -------------------------------------------------------------


class _Espeak:
    _instance = None

    def __init__(self):
        import espeakng_loader

        self.lib = ctypes.CDLL(espeakng_loader.get_library_path())
        self.samples = array.array("h")
        callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

        def collect(wav, count, _events):
            if wav and count > 0:
                self.samples.extend(wav[:count])
            return 0

        self._callback = callback_type(collect)  # garder une référence : appelé depuis le C
        output_retrieval = 1
        rate = self.lib.espeak_Initialize(output_retrieval, 0, espeakng_loader.get_data_path().encode(), 0)
        if rate != RATE:
            raise RuntimeError(f"eSpeak NG : fréquence inattendue ({rate} Hz).")
        self.lib.espeak_SetSynthCallback(self._callback)

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def say(self, text, voice, words_per_minute):
        if self.lib.espeak_SetVoiceByName(voice.encode()) != 0:
            raise RuntimeError(f"eSpeak NG : voix « {voice} » introuvable.")
        self.lib.espeak_SetParameter(1, words_per_minute, 0)  # espeakRATE
        self.samples = array.array("h")
        data = text.encode()
        chars_utf8 = 1
        self.lib.espeak_Synth(ctypes.c_char_p(data), len(data) + 1, 0, 1, 0, chars_utf8, None, None)
        self.lib.espeak_Synchronize()
        return [s / 32768.0 for s in self.samples]


def _music(seconds, seed):
    """Quelques accords (do, la mineur, fa, sol) avec basse et mélodie : de quoi « sonner » comme une louange."""
    rnd = random.Random(seed)
    chords = [(261.63, 329.63, 392.0), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66)]
    melody = [523.25, 587.33, 659.25, 783.99, 659.25, 587.33]
    total = int(seconds * RATE)
    out = []
    for i in range(total):
        t = i / RATE
        chord = chords[int(t / 2.0) % len(chords)]
        beat = (t % 0.5) / 0.5
        envelope = 0.6 + 0.4 * math.exp(-4 * beat)
        value = sum(math.sin(2 * math.pi * f * t) for f in chord) * 0.08 * envelope
        value += math.sin(2 * math.pi * chord[0] / 2 * t) * 0.1
        note = melody[int(t / 0.5) % len(melody)]
        value += math.sin(2 * math.pi * note * t) * 0.06 * math.exp(-3 * beat)
        value += (rnd.random() - 0.5) * 0.004
        fade = min(1.0, t / 1.5, (seconds - t) / 1.5)
        out.append(value * fade)
    return out


# --- Montage d'un fichier ----------------------------------------------------------


def _render_parts(parts, seed):
    """Échantillons du fichier et segments « entendus » (début, fin, texte)."""
    tts = _Espeak.get()
    samples, segments, previous_voice = [], [], None
    for part in parts:
        if isinstance(part, scenario.Pause):
            samples.extend([0.0] * int(part.seconds * RATE))
            previous_voice = None
        elif isinstance(part, scenario.Music):
            start = len(samples) / RATE
            samples.extend(_music(part.seconds, seed))
            if part.heard:
                segments.append({"start": round(start + part.seconds / 2, 2), "end": round(start + part.seconds / 2 + 3, 2),
                                 "text": part.heard})
            previous_voice = None
        else:
            gap = SPEAKER_GAP if previous_voice not in (None, part.voice) else SENTENCE_GAP
            if samples:
                samples.extend([0.0] * int(gap * RATE))
            voice, wpm = scenario.VOICES[part.voice]
            start = len(samples) / RATE
            samples.extend(tts.say(part.said, voice, wpm))
            segments.append({"start": round(start, 2), "end": round(len(samples) / RATE, 2), "text": part.transcript})
            previous_voice = part.voice
    samples.extend([0.0] * int(0.8 * RATE))
    return samples, segments


def _write_wav(path, samples):
    peak = max((abs(s) for s in samples), default=1.0) or 1.0
    scale = 0.7 / peak
    data = array.array("h", (int(max(-1.0, min(1.0, s * scale)) * 32767) for s in samples))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(data.tobytes())


def _encode(wav, target, audio_file):
    if audio_file.device == "salle":
        # Salle : réverbération, bruit de fond, bande passante d'un micro de téléphone, AAC 44,1 kHz.
        graph = (
            "[0:a]aecho=0.8:0.6:45|90:0.22|0.12,highpass=f=90,lowpass=f=9000,volume=0.8[v];"
            "anoisesrc=color=pink:amplitude=0.012:seed=7[n];"
            "[v][n]amix=inputs=2:duration=first:normalize=0[out]"
        )
        codec = ["-c:a", "aac", "-b:a", "96k", "-ar", "44100", "-ac", "1"]
        metadata = ["-metadata", f"creation_time={audio_file.recorded_at:%Y-%m-%dT%H:%M:%S}.000000Z"] if audio_file.recorded_at else []
        extra = ["-movflags", "+faststart"]
    else:
        # Pupitre : micro proche, message vocal WhatsApp (Opus mono 16 kHz, sans date).
        graph = (
            "[0:a]highpass=f=120,lowpass=f=7000[v];"
            "anoisesrc=color=pink:amplitude=0.004:seed=11[n];"
            "[v][n]amix=inputs=2:duration=first:normalize=0[out]"
        )
        codec = ["-c:a", "libopus", "-b:a", "24k", "-ar", "16000", "-ac", "1", "-application", "voip"]
        metadata = ["-map_metadata", "-1"]
        extra = ["-f", "ogg"]
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-filter_complex", graph, "-map", "[out]",
         *codec, *metadata, "-fflags", "+bitexact", *extra, str(target)],
        check=True,
    )


def _fingerprint():
    def plain(value):
        if is_dataclass(value):
            return {k: plain(v) for k, v in asdict(value).items()}
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        return str(value) if not isinstance(value, (int, float, str, type(None))) else value

    payload = json.dumps([GENERATOR_VERSION, scenario.VOICES, plain(scenario.ALL_FILES)], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(cache_dir=CACHE_DIR):
    """Fabrique (ou retrouve en cache) tous les fichiers. Renvoie (dossier, manifeste).

    Le manifeste associe l'empreinte SHA-256 de chaque fichier à ses segments « entendus ».
    """
    folder = Path(cache_dir) / _fingerprint()
    manifest_path = folder / "manifest.json"
    if manifest_path.exists():
        return folder, json.loads(manifest_path.read_text(encoding="utf-8"))

    reason = available()
    if reason:
        raise RuntimeError(reason)
    tmp = Path(tempfile.mkdtemp(prefix="kodesh-e2e-"))
    try:
        files, by_name = {}, {f.name: f for f in scenario.ALL_FILES}
        for index, audio_file in enumerate(scenario.ALL_FILES):
            target = tmp / audio_file.name
            if audio_file.same_as:
                shutil.copyfile(tmp / audio_file.same_as, target)
                files[audio_file.name] = dict(files[audio_file.same_as], name=audio_file.name)
                continue
            samples, segments = _render_parts(audio_file.parts, seed=index)
            wav = tmp / f"{index}.wav"
            _write_wav(wav, samples)
            _encode(wav, target, by_name[audio_file.name])
            wav.unlink()
            files[audio_file.name] = {"name": audio_file.name, "segments": segments}
        manifest = {"files": {sha256_of(tmp / name): entry for name, entry in files.items()}, "names": list(files)}
        (tmp / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        folder.parent.mkdir(parents=True, exist_ok=True)
        if folder.exists():
            shutil.rmtree(folder)
        shutil.move(str(tmp), folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return folder, manifest
