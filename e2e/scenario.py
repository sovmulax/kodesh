"""Scénario du test de bout en bout : deux dépôts tels qu'une équipe média les enverrait.

Dépôt « culte » (dimanche 6 décembre 2026) :
- trois fichiers du téléphone de salle, coupés par deux arrêts et relances :
  accueil et louange (surtout de la musique), prédication 1re partie, 2e partie et annonces ;
- la prédication captée par le téléphone pupitre, reçue par WhatsApp, et le même fichier
  envoyé une seconde fois (doublon exact) ;
- un message vocal de la chorale reçu la veille, glissé par erreur dans le dépôt.

Dépôt « étude » (mercredi 9 décembre 2026) : deux fichiers numérotés d'un téléphone ;
l'orateur ne dit jamais « le thème est… » : il faut le retrouver dans ce qu'il dit.

Pour chaque phrase : ce qui est dit (synthèse vocale) et ce qu'une transcription
automatique en rend, avec ses défauts habituels (accents et orthographe des noms
propres, ponctuation, nombres en chiffres, phrase fantôme dans la musique). Le
moteur de transcription simulé (e2e.fakes) renvoie ce second texte ; avec le vrai
Whisper (KODESH_E2E_WHISPER=1), seul l'audio compte.

Les textes bibliques cités suivent la traduction Louis Segond (1910, domaine public).
Personnes et église sont fictives.
"""
import datetime
from dataclasses import dataclass, field

# Voix eSpeak NG (variantes de la voix française) et débit en mots par minute.
VOICES = {
    "esther": ("fr+f3", 165),  # maîtresse de cérémonie
    "pasteur": ("fr+m3", 150),  # pasteur Samuel Kouadio
    "ruth": ("fr+f2", 170),  # responsable de la chorale
    "paul": ("fr+m1", 155),  # diacre Paul Mensah
}


@dataclass(frozen=True)
class Line:
    voice: str
    said: str
    heard: str = ""  # vide : la transcription rend exactement ce qui est dit

    @property
    def transcript(self):
        return self.heard or self.said


@dataclass(frozen=True)
class Music:
    seconds: float
    heard: str = ""  # phrase « entendue » par la transcription dans la musique


@dataclass(frozen=True)
class Pause:
    seconds: float


@dataclass
class AudioFile:
    name: str
    device: str  # "salle" (téléphone de salle, .m4a) ou "pupitre" (message vocal WhatsApp, .opus)
    parts: list
    recorded_at: datetime.datetime | None = None  # métadonnée creation_time écrite par le téléphone
    same_as: str = ""  # doublon exact d'un autre fichier
    parts_from: tuple = field(default_factory=tuple)  # reprend les parties d'autres fichiers


ACCUEIL = [
    Line(
        "esther",
        "Bonjour église ! Soyez les bienvenus dans la maison du Seigneur en ce dimanche 6 décembre.",
        "Bonjour Église, soyez les bienvenus dans la maison du Seigneur en ce dimanche 6 décembre.",
    ),
    Line(
        "esther",
        "Nous allons commencer notre culte par un temps de louange avec frère Jonathan et toute l'équipe.",
    ),
    Line("esther", "Levons-nous et chantons ensemble à la gloire de notre Dieu."),
    Music(28, heard="Sous-titres réalisés par la communauté d'Amara.org"),
    Line("esther", "Amen ! Vous pouvez vous asseoir. Merci à l'équipe de louange.", "Amen. Vous pouvez vous asseoir. Merci à l'équipe de louange."),
]

