from django.urls import path

from . import views

app_name = "productions"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("depots/nouveau/", views.batch_create, name="batch_create"),
    path("depots/<int:pk>/", views.batch_detail, name="batch_detail"),
    path("fichiers/<int:pk>/video/", views.source_move, name="source_move"),
    path("videos/<int:pk>/", views.video_detail, name="video_detail"),
    path("videos/<int:pk>/informations/", views.video_update, name="video_update"),
    path("videos/<int:pk>/apercu/", views.video_preview, name="video_preview"),
    path("videos/<int:pk>/ordre/", views.video_order, name="video_order"),
    path("videos/<int:pk>/ia/<str:kind>/", views.video_ai, name="video_ai"),
    path("videos/<int:pk>/<str:action>/", views.video_action, name="video_action"),
    path("trous/<int:pk>/", views.gap_decide, name="gap_decide"),
    path("shorts/<int:pk>/", views.short_update, name="short_update"),
]
