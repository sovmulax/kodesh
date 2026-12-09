"""Rendu d'une vidéo : assemblage, habillage, export MP4 1080p.

    intro du modèle → partie principale, coupée au début et à la fin,
                      avec le logo en filigrane et le bandeau de l'orateur → outro du modèle

La partie principale vient soit de **rushes** (fichiers filmés, mis bout à bout), soit
d'**audios** : l'image est alors le fond du modèle (image fixe, ou vidéo jouée en boucle),
avec une forme d'onde animée si le modèle le demande, comme dans son aperçu.

Le son passe dans tous les cas par la chaîne de la piste maîtresse (`master.build` : mêmes
raccords, même volume cible). L'image est mise au format 1920×1080 à 30 images/s (bandes
noires si besoin). L'intro et l'outro gardent leur propre son, sauf si le modèle leur associe un
audio (jingle ou musique) : il le remplace, coupé à leur durée, mis au volume cible, avec un fondu.

Le bandeau (nom et fonction de l'orateur) demande le filtre `drawtext` d'ffmpeg (freetype),
présent dans l'image Docker. Sans lui, la vidéo est rendue sans bandeau, et on le signale.
"""
import functools
import json
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import master

WIDTH, HEIGHT, FPS = 1920, 1080, 30
LOGO_WIDTH, LOGO_MARGIN, LOGO_OPACITY = 240, 48, 0.85
BANNER_START, BANNER_DURATION, BANNER_FADE = 5.0, 10.0, 0.4
BANNER_MIN_LENGTH = 12.0  # en dessous, la vidéo est trop courte pour un bandeau
EDGE_FADE = 0.3  # fondu du son aux coupes du début et de la fin
CUT_FADE = 0.03  # fondu très court aux coupes du milieu (évite un clic)
TIMEOUT = 8 * 3600
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",  # Debian (image Docker)
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",  # macOS
]
ACCENT = "0x2f5d8a"
EMPTY_BACKGROUND = "0x1d1d1b"  # sans fond dans le modèle
WAVE_WIDTH, WAVE_HEIGHT = 1152, 324  # 60 % × 30 % de l'écran, comme dans l'aperçu du modèle

RUSH, AUDIO, MIXED, EMPTY = "rush", "audio", "mixed", "empty"


class RenderError(Exception):
    pass


def kind_of(sources):
    """Rushes seulement, audios seulement, mélange des deux, ou rien du tout."""
    if not sources:
        return EMPTY
    videos = sum(1 for s in sources if s.has_video)
    if videos == len(sources):
        return RUSH
    return AUDIO if videos == 0 else MIXED


@functools.cache
def has_filter(name):
    try:
        completed = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True,
                                   timeout=30, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return any(line.split()[1:2] == [name] for line in completed.stdout.splitlines() if line.strip())


@dataclass(frozen=True)
class Clip:
    """Ce qu'il faut savoir d'une intro ou d'une outro pour l'assembler."""

    path: str
    duration: float
    has_audio: bool
    music_path: str | None = None  # audio choisi dans le modèle, à la place du son de la vidéo


def clip_info(path):
    try:
        completed = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60, check=False,
        )
    except FileNotFoundError as exc:
        raise RenderError("ffprobe est introuvable : installez ffmpeg.") from exc
    if completed.returncode != 0:
        raise RenderError(f"{Path(path).name} : fichier illisible.")
    data = json.loads(completed.stdout or "{}")
    streams = data.get("streams") or []
    if not any(s.get("codec_type") == "video" for s in streams):
        raise RenderError(f"{Path(path).name} : ce n'est pas une vidéo.")
    try:
        duration = float((data.get("format") or {}).get("duration"))
    except (TypeError, ValueError) as exc:
        raise RenderError(f"{Path(path).name} : durée inconnue.") from exc
    return Clip(str(path), duration, any(s.get("codec_type") == "audio" for s in streams))


