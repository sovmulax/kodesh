from django import forms

from library.models import ProductionTemplate, Speaker

from .models import YOUTUBE_DESCRIPTION_MAX, Video

AUDIO_EXTENSIONS = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".opus", ".flac", ".amr", ".3gp"}


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": ",".join(sorted(AUDIO_EXTENSIONS))}))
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
    files = MultipleFileField(label="Fichiers audio des deux téléphones")

    def clean_files(self):
        files = self.cleaned_data["files"]
        rejected = [f.name for f in files if not any(f.name.lower().endswith(ext) for ext in AUDIO_EXTENSIONS)]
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
