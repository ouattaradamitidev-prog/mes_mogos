"""Invités sans compte : chaque invité reçoit un lien personnel, lié au
premier téléphone qui l'ouvre. L'inscription publique (mode « lien ouvert »,
cérémonies ouvertes à l'inscription) et le rattachement à un compte
disparaissent ; le numéro de l'invité devient facultatif."""

import secrets

from django.db import migrations, models

import events.models


def fill_link_tokens(apps, schema_editor):
    Guest = apps.get_model("events", "Guest")
    for guest in Guest.objects.only("pk").iterator():
        Guest.objects.filter(pk=guest.pk).update(link_token=secrets.token_urlsafe(16))


class Migration(migrations.Migration):
    dependencies = [("events", "0010_max_companions_limit")]

    operations = [
        migrations.AddField(
            model_name="guest",
            name="link_token",
            field=models.CharField(max_length=32, null=True),
        ),
        migrations.RunPython(fill_link_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="guest",
            name="link_token",
            field=models.CharField(default=events.models.new_link_token, max_length=32, unique=True),
        ),
        migrations.AddField(
            model_name="guest",
            name="device_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="guest",
            name="opened_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="ouvert le"),
        ),
        migrations.RemoveConstraint(model_name="guest", name="guest_unique_phone_per_event"),
        migrations.AlterField(
            model_name="guest",
            name="phone",
            field=models.CharField(blank=True, max_length=20, verbose_name="téléphone"),
        ),
        migrations.AddConstraint(
            model_name="guest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("phone", ""), _negated=True),
                fields=("event", "phone"),
                name="guest_unique_phone_per_event",
            ),
        ),
        migrations.RemoveField(model_name="guest", name="user"),
        migrations.RemoveField(model_name="guest", name="added_by_organizer"),
        migrations.RemoveField(model_name="event", name="invite_mode"),
        migrations.RemoveField(model_name="ceremony", name="open_registration"),
    ]
