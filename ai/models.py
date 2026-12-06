"""Réglages de l'IA de rédaction (modifiables dans l'admin) et suivi de sa consommation."""
from django.conf import settings
from django.db import models


class AITask(models.Model):
    """Une tâche confiée à l'IA : quel modèle OpenRouter, quelles consignes."""

    class Key(models.TextChoices):
        METADATA = "metadata", "Thème, titre, description et tags"
        SHORTS = "shorts", "Extraits pour les Shorts"
        TRANSCRIPTION = "transcription", "Transcription rapide des audios"
        GROUPING = "grouping", "Regroupement des audios en vidéos"

    key = models.CharField("tâche", max_length=32, choices=Key.choices, unique=True)
    is_enabled = models.BooleanField("activée", default=True)
    model = models.CharField(
        "modèle OpenRouter",
        max_length=120,
        blank=True,
        help_text="Identifiant OpenRouter, par exemple « fournisseur/modèle ». Vide : modèle par défaut du serveur.",
    )
    fallback_models = models.TextField(
        "modèles de secours", blank=True, help_text="Un identifiant par ligne, essayés dans l'ordre si le premier échoue."
    )
    system_prompt = models.TextField(
        "consignes (prompt système)", blank=True,
        help_text="Inutile pour la transcription : le modèle ne reçoit que l'audio.",
    )
    temperature = models.FloatField("température", default=0.4)
    max_output_tokens = models.PositiveIntegerField("longueur maximale de la réponse (tokens)", default=2000)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        verbose_name = "tâche d'IA"
        verbose_name_plural = "tâches d'IA"
        ordering = ["key"]

    def __str__(self):
        return self.get_key_display()

    @property
    def effective_model(self):
        if self.model.strip():
            return self.model.strip()
        if self.key == self.Key.TRANSCRIPTION:
            return settings.OPENROUTER_TRANSCRIPTION_MODEL
        return settings.OPENROUTER_DEFAULT_MODEL

    def fallback_model_list(self):
        return [line.strip() for line in self.fallback_models.splitlines() if line.strip()]


class AIUsage(models.Model):
    """Une requête à OpenRouter : modèle réellement utilisé, tokens et coût, pour suivre le budget."""

    video = models.ForeignKey(
        "productions.Video", verbose_name="vidéo", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="ai_usages",
    )
    task_key = models.CharField("tâche", max_length=32, choices=AITask.Key.choices)
    model = models.CharField("modèle utilisé", max_length=120)
    prompt_tokens = models.PositiveIntegerField("tokens envoyés", default=0)
    completion_tokens = models.PositiveIntegerField("tokens reçus", default=0)
    audio_seconds = models.FloatField("audio envoyé (s)", null=True, blank=True)
    cost = models.DecimalField("coût (crédits OpenRouter)", max_digits=12, decimal_places=6, null=True, blank=True)
    created_at = models.DateTimeField("le", auto_now_add=True)

    class Meta:
        verbose_name = "consommation d'IA"
        verbose_name_plural = "consommation d'IA"
        ordering = ["-created_at"]