@dataclass
class Plan:
    """Tout ce qui entre dans le rendu, préparé avant d'appeler ffmpeg."""

    sources: list
    audio_path: str
    trim_start: float = 0.0
    trim_end: float | None = None
    cuts: list = field(default_factory=list)  # passages retirés au milieu (écran de montage)
    intro: Clip | None = None
    outro: Clip | None = None
    logo_path: str | None = None
    logo_position: str = "top_right"
    target_lufs: float = -14.0
    true_peak_db: float = -1.0
    banner_name: str = ""
    banner_role: str = ""
    font_path: str | None = None
    # Vidéos issues d'audios : fond du modèle et forme d'onde
    kind: str = RUSH
    background_path: str | None = None
    background_is_video: bool = False
    waveform: bool = False
    workdir: Path | None = None
    notes: list = field(default_factory=list)

    @property
    def total(self):
        return sum(s.duration_seconds or 0 for s in self.sources)

    @property
    def ranges(self):
        """Les plages gardées de la piste, après le début, la fin et les coupes."""
        from productions.editing import kept_ranges

        return kept_ranges(self.total, self.trim_start, self.trim_end, self.cuts)

    @property
    def main_length(self):
        return sum(b - a for a, b in self.ranges)

    @property
    def length(self):
        return self.main_length + (self.intro.duration if self.intro else 0) + (
            self.outro.duration if self.outro else 0)


def _fit(label_in, label_out):
    """Mise au format 1920×1080, 30 images/s, sans déformer (bandes noires si besoin)."""
    return (f"[{label_in}]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={FPS},format=yuv420p"
            f"[{label_out}]")


