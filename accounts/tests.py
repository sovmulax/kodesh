from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from . import roles
from .models import User


class RolesTests(TestCase):
    def test_groups_exist_with_permissions(self):
        admin = Group.objects.get(name=roles.ADMIN)
        member = Group.objects.get(name=roles.MEMBER)
        self.assertTrue(admin.permissions.filter(codename="approve_video").exists())
        self.assertTrue(admin.permissions.filter(codename="change_productiontemplate").exists())
        self.assertFalse(member.permissions.filter(codename="approve_video").exists())
        self.assertTrue(member.permissions.filter(codename="change_gap").exists())
        self.assertEqual(member.permissions.count(), len(roles.MEMBER_PERMISSIONS))

    def test_ensure_roles_is_idempotent(self):
        roles.ensure_roles()
        roles.ensure_roles()
        self.assertEqual(Group.objects.filter(name__in=[roles.ADMIN, roles.MEMBER]).count(), 2)

    def test_admin_group_grants_staff_status(self):
        user = User.objects.create_user("marie", password="x")
        self.assertFalse(user.is_staff)
        user.groups.add(Group.objects.get(name=roles.ADMIN))
        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_administrateur)
        user.groups.remove(Group.objects.get(name=roles.ADMIN))
        user.refresh_from_db()
        self.assertFalse(user.is_staff)

    def test_admin_group_grants_staff_status_from_group_side(self):
        user = User.objects.create_user("paul", password="x")
        Group.objects.get(name=roles.ADMIN).user_set.add(user)
        user.refresh_from_db()
        self.assertTrue(user.is_staff)

    def test_role_label(self):
        user = User.objects.create_user("luc", password="x")
        self.assertEqual(user.role_label, "Sans rôle")
        user.groups.add(Group.objects.get(name=roles.MEMBER))
        self.assertEqual(user.role_label, roles.MEMBER)