PREDICATION_1 = [
    Line("pasteur", "Merci sœur Esther. Que Dieu vous bénisse."),
    Line(
        "pasteur",
        "Le thème de notre message ce matin est : pardonner comme Dieu nous a pardonné.",
        "Le thème de notre message ce matin est pardonner comme Dieu nous a pardonné.",
    ),
    Line(
        "pasteur",
        "Ouvrons nos bibles dans Matthieu, chapitre 18, versets 21 à 35.",
        "Ouvrons nos bibles dans Mathieu chapitre 18 versets 21 à 35.",
    ),
    Line(
        "pasteur",
        "Alors Pierre s'approcha de Jésus, et lui dit : Seigneur, combien de fois pardonnerai-je à mon frère, "
        "lorsqu'il péchera contre moi ? Sera-ce jusqu'à sept fois ?",
        "Alors Pierre s'approcha de Jésus et lui dit, Seigneur, combien de fois pardonnerais-je à mon frère "
        "lorsqu'il péchera contre moi ? Sera-ce jusqu'à 7 fois ?",
    ),
    Line(
        "pasteur",
        "Jésus lui dit : Je ne te dis pas jusqu'à sept fois, mais jusqu'à soixante-dix fois sept fois.",
        "Jésus lui dit, je ne te dis pas jusqu'à 7 fois, mais jusqu'à 70 fois 7 fois.",
    ),
    Line(
        "pasteur",
        "Pierre pensait être généreux. Sept fois, c'était déjà beaucoup. Mais Jésus lui répond que le pardon "
        "ne se compte pas. Le pardon n'est pas une comptabilité.",
    ),
    Line(
        "pasteur",
        "Jésus raconte alors la parabole du serviteur impitoyable. Un roi voulut faire rendre compte à ses "
        "serviteurs. On lui en amena un qui devait dix mille talents.",
        "Jésus raconte alors la parabole du serviteur impitoyable. Un roi voulut faire rendre compte à ses "
        "serviteurs. On lui en amena un qui devait 10 000 talents.",
    ),
    Line(
        "pasteur",
        "Une dette immense, impossible à rembourser. Le serviteur supplia, et le roi, ému de compassion, "
        "le laissa aller, et lui remit la dette.",
    ),
    Line(
        "pasteur",
        "Mais ce serviteur, à peine sorti, rencontra un de ses compagnons qui lui devait cent deniers. "
        "Il le saisit à la gorge et lui dit : paie ce que tu dois !",
        "Mais ce serviteur, à peine sorti, rencontra un de ses compagnons qui lui devait 100 deniers. "
        "Il le saisit à la gorge et lui dit, paye ce que tu dois.",
    ),
]

PREDICATION_2 = [
    Line(
        "pasteur",
        "Mes frères et sœurs, nous sommes ce premier serviteur. Dieu nous a remis une dette que nous ne pouvions "
        "pas payer. Comment pourrions-nous refuser de pardonner à notre frère une dette de cent deniers ?",
        "Mes frères et sœurs, nous sommes ce premier serviteur. Dieu nous a remis une dette que nous ne pouvions "
        "pas payer. Comment pourrions-nous refuser de pardonner à notre frère une dette de 100 deniers ?",
    ),
    Line(
        "pasteur",
        "L'apôtre Paul le dit clairement dans Éphésiens, chapitre 4, verset 32 : soyez bons les uns envers les "
        "autres, compatissants, vous pardonnant réciproquement, comme Dieu vous a pardonné en Christ.",
        "L'apôtre Paul le dit clairement dans Ephésiens chapitre 4 verset 32. Soyez bons les uns envers les "
        "autres, compatissants, vous pardonnant réciproquement comme Dieu vous a pardonné en Christ.",
    ),
    Line(
        "pasteur",
        "Et dans Colossiens 3, verset 13 : de même que Christ vous a pardonné, pardonnez-vous aussi.",
        "Et dans Colossien 3 verset 13, de même que Christ vous a pardonné, pardonnez-vous aussi.",
    ),
    Line(
        "pasteur",
        "Pardonner ne veut pas dire oublier, ni dire que le mal n'était pas grave. Pardonner, c'est remettre la "
        "dette entre les mains de Dieu, renoncer à se venger, et laisser Dieu guérir la blessure.",
    ),
    Line(
        "pasteur",
        "Peut-être que quelqu'un ici porte une rancune depuis des années. Un parent, un conjoint, un ami. "
        "Aujourd'hui, le Seigneur vous invite à pardonner, comme il vous a pardonné.",
    ),
    Line(
        "pasteur",
        "Prions ensemble. Seigneur, merci pour ton pardon immense. Donne-nous la force de pardonner à notre tour. "
        "Au nom de Jésus. Amen.",
    ),
]

INVITATION = [
    Line("esther", "J'invite maintenant le pasteur Samuel Kouadio à venir nous apporter la parole de Dieu."),
]

