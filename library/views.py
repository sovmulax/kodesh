from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import ProductionTemplate
from .preview import media_type, preview_context


@login_required
def template_list(request):
    templates = list(ProductionTemplate.objects.select_related("background", "logo"))
    for template in templates:
        video = template.background if media_type(template.background) == "video" else None
        template.background_video_url = video.file.url if video else ""
    return render(request, "library/template_list.html", {"templates": templates})


@login_required
def template_preview(request, pk):
    template = get_object_or_404(ProductionTemplate, pk=pk)
    return render(request, "library/template_preview.html", preview_context(template))
