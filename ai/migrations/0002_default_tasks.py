"""Installe les deux tâches d'IA avec leurs consignes par défaut (modifiables ensuite dans l'admin)."""
from django.db import migrations


def create_default_tasks(apps, schema_editor):
    from ai.prompts import DEFAULT_TASKS

    AITask = apps.get_model("ai", "AITask")
    for key, values in DEFAULT_TASKS.items():
        AITask.objects.get_or_create(key=key, defaults=values)


class Migration(migrations.Migration):
    dependencies = [("ai", "0001_initial")]

    operations = [migrations.RunPython(create_default_tasks, migrations.RunPython.noop)]
