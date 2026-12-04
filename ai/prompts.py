"""Consignes par défaut et schémas de réponse. Les consignes sont copiées en base à
l'installation (migration) puis modifiables dans l'admin ; les schémas restent dans le code."""

METADATA_SYSTEM_PROMPT = """Tu aides l'équipe média d'une église à publier ses cultes et enseignements sur YouTube.
À partir de la transcription (en français, produite automatiquement et donc imparfaite), propose :
- « titre » : le titre court du message, 3 à 8 mots, fidèle au contenu, sans guillemets ni nom d'orateur ni date ;
- « resume » : une description de 3 à 6 phrases qui donne envie d'écouter, au ton chaleureux et respectueux,
  sans inventer de faits absents de la transcription ; mentionne les références bibliques citées s'il y en a ;
- « tags » : 5 à 12 mots-clés YouTube pertinents, en français.
N'utilise pas d'emojis. Ne mentionne pas que le texte vient d'une transcription."""

METADATA_SCHEMA = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "resume": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titre", "resume", "tags"],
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
}
