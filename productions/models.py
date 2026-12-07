"""Le travail de production : dépôts, fichiers sources, vidéos et leur cycle de vie."""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from library.models import ProductionTemplate, Speaker

YOUTUBE_TITLE_MAX = 100
YOUTUBE_DESCRIPTION_MAX = 5000
YOUTUBE_TAGS_MAX = 500
SHORT_MAX_SECONDS = 180


def source_upload_to(instance, filename):
    # Un dossier par lot ; le nom d'origine est gardé dans `original_name`.
    return f"sources/{instance.batch_id}/{uuid.uuid4().hex}_{filename}"


class Batch(models.Model):
    """Un dépôt : les fichiers d'un ou plusieurs cultes, envoyés ensemble."""

    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Déposé"
        ANALYZING = "analyzing", "En analyse"
        TRANSCRIBING = "transcribing", "Transcription"
        ANALYZED = "analyzed", "Analysé"
        ERROR = "error", "Erreur"

    class TranscriptionEngine(models.TextChoices):
        LOCAL = "local", "Sur le serveur"
        OPENROUTER = "openrouter", "Rapide, avec OpenRouter"
        MANUAL = "manual", "Manuelle (sans transcription)"

    BUSY_STATUSES = {Status.UPLOADED, Status.ANALYZING, Status.TRANSCRIBING}

    label = models.CharField("libellé", max_length=150, blank=True)
    template = models.ForeignKey(ProductionTemplate, verbose_name="modèle", on_delete=models.PROTECT)
    status = models.CharField("statut", max_length=16, choices=Status.choices, default=Status.UPLOADED)
    transcription_engine = models.CharField(
        "transcription", max_length=16, choices=TranscriptionEngine.choices, default=TranscriptionEngine.LOCAL
    )
    error_message = models.TextField("erreur", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="déposé par", on_delete=models.PROTECT, related_name="batches"
    )
    created_at = models.DateTimeField("déposé le", auto_now_add=True)

    class Meta:
        verbose_name = "dépôt"
        verbose_name_plural = "dépôts"
        ordering = ["-created_at"]

    @property
    def is_manual(self):
        """Dépôt en mode manuel : ni transcription ni IA d'écoute, l'équipe remplit la fiche elle-même."""
        return self.transcription_engine == self.TranscriptionEngine.MANUAL

    @property
    def engine_phrase(self):
        """Le moteur de transcription, à placer dans une phrase : « rapide, avec OpenRouter »."""
        label = self.get_transcription_engine_display()
        return label[:1].lower() + label[1:]

    def __str__(self):
        return self.label or f"Dépôt du {self.created_at:%d/%m/%Y %H:%M}"


class BatchLogEntry(models.Model):
    """Une ligne du journal d'un dépôt : ce que Kodesh fait, affiché en direct pendant l'analyse."""

    class Level(models.TextChoices):
        INFO = "info", "Information"
        SUCCESS = "success", "Réussite"
        WARNING = "warning", "Attention"
        ERROR = "error", "Erreur"

    batch = models.ForeignKey(Batch, verbose_name="dépôt", on_delete=models.CASCADE, related_name="log_entries")
    level = models.CharField("niveau", max_length=16, choices=Level.choices, default=Level.INFO)
    message = models.TextField("message")
    # Une ligne avec une clé est mise à jour sur place (progression d'une étape).
    key = models.CharField("clé", max_length=64, blank=True)
    progress = models.FloatField("avancement (0 à 1)", null=True, blank=True)
    weight = models.FloatField("poids dans l'avancement", default=0)
    created_at = models.DateTimeField("le", auto_now_add=True)
    updated_at = models.DateTimeField("mis à jour le", auto_now=True)

    class Meta:
        verbose_name = "ligne du journal"
        verbose_name_plural = "journal des dépôts"
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "key"], condition=~models.Q(key=""), name="journal_cle_unique_par_depot"
            )
        ]

    def __str__(self):
        return self.message