class UserManagementTests(TestCase):
    """La section « Utilisateurs » de l'application, réservée aux administrateurs."""

    PASSWORD = "Cantique-des-cantiques-2026"

    def setUp(self):
        self.admin = User.objects.create_user("admin", password="x", first_name="Anne")
        roles.set_role(self.admin, roles.ADMIN)
        self.member = User.objects.create_user("membre", password="x", first_name="Marc")
        roles.set_role(self.member, roles.MEMBER)
        self.client.force_login(self.admin)

    def update_data(self, user, **overrides):
        data = {
            "first_name": user.first_name,
            "last_name": user.last_name,
            "username": user.username,
            "email": user.email,
            "role": roles.role_of(user) or roles.MEMBER,
            "is_active": "on" if user.is_active else "",
        }
        data.update(overrides)
        return {key: value for key, value in data.items() if value != ""}

    def test_members_have_no_access(self):
        self.client.force_login(self.member)
        for url in (
            reverse("accounts:user_list"),
            reverse("accounts:user_create"),
            reverse("accounts:user_update", args=[self.admin.pk]),
        ):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        response = self.client.post(
            reverse("accounts:user_set_password", args=[self.admin.pk]),
            {"new_password1": self.PASSWORD, "new_password2": self.PASSWORD},
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(self.client.get(reverse("productions:dashboard")), reverse("accounts:user_list"))

    def test_list_shows_roles_and_link_in_nav(self):
        response = self.client.get(reverse("accounts:user_list"))
        self.assertContains(response, "Anne")
        self.assertContains(response, "Marc")
        self.assertContains(response, "badge-role-member")
        self.assertContains(self.client.get(reverse("productions:dashboard")), reverse("accounts:user_list"))

    def test_create_user_with_role(self):
        response = self.client.post(
            reverse("accounts:user_create"),
            {
                "first_name": "Ruth",
                "last_name": "Moab",
                "username": "ruth",
                "email": "ruth@example.org",
                "role": roles.ADMIN,
                "password1": self.PASSWORD,
                "password2": self.PASSWORD,
            },
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        ruth = User.objects.get(username="ruth")
        self.assertEqual(roles.role_of(ruth), roles.ADMIN)
        self.assertTrue(ruth.is_staff)
        self.assertTrue(ruth.check_password(self.PASSWORD))

    def test_create_rejects_duplicate_username_ignoring_case(self):
        response = self.client.post(
            reverse("accounts:user_create"),
            {"username": "MEMBRE", "role": roles.MEMBER, "password1": self.PASSWORD, "password2": self.PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(username__iexact="membre").count(), 1)

    def test_change_role_and_deactivate(self):
        response = self.client.post(
            reverse("accounts:user_update", args=[self.member.pk]),
            self.update_data(self.member, role=roles.ADMIN, is_active=""),
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        self.member.refresh_from_db()
        self.assertEqual(roles.role_of(self.member), roles.ADMIN)
        self.assertFalse(self.member.groups.filter(name=roles.MEMBER).exists())
        self.assertTrue(self.member.is_staff)
        self.assertFalse(self.member.is_active)

    def test_cannot_change_own_role_or_deactivate_self(self):
        response = self.client.post(
            reverse("accounts:user_update", args=[self.admin.pk]),
            self.update_data(self.admin, first_name="Annie", role=roles.MEMBER, is_active=""),
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.first_name, "Annie")
        self.assertEqual(roles.role_of(self.admin), roles.ADMIN)
        self.assertTrue(self.admin.is_active)

    def test_demote_an_administrator_when_another_remains(self):
        other = User.objects.create_user("autre", password="x")
        roles.set_role(other, roles.ADMIN)
        response = self.client.post(
            reverse("accounts:user_update", args=[other.pk]), self.update_data(other, role=roles.MEMBER)
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        other.refresh_from_db()
        self.assertEqual(roles.role_of(other), roles.MEMBER)
        self.assertFalse(other.is_staff)

    def test_refuses_to_remove_the_last_active_administrator(self):
        # « gestion » a reçu à la main le droit de gérer les comptes sans être
        # administrateur : il ne peut pas retirer le dernier administrateur actif.
        from django.contrib.auth.models import Permission

        User.objects.create_superuser("racine", password="x", is_active=False)  # inactif : ne compte pas
        manager = User.objects.create_user("gestion", password="x")
        manager.user_permissions.add(*Permission.objects.filter(content_type__app_label="accounts"))
        self.client.force_login(manager)
        response = self.client.post(
            reverse("accounts:user_update", args=[self.admin.pk]), self.update_data(self.admin, role=roles.MEMBER)
        )
        self.assertContains(response, "Il doit rester au moins un administrateur actif.", status_code=400)
        self.assertEqual(roles.role_of(self.admin), roles.ADMIN)

    def test_admin_cannot_touch_a_superuser(self):
        root = User.objects.create_superuser("racine", password="x")
        list_page = self.client.get(reverse("accounts:user_list"))
        self.assertNotContains(list_page, reverse("accounts:user_update", args=[root.pk]))
        self.assertEqual(self.client.get(reverse("accounts:user_update", args=[root.pk])).status_code, 403)
        response = self.client.post(
            reverse("accounts:user_set_password", args=[root.pk]),
            {"new_password1": self.PASSWORD, "new_password2": self.PASSWORD},
        )
        self.assertEqual(response.status_code, 403)
        root.refresh_from_db()
        self.assertFalse(root.check_password(self.PASSWORD))

    def test_superuser_role_is_not_editable(self):
        root = User.objects.create_superuser("racine", password="x")
        self.client.force_login(root)
        response = self.client.post(
            reverse("accounts:user_update", args=[self.admin.pk]), self.update_data(self.admin, role=roles.MEMBER)
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        self.assertEqual(roles.role_of(self.admin), roles.MEMBER)
        response = self.client.get(reverse("accounts:user_update", args=[root.pk]))
        self.assertContains(response, "Superutilisateur : il a tous les droits")

    def test_reset_password_of_a_member(self):
        response = self.client.post(
            reverse("accounts:user_set_password", args=[self.member.pk]),
            {"new_password1": self.PASSWORD, "new_password2": self.PASSWORD},
        )
        self.assertRedirects(response, reverse("accounts:user_update", args=[self.member.pk]))
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(self.PASSWORD))

    def test_reset_password_validates(self):
        response = self.client.post(
            reverse("accounts:user_set_password", args=[self.member.pk]),
            {"new_password1": "123", "new_password2": "123"},
        )
        self.assertEqual(response.status_code, 400)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password("x"))

    def test_own_password_change(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("accounts:password_change"),
            {"old_password": "x", "new_password1": self.PASSWORD, "new_password2": self.PASSWORD},
        )
        self.assertRedirects(response, reverse("productions:dashboard"))
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(self.PASSWORD))
        # La session reste ouverte après le changement.
        self.assertEqual(self.client.get(reverse("productions:dashboard")).status_code, 200)


class UserAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="x")
        roles.set_role(self.admin, roles.ADMIN)
        self.admin = User.objects.get(pk=self.admin.pk)
        self.client.force_login(self.admin)

    def test_cannot_grant_superuser_status_to_self(self):
        url = reverse("admin:accounts_user_change", args=[self.admin.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="is_superuser"')
        data = {
            "username": "admin",
            "is_active": "on",
            "is_superuser": "on",
            "groups": [Group.objects.get(name=roles.ADMIN).pk],
            "last_login_0": "",
            "last_login_1": "",
            "date_joined_0": "04/12/2026",
            "date_joined_1": "10:00:00",
        }
        self.client.post(url, data)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_superuser)

    def test_superuser_is_read_only_for_an_administrator(self):
        root = User.objects.create_superuser("racine", password="x")
        self.assertEqual(self.client.get(reverse("admin:auth_user_password_change", args=[root.pk])).status_code, 403)
        url = reverse("admin:accounts_user_change", args=[root.pk])
        page = self.client.get(url)  # consultation seule
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="username"')
        self.assertEqual(self.client.post(url, {"username": "pirate"}).status_code, 403)
        root.refresh_from_db()
        self.assertEqual(root.username, "racine")
