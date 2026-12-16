"""Rendu d'un Short : un extrait vertical 1080×1920 de la vidéo, prêt pour YouTube Shorts.

    ┌─────────────┐
    │    logo     │
    │   titre     │   titre du Short (drawtext)
    │┌───────────┐│
    ││  image    ││   l'image de la vidéo en 16:9, entière…
    │└───────────┘│
    │ sous-titres │   …sur la même image agrandie et floutée ; sous-titres synchronisés
    └─────────────┘

Pour une vidéo d'audios sur fond fixe (image), il n'y a pas de titre incrusté : les
sous-titres seuls sont au centre de l'écran.

L'image est celle de la vidéo à ce moment-là : les rushes, ou pour une vidéo d'audios le fond
du modèle avec sa forme d'onde. Une vidéo d'audios dont le modèle a un fond vertical (9:16) le
prend en plein écran, comme dans l'aperçu du modèle, au lieu du fond horizontal flouté.
Le son est celui des fichiers, mis au volume du modèle.

Les sous-titres reprennent le texte corrigé par l'équipe, découpé en courtes phrases et calé
sur les mots de la transcription. Titre et sous-titres demandent le filtre `drawtext`
(présent dans l'image Docker) : sans lui, le Short est rendu sans texte, et on le signale.
"""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import master, render

WIDTH, HEIGHT = 1080, 1920
FRAME_HEIGHT = 608  # l'image 16:9 sur toute la largeur
BLUR_SCALE = 4  # le fond est flouté en petit (plus rapide), puis agrandi
LOGO_WIDTH, LOGO_TOP = 200, 130
TITLE_SIZE, TITLE_CHARS = 64, 24
SUBTITLE_SIZE, SUBTITLE_CHARS, SUBTITLE_WORDS = 62, 22, 7
FADE = 0.25
TIMEOUT = 3600


@dataclass(frozen=True)
class Piece:
    """Une partie d'un fichier source qui entre dans le Short."""

    path: str
    start: float  # dans le fichier
    length: float
    has_video: bool


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


@dataclass
class ShortPlan:
    pieces: list
    length: float
    kind: str
    title: str = ""
    cues: list = field(default_factory=list)
    master_audio: str | None = None  # piste maîtresse déjà construite (vidéo d'audios)
    master_start: float = 0.0
    background_path: str | None = None
    background_is_video: bool = False
    vertical_background: bool = False  # le fond est déjà en 9:16 : plein écran, sans bande ni flou
    waveform: bool = False
    logo_path: str | None = None
    font_path: str | None = None
    target_lufs: float = -14.0
    true_peak_db: float = -1.0
    workdir: Path | None = None
    notes: list = field(default_factory=list)

    @property
    def centered_subtitles(self):
        """Vidéo d'audios sur fond fixe (image) : pas de titre, sous-titres au centre de l'écran."""
        return self.kind == render.AUDIO and bool(self.background_path) and not self.background_is_video


def pieces_for(sources, start, end):
    """Les morceaux des fichiers gardés qui couvrent [start, end] sur la frise de la vidéo."""
    pieces = []
    for source in sources:
        offset, duration = source.timeline_offset, source.duration_seconds or 0
        if offset is None or duration <= 0:
            continue
        lo, hi = max(start, offset), min(end, offset + duration)
        if hi - lo > 0.05:
            pieces.append(Piece(source.file.path, lo - offset, hi - lo, bool(source.has_video)))
    return pieces


def _timed_words(segments, start, end):
    """Les mots prononcés entre start et end, avec leurs instants (relatifs au début du Short)."""
    words = []
    for segment in segments:
        if segment.get("end", 0) <= start or segment.get("start", 0) >= end:
            continue
        timed = [w for w in segment.get("words") or [] if "start" in w and "end" in w]
        if not timed:  # pas de mots horodatés : on répartit le texte du segment sur sa durée
            tokens = (segment.get("text") or "").split()
            step = (segment["end"] - segment["start"]) / max(len(tokens), 1)
            timed = [{"start": segment["start"] + i * step, "end": segment["start"] + (i + 1) * step}
                     for i in range(len(tokens))]
        words += [(w["start"] - start, w["end"] - start) for w in timed if start <= w["start"] < end]
    return words


