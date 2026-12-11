from django.contrib import admin

from .models import Album, Media


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ["title", "event", "ceremony", "order"]
    raw_id_fields = ["event", "ceremony"]


@admin.register(Media)
class MediaAdmin(admin.ModelAdmin):
    list_display = ["id", "album", "kind", "size", "hidden", "uploaded_by", "created_at"]
    list_filter = ["kind", "hidden"]
    raw_id_fields = ["album", "uploaded_by"]
