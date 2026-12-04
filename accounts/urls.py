from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("utilisateurs/", views.user_list, name="user_list"),
    path("utilisateurs/nouveau/", views.user_create, name="user_create"),
    path("utilisateurs/<int:pk>/", views.user_update, name="user_update"),
    path("utilisateurs/<int:pk>/mot-de-passe/", views.user_set_password, name="user_set_password"),
    path("mon-mot-de-passe/", views.PasswordChangeView.as_view(), name="password_change"),
]
