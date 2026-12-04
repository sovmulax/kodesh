from django.contrib.auth.models import AbstractUser

from . import roles


class User(AbstractUser):
    """Utilisateur de Kodesh. Son rôle est donné par son groupe (voir `accounts.roles`)."""

    class Meta:
        verbose_name = "utilisateur"
        verbose_name_plural = "utilisateurs"

    @property
    def is_administrateur(self):
        return self.is_superuser or self.groups.filter(name=roles.ADMIN).exists()

    @property
    def role_label(self):
        if self.is_administrateur:
            return roles.ADMIN
        if self.groups.filter(name=roles.MEMBER).exists():
            return roles.MEMBER
        return "Sans rôle"
