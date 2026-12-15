import calendar
import mimetypes
import zipfile
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db.models import Count, Sum
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from config.files import private_file_response
from events.models import Event, Guest
from events import guest_links
from events.permissions import MANAGE, UPLOAD, get_event_for_role, roles_for
from events.services import sends_sms

from .images import SAFE_TYPES, PhotoRejected, check_photo, detect_media
from .models import Album, Media
from .tasks import build_media_variants

LINK_SALT = "mesmogos.media-link"
# Les médias sont servis depuis le domaine du site : on interdit au
# navigateur d'en exécuter quoi que ce soit, même un fichier mal reconnu.
MEDIA_CSP = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox"


def add_months(dt, months):
    month = dt.month - 1 + months
    year, month = dt.year + month // 12, month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def gallery_expires_at(event):
    if not event.gallery_first_published_at or not event.plan.retention_months:
        return None
    return add_months(event.gallery_first_published_at, event.plan.retention_months)


def can_view_gallery(request, event):
    """L'équipe de l'événement (compte), ou un invité confirmé dont le lien
    personnel est ouvert sur ce téléphone, une fois la galerie publiée."""
    user = request.user
    if user.is_authenticated and (user.is_superuser or roles_for(user, event) & UPLOAD):
        return True
    if not event.gallery_published or event.status != Event.Status.PUBLISHED:
        return False
    guest = guest_links.guest_on_this_device(request, event)
    return bool(guest and guest.status == Guest.Status.CONFIRMED)


def media_url(media, variant):
    token = signing.TimestampSigner(salt=LINK_SALT).sign(f"{media.pk}:{variant}")
    return reverse("gallery:file", args=[token])


def _gallery_available(event):
    return event.plan.gallery and event.gallery_enabled


def _used_bytes(event):
    return Media.objects.filter(album__event=event).aggregate(s=Sum("size"))["s"] or 0


# --- Photographe : dépôt ----------------------------------------------------


@login_required
def upload(request, slug):
    event = get_event_for_role(request, slug, UPLOAD)
    if not _gallery_available(event):
        return render(request, "gallery/unavailable.html", {"event": event})
    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        ceremony = event.ceremonies.filter(pk=request.POST.get("ceremony") or None).first()
        max_len = Album._meta.get_field("title").max_length
        if len(title) > max_len:
            # Sans ce contrôle, PostgreSQL refuserait l'enregistrement (erreur 500).
            messages.error(request, f"Titre trop long : {max_len} caractères au plus.")
        elif title or ceremony:
            Album.objects.create(event=event, ceremony=ceremony, title=title or ceremony.name, order=event.albums.count())
            messages.success(request, "Album créé.")
        return redirect("gallery:upload", slug)
    if not event.albums.exists():
        for i, c in enumerate(event.ceremonies.all()):
            Album.objects.create(event=event, ceremony=c, title=c.name, order=i)
    albums = event.albums.annotate(n_media=Count("media"))  # une requête pour tous les albums
    limit = event.plan.storage_gb * 1024**3
    return render(
        request,
        "gallery/upload.html",
        {"event": event, "albums": albums, "used": _used_bytes(event), "limit": limit, "video": event.plan.video},
    )


