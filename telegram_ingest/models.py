"""Réception des audios postés dans un canal Telegram.

Un bot, administrateur du canal, voit passer chaque publication. Les audios sont
téléchargés au fil de l'eau, puis réunis en un dépôt Kodesh quand le canal est resté
calme un moment (voir `telegram_ingest.ingest`).
"""
from django.conf import settings
from django.db import models

from library.models import ProductionTemplate
from productions.models import Batch, SourceFile


class TelegramSettings(models.Model):
    """Les réglages de la réception (une seule ligne, modifiable dans l'admin)."""

    is_enabled = models.BooleanField("activé", default=False)
    channel = models.CharField(
        "canal", max_length=100, blank=True,
        help_text="Identifiant du canal (−100…) ou son nom public (@moncanal). Le bot doit en être administrateur.",
    )
    template = models.ForeignKey(
        ProductionTemplate, verbose_name="modèle des dépôts", null=True, blank=True, on_delete=models.PROTECT,
        help_text="Modèle appliqué aux dépôts créés depuis Telegram (modifiable ensuite vidéo par vidéo).",
    )
    transcription_engine = models.CharField(
        "transcription", max_length=16, choices=Batch.TranscriptionEngine.choices,
        default=Batch.TranscriptionEngine.LOCAL,
    )
    deposit_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="déposé au nom de", null=True, blank=True,
        on_delete=models.PROTECT, related_name="+",
        help_text="Compte qui apparaît comme auteur des dépôts venus de Telegram.",
    )
    idle_minutes = models.PositiveIntegerField(
        "délai de fermeture (minutes)", default=30,
        help_text="Le dépôt est créé et analysé quand aucun audio n'est arrivé depuis ce délai.",
    )
    announce_in_channel = models.BooleanField(
        "annoncer dans le canal", default=False,
        help_text="Le bot poste un message quand un dépôt est créé (il doit pouvoir publier dans le canal).",
    )
    # Suivi du bot (lecture seule)
    last_update_id = models.BigIntegerField("dernière mise à jour lue", default=0)
    last_poll_at = models.DateTimeField("dernier contact avec Telegram", null=True, blank=True)
    last_error = models.TextField("dernière erreur", blank=True)

    class Meta:
        verbose_name = "réglages Telegram"
        verbose_name_plural = "réglages Telegram"

    def __str__(self):
        return "Réglages Telegram"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @property
    def missing(self):
        """Ce qui manque pour que la réception fonctionne (liste vide : tout est prêt)."""
        missing = []
        if not settings.TELEGRAM_BOT_TOKEN:
            missing.append("TELEGRAM_BOT_TOKEN n'est pas défini")
        if not self.channel:
            missing.append("aucun canal")
        if not self.template_id:
            missing.append("aucun modèle")
        if not self.deposit_user_id:
            missing.append("aucun compte de dépôt")
        return missing


def telegram_upload_to(instance, filename):
    return f"telegram/{instance.chat_id}/{instance.message_id}_{filename}"


class TelegramFile(models.Model):
    """Un audio posté dans le canal, de sa réception à son dépôt dans Kodesh."""

    class Status(models.TextChoices):
        PENDING = "pending", "À télécharger"
        DOWNLOADED = "downloaded", "Téléchargé, en attente du dépôt"
        DEPOSITED = "deposited", "Déposé"
        ERROR = "error", "Erreur"

    chat_id = models.BigIntegerField("canal")
    message_id = models.BigIntegerField("message")
    file_id = models.CharField("identifiant Telegram", max_length=255)
    file_unique_id = models.CharField("identifiant unique", max_length=64, unique=True)
    file_name = models.CharField("nom", max_length=255)
    mime_type = models.CharField("type", max_length=100, blank=True)
    size_bytes = models.BigIntegerField("taille (octets)", default=0)
    caption = models.TextField("légende", blank=True)
    author = models.CharField("signature", max_length=255, blank=True)
    posted_at = models.DateTimeField("posté le")

    status = models.CharField("statut", max_length=16, choices=Status.choices, default=Status.PENDING)
    file = models.FileField("fichier reçu", upload_to=telegram_upload_to, blank=True, max_length=255)
    attempts = models.PositiveSmallIntegerField("tentatives", default=0)
    error = models.TextField("erreur", blank=True)
    received_at = models.DateTimeField("reçu le", auto_now_add=True)
    batch = models.ForeignKey(
        Batch, verbose_name="dépôt", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    source = models.ForeignKey(
        SourceFile, verbose_name="fichier source", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "audio reçu de Telegram"
        verbose_name_plural = "audios reçus de Telegram"
        ordering = ["-posted_at"]

    def __str__(self):
        return self.file_name
