from django.urls import path

from . import views

app_name = "gallery"

urlpatterns = [
    path("m/<str:token>/", views.media_file, name="file"),
    path("tableau/<slug:slug>/galerie/depot/", views.upload, name="upload"),
    path("tableau/<slug:slug>/galerie/depot/fichier/", views.upload_file, name="upload_file"),
    path("tableau/<slug:slug>/galerie/", views.manage, name="manage"),
    path("tableau/<slug:slug>/galerie/archive.zip", views.download_zip, name="zip"),
    path("<slug:slug>/galerie/", views.view, name="view"),
]
