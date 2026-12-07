"""Icônes de l'admin Django aux couleurs de Kodesh.

Les icônes de l'admin (Font Awesome Free, licence CC-BY-4.0) gardent leurs formes
et leur disposition ; seules leurs couleurs sont remplacées par celles de la palette
(`static/css/tokens.css`). Les fichiers produits, dans `static/admin/img/`, passent
avant ceux de Django pour les finders de staticfiles.

Après une mise à jour de Django : `python manage.py recolor_admin_icons`.
"""
import re
from pathlib import Path

import django.contrib.admin
from django.conf import settings

DJANGO_ICONS_DIR = Path(django.contrib.admin.__file__).parent / "static" / "admin" / "img"
TOKENS_FILE = Path(settings.BASE_DIR) / "static" / "css" / "tokens.css"
OUTPUT_DIR = Path(settings.BASE_DIR) / "static" / "admin" / "img"

# Couleur d'origine → nom d'une couleur de tokens.css (sans « --k- ») ou valeur directe.
ICON_COLORS = {
    # Liens d'action : orange lisible sur les deux thèmes (--k-icon-accent) ; suppression : rouge.
    "icon-addlink.svg": {"#5fa225": "icon-accent"},
    "icon-changelink.svg": {"#b48c08": "icon-accent"},
    "icon-viewlink.svg": {"#2b70bf": "icon-accent"},
    "icon-hidelink.svg": {"#2b70bf": "icon-accent"},
    "icon-deletelink.svg": {"#dd4646": "danger"},
    "inline-delete.svg": {"#999999": "muted"},
    # États et messages
    "icon-yes.svg": {"#649c35": "ok"},
    "icon-no.svg": {"#c63d3d": "danger"},
    "icon-unknown.svg": {"#666666": "muted"},
    "icon-alert.svg": {"#b78b02": "warn"},
    "icon-info.svg": {"#3f8cc1": "icon-accent"},
    "icon-debug.svg": {"#808080": "muted"},
    # Outils (planches à deux états : normal, puis survol)
    "search.svg": {"#555555": "muted"},
    "icon-calendar.svg": {"#447e9b": "icon-accent", "#003366": "icon-accent"},
    "icon-clock.svg": {"#447e9b": "icon-accent", "#003366": "icon-accent"},
    "selector-icons.svg": {"#666666": "muted", "#447e9b": "icon-accent"},
    "sorting-icons.svg": {"#999999": "muted", "#447e9b": "icon-accent"},
    # Flèches du calendrier : posées sur l'en-tête bleu du calendrier.
    "calendar-icons.svg": {"#000000": "#ffffff", "#333333": "#ffffff"},
}

README = """# Icônes de l'admin aux couleurs de Kodesh

Fichiers générés par `python manage.py recolor_admin_icons` : ne pas les modifier à la main.

Ce sont les icônes de l'admin Django, issues de [Font Awesome Free](https://fontawesome.com)
et distribuées sous licence [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/).
Modification : seules les couleurs ont été remplacées par celles de la palette de Kodesh
(`static/css/tokens.css`) ; les formes sont inchangées.
"""


class IconThemeError(Exception):
    pass


def palette(tokens_file=TOKENS_FILE):
    """Couleurs de tokens.css ; pour une couleur à deux thèmes, light-dark(clair, sombre), la claire."""
    text = tokens_file.read_text(encoding="utf-8")
    pattern = r"--k-([a-z-]+):\s*(?:light-dark\(\s*)?(#[0-9a-fA-F]{3,6})\b"
    return {name: value.lower() for name, value in re.findall(pattern, text)}


def build_icons(source_dir=DJANGO_ICONS_DIR, tokens_file=TOKENS_FILE):
    """Renvoie {nom de fichier: contenu SVG recoloré}."""
    colors = palette(tokens_file)
    icons = {}
    for filename, mapping in ICON_COLORS.items():
        source = source_dir / filename
        if not source.exists():
            raise IconThemeError(f"{filename} n'existe plus dans cette version de Django.")
        svg = source.read_text(encoding="utf-8")
        for old, new in mapping.items():
            target = new if new.startswith("#") else colors.get(new)
            if target is None:
                raise IconThemeError(f"Couleur « --k-{new} » absente de tokens.css.")
            pattern = re.compile(re.escape(old), re.IGNORECASE)
            if not pattern.search(svg):
                raise IconThemeError(f"{filename} : la couleur {old} n'y figure plus (icône modifiée par Django ?).")
            svg = pattern.sub(target, svg)
        icons[filename] = svg
    return icons


def write_icons(output_dir=OUTPUT_DIR):
    output_dir.mkdir(parents=True, exist_ok=True)
    icons = build_icons()
    for filename, svg in icons.items():
        (output_dir / filename).write_text(svg, encoding="utf-8")
    (output_dir / "README.md").write_text(README, encoding="utf-8")
    return sorted(icons)