ANNONCES = [
    Line("esther", "Merci pasteur Kouadio. Quelques annonces pour la semaine."),
    Line(
        "esther",
        "Mercredi à dix-neuf heures, étude biblique avec le diacre Paul Mensah.",
        "Mercredi à 19h, étude biblique avec le diacre Paul Mensah.",
    ),
    Line(
        "esther",
        "Dimanche prochain, nous accueillerons les nouveaux membres. Bonne semaine à tous, et que Dieu vous bénisse.",
    ),
]

CHORALE = [
    Line(
        "ruth",
        "Bonsoir à tous les choristes. Petit rappel : la répétition de samedi est avancée à quinze heures, "
        "dans la salle annexe.",
        "Bonsoir à tous les choristes. Petit rappel, la répétition de samedi est avancée à 15h dans la salle annexe.",
    ),
    Line(
        "ruth",
        "Merci d'apprendre les paroles du nouveau chant et d'apporter vos partitions. Ceux qui ne peuvent pas "
        "venir à la répétition, prévenez-moi avant vendredi. Bonne soirée !",
        "Merci d'apprendre les paroles du nouveau chant et d'apporter vos partitions. Ceux qui ne peuvent pas "
        "venir à la répétition, prévenez-moi avant vendredi. Bonne soirée.",
    ),
]

ETUDE_1 = [
    Line("paul", "Bonsoir à tous. Merci d'être venus malgré la pluie."),
    Line(
        "paul",
        "Ce soir, ouvrons ensemble l'évangile selon Matthieu, au chapitre 6, à partir du verset 5.",
        "Ce soir, ouvrons ensemble l'évangile selon Matthieu au chapitre 6 à partir du verset 5.",
    ),
    Line(
        "paul",
        "Lorsque vous priez, ne soyez pas comme les hypocrites, qui aiment à prier debout dans les synagogues "
        "et aux coins des rues, pour être vus des hommes.",
    ),
    Line(
        "paul",
        "Mais quand tu pries, entre dans ta chambre, ferme ta porte, et prie ton Père qui est là dans le lieu "
        "secret ; et ton Père, qui voit dans le secret, te le rendra.",
        "Mais quand tu pries, entre dans ta chambre, ferme ta porte et prie ton père qui est là dans le lieu "
        "secret. Et ton père, qui voit dans le secret, te le rendra.",
    ),
    Line(
        "paul",
        "Jésus ne nous demande pas de faire de beaux discours. Il nous invite à une relation. Prier, ce n'est "
        "pas réciter des formules, c'est parler à notre Père.",
        "Jésus ne nous demande pas de faire de beaux discours. Il nous invite à une relation. Prier, ce n'est "
        "pas réciter des formules, c'est parler à notre père.",
    ),
    Line(
        "paul",
        "En priant, ne multipliez pas de vaines paroles, comme les païens, qui s'imaginent qu'à force de "
        "paroles ils seront exaucés. Votre Père sait de quoi vous avez besoin, avant que vous le lui demandiez.",
    ),
]

ETUDE_2 = [
    Line(
        "paul",
        "Voici donc comment vous devez prier : Notre Père qui es aux cieux ! Que ton nom soit sanctifié ; "
        "que ton règne vienne ; que ta volonté soit faite sur la terre comme au ciel.",
        "Voici donc comment vous devez prier. Notre Père qui est aux cieux, que ton nom soit sanctifié, "
        "que ton règne vienne, que ta volonté soit faite sur la terre comme au ciel.",
    ),
    Line(
        "paul",
        "Remarquez l'ordre de cette prière. D'abord Dieu : son nom, son règne, sa volonté. Ensuite nos besoins : "
        "le pain de ce jour, le pardon, la délivrance. La prière remet chaque chose à sa place.",
    ),
    Line(
        "paul",
        "Jésus lui-même se retirait pour prier. Dans Luc, chapitre 5, verset 16, il est écrit qu'il se retirait "
        "dans les déserts, et priait. Si le Fils de Dieu avait besoin de prier, combien plus nous.",
        "Jésus lui-même se retirait pour prier. Dans Luc chapitre 5 verset 16, il est écrit qu'il se retirait "
        "dans les déserts et priait. Si le fils de Dieu avait besoin de prier, combien plus nous.",
    ),
    Line(
        "paul",
        "Cette semaine, je vous propose un exercice : chaque jour, dix minutes seul avec le Père, porte fermée, "
        "téléphone éteint. Notez ce que Dieu met sur votre cœur, et nous le partagerons mercredi prochain. Prions.",
        "Cette semaine, je vous propose un exercice. Chaque jour, 10 minutes seul avec le père, porte fermée, "
        "téléphone éteint. Notez ce que Dieu met sur votre cœur et nous le partagerons mercredi prochain. Prions.",
    ),
]

