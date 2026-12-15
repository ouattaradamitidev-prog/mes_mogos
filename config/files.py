"""Envoi des fichiers privés (photos, vidéos, couvertures).

Django vérifie toujours l'accès. Ensuite :
- en production (MEDIA_ACCEL_PREFIX défini), il répond par un simple en-tête
  X-Accel-Redirect et c'est nginx qui envoie le fichier : un téléchargement
  long (vidéo, connexion lente) n'occupe aucun des fils de Django, qui restent
  libres pour les autres clients. nginx gère aussi la lecture par morceaux
  (Range), nécessaire aux vidéos sur iPhone ;
- avec un stockage S3 (S3_BUCKET), il redirige vers un lien signé du
  stockage, valable 5 minutes : le fichier ne passe pas par le serveur ;
- sinon (local, tests), Django envoie le fichier lui-même.
"""

import mimetypes
from urllib.parse import quote

from django.conf import settings
from django.http import FileResponse, HttpResponse, HttpResponseRedirect
from django.utils.http import content_disposition_header


def _on_local_disk(storage):
    try:
        storage.path("")
    except NotImplementedError:
        return False
    return True


def private_file_response(field, *, content_type=None, as_attachment=False, filename=None):
    if not _on_local_disk(field.storage):
        params = {}
        if content_type:
            params["ResponseContentType"] = content_type
        disposition = content_disposition_header(as_attachment, filename or "")
        if disposition:
            params["ResponseContentDisposition"] = disposition
        return HttpResponseRedirect(field.storage.url(field.name, parameters=params))
    prefix = settings.MEDIA_ACCEL_PREFIX
    if not prefix:
        return FileResponse(field.open("rb"), as_attachment=as_attachment, filename=filename, content_type=content_type)
    resp = HttpResponse(content_type=content_type or mimetypes.guess_type(field.name)[0] or "application/octet-stream")
    resp["X-Accel-Redirect"] = prefix + quote(field.name)
    disposition = content_disposition_header(as_attachment, filename or "")
    if disposition:
        resp["Content-Disposition"] = disposition
    return resp
