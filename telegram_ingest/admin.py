from django.conf import settings
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from . import ingest
from .models import TelegramFile, TelegramSettings


@admin.register(TelegramSettings)
class TelegramSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        (None, {"fields": ("is_enabled", "status_display", "channel")}),
        ("Dépôts créés", {"fields": ("template", "transcription_engine", "deposit_user", "idle_minutes",
                                     "announce_in_channel")}),
        ("Suivi", {"fields": ("last_poll_at", "last_error", "last_update_id")}),
    )
    readonly_fields = ("status_display", "last_poll_at", "last_error", "last_update_id")

    def has_add_permission(self, request):
        return not TelegramSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        config = TelegramSettings.load()
        return redirect(reverse("admin:telegram_ingest_telegramsettings_change", args=[config.pk]))

    @admin.display(description="État")
    def status_display(self, obj):
        missing = obj.missing
        if missing:
            return "À compléter : " + ", ".join(missing) + "."
        if not obj.is_enabled:
            return "Prêt, mais désactivé."
        return f"Actif (serveur Bot API : {settings.TELEGRAM_API_URL})."


@admin.register(TelegramFile)
class TelegramFileAdmin(admin.ModelAdmin):
    list_display = ("file_name", "posted_at", "author", "size_display", "status", "batch_link")
    list_filter = ("status",)
    search_fields = ("file_name", "caption", "author")
    readonly_fields = [field.name for field in TelegramFile._meta.fields] + ["batch_link"]
    actions = ["deposit_now", "retry_download"]

    def has_add_permission(self, request):
        return False

    @admin.display(description="Taille")
    def size_display(self, obj):
        return f"{obj.size_bytes / 1_000_000:.1f} Mo".replace(".", ",")

    @admin.display(description="Dépôt")
    def batch_link(self, obj):
        if not obj.batch_id:
            return "—"
        return format_html('<a href="{}">{}</a>', reverse("productions:batch_detail", args=[obj.batch_id]), obj.batch)

    @admin.action(description="Créer le dépôt maintenant, sans attendre le délai")
    def deposit_now(self, request, queryset):
        config = TelegramSettings.load()
        if not config.template_id or not config.deposit_user_id:
            self.message_user(request, "Choisissez d'abord un modèle et un compte de dépôt dans les réglages Telegram.",
                              messages.ERROR)
            return
        batch = ingest.close_idle(config, force=True)
        if batch is None:
            self.message_user(request, "Aucun audio téléchargé n'attend de dépôt.", messages.WARNING)
        else:
            self.message_user(request, f"Dépôt « {batch} » créé, l'analyse démarre.")

    @admin.action(description="Réessayer le téléchargement")
    def retry_download(self, request, queryset):
        count = queryset.filter(status=TelegramFile.Status.ERROR).update(
            status=TelegramFile.Status.PENDING, attempts=0, error=""
        )
        self.message_user(request, f"{count} audio(s) seront retéléchargés au prochain tour d'écoute.")
