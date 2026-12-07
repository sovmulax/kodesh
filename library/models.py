"""Bibliothèque de l'organisation : assets, intervenants et modèles de production."""
from django.core.exceptions import ValidationError
from django.db import models

from .patterns import render_title


class Asset(models.Model):
    class Kind(models.TextChoices):
        LOGO = "logo", "Logo"
        BACKGROUND = "background", "Fond horizontal"
        BACKGROUND_VERTICAL = "background_vertical", "Fond vertical (Shorts)"
        INTRO = "intro", "Intro vidéo"
        OUTRO = "outro", "Outro vidéo"
        JINGLE = "jingle", "Jingle"
        MUSIC = "music", "Musique de fond"
        FONT = "font", "Police"
        TEXT = "text", "Bloc de texte"

    FILE_KINDS = set(Kind.values) - {Kind.TEXT}

    name = models.CharField("nom", max_length=120)
    kind = models.CharField("type", max_length=32, choices=Kind.choices)
    file = models.FileField("fichier", upload_to="assets/%Y/", blank=True)
    content = models.TextField(
        "texte",
        blank=True,
        help_text="Pour les blocs de texte, par exemple le pied de description (liens, réseaux, dons).",
    )
    tags = models.CharField("étiquettes", max_length=200, blank=True)
    is_default = models.BooleanField(
        "par défaut", default=False, help_text="Proposé en premier pour ce type d'asset."
    )
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)

    class Meta:
        verbose_name = "asset"
        verbose_name_plural = "assets"
        ordering = ["kind", "name"]

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"

    def clean(self):
        if self.kind == self.Kind.TEXT and not self.content.strip():
            raise ValidationError({"content": "Un bloc de texte doit contenir du texte."})
        if self.kind in self.FILE_KINDS and not self.file:
            raise ValidationError({"file": "Ce type d'asset demande un fichier."})


class Speaker(models.Model):
    """Orateur ou intervenant (utilisé dans les titres, bandeaux et miniatures)."""

    name = models.CharField("nom", max_length=120)
    role = models.CharField("fonction", max_length=120, blank=True)
    # FileField plutôt qu'ImageField : évite de dépendre de Pillow pour l'instant.
    photo = models.FileField("photo", upload_to="speakers/", blank=True)
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "intervenant"
        verbose_name_plural = "intervenants"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.role})" if self.role else self.name


