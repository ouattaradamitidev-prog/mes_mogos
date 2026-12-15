"""Génération des cartons d'invitation (PNG et PDF) avec Pillow.

Deux cas :
- l'organisateur a envoyé SON carton (Event.custom_card) : on part de son
  image et on y pose le QR code personnel de l'invité, et éventuellement son
  nom et son nombre de places, aux positions choisies ;
- sinon, on dessine le carton à partir d'un modèle (style chic, pagne, festif,
  sobre) avec le nom, les places, les cérémonies et le QR code.

En production, cette génération passe dans une tâche Celery et le résultat est
mis en cache ; pour le MVP elle est faite à la demande.
"""

import hashlib
import io
import os
import random
import time
from pathlib import Path

import qrcode
from django.conf import settings
from django.core.cache import caches
from django.utils import formats
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

W, H = 1240, 1748  # A5 à 150 dpi
MARGIN = 90

FONT_DIRS = [
    Path(settings.BASE_DIR) / "static" / "fonts",
    Path("C:/Windows/Fonts"),
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
]
SERIF = ["PlayfairDisplay-Regular.ttf", "georgia.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"]
SERIF_BOLD = ["PlayfairDisplay-Bold.ttf", "georgiab.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf"]
SANS = ["Inter-Regular.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
SANS_BOLD = ["Inter-Bold.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"]


def _font(candidates, size):
    for folder in FONT_DIRS:
        for name in candidates:
            path = folder / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def _rgb(hex_color, fallback="#222222"):
    try:
        return ImageColor.getrgb(hex_color)
    except ValueError:
        return ImageColor.getrgb(fallback)


def _wrap(draw, text, font, max_width):
    words, lines, line = text.split(), [], ""
    for word in words:
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=font) <= max_width:
            line = test
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines or [""]


def _center(draw, y, text, font, fill, max_width=W - 2 * MARGIN, spacing=1.25):
    for line in _wrap(draw, text, font, max_width):
        w = draw.textlength(line, font=font)
        draw.text(((W - w) / 2, y), line, font=font, fill=fill)
        y += int(font.size * spacing)
    return y


def _ornaments(img, draw, style, accent, ink, seed):
    if style == "chic":
        draw.rectangle([40, 40, W - 40, H - 40], outline=accent, width=4)
        draw.rectangle([56, 56, W - 56, H - 56], outline=accent, width=1)
    elif style == "pagne":
        # Bandes de motifs géométriques en haut et en bas, façon pagne.
        band = 70
        for y0 in (0, H - band):
            draw.rectangle([0, y0, W, y0 + band], fill=accent)
            step = 70
            for i, x in enumerate(range(0, W + step, step)):
                color = ink if i % 2 else (255, 255, 255)
                draw.polygon([(x, y0 + band), (x + step / 2, y0 + 8), (x + step, y0 + band)], fill=color)
                draw.ellipse([x + step / 2 - 6, y0 + band - 22, x + step / 2 + 6, y0 + band - 10], fill=accent)
    elif style == "festif":
        rnd = random.Random(seed)
        palette = [accent, ink, (240, 180, 40), (230, 90, 120), (60, 170, 160)]
        for _ in range(90):
            x, y = rnd.randint(0, W), rnd.choice([rnd.randint(0, 260), rnd.randint(H - 260, H)])
            r = rnd.randint(5, 14)
            draw.ellipse([x - r, y - r, x + r, y + r], fill=rnd.choice(palette))
    else:  # sobre
        draw.rectangle([50, 50, W - 50, H - 50], outline=ink, width=2)


def _qr_image(payload, size, ink):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color=ink, back_color="white").convert("RGB")
    return img.resize((size, size), Image.NEAREST)


def _ceremony_details(ceremony):
    lines, when = [], []
    if ceremony.date:
        when.append(formats.date_format(ceremony.date, "l j F Y").capitalize())
    if ceremony.time:
        when.append(ceremony.time.strftime("%Hh%M"))
    if when:
        lines.append(" à ".join(when))
    if ceremony.venue:
        lines.append(ceremony.venue)
    return lines


MAX_SIDE = 2480  # au-delà, l'image envoyée est réduite (A4 à 300 dpi)
MIN_QR = 220  # px : en dessous, le QR code devient difficile à scanner


