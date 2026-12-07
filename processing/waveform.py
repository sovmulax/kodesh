"""Forme d'onde d'un fichier audio : pics d'amplitude pour l'écran d'ordre des fichiers.

ffmpeg décode le fichier en mono, à basse fréquence (l'enveloppe suffit), puis on garde
le pic de chaque tranche. Le résultat (POINTS valeurs entre 0 et 1) est léger à stocker
et à dessiner, quelle que soit la durée du fichier.
"""
import subprocess
from array import array

POINTS = 800
SAMPLE_RATE = 2000


class WaveformError(Exception):
    pass


def peaks(path, *, points=POINTS, timeout=600):
    try:
        completed = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
             "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            capture_output=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise WaveformError("ffmpeg est introuvable : installez ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise WaveformError("ffmpeg n'a pas répondu à temps.") from exc
    if completed.returncode != 0:
        raise WaveformError(completed.stderr.decode(errors="replace").strip() or "Fichier illisible.")

    samples = array("h")
    data = completed.stdout
    samples.frombytes(data[: len(data) - len(data) % 2])
    if not samples:
        return []
    count = min(points, len(samples))
    size = len(samples) / count
    result = []
    for i in range(count):
        chunk = samples[int(i * size): max(int((i + 1) * size), int(i * size) + 1)]
        result.append(max(max(chunk), -min(chunk)))
    loudest = max(result) or 1
    return [round(value / loudest, 3) for value in result]
