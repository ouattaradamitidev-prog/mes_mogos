"""Versions allégées des photos (affichage mobile) et filigrane optionnel.

Les versions réduites sont faites en arrière-plan (gallery/tasks.py) : à
l'envoi, check_photo() vérifie seulement, vite, que la photo se lit en entier.
"""

import io

from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont, ImageOps

WEB_SIZE = 1600
THUMB_SIZE = 480

# Taille maximale acceptée. Les JPEG sont décodés directement en taille réduite
# (voir build_variants) : même un 200 Mpx (mode haute définition de certains
# téléphones) tient en quelques dizaines de Mo. Les autres formats sont décodés
# en entier (3 octets par pixel), d'où une limite plus basse.
MAX_JPEG_PIXELS = 210_000_000
MAX_OTHER_PIXELS = 60_000_000
# Pillow refuse lui-même au-delà du double : on garde la main sur le message.
Image.MAX_IMAGE_PIXELS = MAX_JPEG_PIXELS


class PhotoRejected(Exception):
    """Photo reconnue mais refusée ; le message est montré au photographe."""


def _resized(img, size, watermark=""):
    copy = img.copy()
    copy.thumbnail((size, size), Image.LANCZOS)
    if watermark:
        draw = ImageDraw.Draw(copy)
        font = ImageFont.load_default(size=max(14, copy.width // 40))
        text = f"© {watermark}"
        w = draw.textlength(text, font=font)
        x, y = copy.width - w - 16, copy.height - font.size - 16
        draw.text((x + 1, y + 1), text, font=font, fill=(0, 0, 0))
        draw.text((x, y), text, font=font, fill=(255, 255, 255))
    buf = io.BytesIO()
    copy.save(buf, "JPEG", quality=82, optimize=True, progressive=True)
    return ContentFile(buf.getvalue())


def check_photo(uploaded):
    """Vérification rapide à l'envoi : la photo se décode jusqu'au bout. Une
    photo coupée par une coupure de réseau est refusée tout de suite, pendant
    que le photographe peut encore la renvoyer. Les JPEG sont décodés en tout
    petit (1/8), ce qui coûte peu ; les autres formats ont déjà été vérifiés
    par detect_media() (img.verify())."""
    try:
        with Image.open(uploaded) as img:
            if img.format == "JPEG":
                img.draft("RGB", (64, 64))
                img.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise PhotoRejected("Photo illisible ou incomplète : renvoyez-la depuis l'appareil.") from exc
    finally:
        uploaded.seek(0)


def build_variants(media, watermark=""):
    """Lève PhotoRejected si la photo ne peut pas être décodée (fichier coupé
    par une coupure de réseau, contenu abîmé)."""
    try:
        with media.original.open("rb") as fh:
            img = Image.open(fh)
            if img.format == "JPEG":
                # Décodage directement à 1/2, 1/4 ou 1/8 de la taille, en
                # restant au-dessus de WEB_SIZE : beaucoup moins de mémoire.
                img.draft("RGB", (WEB_SIZE, WEB_SIZE))
            img = ImageOps.exif_transpose(img).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise PhotoRejected("Photo illisible ou incomplète : renvoyez-la depuis l'appareil.") from exc
    media.web.save("web.jpg", _resized(img, WEB_SIZE, watermark), save=False)
    media.thumb.save("thumb.jpg", _resized(img, THUMB_SIZE), save=False)


# Formats acceptés, reconnus d'après le contenu du fichier (jamais d'après son
# nom ni le type annoncé par le navigateur) : extension et type servis.
IMAGE_FORMATS = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "WEBP": ("webp", "image/webp"), "GIF": ("gif", "image/gif")}
VIDEO_FORMATS = {"mp4": "video/mp4", "mov": "video/quicktime", "m4v": "video/x-m4v", "webm": "video/webm"}
SAFE_TYPES = {mime for _, mime in IMAGE_FORMATS.values()} | set(VIDEO_FORMATS.values())


def detect_media(uploaded):
    """Renvoie ("photo" | "video", extension) d'après les premiers octets du
    fichier, ou None si ce n'est ni une photo ni une vidéo acceptée."""
    try:
        head = uploaded.read(16)
    finally:
        uploaded.seek(0)
    if len(head) >= 12 and head[4:8] == b"ftyp":  # MP4, MOV, M4V (conteneur ISO)
        brand = head[8:12]
        if brand == b"qt  ":
            return "video", "mov"
        if brand.startswith(b"M4V"):
            return "video", "m4v"
        if brand[:3] in (b"hei", b"mif", b"avi"):  # HEIC/AVIF : images, non gérées ici
            return None
        return "video", "mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):  # WebM (Matroska)
        return "video", "webm"
    try:
        with Image.open(uploaded) as img:
            fmt = img.format
            pixels = img.width * img.height
            img.verify()
    except Image.DecompressionBombError:
        raise PhotoRejected("Photo trop grande.")
    except Exception:
        return None
    finally:
        uploaded.seek(0)
    if fmt not in IMAGE_FORMATS:
        return None
    if pixels > (MAX_JPEG_PIXELS if fmt == "JPEG" else MAX_OTHER_PIXELS):
        raise PhotoRejected("Photo trop grande : envoyez-la en JPEG, ou réduisez sa résolution.")
    return "photo", IMAGE_FORMATS[fmt][0]
