"""Formules et modèles de cartons de départ (cahier des charges, décembre 2026).
Les prix restent à valider auprès de vrais organisateurs : modifiables dans
l'admin."""

from django.db import migrations

PLANS = [
    dict(code="decouverte", name="Découverte", price=0, max_guests=50, max_ceremonies=1, order=0),
    dict(code="essentiel", name="Essentiel", price=15000, max_guests=200, qr_codes=True, order=1),
    dict(
        code="premium", name="Premium", price=35000, max_guests=500, qr_codes=True, gallery=True,
        storage_gb=20, retention_months=6, sms_reminders=True, order=2,
    ),
    dict(
        code="prestige", name="Prestige", price=75000, max_guests=None, qr_codes=True, gallery=True, video=True,
        storage_gb=100, retention_months=12, sms_reminders=True, custom_slug=True, hide_branding=True, order=3,
    ),
]

TEMPLATES = [
    ("Mariage chic", "mariage", "chic", "#FFFDF8", "#2B2B2B", "#B8860B"),
    ("Mariage pagne", "mariage", "pagne", "#FFF7EC", "#3A2416", "#D35400"),
    ("Mariage épuré", "mariage", "sobre", "#FFFFFF", "#222222", "#7A1F3D"),
    ("Anniversaire festif", "anniversaire", "festif", "#FFFFFF", "#1F2A44", "#E4572E"),
    ("Anniversaire chic", "anniversaire", "chic", "#14161F", "#F5F0E6", "#D4AF37"),
    ("Baptême doux", "bapteme", "chic", "#F7FAFF", "#23324D", "#6C9BD2"),
    ("Baptême pagne", "bapteme", "pagne", "#FFFBF2", "#2E2A24", "#2E8B57"),
    ("Funérailles sobre", "funerailles", "sobre", "#FFFFFF", "#1A1A1A", "#4A4A4A"),
    ("Funérailles ivoire", "funerailles", "sobre", "#F6F3EC", "#2A2A2A", "#5B4A3A"),
    ("Événement professionnel", "autre", "sobre", "#FFFFFF", "#1C2333", "#1F6FEB"),
    ("Soirée festive", "autre", "festif", "#101418", "#F2F2F2", "#F4B400"),
]


def seed(apps, schema_editor):
    Plan = apps.get_model("events", "Plan")
    CardTemplate = apps.get_model("events", "CardTemplate")
    for data in PLANS:
        data = dict(data)
        code = data.pop("code")
        Plan.objects.update_or_create(code=code, defaults=data)
    for name, event_type, style, bg, ink, accent in TEMPLATES:
        CardTemplate.objects.get_or_create(
            name=name, event_type=event_type, defaults=dict(style=style, background=bg, ink=ink, accent=accent)
        )


class Migration(migrations.Migration):
    dependencies = [("events", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
