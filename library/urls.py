from django.urls import path

from . import views

app_name = "library"

urlpatterns = [
    path("modeles/", views.template_list, name="template_list"),
    path("modeles/<int:pk>/", views.template_preview, name="template_preview"),
]
