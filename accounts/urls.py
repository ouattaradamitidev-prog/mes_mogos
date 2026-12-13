from django.urls import path

from . import deletion, devices, email_check, recovery, views

app_name = "accounts"

urlpatterns = [
    path("connexion/", views.login_phone, name="login"),
    path("connexion/code/", views.verify_code, name="verify"),
    path("connexion/renvoyer/", views.resend_code, name="resend"),
    path("connexion/appareil/", devices.device_check, name="device"),
    path("connexion/appareil/renvoyer/", devices.device_resend, name="device_resend"),
    path("deconnexion/", views.logout_view, name="logout"),
    path("numero/", views.phone_change, name="phone_change"),
    path("numero/code/", views.phone_change_verify, name="phone_change_verify"),
    path("numero/renvoyer/", views.phone_change_resend, name="phone_change_resend"),
    path("supprimer/", deletion.delete_account, name="delete"),
    path("deconnecter-appareils/", views.logout_everywhere, name="logout_everywhere"),
    path("email/", email_check.email_settings, name="email"),
    path("email/code/", email_check.email_verify, name="email_verify"),
    path("email/renvoyer/", email_check.email_resend, name="email_resend"),
    path("recuperation/", recovery.recovery_start, name="recovery"),
    path("recuperation/code/", recovery.recovery_code, name="recovery_code"),
    path("recuperation/numero/", recovery.recovery_phone, name="recovery_phone"),
    path("recuperation/confirmation/", recovery.recovery_confirm, name="recovery_confirm"),
    path("recuperation/renvoyer/", recovery.recovery_resend, name="recovery_resend"),
]
