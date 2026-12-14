from django.urls import include, path

from . import payments, views_guest as guest, views_organizer as org, views_scan as scan

app_name = "events"

# Espace organisateur sous /tableau/ ; pages des invités sous /i/<jeton>/
# (lien personnel) ; aperçu et couverture d'un événement à la racine du site
# (mesmogos.ci/mariage-awa-et-yao/), déclarés en dernier.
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
    path("<slug:slug>/invites/<int:pk>/lien/", org.guest_link, name="guest_link"),
    path("<slug:slug>/lien-commun/", org.share_link_replace, name="share_link_replace"),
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
    path("e/<str:token>/", guest.join, name="join"),
    path("e/<str:token>/code/", guest.join_verify, name="join_verify"),
    path("e/<str:token>/code/renvoyer/", guest.join_resend, name="join_resend"),
    path("i/<str:token>/", guest.invitation, name="invitation"),
    path("i/<str:token>/reponse/", guest.reply, name="reply"),
    path("i/<str:token>/carton.<str:fmt>", guest.card_file, name="card_file"),
    path("i/<str:token>/photos/", guest.gallery, name="guest_gallery"),
    path("<slug:slug>/", guest.preview, name="public"),
    path("<slug:slug>/couverture/", guest.cover, name="cover"),
]

urlpatterns = [path("tableau/", include(organizer))] + public
