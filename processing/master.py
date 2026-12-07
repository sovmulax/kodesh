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


def run_ffmpeg(args, timeout):
    try:
        completed = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args],
                                   capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise MasterError("ffmpeg est introuvable : installez ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MasterError("ffmpeg n'a pas fini à temps.") from exc
    if completed.returncode != 0:
        lines = [line for line in completed.stderr.strip().splitlines() if line.strip()]
        raise MasterError(lines[-1] if lines else "ffmpeg a échoué.")
    return completed.stderr


def build(sources, output_path, *, target_lufs=-14.0, true_peak_db=-1.0, timeout=3 * 3600):
    """Écrit la piste maîtresse dans `output_path` (FLAC)."""
    if not sources:
        raise MasterError("Aucun fichier à assembler : gardez au moins un fichier dans la vidéo.")
    inputs, chain = _chain(sources)
    target = f"I={target_lufs}:TP={true_peak_db}:LRA={LOUDNESS_RANGE}"

    # 1re passe : mesurer le volume de l'ensemble.
    report = run_ffmpeg([*inputs, "-filter_complex", f"{chain};[cat]loudnorm={target}:print_format=json[out]",
                   "-map", "[out]", "-f", "null", "-"], timeout)
    match = _JSON_RE.search(report)
    measured = json.loads(match.group()) if match else None

    # 2e passe : corriger, linéairement si la mesure est disponible.
    norm = f"loudnorm={target}"
    if measured:
        norm += (f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                 f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
                 f":offset={measured['target_offset']}:linear=true")
    run_ffmpeg([*inputs, "-filter_complex", f"{chain};[cat]{norm},aresample=48000[out]",
          "-map", "[out]", "-c:a", "flac", "-y", str(output_path)], timeout)

    duration = sum(s.duration_seconds or 0 for s in sources)
    lufs = None
    if measured:
        try:
            lufs = float(measured["input_i"])
        except (TypeError, ValueError):
            lufs = None
    return MasterResult(duration_seconds=duration, measured_lufs=lufs, target_lufs=target_lufs)
