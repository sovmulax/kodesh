from django import forms
from django.contrib.auth.forms import UserCreationForm, UsernameField
from django.core.exceptions import ValidationError

from . import roles
from .models import User


def role_field():
    return forms.ChoiceField(label="Rôle", choices=roles.ROLE_CHOICES, widget=forms.RadioSelect)


class UserCreateForm(UserCreationForm):
    """Création d'un compte par un administrateur, avec un mot de passe provisoire."""

    role = role_field()

    field_order = ["first_name", "last_name", "username", "email", "role", "password1", "password2"]

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username", "email")
        field_classes = {"username": UsernameField}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].initial = roles.MEMBER
        self.fields["username"].widget.attrs.pop("autofocus", None)
        self.fields["first_name"].widget.attrs["autofocus"] = True
        self.fields["password1"].label = "Mot de passe provisoire"

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            roles.set_role(user, self.cleaned_data["role"])
        return user


class UserUpdateForm(forms.ModelForm):
    """Identité, rôle et activation d'un compte, modifiés par un administrateur."""

    role = role_field()

    field_order = ["first_name", "last_name", "username", "email", "role", "is_active"]

    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "email", "is_active")
        field_classes = {"username": UsernameField}
        labels = {"is_active": "Compte actif"}
        help_texts = {
            "is_active": "Un compte désactivé ne peut plus se connecter ; son historique (dépôts, "
            "validations, approbations) est conservé.",
        }

    def __init__(self, *args, editor, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance
        role = self.fields["role"]
        role.initial = roles.ADMIN if user.is_superuser else roles.role_of(user)
        if user.is_superuser:
            role.disabled = True
            role.help_text = "Superutilisateur : il a tous les droits, quel que soit son rôle."
        if user.pk == editor.pk:
            for name in ("role", "is_active"):
                self.fields[name].disabled = True
            self.fields["is_active"].help_text = (
                "Vous ne pouvez ni changer votre propre rôle ni désactiver votre compte : "
                "demandez-le à un autre administrateur."
            )

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Cet identifiant est déjà pris.")
        return username

    def clean(self):
        cleaned = super().clean()
        user = self.instance  # encore tel qu'en base : le formulaire ne l'a pas modifié
        if not (user.is_active and user.is_administrateur):
            return cleaned
        stays_admin = user.is_superuser or cleaned.get("role") == roles.ADMIN
        if stays_admin and cleaned.get("is_active", True):
            return cleaned
        if not roles.active_administrators().exclude(pk=user.pk).exists():
            raise ValidationError("Il doit rester au moins un administrateur actif.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit and not self.fields["role"].disabled:
            roles.set_role(user, self.cleaned_data["role"])
        return user
