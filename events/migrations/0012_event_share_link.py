"""Lien commun de l'événement : partagé à tous les invités, seuls les
numéros de la liste y reçoivent leur carton."""

import secrets

import django.db.models.deletion
from django.db import migrations, models

import events.models


def fill_share_tokens(apps, schema_editor):
    Event = apps.get_model("events", "Event")
    for event in Event.objects.only("pk").iterator():
        Event.objects.filter(pk=event.pk).update(share_token=secrets.token_urlsafe(16))


class Migration(migrations.Migration):
    dependencies = [("events", "0011_personal_guest_links")]

    operations = [
        migrations.AddField(model_name="event", name="share_token", field=models.CharField(max_length=32, null=True)),
        migrations.RunPython(fill_share_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="event",
            name="share_token",
            field=models.CharField(default=events.models.new_link_token, max_length=32, unique=True),
        ),
        migrations.CreateModel(
            name="JoinFailure",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ip", models.GenericIPAddressField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="+", to="events.event"
                    ),
                ),
            ],
            options={"verbose_name": "numéro refusé sur le lien commun"},
        ),
    ]
