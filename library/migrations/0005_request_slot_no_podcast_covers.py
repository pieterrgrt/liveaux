from django.db import migrations, models


def clear_podcast_covers(apps, schema_editor):
    """Apple allows its artwork for promoting what's in its store only, so liveaux no longer keeps it."""
    Item = apps.get_model("library", "Item")
    Item.objects.filter(source="itunes").update(cover=None, cover_type="", cover_url="")


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0004_wikipedia_credit"),
    ]

    operations = [
        migrations.CreateModel(
            name="RequestSlot",
            fields=[
                ("name", models.CharField(max_length=40, primary_key=True, serialize=False)),
                ("next_at", models.DateTimeField()),
            ],
        ),
        migrations.RunPython(clear_podcast_covers, migrations.RunPython.noop),
    ]
