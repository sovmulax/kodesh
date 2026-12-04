from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "first_name", "last_name", "email", "role_label", "is_active")
    list_filter = ("groups", "is_active")

    @admin.display(description="Rôle")
    def role_label(self, obj):
        return obj.role_label
