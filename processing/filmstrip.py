"""Bande de vignettes d'un rush, pour la frise de l'écran de montage.

Une seule image JPEG : `frames` vignettes de 160×90 côte à côte, prises à intervalles réguliers
(au milieu de chaque tranche). Chaque vignette est lue après un saut direct dans le fichier
(`-ss` avant `-i`) : quelques secondes suffisent, même pour une heure de 1080p.
"""
import subprocess
from pathlib import Path

TILE_WIDTH, TILE_HEIGHT = 160, 90
SECONDS_PER_FRAME = 20  # une vignette toutes les 20 s…
MIN_FRAMES, MAX_FRAMES = 6, 90  # …dans ces limites


class FilmstripError(Exception):
    pass


def frame_count(duration):
    return max(MIN_FRAMES, min(MAX_FRAMES, round((duration or 0) / SECONDS_PER_FRAME)))


def make(path, duration, output_path, *, timeout=600):
    """Écrit la bande de vignettes de `path` dans `output_path` ; renvoie le nombre de vignettes."""
    if not duration or duration <= 0:
        raise FilmstripError("Durée inconnue.")
    count = frame_count(duration)
    inputs, graph = [], []
    for i in range(count):
        inputs += ["-ss", f"{(i + 0.5) * duration / count:.3f}", "-i", str(path)]
        graph.append(f"[{i}:v]trim=end_frame=1,scale={TILE_WIDTH}:{TILE_HEIGHT}:force_original_aspect_ratio=decrease,"
                     f"pad={TILE_WIDTH}:{TILE_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuvj420p[t{i}]")
    graph.append(f"{''.join(f'[t{i}]' for i in range(count))}hstack=inputs={count}[out]")
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    try:
        completed = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", *inputs, "-filter_complex", ";".join(graph), "-map", "[out]",
             "-frames:v", "1", "-q:v", "5", "-y", str(output_path)],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise FilmstripError("ffmpeg est introuvable : installez ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise FilmstripError("ffmpeg n'a pas répondu à temps.") from exc
    if completed.returncode != 0:
        raise FilmstripError(completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "Échec.")
    return count
