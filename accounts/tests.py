from django.contrib.auth.models import Group
from django.test import TestCase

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