def _chunks(tokens):
    """Courtes phrases de sous-titres : au plus SUBTITLE_WORDS mots, coupées après la ponctuation."""
    chunks, current = [], []
    for token in tokens:
        current.append(token)
        too_long = len(" ".join(current)) > SUBTITLE_CHARS * 2 - 6
        if len(current) >= SUBTITLE_WORDS or too_long or re.search(r"[.!?;:]$", token):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def subtitle_cues(text, segments, start, end):
    """Le texte corrigé, découpé et calé sur les mots de la transcription (au prorata des mots)."""
    length = end - start
    tokens = text.split()
    if not tokens or length <= 0:
        return []
    words = _timed_words(segments, start, end)
    chunks = _chunks(tokens)
    cues, index = [], 0
    for chunk in chunks:
        first, last = index, index + len(chunk) - 1
        index += len(chunk)
        if words:
            ratio = len(words) / len(tokens)
            cue_start = words[min(int(first * ratio), len(words) - 1)][0]
            cue_end = words[min(int(math.ceil((last + 1) * ratio)) - 1, len(words) - 1)][1]
        else:
            cue_start, cue_end = first / len(tokens) * length, (last + 1) / len(tokens) * length
        cues.append(Cue(max(0.0, cue_start), min(length, max(cue_end, cue_start + 0.6)), " ".join(chunk)))
    # Chaque sous-titre reste affiché jusqu'au suivant (pas de trou qui clignote).
    joined = [Cue(c.start, nxt.start if nxt.start > c.start else c.end, c.text) for c, nxt in zip(cues, cues[1:])]
    return joined + cues[-1:] if cues else []


def wrap(text, width):
    """Coupe un texte en lignes d'au plus `width` caractères, sans couper les mots."""
    lines, current = [], ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines


def _text_filters(plan, lines, *, size, top, name, enable=None, color="white"):
    """Une ligne de texte centrée par filtre drawtext (centrage fiable quelle que soit la version)."""
    font = f":fontfile={render._quote(plan.font_path)}" if plan.font_path else ""
    when = f":enable={render._quote(enable)}" if enable else ""
    filters = []
    for i, line in enumerate(lines):
        textfile = plan.workdir / f"{name}-{i}.txt"
        textfile.write_text(line, encoding="utf-8")
        filters.append(
            f"drawtext=textfile={render._quote(textfile)}{font}:expansion=none:fontsize={size}:fontcolor={color}"
            f":x=(w-text_w)/2:y={top + i * int(size * 1.25)}:borderw=5:bordercolor=black@0.85{when}"
        )
    return filters