def load_custom_card(event):
    with event.custom_card.open("rb") as fh:
        img = Image.open(fh)
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            flat = Image.new("RGB", img.size, (255, 255, 255))
            flat.paste(img, mask=img.split()[-1])
            img = flat
        else:
            img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return img


def _render_custom(guest, event):
    img = load_custom_card(event)
    w, h = img.size
    draw = ImageDraw.Draw(img)

    if event.print_guest_name:
        color = _rgb(event.name_color)
        font = _font(SERIF_BOLD, max(14, int(w * event.name_size / 100)))
        small = _font(SANS, max(12, int(font.size * 0.5)))
        lines = _wrap(draw, guest.name, font, w * 0.9)
        places = "1 place" if guest.seats == 1 else f"{guest.seats} places"
        if guest.table:
            places += f" · Table {guest.table}"
        total = len(lines) * int(font.size * 1.2) + int(small.size * 1.4)
        y = h * event.name_y / 100 - total / 2
        cx = w * event.name_x / 100
        for line in lines:
            draw.text((cx - draw.textlength(line, font=font) / 2, y), line, font=font, fill=color)
            y += int(font.size * 1.2)
        draw.text((cx - draw.textlength(places, font=small) / 2, y), places, font=small, fill=color)

    if event.plan.qr_codes:
        size = max(MIN_QR, int(w * event.qr_size / 100))
        size = min(size, w, h)
        qr = _qr_image(guest.qr_payload, size, (0, 0, 0))
        x = int(w * event.qr_x / 100 - size / 2)
        y = int(h * event.qr_y / 100 - size / 2)
        img.paste(qr, (max(0, min(x, w - size)), max(0, min(y, h - size))))

    if not event.plan.hide_branding:
        font = _font(SANS, max(12, w // 70))
        text = f"Créé avec {settings.PLATFORM_NAME}"
        tw = draw.textlength(text, font=font)
        pad = font.size // 2
        box = [w - tw - 3 * pad, h - font.size - 3 * pad, w - pad, h - pad]
        draw.rounded_rectangle(box, radius=pad, fill=(255, 255, 255))
        draw.text((box[0] + pad, box[1] + pad // 2), text, font=font, fill=(90, 90, 90))
    return img


def render_card(guest, ceremonies=None):
    """Renvoie l'image PIL du carton de cet invité. `ceremonies` permet
    l'aperçu avec un invité fictif (non enregistré)."""
    event = guest.event
    if event.custom_card:
        return _render_custom(guest, event)
    if ceremonies is None:
        ceremonies = guest.ceremonies.order_by("order", "date", "time")
    template = event.card_template
    style = template.style if template else ("sobre" if event.is_funeral else "chic")
    background = _rgb(template.background if template else "#FFFFFF", "#FFFFFF")
    ink = _rgb(template.ink if template else "#222222")
    accent = _rgb(event.primary_color or (template.accent if template else "#B8860B"))
    vocab = event.vocabulary

    img = Image.new("RGB", (W, H), background)
    draw = ImageDraw.Draw(img)
    _ornaments(img, draw, style, accent, ink, seed=guest.qr_token)

    has_qr = event.plan.qr_codes
    y = 150 if (event.cover or has_qr) else 260
    if event.cover:
        try:
            with event.cover.open("rb") as fh:
                cover = Image.open(fh).convert("RGB")
                cover = ImageOps.fit(cover, (W - 2 * MARGIN - 40, 420))
            img.paste(cover, (MARGIN + 20, y))
            y += 420 + 50
        except (OSError, ValueError):
            pass

    y = _center(draw, y, event.title, _font(SERIF_BOLD, 84), accent)
    y += 50
    y = _center(draw, y, vocab["invite_verb"], _font(SERIF, 42), ink)
    y += 16
    y = _center(draw, y, guest.name, _font(SERIF_BOLD, 72), ink)
    places = "1 place" if guest.seats == 1 else f"{guest.seats} places"
    if guest.table:
        places += f" · Table {guest.table}"
    y = _center(draw, y + 14, places, _font(SANS, 34), ink)
    y += 60

    name_font, detail_font = _font(SERIF_BOLD, 42), _font(SANS, 30)
    for ceremony in ceremonies:
        draw.line([(W / 2 - 60, y), (W / 2 + 60, y)], fill=accent, width=2)
        y += 24
        y = _center(draw, y, ceremony.name, name_font, accent)
        for detail in _ceremony_details(ceremony):
            y = _center(draw, y, detail, detail_font, ink)
        y += 28

    if has_qr:
        size = 360
        qr_y = max(y + 40, H - size - 230)
        qr = _qr_image(guest.qr_payload, size, ink)
        img.paste(qr, ((W - size) // 2, qr_y))
        _center(draw, qr_y + size + 16, "À présenter à l'entrée", _font(SANS, 26), ink)

    if not event.plan.hide_branding:
        _center(draw, H - 120, f"Créé avec {settings.PLATFORM_NAME}", _font(SANS, 22), ink)
    return img


def to_png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def to_pdf(img):
    buf = io.BytesIO()
    # Résolution choisie pour que le carton tienne sur une page A5/A4.
    img.save(buf, "PDF", resolution=max(150.0, max(img.size) / 8.27))
    return buf.getvalue()


# Changer ce numéro quand le dessin des cartons change : les cartons déjà
# gardés en cache seront recalculés.
CARD_VERSION = 1
CARD_CACHE_SECONDS = 6 * 3600


def _file_state(field):
    if not field:
        return None
    try:
        return (field.name, field.size, field.storage.get_modified_time(field.name).timestamp())
    except (OSError, NotImplementedError, ValueError):
        return (field.name, None, None)


def _fields(obj):
    return [(f.attname, getattr(obj, f.attname)) for f in obj._meta.concrete_fields] if obj else None


# Champs de l'invité qui apparaissent sur le carton. Les autres (téléphone
# lié, date d'ouverture, SMS des photos…) changent sans rien changer au
# dessin : ils ne doivent pas le faire recalculer.
GUEST_CARD_FIELDS = ("pk", "name", "companions", "table", "qr_token")


def card_fingerprint(guest):
    """Tout ce dont dépend le dessin d'un carton : l'invité (ce qui s'en
    affiche), l'événement, ses cérémonies, le modèle et les images. Si l'un
    change, l'empreinte change et le carton est recalculé."""
    event = guest.event
    state = repr((
        CARD_VERSION,
        [(f, getattr(guest, f)) for f in GUEST_CARD_FIELDS],
        _fields(event),
        _fields(event.plan),
        _fields(event.card_template),
        [_fields(c) for c in guest.ceremonies.order_by("pk")],
        _file_state(event.cover),
        _file_state(event.custom_card),
    ))
    return hashlib.sha256(state.encode()).hexdigest()


def purge_card_cache():
    """Efface du disque les cartons gardés depuis plus de CARD_CACHE_SECONDS.
    Le cache n'efface un carton périmé que s'il est redemandé : sans ce
    ménage (purge_expired, chaque nuit), les cartons d'un événement archivé,
    avec nom et QR code, resteraient sur le disque. Renvoie le nombre
    effacé."""
    location = settings.CACHES["cards"]["LOCATION"]
    limit = time.time() - CARD_CACHE_SECONDS
    removed = 0
    try:
        entries = list(os.scandir(location))
    except FileNotFoundError:
        return 0
    for entry in entries:
        if entry.name.endswith(".djcache") and entry.stat().st_mtime < limit:
            try:
                os.remove(entry.path)
                removed += 1
            except FileNotFoundError:
                pass
    return removed


def _cached(kind, guest, render):
    """Un carton coûte environ 0,5 s de calcul : il est gardé en cache tant
    que rien de ce dont il dépend n'a changé. Le cache « cards » est sur
    disque, partagé par tous les processus du serveur."""
    key = f"card:{kind}:{card_fingerprint(guest)}"
    data = caches["cards"].get(key)
    if data is None:
        data = render()
        caches["cards"].set(key, data, CARD_CACHE_SECONDS)
    return data


def card_png(guest):
    return _cached("png", guest, lambda: to_png(render_card(guest)))


def card_pdf(guest):
    return _cached("pdf", guest, lambda: to_pdf(render_card(guest)))
