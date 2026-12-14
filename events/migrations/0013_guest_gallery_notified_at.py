from django.db import migrations, models
from django.utils import timezone


def mark_already_notified(apps, schema_editor):
    """Invités des galeries déjà publiées : prévenus à la publication, par
    l'ancien envoi direct. La nouvelle tâche ne doit pas les prévenir encore."""
    Guest = apps.get_model("events", "Guest")
    Guest.objects.filter(event__gallery_first_published_at__isnull=False).update(gallery_notified_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("events", "0012_event_share_link")]

    operations = [
        migrations.AddField(
            model_name="guest",
            name="gallery_notified_at",
            field=models.DateTimeField(blank=True, editable=False, null=True, verbose_name="prévenu des photos le"),
        ),
        migrations.RunPython(mark_already_notified, migrations.RunPython.noop),
    ]