@login_required
@require_POST
def upload_file(request, slug):
    """Reçoit UN fichier. Le navigateur envoie les fichiers un par un et
    renvoie automatiquement ceux qui échouent (coupure de réseau)."""
    event = get_event_for_role(request, slug, UPLOAD)
    if not _gallery_available(event):
        return JsonResponse({"error": "Galerie non disponible avec cette formule."}, status=403)
    album = get_object_or_404(Album, pk=request.POST.get("album"), event=event)
    f = request.FILES.get("file")
    if not f:
        return HttpResponseBadRequest()
    limit = event.plan.storage_gb * 1024**3
    if limit and _used_bytes(event) + f.size > limit:
        return JsonResponse({"error": "Espace de stockage de la formule épuisé."}, status=413)

    # Type reconnu d'après le contenu, jamais d'après le nom ou le navigateur :
    # un « .html » annoncé comme vidéo est refusé.
    try:
        detected = detect_media(f)
    except PhotoRejected as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    if detected is None:
        return JsonResponse({"error": "Format non reconnu (photos JPG, PNG, WEBP ; vidéos MP4, MOV, WEBM)."}, status=415)
    kind_name, ext = detected
    if kind_name == "video":
        if not event.plan.video:
            return JsonResponse({"error": "Les vidéos ne sont pas incluses dans cette formule."}, status=403)
        kind = Media.Kind.VIDEO
    else:
        kind = Media.Kind.PHOTO

    if kind == Media.Kind.PHOTO:
        # Réponse 4xx : le navigateur ne renvoie pas une photo qui échouerait à nouveau.
        try:
            check_photo(f)
        except PhotoRejected as exc:
            return JsonResponse({"error": str(exc)}, status=422)
    media = Media(album=album, kind=kind, original_name=f.name[:255], size=f.size, uploaded_by=request.user)
    media.original.save(f"media.{ext}", f, save=False)  # extension imposée par le type reconnu
    media.size = media.original.size
    if kind == Media.Kind.PHOTO:
        # Versions réduites faites par le worker : le photographe enchaîne
        # ses envois sans attendre, et les autres clients ne sont pas ralentis.
        media.ready = False
        media.watermark = request.user.name[:150] if request.POST.get("watermark") == "1" else ""
        media.save()
        build_media_variants.enqueue(media.pk)
        try:
            media.refresh_from_db()  # déjà prête si la tâche s'est exécutée aussitôt (local, tests)
        except Media.DoesNotExist:
            return JsonResponse({"error": "Photo illisible ou incomplète : renvoyez-la depuis l'appareil."}, status=422)
    else:
        media.save()
    return JsonResponse({"id": media.pk, "thumb": media_url(media, "thumb") if media.thumb else None})


# --- Organisateur : validation et publication ------------------------------


@login_required
def manage(request, slug):
    event = get_event_for_role(request, slug, MANAGE)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "toggle":
            media = get_object_or_404(Media, pk=request.POST.get("media"), album__event=event)
            media.hidden = not media.hidden
            media.save(update_fields=["hidden"])
            if request.headers.get("HX-Request"):
                return render(request, "gallery/_manage_tile.html", {"m": media, "event": event, "url": media_url(media, "thumb")})
        elif action == "delete":
            # Suppression définitive (photo ratée, personne qui demande à être
            # retirée) : la ligne et ses fichiers, qui libèrent l'espace.
            media = get_object_or_404(Media, pk=request.POST.get("media"), album__event=event)
            media.delete()
            if request.headers.get("HX-Request"):
                return HttpResponse("")
            messages.success(request, "Photo supprimée définitivement.")
        elif action == "publish" and not event.gallery_published:
            now = timezone.now()
            # Verrou conditionnel : deux clics simultanés ne préviennent pas
            # deux fois les invités.
            first = Event.objects.filter(pk=event.pk, gallery_first_published_at__isnull=True).update(
                gallery_first_published_at=now
            )
            Event.objects.filter(pk=event.pk).update(gallery_published_at=now)
            event.refresh_from_db()
            if first and sends_sms(event):
                messages.success(
                    request, "Galerie publiée. Vos invités confirmés sont prévenus par SMS dans les minutes qui viennent."
                )
            elif first:
                messages.success(
                    request,
                    "Galerie publiée. Prévenez vos invités sur WhatsApp : dans la liste des invités, choisissez le message « Photos ».",
                )
            else:
                messages.success(request, "Galerie republiée (les invités avaient déjà été prévenus).")
        elif action == "unpublish":
            event.gallery_published_at = None
            event.save(update_fields=["gallery_published_at"])
            messages.success(request, "Galerie dépubliée.")
        return redirect("gallery:manage", slug)
    albums = [
        (album, [(m, media_url(m, "thumb")) for m in album.media.all()])
        for album in event.albums.prefetch_related("media")
    ]
    return render(
        request,
        "gallery/manage.html",
        {"event": event, "albums": albums, "expires_at": gallery_expires_at(event), "sends_sms": sends_sms(event)},
    )


class _ZipSink:
    """Destination d'écriture du ZIP : garde les octets produits jusqu'à ce
    qu'ils soient envoyés. Sans seek(), zipfile écrit l'archive d'une traite
    (tailles et sommes de contrôle après chaque fichier)."""

    def __init__(self):
        self.chunks = []
        self.position = 0

    def write(self, data):
        self.chunks.append(bytes(data))
        self.position += len(data)
        return len(data)

    def tell(self):
        return self.position

    def flush(self):
        pass

    def drain(self):
        chunks, self.chunks = self.chunks, []
        return chunks