def _audio_format():
    return "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _quote(value):
    """Valeur d'option de filtre entre apostrophes (chemins, expressions avec des virgules)."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "'\\''") + "'"


def _logo_xy(position):
    m = LOGO_MARGIN
    return {
        "top_left": (f"{m}", f"{m}"),
        "top_right": (f"W-w-{m}", f"{m}"),
        "bottom_left": (f"{m}", f"H-h-{m}"),
        "bottom_right": (f"W-w-{m}", f"H-h-{m}"),
    }.get(position, (f"W-w-{m}", f"{m}"))


def banner_filters(plan):
    """Le bandeau « nom, fonction » en bas à gauche, en fondu, de 5 s à 15 s après le début."""
    if not plan.banner_name or plan.main_length < BANNER_MIN_LENGTH:
        return []
    start, end = BANNER_START, BANNER_START + BANNER_DURATION
    enable = _quote(f"between(t,{start:g},{end:g})")
    alpha = _quote(f"if(lt(t,{start + BANNER_FADE:g}),(t-{start:g})/{BANNER_FADE:g},"
                   f"if(gt(t,{end - BANNER_FADE:g}),({end:g}-t)/{BANNER_FADE:g},1))")
    font = f":fontfile={_quote(plan.font_path)}" if plan.font_path else ""
    lines = [(plan.banner_name, 58, "white", 250)]
    if plan.banner_role:
        lines.append((plan.banner_role, 38, "0xe8e4dc", 165))
    # Barre d'accent à gauche, du haut du premier cadre au bas du dernier (cadres de 20 px autour du texte).
    # Dans drawbox, h est la hauteur de la barre elle-même : la hauteur de l'image est ih.
    top = lines[0][3] + 20
    bottom = lines[-1][3] - lines[-1][1] - 20
    filters = [f"drawbox=x=96:y=ih-{top}:w=8:h={top - bottom}:color={ACCENT}@0.95:t=fill:enable={enable}"]
    for i, (text, size, color, from_bottom) in enumerate(lines):
        textfile = plan.workdir / f"bandeau-{i}.txt"
        textfile.write_text(text, encoding="utf-8")
        filters.append(
            f"drawtext=textfile={_quote(textfile)}{font}:expansion=none:fontsize={size}:fontcolor={color}"
            f":x=128:y=h-{from_bottom}:box=1:boxcolor=0x1d1d1b@0.72:boxborderw=20"
            f":alpha={alpha}:enable={enable}"
        )
    return filters


def command(plan, output_path):
    """La commande ffmpeg complète (séparée du rendu pour pouvoir la vérifier)."""
    inputs, graph, index = [], [], 0

    def add(path, *options):
        nonlocal index
        inputs.extend([*options, "-i", str(path)])
        index += 1
        return index - 1

    segments = []
    if plan.intro:
        segments.append(_clip_segment(plan, plan.intro, add, "intro", graph))

    # Partie principale : l'image (rushes ou fond), coupée, avec le son de la chaîne audio.
    if plan.kind == RUSH:
        _rush_picture(plan, add, graph)
    else:
        _background_picture(plan, add, graph)
    audio = add(plan.audio_path)
    length = plan.main_length
    edges = (f"afade=t=in:d={EDGE_FADE},"
             f"afade=t=out:st={max(0.0, length - EDGE_FADE):.3f}:d={EDGE_FADE}[main_a]")
    graph.append(f"[{audio}:a]{_audio_format()}[full_a]")
    graph.append(_keep_ranges("full_a", "kept_a", plan.ranges, audio=True))
    graph.append(f"[kept_a]{edges}")
    current = "main0"
    if plan.waveform:
        graph[-1] = graph[-1].replace("[main_a]", "[main_a0]")
        graph.append("[main_a0]asplit=2[main_a][wave_in]")
        # Une seule onde (mono), blanche à pleine intensité (showwaves l'atténue par défaut).
        graph.append(f"[wave_in]aformat=channel_layouts=mono,showwaves=s={WAVE_WIDTH}x{WAVE_HEIGHT}:mode=cline"
                     f":rate={FPS}:scale=sqrt:draw=full:colors=white@0.85,format=rgba[wave]")
        graph.append("[main0][wave]overlay=x=(W-w)/2:y=(H-h)/2:format=auto,format=yuv420p[mainw]")
        current = "mainw"
    if plan.logo_path:
        logo = add(plan.logo_path)
        x, y = _logo_xy(plan.logo_position)
        graph.append(f"[{logo}:v]scale={LOGO_WIDTH}:-1,format=rgba,colorchannelmixer=aa={LOGO_OPACITY}[logo]")
        graph.append(f"[{current}][logo]overlay=x={x}:y={y}:format=auto,format=yuv420p[main1]")
        current = "main1"
    banner = banner_filters(plan)
    if banner:
        graph.append(f"[{current}]{','.join(banner)}[main2]")
        current = "main2"
    segments.append((f"[{current}]", "[main_a]"))

    if plan.outro:
        segments.append(_clip_segment(plan, plan.outro, add, "outro", graph))

    pairs = "".join(v + a for v, a in segments)
    graph.append(f"{pairs}concat=n={len(segments)}:v=1:a=1[outv][outa]")
    return [
        *inputs, "-filter_complex", ";".join(graph), "-map", "[outv]", "-map", "[outa]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-y", str(output_path),
    ]


def _rush_picture(plan, add, graph):
    """Les rushes bout à bout, puis coupés : [main0]."""
    labels = []
    for i, source in enumerate(plan.sources):
        k = add(source.file.path)
        duration = source.duration_seconds or 0
        graph.append(_fit(f"{k}:v", f"f{i}"))
        # Chaque rush garde exactement la durée de son son (image prolongée ou coupée au besoin).
        graph.append(f"[f{i}]tpad=stop_mode=clone:stop_duration=2,trim=duration={duration:.3f},"
                     f"setpts=PTS-STARTPTS[r{i}]")
        labels.append(f"[r{i}]")
    graph.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[rushes]")
    graph.append(_keep_ranges("rushes", "main0", plan.ranges, audio=False))


def _background_picture(plan, add, graph):
    """Le fond du modèle sur toute la durée de la partie principale : [main0]."""
    length = f"trim=duration={plan.main_length:.3f},setpts=PTS-STARTPTS"
    if plan.background_path is None:
        graph.append(f"color=c={EMPTY_BACKGROUND}:s={WIDTH}x{HEIGHT}:r={FPS},format=yuv420p,setsar=1,"
                     f"{length}[main0]")
    elif plan.background_is_video:
        k = add(plan.background_path, "-stream_loop", "-1")
        graph.append(_fit(f"{k}:v", "bg"))
        graph.append(f"[bg]{length}[main0]")
    else:
        # Image fixe : décodée une seule fois, puis répétée en mémoire (rapide, même pour 3 h).
        k = add(plan.background_path, "-framerate", str(FPS))
        graph.append(f"[{k}:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
                     f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p,"
                     f"loop=loop=-1:size=1:start=0,fps={FPS},{length}[main0]")


def _keep_ranges(label_in, label_out, ranges, *, audio):
    """Ne garde que les plages voulues d'un flux, mises bout à bout (un fondu très court à chaque coupe)."""
    trim, setpts = ("atrim", "asetpts") if audio else ("trim", "setpts")
    if len(ranges) == 1:
        (start, end), = ranges
        return f"[{label_in}]{trim}=start={start:.3f}:end={end:.3f},{setpts}=PTS-STARTPTS[{label_out}]"
    n = len(ranges)
    parts = [f"[{label_in}]{'asplit' if audio else 'split'}={n}{''.join(f'[{label_out}_s{i}]' for i in range(n))}"]
    for i, (start, end) in enumerate(ranges):
        fade = (f",afade=t=in:d={CUT_FADE},afade=t=out:st={max(0.0, end - start - CUT_FADE):.3f}:d={CUT_FADE}"
                if audio else "")
        parts.append(f"[{label_out}_s{i}]{trim}=start={start:.3f}:end={end:.3f},{setpts}=PTS-STARTPTS{fade}"
                     f"[{label_out}_k{i}]")
    joined = "".join(f"[{label_out}_k{i}]" for i in range(n))
    parts.append(f"{joined}concat=n={n}:v={0 if audio else 1}:a={1 if audio else 0}[{label_out}]")
    return ";".join(parts)


