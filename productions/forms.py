from django import forms
from django.conf import settings

from library.models import ProductionTemplate, Speaker

from .models import YOUTUBE_DESCRIPTION_MAX, Batch, Video

AUDIO_EXTENSIONS = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".opus", ".flac", ".amr", ".3gp"}
# Rushes vidéo (filmés en 1080p) : assemblés, habillés et rendus en MP4.
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts"}
ACCEPTED_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": ",".join(sorted(ACCEPTED_EXTENSIONS))}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_clean(item, initial) for item in data]
        return [single_clean(data, initial)]


class BatchUploadForm(forms.Form):
    template = forms.ModelChoiceField(
        label="Modèle", queryset=ProductionTemplate.objects.filter(is_active=True), empty_label=None
    )
    label = forms.CharField(label="Libellé (facultatif)", max_length=150, required=False)
    files = MultipleFileField(label="Fichiers")
    transcription_engine = forms.ChoiceField(
        label="Transcription", choices=Batch.TranscriptionEngine.choices, widget=forms.RadioSelect,
        initial=Batch.TranscriptionEngine.LOCAL, required=False,
    )

    ENGINE_HELP = {
        Batch.TranscriptionEngine.LOCAL: "Gratuit. Le serveur écoute tout lui-même : compter longtemps pour un culte "
                                         "entier (souvent plus d'une heure).",
        Batch.TranscriptionEngine.OPENROUTER: "Quelques minutes. Payant, coût suivi dans l'administration. "
                                              "L'audio, découpé en courts passages, est envoyé à un service de "
                                              "transcription qui ne le conserve pas.",
    }

    AUDIO, RUSHES = "audio", "rushes"
    MODES = {
        AUDIO: (AUDIO_EXTENSIONS, "Fichiers audio des deux téléphones",
                "M4A, MP3, WAV, AAC, OGG, FLAC… Tous les fichiers du culte, dans n'importe quel ordre."),
        RUSHES: (VIDEO_EXTENSIONS, "Rushes vidéo",
                 "MP4, MOV, MKV, WEBM… Un ou plusieurs fichiers filmés, qui seront mis bout à bout "
                 "(l'ordre se règle ensuite)."),
    }

    def __init__(self, *args, fast_transcription=False, mode=AUDIO, **kwargs):
        super().__init__(*args, **kwargs)
        self.mode = mode
        self.extensions, label, help_text = self.MODES[mode]
        files = self.fields["files"]
        files.label, files.help_text = label, help_text
        files.widget.attrs["accept"] = ",".join(sorted(self.extensions))
        if not (fast_transcription and settings.TRANSCRIPTION_ENABLED):
            del self.fields["transcription_engine"]

    @property
    def engine_choices(self):
        """Choix de transcription avec leur explication, pour le gabarit."""
        field = self["transcription_engine"] if "transcription_engine" in self.fields else None
        if field is None:
            return []
        return [(radio, self.ENGINE_HELP[radio.data["value"]]) for radio in field]

    @property
    def chosen_engine(self):
        return self.cleaned_data.get("transcription_engine") or Batch.TranscriptionEngine.LOCAL

    def clean_files(self):
        files = self.cleaned_data["files"]
        rejected = [f.name for f in files if not any(f.name.lower().endswith(ext) for ext in self.extensions)]
        if rejected:
            other, page = ("rushes vidéo", "rushes") if self.mode == self.AUDIO else ("fichiers audio", "audios")
            wrong_page = all(any(f.lower().endswith(ext) for ext in ACCEPTED_EXTENSIONS) for f in rejected)
            hint = f" Pour des {other}, utilisez « Déposer des {page} »." if wrong_page else ""
            raise forms.ValidationError(f"Formats non pris en charge ici : {', '.join(rejected)}.{hint}")
        return files


class VideoInfoForm(forms.ModelForm):
    class Meta:
        model = Video
        fields = [
            "speaker", "event_date", "theme", "bible_references", "subject", "title", "description", "tags",
        ]
        widgets = {
            "event_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "description": forms.Textarea(attrs={"rows": 8, "maxlength": YOUTUBE_DESCRIPTION_MAX}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["speaker"].queryset = Speaker.objects.filter(is_active=True)
        if not self.instance.is_editable:
            for field in self.fields.values():
                field.disabled = True


class VideoTrimForm(forms.ModelForm):
    """La coupe du début et de la fin, réglée à l'étape du rendu."""

    class Meta:
        model = Video
        fields = ["trim_start", "trim_end"]
        widgets = {
            "trim_start": forms.NumberInput(attrs={"step": "0.1", "min": "0"}),
            "trim_end": forms.NumberInput(attrs={"step": "0.1", "min": "0"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trim_start"].help_text = "Secondes à retirer au début de la piste (installation, silence…)."
        self.fields["trim_end"].help_text = "Moment où la vidéo s'arrête, en secondes. Vide : jusqu'au bout."
        if not self.instance.is_editable:
            for field in self.fields.values():
                field.disabled = True


class SendBackForm(forms.Form):
    comment = forms.CharField(label="Ce qu'il faut corriger", widget=forms.Textarea(attrs={"rows": 3}))


class PublishForm(forms.Form):
    youtube_url = forms.URLField(label="Lien YouTube (facultatif)", required=False)