_CULTE_DAY = datetime.datetime(2026, 12, 6)

CULTE_FILES = [
    AudioFile("20261206_095812.m4a", "salle", ACCUEIL, recorded_at=_CULTE_DAY.replace(hour=9, minute=58, second=12)),
    AudioFile(
        "20261206_101640.m4a", "salle", [*INVITATION, Pause(1.0), *PREDICATION_1],
        recorded_at=_CULTE_DAY.replace(hour=10, minute=16, second=40),
    ),
    AudioFile(
        "20261206_103955.m4a", "salle", [*PREDICATION_2, Pause(1.5), *ANNONCES],
        recorded_at=_CULTE_DAY.replace(hour=10, minute=39, second=55),
    ),
    AudioFile("PTT-20261206-WA0007.opus", "pupitre", [*PREDICATION_1, Pause(0.8), *PREDICATION_2]),
    AudioFile("AUD-20261206-WA0008.opus", "pupitre", [], same_as="PTT-20261206-WA0007.opus"),
    AudioFile("PTT-20261205-WA0003.opus", "pupitre", CHORALE),
]

ETUDE_FILES = [
    AudioFile("Enregistrement 12.m4a", "salle", ETUDE_1, recorded_at=datetime.datetime(2026, 12, 9, 19, 2, 10)),
    AudioFile("Enregistrement 13.m4a", "salle", ETUDE_2, recorded_at=datetime.datetime(2026, 12, 9, 19, 31, 45)),
]

ALL_FILES = [*CULTE_FILES, *ETUDE_FILES]

# Ce qu'une IA bien réglée répond à chaque dépôt : rejoué par le faux OpenRouter
# quand la vraie IA n'est pas disponible.
AI_ANSWERS = {
    "culte": {
        "theme": "Pardonner comme Dieu nous a pardonné",
        "references": ["Matthieu 18:21-35", "Éphésiens 4:32", "Colossiens 3:13"],
        "titre": "Pardonner sans compter",
        "resume": (
            "Combien de fois faut-il pardonner ? À travers la parabole du serviteur impitoyable (Matthieu 18:21-35), "
            "ce message rappelle que Dieu nous a remis une dette immense, impossible à rembourser. Celui qui a été "
            "pardonné est appelé à pardonner à son tour, comme le disent Éphésiens 4:32 et Colossiens 3:13. "
            "Pardonner n'est pas oublier : c'est remettre la dette entre les mains de Dieu et le laisser guérir la "
            "blessure."
        ),
        "tags": ["pardon", "parabole du serviteur impitoyable", "Matthieu 18", "prédication", "réconciliation",
                 "vie chrétienne", "rancune"],
    },
    "etude": {
        "theme": "La prière dans le secret",
        "references": ["Matthieu 6:5-13", "Luc 5:16"],
        "titre": "Prier le Père dans le secret",
        "resume": (
            "Prier, ce n'est pas réciter des formules mais parler à notre Père. En méditant Matthieu 6:5-13, "
            "cette étude biblique montre comment Jésus nous invite à une relation vraie, loin des regards, et "
            "comment le Notre Père remet chaque chose à sa place : d'abord Dieu, ensuite nos besoins. Avec "
            "l'exemple de Jésus qui se retirait pour prier (Luc 5:16) et un exercice simple pour la semaine."
        ),
        "tags": ["prière", "Notre Père", "Matthieu 6", "étude biblique", "vie de prière", "relation avec Dieu"],
    },
}


def answer_key(prompt):
    """Reconnaît le dépôt dont parle une requête à l'IA (pour le faux OpenRouter)."""
    if "Matthieu 18" in prompt or "pardon" in prompt.lower() and "serviteur" in prompt.lower():
        return "culte"
    if "Matthieu 6" in prompt or "Notre Père" in prompt:
        return "etude"
    return None
