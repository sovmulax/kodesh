"""Piste maîtresse d'une vidéo : ses fichiers mis bout à bout dans l'ordre choisi, au bon volume.

Chaîne (ffmpeg) : chaque fichier est rééchantillonné en 48 kHz stéréo, recadré à sa durée
exacte (pour que la frise provisoire et la piste coïncident), avec un fondu très court au
début et à la fin pour éviter un clic au raccord ; puis tout est mis bout à bout et
normalisé en deux passes (`loudnorm` : mesure, puis correction linéaire) au volume cible
du modèle. Le résultat est en FLAC, sans perte : on n'encodera qu'une fois, au rendu.
"""
import json
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass

FADE_SECONDS = 0.15
LOUDNESS_RANGE = 11
_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


class MasterError(Exception):
    pass


@dataclass(frozen=True)
class MasterResult:
    duration_seconds: float
    measured_lufs: float | None
    target_lufs: float


def _chain(sources):
    inputs, parts = [], []
    for i, source in enumerate(sources):
        inputs += ["-i", source.file.path]
        steps = ["aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
        duration = source.duration_seconds or 0
        if duration > 4 * FADE_SECONDS:
            steps += [
                f"atrim=0:{duration:.3f}",
                f"apad=whole_dur={duration:.3f}",
                f"afade=t=in:d={FADE_SECONDS}",
                f"afade=t=out:st={duration - FADE_SECONDS:.3f}:d={FADE_SECONDS}",
            ]
        parts.append(f"[{i}:a]{','.join(steps)}[a{i}]")
    joined = "".join(f"[a{i}]" for i in range(len(sources)))
    parts.append(f"{joined}concat=n={len(sources)}:v=0:a=1[cat]")
    return inputs, ";".join(parts)


def run_ffmpeg(args, timeout, *, on_progress=None, duration=None):
    """Lance ffmpeg ; avec `on_progress`, l'appelle avec la fraction faite (0 à 1) au fil du traitement.

    `duration` : durée attendue du résultat, en secondes, pour convertir le temps traité en fraction.
    Renvoie la sortie d'erreur d'ffmpeg (où il écrit ses mesures).
    """
    if on_progress is None or not duration:
        return _run_quiet(args, timeout)
    return _run_with_progress(args, timeout, on_progress, duration)


def _run_quiet(args, timeout):
    try:
        completed = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args],
                                   capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise MasterError("ffmpeg est introuvable : installez ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MasterError("ffmpeg n'a pas fini à temps.") from exc
    _check(completed.returncode, completed.stderr)
    return completed.stderr


def _run_with_progress(args, timeout, on_progress, duration):
    # La sortie d'erreur va dans un fichier : lue en même temps que la progression, elle pourrait
    # remplir son tuyau et bloquer ffmpeg.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as errors:
        try:
            process = subprocess.Popen(
                ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-progress", "pipe:1", *args],
                stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8", errors="replace",
            )
        except FileNotFoundError as exc:
            raise MasterError("ffmpeg est introuvable : installez ffmpeg.") from exc
        deadline = time.monotonic() + timeout
        try:
            for line in process.stdout:
                if time.monotonic() > deadline:
                    raise MasterError("ffmpeg n'a pas fini à temps.")
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.isdigit():
                    on_progress(min(1.0, int(value) / 1e6 / duration))
            process.wait(timeout=max(1.0, deadline - time.monotonic()))
        except (MasterError, subprocess.TimeoutExpired) as exc:
            process.kill()
            process.wait()
            raise MasterError("ffmpeg n'a pas fini à temps.") from exc
        except BaseException:
            process.kill()
            process.wait()
            raise
        errors.seek(0)
        stderr = errors.read()
    _check(process.returncode, stderr)
    return stderr


def _check(returncode, stderr):
    if returncode != 0:
        lines = [line for line in stderr.strip().splitlines() if line.strip()]
        raise MasterError(lines[-1] if lines else "ffmpeg a échoué.")


def build(sources, output_path, *, target_lufs=-14.0, true_peak_db=-1.0, timeout=3 * 3600, on_progress=None):
    """Écrit la piste maîtresse dans `output_path` (FLAC).

    `on_progress(étape, fraction)` est appelé pendant la mesure (« measure ») puis la correction
    (« normalize ») du volume.
    """
    if not sources:
        raise MasterError("Aucun fichier à assembler : gardez au moins un fichier dans la vidéo.")
    inputs, chain = _chain(sources)
    target = f"I={target_lufs}:TP={true_peak_db}:LRA={LOUDNESS_RANGE}"
    total = sum(s.duration_seconds or 0 for s in sources)

    def step(name):
        return (lambda fraction: on_progress(name, fraction)) if on_progress else None

    # 1re passe : mesurer le volume de l'ensemble.
    report = run_ffmpeg([*inputs, "-filter_complex", f"{chain};[cat]loudnorm={target}:print_format=json[out]",
                   "-map", "[out]", "-f", "null", "-"], timeout, on_progress=step("measure"), duration=total)
    match = _JSON_RE.search(report)
    measured = json.loads(match.group()) if match else None

    # 2e passe : corriger, linéairement si la mesure est disponible.
    norm = f"loudnorm={target}"
    if measured:
        norm += (f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                 f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
                 f":offset={measured['target_offset']}:linear=true")
    run_ffmpeg([*inputs, "-filter_complex", f"{chain};[cat]{norm},aresample=48000[out]",
          "-map", "[out]", "-c:a", "flac", "-y", str(output_path)], timeout,
               on_progress=step("normalize"), duration=total)

    duration = total
    lufs = None
    if measured:
        try:
            lufs = float(measured["input_i"])
        except (TypeError, ValueError):
            lufs = None
    return MasterResult(duration_seconds=duration, measured_lufs=lufs, target_lufs=target_lufs)