class SourceFile(models.Model):
    """Un fichier déposé (audio, ou rush vidéo), avec ce que l'analyse en a appris."""

    class Device(models.TextChoices):
        UNKNOWN = "unknown", "Inconnu"
        ROOM = "room", "Téléphone de salle"
        PULPIT = "pulpit", "Téléphone pupitre"

    batch = models.ForeignKey(Batch, verbose_name="dépôt", on_delete=models.CASCADE, related_name="sources")
    # Un dépôt peut contenir plusieurs cultes : chaque fichier est rattaché à sa vidéo
    # (regroupement automatique après l'écoute, corrigeable par l'équipe). Vide : non classé.
    video = models.ForeignKey(
        "Video", verbose_name="vidéo", null=True, blank=True, on_delete=models.SET_NULL, related_name="sources"
    )
    file = models.FileField("fichier", upload_to=source_upload_to, max_length=255)
    original_name = models.CharField("nom d'origine", max_length=255)
    size_bytes = models.BigIntegerField("taille (octets)", default=0)
    sha256 = models.CharField("empreinte SHA-256", max_length=64, blank=True, db_index=True)

    # Lu par ffprobe
    duration_seconds = models.FloatField("durée (s)", null=True, blank=True)
    codec = models.CharField("codec", max_length=32, blank=True)
    sample_rate = models.PositiveIntegerField("fréquence d'échantillonnage", null=True, blank=True)
    channels = models.PositiveSmallIntegerField("canaux", null=True, blank=True)
    bit_rate = models.PositiveIntegerField("débit (bit/s)", null=True, blank=True)
    tag_creation_time = models.DateTimeField("date d'enregistrement (métadonnées)", null=True, blank=True)

    # Lu dans le nom du fichier (voir processing.filename_hints)
    name_pattern = models.CharField("style de nom", max_length=32, blank=True)
    name_recorded_at = models.DateTimeField("début d'après le nom", null=True, blank=True)
    name_received_on = models.DateField("reçu le (WhatsApp)", null=True, blank=True)
    name_sequence = models.PositiveIntegerField("numéro dans le nom", null=True, blank=True)

    # Piste image : le fichier est un rush vidéo (sinon un audio)
    has_video = models.BooleanField("rush vidéo", default=False)
    width = models.PositiveIntegerField("largeur (px)", null=True, blank=True)
    height = models.PositiveIntegerField("hauteur (px)", null=True, blank=True)

    # Ordre dans la vidéo, choisi par l'équipe en glissant les fichiers (vide : ordre chronologique)
    position = models.PositiveIntegerField("ordre dans la vidéo", null=True, blank=True)
    # Vide : automatique (un fichier daté d'avant le culte est écarté) ; sinon choix de l'équipe.
    included = models.BooleanField("dans la vidéo", null=True, blank=True)
    # Forme d'onde : pics d'amplitude (0 à 1) à intervalles réguliers, pour l'écran d'ordre.
    waveform = models.JSONField("forme d'onde", default=list, blank=True)
    device = models.CharField("appareil", max_length=16, choices=Device.choices, default=Device.UNKNOWN)
    timeline_offset = models.FloatField("position sur la frise (s)", null=True, blank=True)
    filmstrip = models.FileField("vignettes (rush)", upload_to="filmstrips/", blank=True, max_length=255)
    filmstrip_frames = models.PositiveSmallIntegerField("nombre de vignettes", default=0)
    duplicate_of = models.ForeignKey(
        "self", verbose_name="doublon de", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    analyzed_at = models.DateTimeField("analysé le", null=True, blank=True)

    # Écoute : transcription du fichier et indices de thème qu'on en tire (ai.themes)
    transcript = models.TextField("transcription", blank=True)
    transcript_segments = models.JSONField("segments de transcription", default=list, blank=True)
    transcribed_at = models.DateTimeField("transcrit le", null=True, blank=True)
    transcription_error = models.TextField("erreur de transcription", blank=True)
    theme_hints = models.JSONField("indices de thème", default=dict, blank=True)

    created_at = models.DateTimeField("déposé le", auto_now_add=True)

    class Meta:
        verbose_name = "fichier source"
        verbose_name_plural = "fichiers sources"
        ordering = ["batch", "created_at"]

    def __str__(self):
        return self.original_name

    @property
    def hints(self):
        from ai.themes import ThemeHints

        return ThemeHints.from_dict(self.theme_hints)

    @property
    def speech_share(self):
        """Part du fichier où l'on parle (le reste : musique, silence), entre 0 et 1."""
        speech = (self.theme_hints or {}).get("parole_s")
        if speech is None or not self.duration_seconds:
            return None
        return min(1.0, speech / self.duration_seconds)


class Video(models.Model):
    """Une vidéo à produire. Son statut suit le circuit décrit dans `productions.workflow`."""

    class Status(models.TextChoices):
        ANALYZING = "analyzing", "En analyse"
        TO_VALIDATE = "to_validate", "À valider"
        RENDERING = "rendering", "En rendu"
        TO_APPROVE = "to_approve", "À approuver"
        SENT_BACK = "sent_back", "Renvoyée"
        APPROVED = "approved", "Approuvée"
        PUBLISHED = "published", "Publiée"
        ERROR = "error", "Erreur"

    EDITABLE_STATUSES = {Status.TO_VALIDATE, Status.SENT_BACK, Status.TO_APPROVE}

    batch = models.ForeignKey(Batch, verbose_name="dépôt", on_delete=models.CASCADE, related_name="videos")
    template = models.ForeignKey(ProductionTemplate, verbose_name="modèle", on_delete=models.PROTECT)
    status = models.CharField("statut", max_length=16, choices=Status.choices, default=Status.ANALYZING)
    error_message = models.TextField("erreur", blank=True)

    # Contexte saisi par l'équipe
    speaker = models.ForeignKey(
        Speaker, verbose_name="orateur", null=True, blank=True, on_delete=models.SET_NULL, related_name="videos"
    )
    event_date = models.DateField("date du culte", null=True, blank=True)
    subject = models.CharField(
        "titre court / sujet", max_length=150, blank=True, help_text="Remplit {titre} dans le gabarit du modèle."
    )
    theme = models.CharField(
        "thème du message", max_length=150, blank=True,
        help_text="Retrouvé dans la transcription (annonce de l'orateur, puis IA). À corriger si besoin.",
    )
    bible_references = models.CharField(
        "références bibliques", max_length=255, blank=True, help_text="Séparées par des virgules."
    )

    # Métadonnées YouTube
    title = models.CharField("titre", max_length=YOUTUBE_TITLE_MAX, blank=True)
    description = models.TextField("description", max_length=YOUTUBE_DESCRIPTION_MAX, blank=True)
    tags = models.CharField("tags", max_length=YOUTUBE_TAGS_MAX, blank=True, help_text="Séparés par des virgules.")

    # Coupe du début et de la fin (secondes sur la piste maîtresse)
    trim_start = models.FloatField("coupe au début (s)", default=0)
    trim_end = models.FloatField("coupe à la fin (s)", null=True, blank=True)
    cuts = models.JSONField(
        "passages retirés", default=list, blank=True,
        help_text="Liste de {start, end} en secondes sur la piste, faite dans l'écran de montage.",
    )

    # Produits par le pipeline
    master_audio = models.FileField("piste maîtresse", upload_to="masters/", blank=True, max_length=255)
    output = models.FileField("vidéo rendue", upload_to="renders/", blank=True, max_length=255)
    # Avancement du rendu en cours, écrit par la tâche et lu par la page de suivi
    render_progress = models.FloatField("avancement du rendu", null=True, blank=True)
    render_step = models.CharField("étape du rendu", max_length=200, blank=True)
    render_started_at = models.DateTimeField("rendu lancé le", null=True, blank=True)
    render_updated_at = models.DateTimeField("rendu mis à jour le", null=True, blank=True)
    transcript = models.TextField("transcription", blank=True)
    transcript_segments = models.JSONField(
        "segments de transcription", default=list, blank=True,
        help_text="Liste de {start, end, text, words} produite par la transcription.",
    )
    theme_hints = models.JSONField("indices de thème", default=dict, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="créée par", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="approuvée par", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    approved_at = models.DateTimeField("approuvée le", null=True, blank=True)
    youtube_url = models.URLField("lien YouTube", blank=True)
    created_at = models.DateTimeField("créée le", auto_now_add=True)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        verbose_name = "vidéo"
        verbose_name_plural = "vidéos"
        ordering = ["-created_at"]
        permissions = [("approve_video", "Peut approuver ou renvoyer une vidéo")]

    def __str__(self):
        return self.title or self.subject or self.theme or f"Vidéo n° {self.pk}"

    @property
    def render_progress_percent(self):
        return int((self.render_progress or 0) * 100)

    @property
    def is_editable(self):
        return self.status in self.EDITABLE_STATUSES

    @property
    def can_change_template(self):
        """Le modèle se change tant que la vidéo attend un (nouveau) rendu."""
        return self.status in (self.Status.TO_VALIDATE, self.Status.SENT_BACK)

    @property
    def is_manual(self):
        """Vidéo d'un dépôt en mode manuel : la fiche (et la transcription, si on veut) est saisie à la main."""
        return self.batch.is_manual

    def pending_gaps(self):
        return self.gaps.filter(decision=Gap.Decision.PENDING)

    def tag_list(self):
        return [tag.strip() for tag in self.tags.split(",") if tag.strip()]

    @property
    def hints(self):
        from ai.themes import ThemeHints

        return ThemeHints.from_dict(self.theme_hints)

    def clean(self):
        if self.trim_end is not None and self.trim_end <= self.trim_start:
            raise ValidationError({"trim_end": "La coupe de fin doit être après la coupe de début."})


class Passage(models.Model):
    """Un morceau de la piste maîtresse : quelle source, parole ou musique."""

    class Kind(models.TextChoices):
        SPEECH = "speech", "Parole"
        MUSIC = "music", "Musique"
        OTHER = "other", "Autre"

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name="passages")
    start = models.FloatField("début (s)")
    end = models.FloatField("fin (s)")
    source = models.ForeignKey(SourceFile, verbose_name="source retenue", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField("contenu", max_length=16, choices=Kind.choices, default=Kind.OTHER)

    class Meta:
        verbose_name = "passage"
        verbose_name_plural = "passages"
        ordering = ["video", "start"]


class Gap(models.Model):
    """Un trou dans l'enregistrement principal. L'équipe décide de le combler ou non."""

    class Decision(models.TextChoices):
        PENDING = "pending", "À décider"
        FILL = "fill", "Combler"
        CUT = "cut", "Laisser couper"

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name="gaps")
    start = models.FloatField("début (s)")
    end = models.FloatField("fin (s)")
    covered_by = models.ForeignKey(
        SourceFile, verbose_name="couvert par", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    content_hint = models.CharField(
        "contenu du passage manquant", max_length=16, choices=Passage.Kind.choices, default=Passage.Kind.OTHER
    )
    decision = models.CharField("décision", max_length=16, choices=Decision.choices, default=Decision.PENDING)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="décidé par", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    decided_at = models.DateTimeField("décidé le", null=True, blank=True)

    class Meta:
        verbose_name = "trou"
        verbose_name_plural = "trous"
        ordering = ["video", "start"]

    @property
    def duration(self):
        return self.end - self.start


class Short(models.Model):
    """Un extrait vertical proposé par l'IA, validé par l'équipe."""

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposé"
        ACCEPTED = "accepted", "Retenu"
        REJECTED = "rejected", "Écarté"
        RENDERING = "rendering", "Rendu en cours"
        RENDERED = "rendered", "Rendu"

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name="shorts")
    start = models.FloatField("début (s)")
    end = models.FloatField("fin (s)")
    reason = models.TextField("pourquoi cet extrait", blank=True)
    title = models.CharField("titre", max_length=YOUTUBE_TITLE_MAX, blank=True)
    description = models.TextField("description", blank=True)
    subtitle_text = models.TextField("texte des sous-titres", blank=True, help_text="Corrigeable avant le rendu.")
    status = models.CharField("statut", max_length=16, choices=Status.choices, default=Status.PROPOSED)
    output = models.FileField("Short rendu", upload_to="shorts/", blank=True, max_length=255)
    error_message = models.TextField("erreur du dernier rendu", blank=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)

    class Meta:
        verbose_name = "Short"
        verbose_name_plural = "Shorts"
        ordering = ["video", "start"]

    @property
    def duration(self):
        return self.end - self.start

    def clean(self):
        if self.end <= self.start:
            raise ValidationError("La fin doit être après le début.")
        if self.duration > SHORT_MAX_SECONDS:
            raise ValidationError("YouTube limite les Shorts à 3 minutes.")


class VideoEvent(models.Model):
    """Historique : qui a fait quoi sur une vidéo."""

    class Action(models.TextChoices):
        CREATED = "created", "Création"
        EDITED = "edited", "Modification des informations"
        GAP_DECIDED = "gap_decided", "Décision sur un trou"
        TRANSCRIBED = "transcribed", "Transcription et thème"
        TRANSCRIPTION_FAILED = "transcription_failed", "Échec de la transcription"
        AI_GENERATED = "ai_generated", "Proposition de l'IA"
        AI_FAILED = "ai_failed", "Échec de l'IA"
        RENDER_STARTED = "render_started", "Rendu lancé"
        RENDER_FINISHED = "render_finished", "Rendu terminé"
        RENDER_FAILED = "render_failed", "Échec du rendu"
        SUBMITTED = "submitted", "Envoyée en approbation"
        APPROVED = "approved", "Approuvée"
        SENT_BACK = "sent_back", "Renvoyée"
        PUBLISHED = "published", "Marquée publiée"
        ORDERED = "ordered", "Ordre des fichiers"
        MASTER_BUILT = "master_built", "Piste maîtresse construite"
        MASTER_FAILED = "master_failed", "Échec de la piste maîtresse"
        FILES_FREED = "files_freed", "Fichiers supprimés du serveur"

    class Task(models.TextChoices):
        """Tâche automatique concernée, pour pouvoir relancer celles qui ont échoué."""

        TRANSCRIPTION = "transcription", "Transcription"
        METADATA = "metadata", "Thème, titre, description et tags"
        SHORTS = "shorts", "Extraits pour les Shorts"
        MASTER = "master", "Piste maîtresse"
        RENDER = "render", "Rendu de la vidéo"

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name="events")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField("action", max_length=32, choices=Action.choices)
    task = models.CharField("tâche", max_length=16, choices=Task.choices, blank=True)
    comment = models.TextField("commentaire", blank=True)
    created_at = models.DateTimeField("le", auto_now_add=True)

    class Meta:
        verbose_name = "événement"
        verbose_name_plural = "historique"
        ordering = ["-created_at", "-pk"]


class StorageCleanup(models.Model):
    """Une libération d'espace disque : quels fichiers, combien, par qui (voir productions.storage)."""

    class Kind(models.TextChoices):
        WORKING = "working", "Fichiers de travail des vidéos publiées"
        OLD_RENDERS = "old_renders", "Vidéos rendues anciennes"
        ORPHANS = "orphans", "Fichiers orphelins et temporaires"
        VIDEO = "video", "Fichiers d'une vidéo"

    kind = models.CharField("nettoyage", max_length=16, choices=Kind.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="par", null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="+")
    files = models.PositiveIntegerField("fichiers supprimés", default=0)
    bytes = models.BigIntegerField("octets libérés", default=0)
    detail = models.CharField("détail", max_length=255, blank=True)
    created_at = models.DateTimeField("le", auto_now_add=True)

    class Meta:
        verbose_name = "libération d'espace"
        verbose_name_plural = "libérations d'espace"
        ordering = ["-created_at", "-pk"]
        permissions = [("manage_storage", "Peut voir l'espace disque et supprimer des fichiers du serveur")]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.created_at:%d/%m/%Y})"
