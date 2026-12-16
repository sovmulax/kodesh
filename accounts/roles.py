"""Les deux rôles de Kodesh, portés par des groupes Django.

- Administrateur : comptes, bibliothèque d'assets, modèles, réglages de l'IA,
  approbation des vidéos. Accède à l'admin Django.
- Membre : dépôt, validation, décisions sur les trous, métadonnées, Shorts.
  Travaille dans l'interface de l'application.

Les groupes et leurs permissions sont (re)créés après chaque `migrate`.
"""
from django.apps import apps as global_apps

ADMIN = "Administrateur"
MEMBER = "Membre"

ROLE_CHOICES = [
    (MEMBER, "Membre : dépose les audios, valide les montages, rédige titres, descriptions et Shorts."),
    (ADMIN, "Administrateur : en plus, approuve les vidéos et gère les comptes, la bibliothèque et l'IA."),
]

# (app_label, codename) — "*" = toutes les permissions du modèle ou de l'app.
ADMIN_PERMISSIONS = [
    ("accounts", "*"),
    ("library", "*"),
    ("productions", "*"),
    ("ai", "*"),
    ("telegram_ingest", "*"),
    ("auth", "view_group"),
]

MEMBER_PERMISSIONS = [
    ("library", "view_asset"),
    ("library", "view_speaker"),
    ("library", "view_productiontemplate"),
    ("productions", "add_batch"),
    ("productions", "view_batch"),
    ("productions", "add_sourcefile"),
    ("productions", "view_sourcefile"),
    ("productions", "view_video"),
    ("productions", "change_video"),
    ("productions", "view_gap"),
    ("productions", "change_gap"),
    ("productions", "view_passage"),
    ("productions", "view_short"),
    ("productions", "change_short"),
    ("productions", "view_videoevent"),
]


def _resolve(permission_model, spec):
    perms = permission_model.objects.none()
    for app_label, codename in spec:
        qs = permission_model.objects.filter(content_type__app_label=app_label)
        if codename != "*":
            qs = qs.filter(codename=codename)
        perms = perms | qs
    return perms


def ensure_roles(apps=global_apps):
    """Crée les deux groupes et leur donne leurs permissions (idempotent)."""
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for name, spec in ((ADMIN, ADMIN_PERMISSIONS), (MEMBER, MEMBER_PERMISSIONS)):
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.set(_resolve(Permission, spec))


def ensure_roles_after_migrate(sender, apps=global_apps, **kwargs):
    # post_migrate est envoyé une fois par app : les permissions de toutes les
    # apps existent au plus tard au dernier envoi, et ensure_roles est idempotent.
    try:
        apps.get_model("auth", "Group")
    except LookupError:
        return
    ensure_roles(apps)


def role_of(user):
    """Le rôle porté par les groupes de l'utilisateur (None s'il n'en a aucun)."""
    names = {group.name for group in user.groups.all()}
    if ADMIN in names:
        return ADMIN
    if MEMBER in names:
        return MEMBER
    return None


def set_role(user, role):
    """Place l'utilisateur dans le groupe du rôle et le retire de l'autre.

    Ses autres groupes éventuels ne bougent pas ; le statut « équipe » suit
    (voir `accounts.signals`).
    """
    Group = global_apps.get_model("auth", "Group")
    groups = Group.objects.filter(name__in=[ADMIN, MEMBER])
    user.groups.remove(*groups.exclude(name=role))
    user.groups.add(groups.get(name=role))


def active_administrators():
    from django.db.models import Q

    User = global_apps.get_model("accounts", "User")
    return User.objects.filter(is_active=True).filter(Q(is_superuser=True) | Q(groups__name=ADMIN)).distinct()
