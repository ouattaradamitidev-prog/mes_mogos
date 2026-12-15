"""Préparation des photos en arrière-plan (voir TASKS dans config/settings.py).

Réduire une photo de téléphone (souvent 12 à 50 Mpx) prend du temps et de la
mémoire : fait pendant l'envoi, ce travail occuperait le serveur au détriment
des autres clients. Le worker s'en charge ; la photo est montrée aux invités
dès qu'elle est prête (Media.ready).
"""

import logging

from django.tasks import task

from .images import PhotoRejected, build_variants
from .models import Media

logger = logging.getLogger("mesmogos")


@task()
def build_media_variants(media_id):
    media = Media.objects.filter(pk=media_id, ready=False).first()
    if media is None:  # supprimée entre-temps, ou déjà prête
        return False
    try:
        build_variants(media, media.watermark)
    except PhotoRejected:
        # Passée malgré la vérification à l'envoi : retirée (ses fichiers
        # sont effacés par gallery/signals.py) plutôt que montrée cassée.
        logger.warning("Photo %s illisible : retirée de la galerie", media_id)
        media.delete()
        return False
    # Espace réellement occupé sur le disque : original et versions réduites
    # (écran, miniature), pour que le quota de la formule protège le serveur.
    size = sum(field.size for field in (media.original, media.web, media.thumb) if field)
    updated = Media.objects.filter(pk=media_id).update(web=media.web.name, thumb=media.thumb.name, size=size, ready=True)
    if not updated:
        # Supprimée pendant la préparation : les versions réduites ne sont
        # rattachées à rien, on les efface.
        for field in (media.web, media.thumb):
            field.delete(save=False)
        return False
    return True