MUSIC_FADE = 1.0  # fondu de fin de l'audio d'une intro ou d'une outro


def _clip_segment(plan, clip, add, name, graph):
    """Image et son d'une intro ou d'une outro : [name_v] et [name_a], exactement à sa durée."""
    k = add(clip.path)
    graph.append(_fit(f"{k}:v", f"{name}_v"))
    if clip.music_path:
        # On ne lit de l'audio que ce qui servira (une musique peut durer plusieurs minutes).
        music = add(clip.music_path, "-t", f"{clip.duration + 1:.3f}")
        fade = min(MUSIC_FADE, clip.duration / 4)
        graph.append(
            f"[{music}:a]{_audio_format()},loudnorm=I={plan.target_lufs}:TP={plan.true_peak_db}:LRA=11,"
            f"{_audio_format()},apad,atrim=duration={clip.duration:.3f},"
            f"afade=t=out:st={clip.duration - fade:.3f}:d={fade:.3f}[{name}_a]"
        )
    elif clip.has_audio:
        graph.append(f"[{k}:a]{_audio_format()},apad,atrim=duration={clip.duration:.3f}[{name}_a]")
    else:
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={clip.duration:.3f},{_audio_format()}[{name}_a]")
    return f"[{name}_v]", f"[{name}_a]"


def _font(template_font, workdir):
    """La police du bandeau, copiée dans le dossier de travail (chemin sans caractère gênant)."""
    candidates = [template_font] if template_font else []
    candidates += FONT_CANDIDATES
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            target = workdir / f"police{Path(candidate).suffix.lower() or '.ttf'}"
            shutil.copyfile(candidate, target)
            return str(target)
    return None  # drawtext prendra la police par défaut du système (fontconfig)


@dataclass(frozen=True)
class RenderResult:
    duration_seconds: float
    picture: str  # ce qu'on voit pendant la partie principale, pour l'historique
    notes: tuple


def _music_path(asset):
    """Chemin de l'audio d'une intro ou d'une outro, après avoir vérifié qu'il se lit."""
    from .probe import ProbeError, probe

    try:
        probe(asset.file.path)
    except ProbeError as exc:
        raise RenderError(f"Audio « {asset.name} » du modèle : {exc}") from exc
    return asset.file.path


def _picture(plan):
    if plan.kind == RUSH:
        return "à partir des rushes"
    picture = "fond vidéo" if plan.background_is_video else "image fixe" if plan.background_path else "fond uni"
    return f"{picture} et forme d'onde" if plan.waveform else picture


