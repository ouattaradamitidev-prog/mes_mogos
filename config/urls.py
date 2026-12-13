from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts.admin_guard import guard_admin_login
from events import views_organizer

# Tentatives de connexion à l'administration limitées (accounts/admin_guard.py).
# Avant urlpatterns : admin.site.urls fige la vue de connexion à sa création.
admin.site.login = guard_admin_login(admin.site.login)

urlpatterns = [
    path("", views_organizer.home, name="home"),
    path("conditions/", views_organizer.legal, name="legal"),
    path("equipe-root/", admin.site.urls),
    path("compte/", include("accounts.urls")),
    path("", include("gallery.urls")),
    path("", include("events.urls")),  # en dernier : capture les adresses d'événements
]

admin.site.site_header = f"{settings.PLATFORM_NAME} — administration"
admin.site.site_title = f"{settings.PLATFORM_NAME} · {settings.STUDIO_NAME}"
