import uuid

from django.conf import settings
from django.db import models

from events.models import Ceremony, Event


def media_upload_to(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"events/{instance.album.event_id}/original/{uuid.uuid4().hex}.{ext}"


def web_upload_to(instance, filename):
    return f"events/{instance.album.event_id}/web/{uuid.uuid4().hex}.jpg"


def thumb_upload_to(instance, filename):
    return f"events/{instance.album.event_id}/thumb/{uuid.uuid4().hex}.jpg"


class Album(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="albums")
    ceremony = models.ForeignKey(Ceremony, on_delete=models.SET_NULL, null=True, blank=True, related_name="albums")
    title = models.CharField("titre", max_length=100)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.title


class Media(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", "Photo"
        VIDEO = "video", "Vidéo"

    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="media")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PHOTO)
    original = models.FileField(upload_to=media_upload_to)
    web = models.ImageField(upload_to=web_upload_to, blank=True)  # version allégée pour le mobile
    thumb = models.ImageField(upload_to=thumb_upload_to, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    size = models.PositiveBigIntegerField(default=0)  # octets sur le disque, versions réduites comprises
    hidden = models.BooleanField("masquée", default=False)
    # Faux tant que les versions réduites d'une photo sont en préparation
    # (gallery/tasks.py) : la photo n'est pas encore montrée aux invités.
    ready = models.BooleanField("prête", default=True)
    watermark = models.CharField("filigrane", max_length=150, blank=True)  # nom du photographe, si demandé
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "média"
        verbose_name_plural = "médias"

    @property
    def event(self):
        return self.album.event