def plan_for(video, sources, workdir):
    """Prépare le rendu : vérifie les fichiers et la coupe, et rassemble les assets du modèle."""
    from library.models import Asset, ProductionTemplate
    from library.preview import media_type

    kind = kind_of(sources)
    if kind == EMPTY:
        raise RenderError("Aucun fichier n'est gardé dans la vidéo.")
    if kind == MIXED:
        raise RenderError("Cette vidéo mêle des rushes et des audios : décochez les audios (case « dans la "
                          "vidéo ») ou déplacez-les dans une autre vidéo.")
    template = video.template
    plan = Plan(sources=list(sources), audio_path=str(workdir / "son.flac"), workdir=workdir, kind=kind,
                trim_start=max(0.0, video.trim_start or 0.0), trim_end=video.trim_end, cuts=list(video.cuts or []),
                logo_position=template.logo_position, target_lufs=template.target_lufs,
                true_peak_db=template.true_peak_db)
    if plan.trim_start >= plan.total:
        raise RenderError("La coupe du début dépasse la durée de la vidéo.")
    if plan.main_length <= 1:
        raise RenderError("Après les coupes du début et de la fin, il ne reste presque rien de la vidéo.")
    for slot in ("intro", "outro"):
        asset = getattr(template, slot)
        if asset and asset.file:
            clip = clip_info(asset.file.path)
            music = getattr(template, f"{slot}_audio")
            if music and music.file:
                clip = replace(clip, music_path=_music_path(music))
            setattr(plan, slot, clip)
    if template.logo and template.logo.file:
        plan.logo_path = template.logo.file.path
    if kind == AUDIO:
        background = template.background
        media = media_type(background)
        if media == "video":
            clip_info(background.file.path)  # vérifie qu'elle se lit
            plan.background_path, plan.background_is_video = background.file.path, True
        elif media == "image":
            plan.background_path = background.file.path
        else:
            plan.notes.append("pas de fond dans le modèle : fond uni")
        plan.waveform = template.visual_style == ProductionTemplate.VisualStyle.WAVEFORM
    if video.speaker:
        if has_filter("drawtext"):
            plan.banner_name, plan.banner_role = video.speaker.name, video.speaker.role
            font = Asset.objects.filter(kind=Asset.Kind.FONT).exclude(file="").order_by("-is_default", "name").first()
            plan.font_path = _font(font.file.path if font else None, workdir)
        else:
            plan.notes.append("bandeau de l'orateur omis : ffmpeg n'a pas le filtre drawtext sur ce serveur")
    return plan


def bake_logo(plan):
    """Incruste le logo dans l'image de fond une fois pour toutes, avant l'encodage.

    Sur une image fixe, le logo ne bouge jamais : le superposer à chacune des images de la vidéo
    (plus de 300 000 pour un culte de 3 h) coûte environ un tiers du temps d'encodage pour rien.
    Le logo, dans un coin, ne croise pas la forme d'onde (centrée) : l'ordre des calques ne change
    rien à l'image. Si l'incrustation échoue, le logo reste superposé pendant l'encodage, comme avant.
    """
    if plan.kind != AUDIO or plan.background_is_video or not plan.background_path or not plan.logo_path:
        return plan
    target = Path(plan.workdir) / "fond-et-logo.png"
    x, y = _logo_xy(plan.logo_position)
    graph = (f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
             f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=rgba[bg];"
             f"[1:v]scale={LOGO_WIDTH}:-1,format=rgba,colorchannelmixer=aa={LOGO_OPACITY}[logo];"
             f"[bg][logo]overlay=x={x}:y={y}:format=rgb,format=rgb24[out]")
    try:
        master.run_ffmpeg(["-i", str(plan.background_path), "-i", str(plan.logo_path), "-filter_complex", graph,
                           "-map", "[out]", "-frames:v", "1", "-update", "1", "-y", str(target)], 120)
    except master.MasterError:
        return plan
    return replace(plan, background_path=str(target), logo_path=None)


# Part de chaque étape dans la barre d'avancement (l'encodage est de loin le plus long).
STEPS = {
    "measure": (0.0, 0.05, "Préparation du son : mesure du volume"),
    "normalize": (0.05, 0.10, "Préparation du son : réglage du volume"),
    "encode": (0.10, 1.0, "Assemblage et encodage de la vidéo"),
}


def render(video, sources, output_path, *, workdir, on_progress=None):
    """Rend la vidéo dans `output_path` (MP4 H.264/AAC, 1080p).

    `on_progress(fraction, message)` suit l'avancement d'ensemble, de 0 à 1.
    """
    workdir = Path(workdir)
    plan = plan_for(video, sources, workdir)
    template = video.template

    def report(name, fraction):
        if on_progress:
            low, high, message = STEPS[name]
            on_progress(low + (high - low) * fraction, message)

    try:
        report("measure", 0)
        master.build(plan.sources, plan.audio_path, target_lufs=template.target_lufs,
                     true_peak_db=template.true_peak_db, timeout=TIMEOUT, on_progress=report)
        report("encode", 0)
        plan = bake_logo(plan)
        master.run_ffmpeg(command(plan, output_path), TIMEOUT, duration=plan.length,
                          on_progress=(lambda fraction: report("encode", fraction)) if on_progress else None)
    except master.MasterError as exc:
        raise RenderError(str(exc)) from exc
    return RenderResult(duration_seconds=plan.length, picture=_picture(plan), notes=tuple(plan.notes))