def command(plan, output_path):
    inputs, graph, index = [], [], 0

    def add(path, *options):
        nonlocal index
        inputs.extend([*options, "-i", str(path)])
        index += 1
        return index - 1

    length = plan.length
    # Les morceaux des fichiers ne servent pas quand le son vient de la piste maîtresse et l'image du fond.
    needed = plan.kind == render.RUSH or not plan.master_audio
    piece_inputs = [add(p.path, "-ss", f"{p.start:.3f}", "-t", f"{p.length:.3f}") for p in plan.pieces] if needed else []

    # Le son : la piste maîtresse si elle existe, sinon les morceaux des fichiers.
    target = f"I={plan.target_lufs}:TP={plan.true_peak_db}:LRA={master.LOUDNESS_RANGE}"
    fades = f"afade=t=in:d={FADE},afade=t=out:st={max(0.0, length - FADE):.3f}:d={FADE}"
    if plan.master_audio:
        k = add(plan.master_audio, "-ss", f"{plan.master_start:.3f}", "-t", f"{length:.3f}")
        graph.append(f"[{k}:a]{render._audio_format()},apad,atrim=duration={length:.3f},{fades}[a]")
    else:
        parts = []
        for i, (k, piece) in enumerate(zip(piece_inputs, plan.pieces)):
            graph.append(f"[{k}:a]{render._audio_format()},apad,atrim=duration={piece.length:.3f}[pa{i}]")
            parts.append(f"[pa{i}]")
        graph.append(f"{''.join(parts)}concat=n={len(parts)}:v=0:a=1,loudnorm={target},"
                     f"{render._audio_format()},{fades}[a]")

    # L'image 16:9 : les rushes, ou le fond du modèle (et sa forme d'onde).
    duration = f"trim=duration={length:.3f},setpts=PTS-STARTPTS"
    if plan.kind == render.RUSH:
        parts = []
        for i, (k, piece) in enumerate(zip(piece_inputs, plan.pieces)):
            graph.append(render._fit(f"{k}:v", f"f{i}"))
            graph.append(f"[f{i}]tpad=stop_mode=clone:stop_duration=2,trim=duration={piece.length:.3f},"
                         f"setpts=PTS-STARTPTS[r{i}]")
            parts.append(f"[r{i}]")
        graph.append(f"{''.join(parts)}concat=n={len(parts)}:v=1:a=0,{duration}[pic]")
    elif plan.vertical_background:
        # Fond vertical du modèle : il remplit l'écran (recadré au centre s'il n'est pas en 9:16).
        cover = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},setsar=1,"
                 "format=yuv420p")
        if plan.background_is_video:
            k = add(plan.background_path, "-stream_loop", "-1")
            graph.append(f"[{k}:v]{cover},fps={render.FPS},{duration}[bg0]")
        else:
            k = add(plan.background_path, "-framerate", str(render.FPS))
            graph.append(f"[{k}:v]{cover},loop=loop=-1:size=1:start=0,fps={render.FPS},{duration}[bg0]")
        if plan.waveform:
            graph.append("[a]asplit=2[a_out][wave_in]")
            graph.append(f"[wave_in]aformat=channel_layouts=mono,showwaves=s={WIDTH}x{FRAME_HEIGHT // 2}"
                         f":mode=cline:rate={render.FPS}:scale=sqrt:draw=full:colors=white@0.85,format=rgba[wave]")
            graph.append("[bg0][wave]overlay=x=(W-w)/2:y=(H-h)/2:format=auto,format=yuv420p[v0]")
        else:
            graph.append("[bg0]null[v0]")
    else:
        if plan.background_path is None:
            graph.append(f"color=c={render.EMPTY_BACKGROUND}:s={render.WIDTH}x{render.HEIGHT}:r={render.FPS},"
                         f"format=yuv420p,setsar=1,{duration}[bg0]")
        elif plan.background_is_video:
            k = add(plan.background_path, "-stream_loop", "-1")
            graph.append(render._fit(f"{k}:v", "bgf"))
            graph.append(f"[bgf]{duration}[bg0]")
        else:
            k = add(plan.background_path, "-framerate", str(render.FPS))
            graph.append(f"[{k}:v]scale={render.WIDTH}:{render.HEIGHT}:force_original_aspect_ratio=decrease,"
                         f"pad={render.WIDTH}:{render.HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,"
                         f"format=yuv420p,loop=loop=-1:size=1:start=0,fps={render.FPS},{duration}[bg0]")
        if plan.waveform:
            graph.append("[a]asplit=2[a_out][wave_in]")
            graph.append(f"[wave_in]aformat=channel_layouts=mono,showwaves=s={render.WAVE_WIDTH}x{render.WAVE_HEIGHT}"
                         f":mode=cline:rate={render.FPS}:scale=sqrt:draw=full:colors=white@0.85,format=rgba[wave]")
            graph.append("[bg0][wave]overlay=x=(W-w)/2:y=(H-h)/2:format=auto,format=yuv420p[pic]")
        else:
            graph.append("[bg0]null[pic]")
    audio_label = "[a_out]" if plan.kind != render.RUSH and plan.waveform else "[a]"

    # Mise en page verticale : fond flouté, image entière au centre, logo, titre, sous-titres.
    frame_top = (HEIGHT - FRAME_HEIGHT) // 2
    if not (plan.kind != render.RUSH and plan.vertical_background):
        small_w, small_h = WIDTH // BLUR_SCALE, HEIGHT // BLUR_SCALE
        graph.append("[pic]split=2[p_bg][p_fg]")
        graph.append(f"[p_bg]scale={small_w}:{small_h}:force_original_aspect_ratio=increase,crop={small_w}:{small_h},"
                     f"gblur=sigma=12,eq=brightness=-0.18:saturation=1.15,scale={WIDTH}:{HEIGHT},setsar=1[blur]")
        graph.append(f"[p_fg]scale={WIDTH}:{FRAME_HEIGHT},setsar=1[front]")
        # Un filet clair au-dessus et au-dessous de l'image, pour la détacher même d'un fond sombre.
        graph.append(f"[blur][front]overlay=x=0:y={frame_top},format=yuv420p,"
                     f"drawbox=x=0:y={frame_top - 3}:w={WIDTH}:h=3:color=white@0.35:t=fill,"
                     f"drawbox=x=0:y={frame_top + FRAME_HEIGHT}:w={WIDTH}:h=3:color=white@0.35:t=fill[v0]")
    current = "v0"
    if plan.logo_path:
        k = add(plan.logo_path)
        graph.append(f"[{k}:v]scale={LOGO_WIDTH}:-1,format=rgba[logo]")
        graph.append(f"[{current}][logo]overlay=x=(W-w)/2:y={LOGO_TOP}:format=auto,format=yuv420p[v1]")
        current = "v1"
    texts = []
    if render.has_filter("drawtext"):
        # Audio sur fond fixe : pas de titre incrusté, les sous-titres seuls au centre de l'écran.
        # Rushes et fonds vidéo : titre au-dessus de l'image, sous-titres en dessous.
        centered = plan.centered_subtitles
        if plan.title and not centered:
            lines = wrap(plan.title, TITLE_CHARS)[:3]
            top = frame_top - 70 - len(lines) * int(TITLE_SIZE * 1.25)
            texts += _text_filters(plan, lines, size=TITLE_SIZE, top=top, name="titre")
        line_height = int(SUBTITLE_SIZE * 1.25)
        for n, cue in enumerate(plan.cues):
            lines = wrap(cue.text, SUBTITLE_CHARS)[:3]
            top = (HEIGHT - len(lines) * line_height) // 2 if centered else frame_top + FRAME_HEIGHT + 90
            texts += _text_filters(plan, lines, size=SUBTITLE_SIZE, top=top,
                                   name=f"st{n}", enable=f"between(t,{cue.start:.2f},{cue.end:.2f})",
                                   color="0xfff4d6")
    if texts:
        graph.append(f"[{current}]{','.join(texts)}[v2]")
        current = "v2"

    return [
        *inputs, "-filter_complex", ";".join(graph), "-map", f"[{current}]", "-map", audio_label,
        "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-r", str(render.FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        "-y", str(output_path),
    ]


def plan_for(short, sources, workdir):
    from library.models import Asset, ProductionTemplate
    from library.preview import media_type

    video = short.video
    template = video.template
    kind = render.kind_of(sources)
    if kind == render.EMPTY:
        raise render.RenderError("Aucun fichier n'est gardé dans la vidéo.")
    if kind == render.MIXED:
        raise render.RenderError("La vidéo mêle des rushes et des audios : réglez d'abord ses fichiers.")
    start, end = max(0.0, short.start), short.end
    pieces = pieces_for(sources, start, end)
    if not pieces:
        raise render.RenderError("Cet extrait tombe hors des fichiers gardés dans la vidéo.")
    plan = ShortPlan(pieces=pieces, length=sum(p.length for p in pieces), kind=kind, title=short.title,
                     workdir=Path(workdir), target_lufs=template.target_lufs, true_peak_db=template.true_peak_db)
    if plan.length < 3:
        raise render.RenderError("Cet extrait dure moins de 3 secondes.")
    if kind == render.AUDIO:
        if video.master_audio:
            plan.master_audio, plan.master_start = video.master_audio.path, start
        # Le fond vertical (9:16) est fait pour les Shorts ; à défaut, le fond horizontal.
        background = template.background_vertical
        media = media_type(background)
        if media in ("video", "image"):
            plan.vertical_background = True
        else:
            background = template.background
            media = media_type(background)
        if media == "video":
            plan.background_path, plan.background_is_video = background.file.path, True
        elif media == "image":
            plan.background_path = background.file.path
        plan.waveform = template.visual_style == ProductionTemplate.VisualStyle.WAVEFORM
    if template.logo and template.logo.file:
        plan.logo_path = template.logo.file.path
    if render.has_filter("drawtext"):
        font = Asset.objects.filter(kind=Asset.Kind.FONT).exclude(file="").order_by("-is_default", "name").first()
        plan.font_path = render._font(font.file.path if font else None, plan.workdir)
        plan.cues = subtitle_cues(short.subtitle_text, video.transcript_segments or [], start, start + plan.length)
    else:
        plan.font_path = None
        plan.notes.append("titre et sous-titres omis : ffmpeg n'a pas le filtre drawtext sur ce serveur")
    return plan


def render_short(short, sources, output_path, *, workdir):
    """Rend le Short dans `output_path` (MP4 vertical 1080×1920). Renvoie (durée, remarques)."""
    plan = plan_for(short, sources, workdir)
    try:
        master.run_ffmpeg(command(plan, output_path), TIMEOUT)
    except master.MasterError as exc:
        raise render.RenderError(str(exc)) from exc
    return plan.length, tuple(plan.notes)
