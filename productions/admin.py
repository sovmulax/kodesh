from django.contrib import admin

from .models import Batch, Gap, Passage, Short, SourceFile, Video, VideoEvent


class SourceFileInline(admin.TabularInline):
    model = SourceFile
    extra = 0
    fields = ("original_name", "device", "duration_seconds", "codec", "name_pattern", "timeline_offset", "duplicate_of")
    readonly_fields = ("original_name", "duration_seconds", "codec", "name_pattern", "duplicate_of")
    show_change_link = True


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("__str__", "template", "status", "created_by", "created_at")
    list_filter = ("status", "template")
    inlines = [SourceFileInline]


@admin.register(SourceFile)
class SourceFileAdmin(admin.ModelAdmin):
    list_display = ("original_name", "batch", "device", "duration_seconds", "name_pattern", "analyzed_at")
    list_filter = ("device", "name_pattern")
    search_fields = ("original_name",)


class GapInline(admin.TabularInline):
    model = Gap
    extra = 0


class ShortInline(admin.TabularInline):
    model = Short
    extra = 0
    fields = ("start", "end", "title", "status")


class EventInline(admin.TabularInline):
    model = VideoEvent
    extra = 0
    can_delete = False
    readonly_fields = ("created_at", "user", "action", "comment")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = ("__str__", "status", "template", "speaker", "event_date", "updated_at")
    list_filter = ("status", "template", "speaker")
    search_fields = ("title", "subject", "description")
    readonly_fields = ("status", "approved_by", "approved_at", "created_by", "created_at", "updated_at")
    inlines = [GapInline, ShortInline, EventInline]


admin.site.register(Passage)
