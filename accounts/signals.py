"""Un administrateur a besoin du statut « équipe » pour entrer dans l'admin Django :
il suit automatiquement l'appartenance au groupe Administrateur."""
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from . import roles
from .models import User


@receiver(m2m_changed, sender=User.groups.through)
def sync_staff_status(sender, instance, action, reverse, **kwargs):
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    users = [instance] if not reverse else list(User.objects.filter(pk__in=kwargs.get("pk_set") or []))
    if reverse and action == "post_clear":
        return
    for user in users:
        is_admin = user.groups.filter(name=roles.ADMIN).exists()
        is_staff = is_admin or user.is_superuser
        if user.is_staff != is_staff:
            User.objects.filter(pk=user.pk).update(is_staff=is_staff)
            user.is_staff = is_staff
