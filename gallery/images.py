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


def is_image(uploaded):
    try:
        with Image.open(uploaded) as img:
            img.verify()
        return True
    except Exception:
        return False
    finally:
        uploaded.seek(0)
