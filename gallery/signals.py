from django.db.models.signals import post_delete
from django.dispatch import receiver

from events.files import delete_files_on_commit

from .models import Media


@receiver(post_delete, sender=Media)
def delete_media_files(sender, instance, **kwargs):
    """Photo supprimée, album ou événement supprimé : fichiers effacés."""
    delete_files_on_commit(instance.original, instance.web, instance.thumb)
