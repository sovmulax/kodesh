"""Nouvelles consignes de la rédaction : l'IA retrouve aussi le thème et les références bibliques.

Les consignes ne sont remplacées que si l'équipe ne les a pas modifiées dans l'admin.
"""
from django.db import migrations, models

PREVIOUS_METADATA_PROMPT = (
    "Tu aides l'équipe média d'une église à publier ses cultes et enseignements sur YouTube.\nÀ partir de la transcription (en français, produite automatiquement et donc imparfaite), propose :\n- « titre » : le titre court du message, 3 à 8 mots, fidèle au contenu, sans guillemets ni nom d'orateur ni date ;\n- « resume » : une description de 3 à 6 phrases qui donne envie d'écouter, au ton chaleureux et respectueux,\n  sans inventer de faits absents de la transcription ; mentionne les références bibliques citées s'il y en a ;\n- « tags » : 5 à 12 mots-clés YouTube pertinents, en français.\nN'utilise pas d'emojis. Ne mentionne pas que le texte vient d'une transcription."
)


def update_prompt(apps, schema_editor):
    from ai.prompts import METADATA_SYSTEM_PROMPT

    AITask = apps.get_model("ai", "AITask")
    AITask.objects.filter(key="metadata", system_prompt=PREVIOUS_METADATA_PROMPT).update(
        system_prompt=METADATA_SYSTEM_PROMPT
    )


class Migration(migrations.Migration):
    dependencies = [("ai", "0002_default_tasks")]

    operations = [
        migrations.AlterField(
            model_name="aitask",
            name="key",
            field=models.CharField(
                choices=[("metadata", "Thème, titre, description et tags"), ("shorts", "Extraits pour les Shorts")],
                max_length=32,
                unique=True,
                verbose_name="tâche",
            ),
        ),
        migrations.AlterField(
            model_name="aiusage",
            name="task_key",
            field=models.CharField(
                choices=[("metadata", "Thème, titre, description et tags"), ("shorts", "Extraits pour les Shorts")],
                max_length=32,
                verbose_name="tâche",
            ),
        ),
        migrations.RunPython(update_prompt, migrations.RunPython.noop),
    ]
