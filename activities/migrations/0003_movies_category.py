from django.db import migrations


def add_movies_category(apps, schema_editor):
    Category = apps.get_model("activities", "Category")
    Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})


class Migration(migrations.Migration):
    dependencies = [("activities", "0002_default_categories")]

    operations = [migrations.RunPython(add_movies_category, migrations.RunPython.noop)]
