"""Effacement des fichiers quand la ligne qui les référence disparaît.

Django ne supprime jamais les fichiers d'un FileField : sans ce module, un
événement supprimé laisserait ses photos, vidéos, couverture et carton sur
le disque, sans plus aucun lien vers eux. L'effacement a lieu après la
validation de la transaction, pour ne rien perdre si elle est annulée.
"""

import logging

from django.db import transaction

logger = logging.getLogger("mesmogos")


def delete_files_on_commit(*files):
    targets = [(f.storage, f.name) for f in files if f and f.name]

    def run():
        for storage, name in targets:
            try:
                storage.delete(name)
            except Exception:
                logger.exception("Fichier %s non supprimé", name)

    if targets:
        transaction.on_commit(run)
