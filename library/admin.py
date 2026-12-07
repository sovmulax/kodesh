from django.contrib import admin

from .models import Asset, ProductionTemplate, Speaker


@admin.register(Asset)
class AssetAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "is_default", "updated_at")
    list_filter = ("kind", "is_default")
    search_fields = ("name", "tags", "content")


@admin.register(Speaker)
class SpeakerAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "role")


@admin.register(ProductionTemplate)
class ProductionTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "audio_profile", "visual_style", "is_active")
    list_filter = ("is_active", "audio_profile", "visual_style")
    search_fields = ("name",)
    fieldsets = (
        (None, {"fields": ("name", "is_active")}),
        ("Audio", {"fields": ("audio_profile", "target_lufs", "true_peak_db", "gap_policy")}),
        (
            "Visuel",
            {"fields": ("visual_style", "background", "background_vertical", "logo", "logo_position",
                        ("intro", "intro_audio"), ("outro", "outro_audio"))},
        ),
        ("Titre et description", {"fields": ("title_pattern", "description_footer", "fixed_tags")}),
        (
            "Shorts",
            {"fields": (("shorts_count_min", "shorts_count_max"), ("shorts_duration_min", "shorts_duration_max"))},
        ),
        ("Aide-mémoire YouTube Studio", {"fields": ("youtube_playlist", "youtube_visibility")}),
    )
