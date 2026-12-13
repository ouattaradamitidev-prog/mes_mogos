from django.conf import settings
from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path
from django.views.generic import RedirectView

from accounts.admin_guard import guard_admin_login
from events import views_app, views_organizer

# Tentatives de connexion à l'administration limitées (accounts/admin_guard.py).
# Avant urlpatterns : admin.site.urls fige la vue de connexion à sa création.
admin.site.login = guard_admin_login(admin.site.login)

urlpatterns = [
    path("", views_organizer.home, name="home"),
    path("conditions/", views_organizer.legal, name="legal"),
    # Application installable (PWA). Le service worker est servi à la racine
    # pour que sa portée couvre tout le site.
    path("sw.js", views_app.service_worker, name="app_sw"),
    path("hors-ligne/", views_app.offline, name="offline"),
    path("favicon.ico", RedirectView.as_view(url=static("pwa/favicon-32.png"), permanent=True)),
    path("equipe-root/", admin.site.urls),
    path("compte/", include("accounts.urls")),
    path("", include("gallery.urls")),
    path("", include("events.urls")),  # en dernier : capture les adresses d'événements
]

admin.site.site_header = f"{settings.PLATFORM_NAME} — administration"
admin.site.site_title = f"{settings.PLATFORM_NAME} · {settings.STUDIO_NAME}"
