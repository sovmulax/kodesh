"""Consignes par défaut et schémas de réponse. Les consignes sont copiées en base à
l'installation (migration) puis modifiables dans l'admin ; les schémas restent dans le code."""

METADATA_SYSTEM_PROMPT = """Tu aides l'équipe média d'une église à publier ses cultes et enseignements sur YouTube.
On te donne la transcription automatique d'un culte ou d'un enseignement, en français. Elle est imparfaite :
mots mal reconnus, ponctuation approximative, nombres en chiffres ou en lettres, et parfois plusieurs fichiers
mis bout à bout. On te donne aussi des indices repérés automatiquement (thème annoncé, références bibliques,
mots fréquents) : vérifie-les dans la transcription avant de t'en servir.
Les annonces, la louange, les prières et les remerciements ne sont pas le thème : appuie-toi sur la prédication
ou l'enseignement. Propose :
- « theme » : le thème central du message, en quelques mots (par exemple « Le pardon », « La persévérance dans
  la prière ») ; si l'orateur annonce son thème, reprends sa formulation ;
- « references » : les références bibliques citées dans la transcription, au format « Livre chapitre:verset-verset »
  (par exemple « Matthieu 18:21-35 », « 1 Corinthiens 13 ») ; liste vide s'il n'y en a pas ; n'en invente aucune ;
- « titre » : le titre court du message, 3 à 8 mots, fidèle au contenu, sans guillemets ni nom d'orateur ni date ;
- « resume » : une description de 3 à 6 phrases qui donne envie d'écouter, au ton chaleureux et respectueux,
  sans inventer de faits absents de la transcription ; mentionne les références bibliques principales ;
- « tags » : 5 à 12 mots-clés YouTube pertinents, en français.
N'utilise pas d'emojis. Ne mentionne pas que le texte vient d'une transcription."""

METADATA_SCHEMA = {
    "type": "object",
    "properties": {
        "theme": {"type": "string"},
        "references": {"type": "array", "items": {"type": "string"}},
        "titre": {"type": "string"},
        "resume": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["theme", "references", "titre", "resume", "tags"],
    "additionalProperties": False,
}

SHORTS_SYSTEM_PROMPT = """Tu repères dans un culte ou un enseignement les meilleurs passages à publier en Shorts YouTube.
On te donne la transcription découpée en segments horodatés en secondes.
Choisis des passages qui :
- contiennent une idée complète et compréhensible sans le reste du message ;
- commencent au début d'une phrase et se terminent à la fin d'une phrase ;
- sont forts : une exhortation, une image marquante, une vérité clairement énoncée, un témoignage.
Évite les annonces, les remerciements, les passages chantés et les prières très longues.
Pour chaque passage, donne « debut » et « fin » en secondes (en t'alignant sur les segments),
un « titre » accrocheur de moins de 70 caractères et une « raison » d'une phrase.
Respecte le nombre et la durée de passages demandés."""

SHORTS_SCHEMA = {
    "type": "object",
    "properties": {
        "extraits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "debut": {"type": "number"},
                    "fin": {"type": "number"},
                    "titre": {"type": "string"},
                    "raison": {"type": "string"},
                },
                "required": ["debut", "fin", "titre", "raison"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["extraits"],
    "additionalProperties": False,
}

DEFAULT_TASKS = {
    "metadata": {"system_prompt": METADATA_SYSTEM_PROMPT, "temperature": 0.4, "max_output_tokens": 1500},
    "shorts": {"system_prompt": SHORTS_SYSTEM_PROMPT, "temperature": 0.3, "max_output_tokens": 2000},
    # Transcription : le modèle ne reçoit que l'audio, ni consignes ni limite de réponse.
    "transcription": {"system_prompt": "", "temperature": 0.0, "max_output_tokens": 0},
}