def _zip_entries(event):
    """(nom dans l'archive, média), avec des noms nettoyés : pas de « ../ »
    ni de caractère dangereux venant d'un titre d'album ou d'un nom de fichier."""
    used = set()
    for a, album in enumerate(event.albums.all(), start=1):
        folder = slugify(album.title)[:60] or f"album-{a}"
        for i, m in enumerate(album.media.all(), start=1):
            ext = m.original.name.rsplit(".", 1)[-1].lower() if "." in m.original.name else "bin"
            stem = slugify(m.original_name.rsplit(".", 1)[0])[:60] or m.kind
            name = f"{folder}/{i:04d}-{stem}.{ext}"
            while name in used:
                name = f"{folder}/{i:04d}-{stem}-{len(used)}.{ext}"
            used.add(name)
            yield name, m


def _zip_stream(entries):
    sink = _ZipSink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for name, m in entries:
            with m.original.open("rb") as src, zf.open(name, "w", force_zip64=True) as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
                    yield from sink.drain()
            yield from sink.drain()
    yield from sink.drain()


@login_required
def download_zip(request, slug):
    """Archive de toute la galerie, produite au fil de l'envoi : le
    téléchargement commence tout de suite, sans copie temporaire de la
    galerie sur le disque ni attente de la fin de la construction (une
    galerie de 20 ou 100 Go dépasserait tout délai)."""
    event = get_event_for_role(request, slug, MANAGE)
    entries = list(_zip_entries(event))
    resp = StreamingHttpResponse(_zip_stream(entries), content_type="application/zip")
    resp["Content-Disposition"] = f'attachment; filename="galerie-{event.slug}.zip"'
    # nginx transmet directement, sans copier l'archive dans ses fichiers temporaires.
    resp["X-Accel-Buffering"] = "no"
    return resp


# --- Invités : consultation -------------------------------------------------


def gallery_page(request, event, back=None):
    """Page des photos, pour l'équipe (view) comme pour les invités (lien
    personnel, events.views_guest.gallery). L'accès est vérifié avant."""
    expires_at = gallery_expires_at(event)
    if expires_at and expires_at < timezone.now():
        return render(request, "gallery/expired.html", {"event": event})
    albums = []
    for album in event.albums.prefetch_related("media"):
        items = [
            {
                "m": m,
                "thumb": media_url(m, "thumb") if m.thumb else None,
                "web": media_url(m, "web" if m.web else "original"),
                "download": media_url(m, "original"),
            }
            for m in album.media.all()
            if not m.hidden and m.ready
        ]
        if items:
            albums.append((album, items))
    return render(request, "gallery/view.html", {"event": event, "albums": albums, "expires_at": expires_at, "back": back})


@login_required
def view(request, slug):
    """La galerie telle que la voient les invités, pour l'équipe. Les
    invités, eux, y arrivent par leur lien personnel."""
    event = get_event_for_role(request, slug, UPLOAD)
    if not _gallery_available(event):
        raise Http404
    return gallery_page(request, event, back=reverse("gallery:manage", args=[slug]))


def media_file(request, token):
    """Sert un média via un lien signé qui expire (MEDIA_LINK_MAX_AGE) ET
    uniquement à une personne qui a accès à la galerie."""
    try:
        value = signing.TimestampSigner(salt=LINK_SALT).unsign(token, max_age=timedelta(seconds=settings.MEDIA_LINK_MAX_AGE))
        pk, variant = value.split(":")
    except (signing.BadSignature, ValueError):
        raise Http404
    media = get_object_or_404(Media.objects.select_related("album__event__plan"), pk=pk)
    event = media.album.event
    if not can_view_gallery(request, event):
        raise Http404
    if media.hidden and not roles_for(request.user, event) & UPLOAD:
        raise Http404
    field = {"thumb": media.thumb, "web": media.web, "original": media.original}.get(variant)
    if not field:
        raise Http404
    content_type = mimetypes.guess_type(field.name)[0]
    safe = content_type in SAFE_TYPES
    # Un ancien fichier au type inattendu n'est jamais affiché : téléchargé.
    as_attachment = not safe or (variant == "original" and request.GET.get("dl") == "1")
    resp = private_file_response(
        field,
        as_attachment=as_attachment,
        filename=media.original_name or None,
        content_type=content_type if safe else "application/octet-stream",
    )
    resp["Cache-Control"] = "private, max-age=300"
    resp["X-Robots-Tag"] = "noindex"
    resp["Content-Security-Policy"] = MEDIA_CSP
    return resp
