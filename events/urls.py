from django.urls import include, path

from . import payments, views_organizer as org, views_public as pub, views_scan as scan

app_name = "events"

# Espace organisateur sous /tableau/ ; pages publiques des événements à la
# racine du site (mesmogos.ci/mariage-awa-et-yao/), déclarées en dernier.
organizer = [
    path("", org.dashboard, name="dashboard"),
    path("nouveau/", org.event_create, name="create"),
    path("membre/<str:token>/", org.accept_invite, name="accept_invite"),
    path("paiement/retour/<str:reference>/", org.payment_return, name="payment_return"),
    path("paiement/webhook/", payments.payment_webhook, name="payment_webhook"),
    path("<slug:slug>/", org.event_overview, name="overview"),
    path("<slug:slug>/reglages/", org.event_settings, name="settings"),
    path("<slug:slug>/publier/", org.event_publish, name="publish"),
    path("<slug:slug>/supprimer/", org.event_delete, name="delete"),
    path("<slug:slug>/carton/", org.card_design, name="card_design"),
    path("<slug:slug>/carton/image.png", org.custom_card_image, name="custom_card_image"),
    path("<slug:slug>/carton/apercu.png", org.card_preview, name="card_preview"),
    path("<slug:slug>/ceremonies/", org.ceremonies, name="ceremonies"),
    path("<slug:slug>/ceremonies/<int:pk>/", org.ceremony_edit, name="ceremony_edit"),
    path("<slug:slug>/invites/", org.guests, name="guests"),
    path("<slug:slug>/invites/ajouter/", org.guest_edit, name="guest_add"),
    path("<slug:slug>/invites/import/", org.guests_bulk, name="guests_bulk"),
    path("<slug:slug>/invites/export.xlsx", org.guests_export, name="guests_export"),
    path("<slug:slug>/invites/<int:pk>/", org.guest_edit, name="guest_edit"),
    path("<slug:slug>/invites/<int:pk>/carton.<str:fmt>", org.guest_card, name="guest_card"),
    path("<slug:slug>/equipe/", org.members, name="members"),
    path("<slug:slug>/formule/", org.plans, name="plans"),
    path("<slug:slug>/formule/<slug:code>/payer/", org.pay, name="pay"),
    path("<slug:slug>/scan/", scan.scan_page, name="scan"),
    path("<slug:slug>/scan/sw.js", scan.scan_service_worker, name="scan_sw"),
    path("<slug:slug>/scan/donnees/", scan.scan_data, name="scan_data"),
    path("<slug:slug>/scan/verifier/", scan.scan_check, name="scan_check"),
    path("<slug:slug>/scan/synchroniser/", scan.scan_sync, name="scan_sync"),
]

public = [
    # Sous /compte/ (adresse réservée) pour ne pas entrer en conflit avec un slug.
    path("compte/invitations/", pub.my_invitations, name="my_invitations"),
    path("<slug:slug>/", pub.public_page, name="public"),
    path("<slug:slug>/couverture/", pub.cover, name="cover"),
    path("<slug:slug>/inscription/", pub.register, name="register"),
    path("<slug:slug>/inscription/valider/", pub.register_finish, name="register_finish"),
    path("<slug:slug>/mon-carton/", pub.my_card, name="my_card"),
    path("<slug:slug>/mon-carton.<str:fmt>", pub.my_card_file, name="my_card_file"),
]

urlpatterns = [path("tableau/", include(organizer))] + public
