from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User
from .views import can_manage


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "first_name", "last_name", "email", "role_label", "is_active")
    list_filter = ("groups", "is_active")

    @admin.display(description="Rôle")
    def role_label(self, obj):
        return obj.role_label

    # Mêmes garde-fous que l'écran « Utilisateurs » : un administrateur qui n'est pas
    # superutilisateur ne peut ni s'octroyer des droits ni toucher à un superutilisateur.
    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            fields += ("is_superuser", "is_staff", "user_permissions")
        return fields

    def has_change_permission(self, request, obj=None):
        if obj is not None and not can_manage(request.user, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and not can_manage(request.user, obj):
            return False
        return super().has_delete_permission(request, obj)
