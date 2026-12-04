from django.contrib import admin
from django.db.models import Sum

from .models import AITask, AIUsage


@admin.register(AITask)
class AITaskAdmin(admin.ModelAdmin):
    list_display = ("__str__", "is_enabled", "model_display", "updated_at")
    fields = ("key", "is_enabled", "model", "fallback_models", "system_prompt", "temperature", "max_output_tokens")

    def get_readonly_fields(self, request, obj=None):
        return ("key",) if obj else ()

    @admin.display(description="Modèle")
    def model_display(self, obj):
        return obj.effective_model or "— non défini —"


@admin.register(AIUsage)
class AIUsageAdmin(admin.ModelAdmin):
    list_display = ("created_at", "task_key", "model", "prompt_tokens", "completion_tokens", "cost", "video")
    list_filter = ("task_key", "model")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context)
        try:
            queryset = response.context_data["cl"].queryset
        except (AttributeError, KeyError):
            return response
        response.context_data["title"] = (
            f"Consommation d'IA : {queryset.aggregate(total=Sum('cost'))['total'] or 0:.4f} crédits sur la sélection"
        )
        return response
