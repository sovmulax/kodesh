"""Gabarits de titres : « {titre} | {orateur} | Culte du {date} »."""
import datetime
import string

from django.utils.formats import date_format

SEPARATOR = "|"
YOUTUBE_TITLE_MAX = 100


class _Blank(dict):
    def __missing__(self, key):
        return ""


def render_title(pattern, *, titre="", orateur="", date=None):
    """Remplit le gabarit. Une partie dont les variables sont vides disparaît avec
    son séparateur « | », et le résultat respecte la limite de 100 caractères de YouTube."""
    if isinstance(date, (datetime.date, datetime.datetime)):
        date = date_format(date, "j F Y")
    values = _Blank(titre=(titre or "").strip(), orateur=(orateur or "").strip(), date=date or "")

    parts = []
    for raw_part in pattern.split(SEPARATOR):
        fields = [name for _, name, _, _ in string.Formatter().parse(raw_part) if name]
        if fields and not any(values[name] for name in fields):
            continue
        rendered = raw_part.format_map(values).strip()
        if rendered:
            parts.append(rendered)
    title = f" {SEPARATOR} ".join(parts)
    return truncate(title, YOUTUBE_TITLE_MAX)


def truncate(text, limit):
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rstrip()
    if " " in cut:
        cut = cut[: cut.rfind(" ")].rstrip(" |-–,")
    return cut + "…"
