from django.db import migrations

CREDIT = "From Wikipedia (CC BY-SA 4.0)."


def take_credit_out(apps, schema_editor):
    """The credit used to be the last paragraph of the description; now the page and the feed add it themselves."""
    Item = apps.get_model("library", "Item")
    for item in Item.objects.filter(source="wikidata", description__endswith=CREDIT).only("pk", "description"):
        item.description = item.description.removesuffix(CREDIT).rstrip()
        item.save(update_fields=["description"])


def put_credit_back(apps, schema_editor):
    Item = apps.get_model("library", "Item")
    for item in Item.objects.filter(source="wikidata").exclude(description="").only("pk", "description"):
        item.description = f"{item.description}\n\n{CREDIT}"
        item.save(update_fields=["description"])


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0003_free_sources"),
    ]

    operations = [
        migrations.RunPython(take_credit_out, put_credit_back),
    ]
