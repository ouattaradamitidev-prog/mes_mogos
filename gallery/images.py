"""Versions allégées des photos (affichage mobile) et filigrane optionnel.

En production, ce traitement et la conversion des vidéos (FFmpeg, plusieurs
qualités) passent dans des tâches Celery.
"""

import io

from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont, ImageOps

WEB_SIZE = 1600
THUMB_SIZE = 480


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


def build_variants(media, watermark=""):
    with media.original.open("rb") as fh:
        img = Image.open(fh)
        img = ImageOps.exif_transpose(img).convert("RGB")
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
            img.verify()
    except Exception:
        return None
    finally:
        uploaded.seek(0)
    if fmt in IMAGE_FORMATS:
        return "photo", IMAGE_FORMATS[fmt][0]
    return None
