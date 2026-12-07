from django.urls import path

from . import views, views_stats, views_storage

app_name = "productions"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("depots/nouveau/", views.batch_create, name="batch_create"),
    path("depots/rushes/", views.batch_create, {"mode": "rushes"}, name="batch_create_rushes"),
    path("depots/<int:pk>/", views.batch_detail, name="batch_detail"),
    path("fichiers/<int:pk>/video/", views.source_move, name="source_move"),
    path("videos/<int:pk>/", views.video_detail, name="video_detail"),
    path("videos/<int:pk>/informations/", views.video_update, name="video_update"),
    path("videos/<int:pk>/apercu/", views.video_preview, name="video_preview"),
    path("videos/<int:pk>/ordre/", views.video_order, name="video_order"),
    path("videos/<int:pk>/rendu/", views.video_render, name="video_render"),
    path("videos/<int:pk>/montage/", views.video_montage, name="video_montage"),
    path("videos/<int:pk>/ia/<str:kind>/", views.video_ai, name="video_ai"),
    path("videos/<int:pk>/<str:action>/", views.video_action, name="video_action"),
    path("trous/<int:pk>/", views.gap_decide, name="gap_decide"),
    path("shorts/<int:pk>/", views.short_update, name="short_update"),
    path("shorts/<int:pk>/etat/", views.short_state, name="short_state"),
    path("shorts/<int:pk>/rendu/", views.short_render, name="short_render"),
    path("videos/<int:pk>/shorts/rendu/", views.shorts_render_all, name="shorts_render_all"),
    path("espace-disque/", views_storage.storage_overview, name="storage"),
    path("statistiques/", views_stats.statistics, name="statistics"),
]
