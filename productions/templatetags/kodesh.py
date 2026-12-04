from django import template

register = template.Library()


@register.filter
def duration(seconds):
    """1234.5 → « 20:34 » ; 7384 → « 2:03:04 »."""
    if seconds in (None, ""):
        return "—"
    seconds = int(round(float(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


@register.filter
def percent(value):
    """0.853 → 85"""
    try:
        return round(float(value) * 100)
    except (TypeError, ValueError):
        return ""
