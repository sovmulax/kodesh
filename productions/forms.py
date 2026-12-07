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
    files = MultipleFileField(
        label="Fichiers audio des deux téléphones, ou rushes vidéo",
        help_text="Audio : M4A, MP3, WAV… Rushes : MP4, MOV, MKV… (un ou plusieurs fichiers à mettre bout à bout).",
    )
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

    def __init__(self, *args, fast_transcription=False, **kwargs):
        super().__init__(*args, **kwargs)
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
        rejected = [f.name for f in files if not any(f.name.lower().endswith(ext) for ext in ACCEPTED_EXTENSIONS)]
        if rejected:
            raise forms.ValidationError(f"Formats non pris en charge : {', '.join(rejected)}")
        return files


class VideoInfoForm(forms.ModelForm):
    class Meta:
        model = Video
        fields = [
            "speaker", "event_date", "theme", "bible_references", "subject", "title", "description", "tags",
            "trim_start", "trim_end",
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


class SendBackForm(forms.Form):
    comment = forms.CharField(label="Ce qu'il faut corriger", widget=forms.Textarea(attrs={"rows": 3}))


class PublishForm(forms.Form):
    youtube_url = forms.URLField(label="Lien YouTube (facultatif)", required=False)
