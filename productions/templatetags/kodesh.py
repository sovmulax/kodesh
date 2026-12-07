from django import template

register = template.Library()


@register.filter
def octets(value):
    """Taille d'un fichier : 4,6 Ko, 1,2 Go…"""
    from productions.storage import human_size

    return human_size(value)


@register.filter
def dollars(value):
    """Coût en crédits OpenRouter (dollars) : 1,02 $ ; sous un centime, 0,0034 $."""
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        return "—"
    if amount == 0:
        return "0 $"
    text = f"{amount:.2f}" if abs(amount) >= 0.01 else f"{amount:.4f}"
    return text.replace(".", ",") + " $"


@register.filter
def nombre(value):
    """1234567 → « 1 234 567 » (espace fine insécable entre les milliers)."""
    try:
        return f"{int(round(float(value or 0))):,}".replace(",", "\u202f")
    except (TypeError, ValueError):
        return "—"


@register.filter
def heures(seconds):
    """Durée en heures et minutes : 40877 → « 11 h 21 min » ; 300 → « 5 min »."""
    try:
        minutes = int(round(float(seconds or 0) / 60))
    except (TypeError, ValueError):
        return "—"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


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


# Couleurs principales proposées (bouton « Couleur principale » de la barre latérale).
# La première est celle d'origine ; on peut aussi en choisir une autre au sélecteur.
PRIMARY_COLORS = [
    ("#ff9a00", "Orange (d'origine)"),
    ("#2680eb", "Bleu"),
    ("#12a5b5", "Turquoise"),
    ("#2d9d78", "Vert"),
    ("#f2c00f", "Jaune"),
    ("#e34850", "Rouge"),
    ("#e34e9b", "Rose"),
    ("#9256d9", "Violet"),
]


@register.simple_tag
def primary_colors():
    return PRIMARY_COLORS
