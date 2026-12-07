from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from productions.views import protected_media

from .health import health

admin.site.site_header = "Kodesh : administration"
admin.site.site_title = "Kodesh"
admin.site.index_title = "Bibliothèque, modèles et comptes"

urlpatterns = [
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
    path("connexion/", auth_views.LoginView.as_view(), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("media/<path:path>", protected_media, name="protected_media"),
    path("", include("accounts.urls")),
    path("", include("library.urls")),
    path("", include("productions.urls")),
]