class ProductionTemplate(models.Model):
    """Un « modèle » : assets et règles appliqués à toutes les vidéos qui l'utilisent."""

    class AudioProfile(models.TextChoices):
        FULL_SERVICE = "full_service", "Culte complet (parole et musique)"
        SERMON = "sermon", "Prédication / enseignement"
        MUSIC = "music", "Louange / musique"
        PODCAST = "podcast", "Podcast / émission"

    class VisualStyle(models.TextChoices):
        STILL_IMAGE = "still_image", "Image fixe"
        WAVEFORM = "waveform", "Forme d'onde animée"

    class GapPolicy(models.TextChoices):
        ALWAYS_ASK = "always_ask", "Toujours demander"

    class LogoPosition(models.TextChoices):
        TOP_LEFT = "top_left", "En haut à gauche"
        TOP_RIGHT = "top_right", "En haut à droite"
        BOTTOM_LEFT = "bottom_left", "En bas à gauche"
        BOTTOM_RIGHT = "bottom_right", "En bas à droite"

    class Visibility(models.TextChoices):
        PUBLIC = "public", "Publique"
        UNLISTED = "unlisted", "Non répertoriée"
        PRIVATE = "private", "Privée"

    name = models.CharField("nom", max_length=120, unique=True)
    is_active = models.BooleanField("actif", default=True)

    # Audio
    audio_profile = models.CharField(
        "profil audio", max_length=32, choices=AudioProfile.choices, default=AudioProfile.FULL_SERVICE
    )
    target_lufs = models.FloatField("volume cible (LUFS)", default=-14.0)
    true_peak_db = models.FloatField("crête maximale (dBTP)", default=-1.0)
    gap_policy = models.CharField(
        "trous", max_length=32, choices=GapPolicy.choices, default=GapPolicy.ALWAYS_ASK
    )

    # Visuel
    visual_style = models.CharField(
        "style visuel", max_length=32, choices=VisualStyle.choices, default=VisualStyle.STILL_IMAGE
    )
    background = models.ForeignKey(
        Asset, verbose_name="fond", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.BACKGROUND},
    )
    background_vertical = models.ForeignKey(
        Asset, verbose_name="fond vertical (Shorts)", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.BACKGROUND_VERTICAL},
    )
    logo = models.ForeignKey(
        Asset, verbose_name="logo", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.LOGO},
    )
    logo_position = models.CharField(
        "position du logo", max_length=16, choices=LogoPosition.choices, default=LogoPosition.TOP_RIGHT
    )
    intro = models.ForeignKey(
        Asset, verbose_name="intro", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.INTRO},
    )
    outro = models.ForeignKey(
        Asset, verbose_name="outro", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.OUTRO},
    )
    intro_audio = models.ForeignKey(
        Asset, verbose_name="audio de l'intro", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind__in": [Asset.Kind.JINGLE, Asset.Kind.MUSIC]},
        help_text="Jingle ou musique joué pendant l'intro, à la place de son propre son. "
                  "Coupé à la durée de l'intro, avec un fondu à la fin.",
    )
    outro_audio = models.ForeignKey(
        Asset, verbose_name="audio de l'outro", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind__in": [Asset.Kind.JINGLE, Asset.Kind.MUSIC]},
        help_text="Jingle ou musique joué pendant l'outro, à la place de son propre son. "
                  "Coupé à la durée de l'outro, avec un fondu à la fin.",
    )

    # Textes
    title_pattern = models.CharField(
        "gabarit du titre",
        max_length=200,
        default="{titre} | {orateur} | Culte du {date}",
        help_text="Variables : {titre}, {orateur}, {date}. Une variable vide est retirée avec son séparateur « | ».",
    )
    description_footer = models.ForeignKey(
        Asset, verbose_name="pied de description", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", limit_choices_to={"kind": Asset.Kind.TEXT},
    )
    fixed_tags = models.CharField(
        "tags fixes", max_length=300, blank=True, help_text="Séparés par des virgules ; ajoutés à ceux de l'IA."
    )

    # Shorts
    shorts_count_min = models.PositiveSmallIntegerField("Shorts proposés (min)", default=3)
    shorts_count_max = models.PositiveSmallIntegerField("Shorts proposés (max)", default=5)
    shorts_duration_min = models.PositiveSmallIntegerField("durée d'un Short (min, s)", default=30)
    shorts_duration_max = models.PositiveSmallIntegerField("durée d'un Short (max, s)", default=60)

    # Aide-mémoire pour YouTube Studio (la publication reste manuelle)
    youtube_playlist = models.CharField("playlist YouTube", max_length=150, blank=True)
    youtube_visibility = models.CharField(
        "visibilité YouTube", max_length=16, choices=Visibility.choices, default=Visibility.PUBLIC
    )

    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)

    class Meta:
        verbose_name = "modèle"
        verbose_name_plural = "modèles"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        errors = {}
        if self.shorts_count_min > self.shorts_count_max:
            errors["shorts_count_min"] = "Le minimum dépasse le maximum."
        if self.shorts_duration_min > self.shorts_duration_max:
            errors["shorts_duration_min"] = "Le minimum dépasse le maximum."
        if self.shorts_duration_max > 180:
            errors["shorts_duration_max"] = "YouTube limite les Shorts à 3 minutes (180 s)."
        if self.intro_audio_id and not self.intro_id:
            errors["intro_audio"] = "Choisissez d'abord la vidéo d'intro que cet audio accompagne."
        if self.outro_audio_id and not self.outro_id:
            errors["outro_audio"] = "Choisissez d'abord la vidéo d'outro que cet audio accompagne."
        if errors:
            raise ValidationError(errors)

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("library:template_preview", args=[self.pk])

    def render_title(self, *, titre="", orateur="", date=None):
        return render_title(self.title_pattern, titre=titre, orateur=orateur, date=date)

    def fixed_tag_list(self):
        return [tag.strip() for tag in self.fixed_tags.split(",") if tag.strip()]
