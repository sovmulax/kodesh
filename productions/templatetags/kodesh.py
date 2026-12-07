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


@register.simple_tag
def asset(path):
    """L'adresse d'un fichier statique, qui change dès que le fichier change.

    En production, collectstatic donne déjà aux fichiers un nom qui dépend de leur contenu.
    En développement, le navigateur garderait l'ancienne version en cache (pas d'en-tête
    Cache-Control) : on ajoute la date de modification du fichier à l'adresse.
    """
    from django.conf import settings
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static

    url = static(path)
    if settings.DEBUG:
        found = finders.find(path)
        if found:
            import os

            url += f"?v={int(os.path.getmtime(found))}"
    return url
