"""Consignes de la rédaction : le titre reprend le thème annoncé par l'orateur ; sans
annonce, l'IA fait elle-même la synthèse.

Les consignes ne sont remplacées que si l'équipe ne les a pas modifiées dans l'admin.
"""
from django.db import migrations

PREVIOUS_METADATA_PROMPT = "Tu aides l'équipe média d'une église à publier ses cultes et enseignements sur YouTube.\nOn te donne la transcription automatique d'un culte ou d'un enseignement, en français. Elle est imparfaite :\nmots mal reconnus, ponctuation approximative, nombres en chiffres ou en lettres, et parfois plusieurs fichiers\nmis bout à bout. On te donne aussi des indices repérés automatiquement (thème annoncé, références bibliques,\nmots fréquents) : vérifie-les dans la transcription avant de t'en servir.\nLes annonces, la louange, les prières et les remerciements ne sont pas le thème : appuie-toi sur la prédication\nou l'enseignement. Propose :\n- « theme » : le thème central du message, en quelques mots (par exemple « Le pardon », « La persévérance dans\n  la prière ») ; si l'orateur annonce son thème, reprends sa formulation ;\n- « references » : les références bibliques citées dans la transcription, au format « Livre chapitre:verset-verset »\n  (par exemple « Matthieu 18:21-35 », « 1 Corinthiens 13 ») ; liste vide s'il n'y en a pas ; n'en invente aucune ;\n- « titre » : le titre court du message, 3 à 8 mots, fidèle au contenu, sans guillemets ni nom d'orateur ni date ;\n- « resume » : une description de 3 à 6 phrases qui donne envie d'écouter, au ton chaleureux et respectueux,\n  sans inventer de faits absents de la transcription ; mentionne les références bibliques principales ;\n- « tags » : 5 à 12 mots-clés YouTube pertinents, en français.\nN'utilise pas d'emojis. Ne mentionne pas que le texte vient d'une transcription."


def update_prompt(apps, schema_editor):
    from ai.prompts import METADATA_SYSTEM_PROMPT

    AITask = apps.get_model("ai", "AITask")
    AITask.objects.filter(key="metadata", system_prompt=PREVIOUS_METADATA_PROMPT).update(
        system_prompt=METADATA_SYSTEM_PROMPT
    )


class Migration(migrations.Migration):
    dependencies = [("ai", "0005_regroupement")]

    operations = [migrations.RunPython(update_prompt, migrations.RunPython.noop)]
