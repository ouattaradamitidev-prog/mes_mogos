from django.db.models.signals import post_delete
from django.dispatch import receiver

from .files import delete_files_on_commit
from .models import Event


@receiver(post_delete, sender=Event)
def delete_event_files(sender, instance, **kwargs):
    delete_files_on_commit(instance.cover, instance.custom_card)
