from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("connexion/", views.login_phone, name="login"),
    path("connexion/code/", views.verify_code, name="verify"),
    path("connexion/renvoyer/", views.resend_code, name="resend"),
    path("deconnexion/", views.logout_view, name="logout"),
    path("numero/", views.phone_change, name="phone_change"),
    path("numero/code/", views.phone_change_verify, name="phone_change_verify"),
    path("numero/renvoyer/", views.phone_change_resend, name="phone_change_resend"),
]
