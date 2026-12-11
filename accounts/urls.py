from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("connexion/", views.login_phone, name="login"),
    path("connexion/code/", views.verify_code, name="verify"),
    path("connexion/renvoyer/", views.resend_code, name="resend"),
    path("deconnexion/", views.logout_view, name="logout"),
]
