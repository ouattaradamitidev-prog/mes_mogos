"""Génération des cartons d'invitation (PNG et PDF) avec Pillow.

Chaque modèle de carton a un "style" (chic, pagne, festif, sobre) qui décide
des ornements. Le nom de l'invité, son nombre de places, ses cérémonies et son
QR code personnel s'inscrivent automatiquement.

En production, cette génération passe dans une tâche Celery et le résultat est
mis en cache ; pour le MVP elle est faite à la demande.
"""

import io
import random
from pathlib import Path

import qrcode
from django.conf import settings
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


def render_card(guest):
    """Renvoie l'image PIL du carton de cet invité."""
    event = guest.event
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
    for ceremony in guest.ceremonies.order_by("order", "date", "time"):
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


def card_png(guest):
    buf = io.BytesIO()
    render_card(guest).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def card_pdf(guest):
    buf = io.BytesIO()
    render_card(guest).save(buf, "PDF", resolution=150.0)
    return buf.getvalue()
