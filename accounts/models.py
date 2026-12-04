from django.contrib.auth.models import AbstractUser

from . import roles


class User(AbstractUser):
    """Utilisateur de Kodesh. Son rôle est donné par son groupe (voir `accounts.roles`)."""

    class Meta:
        verbose_name = "utilisateur"
        verbose_name_plural = "utilisateurs"

    # Ces propriétés lisent user.groups.all() : un prefetch_related("groups")
    # leur évite une requête par utilisateur dans les listes.
    @property
    def is_administrateur(self):
        return self.is_superuser or roles.role_of(self) == roles.ADMIN

    @property
    def role_label(self):
        if self.is_superuser:
            return roles.ADMIN
        return roles.role_of(self) or "Sans rôle"
