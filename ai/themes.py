"""Indices de thème tirés d'une transcription, sans IA.

Trois indices, du plus sûr au plus vague :
- l'annonce du thème par l'orateur (« le thème de notre message ce matin est… »,
  « nous allons méditer sur… ») ;
- les références bibliques citées (« Matthieu chapitre 18, versets 21 à 35 ») ;
- les mots qui reviennent le plus, hors mots outils et vocabulaire de tout culte.

Ils servent à montrer à l'équipe de quoi parle chaque fichier, à guider l'IA et,
quand l'orateur annonce son thème, à le proposer même sans IA.

La transcription automatique écrit les nombres tantôt en chiffres, tantôt en
lettres, et oublie parfois accents et majuscules : tout est comparé en minuscules
sans accents.
"""
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

# --- Normalisation -------------------------------------------------------------


def _fold_char(char):
    lower = char.lower()
    if len(lower) != 1:
        return char
    base = unicodedata.normalize("NFD", lower)[0]
    return {"’": "'", "‘": "'"}.get(base, base)


def fold(text):
    """Minuscules sans accents, caractère pour caractère : les positions restent
    celles du texte d'origine (on peut donc y relire l'extrait trouvé)."""
    return "".join(_fold_char(c) for c in text)


# --- Nombres écrits en lettres ---------------------------------------------------

_NUMBER_WORDS = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
    "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
    "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
    "cent": 100, "cents": 100, "et": 0,
}
_NUMBER_TOKEN = "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
_NUM = rf"(?:\d{{1,3}}|(?:{_NUMBER_TOKEN})(?![a-z])(?:[\s-]+(?:{_NUMBER_TOKEN})(?![a-z]))*)"


def parse_number(text):
    """« 18 », « dix-huit », « quatre-vingt-dix-neuf » → entier (None si ce n'est pas un nombre)."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    current = 0
    for token in re.split(r"[\s-]+", text):
        value = _NUMBER_WORDS.get(token)
        if value is None:
            return None
        if token in ("vingt", "vingts") and current % 100 == 4:
            current += 76  # quatre-vingt
        elif token in ("cent", "cents"):
            current = (current or 1) * 100
        else:
            current += value
    return current or None


# --- Références bibliques --------------------------------------------------------

# (nom affiché, motif sans accents, nom aussi courant ailleurs : exige « chapitre » ou un verset)
_BOOKS = [
    ("Genèse", "genese", False), ("Exode", "exode", True), ("Lévitique", "levitique", False),
    ("Nombres", "nombres", True), ("Deutéronome", "deuteronome", False), ("Josué", "josue", False),
    ("Juges", "juges", True), ("Ruth", "ruth", True), ("Samuel", "samuel", True), ("Rois", "rois", True),
    ("Chroniques", "chroniques", True), ("Esdras", "esdras", False), ("Néhémie", "nehemie", False),
    ("Esther", "esther", True), ("Job", "job", True), ("Psaumes", "psaumes?", False),
    ("Proverbes", "proverbes", False), ("Ecclésiaste", "ecclesiaste", False),
    ("Cantique des cantiques", "cantique des cantiques", False), ("Ésaïe", "esaie|isaie", False),
    ("Jérémie", "jeremie", False), ("Lamentations", "lamentations", True), ("Ézéchiel", "ezechiel", False),
    ("Daniel", "daniel", True), ("Osée", "osee", True), ("Joël", "joel", True), ("Amos", "amos", True),
    ("Abdias", "abdias", False), ("Jonas", "jonas", True), ("Michée", "michee", True), ("Nahum", "nahum", False),
    ("Habacuc", "habacuc", False), ("Sophonie", "sophonie", False), ("Aggée", "aggee", False),
    ("Zacharie", "zacharie", True), ("Malachie", "malachie", False),
    ("Matthieu", "matthieu|mathieu", False), ("Marc", "marc", True), ("Luc", "luc", True), ("Jean", "jean", True),
    ("Actes", "actes(?: des apotres)?", True), ("Romains", "romains", False),
    ("Corinthiens", "corinthiens?", False), ("Galates", "galates?", False), ("Éphésiens", "ephesiens?", False),
    ("Philippiens", "philippiens?", False), ("Colossiens", "colossiens?", False),
    ("Thessaloniciens", "thessaloniciens?", False), ("Timothée", "timothee", True), ("Tite", "tite", True),
    ("Philémon", "philemon", False), ("Hébreux", "hebreux", False), ("Jacques", "jacques", True), ("Pierre", "pierre", True),
    ("Jude", "jude", True), ("Apocalypse", "apocalypse", False),
]
_BOOK_BY_PATTERN = {}
for _name, _pattern, _ambiguous in _BOOKS:
    _BOOK_BY_PATTERN[_pattern] = (_name, _ambiguous)

_ORDINALS = {
    "1": 1, "i": 1, "premier": 1, "premiere": 1, "1er": 1, "1re": 1, "1ere": 1,
    "2": 2, "ii": 2, "deuxieme": 2, "second": 2, "seconde": 2, "2e": 2, "2eme": 2, "2nd": 2, "2nde": 2,
    "3": 3, "iii": 3, "troisieme": 3, "3e": 3, "3eme": 3,
}
_ORDINAL = "|".join(sorted(_ORDINALS, key=len, reverse=True))
_BOOK_ALTERNATION = "|".join(f"(?P<b{i}>{pattern})" for i, (_n, pattern, _a) in enumerate(_BOOKS))

_REFERENCE_RE = re.compile(
    rf"""(?<![a-z0-9])
    (?:(?P<ord>{_ORDINAL})\s+(?:(?:epitre|lettre)\s+(?:de\s+|d'|aux\s+|a\s+)?)?)?
    (?:{_BOOK_ALTERNATION})(?![a-z])
    \s*,?\s*(?:(?:au\s+|le\s+|du\s+)?(?P<chapkw>chapitres?|chap\.?)\s*)?
    (?P<chap>{_NUM})(?![a-z0-9])
    (?:
        (?:\s*[:.]\s*|\s*,\s*(?:au\s+|aux\s+)?(?:versets?\s+|v\.?\s*)?|\s+v\.?\s*
           |\s*,?\s+(?:(?:a\s+partir\s+|depuis\s+)?(?:du|au|aux|des|le|les)\s+)?versets?\s+)
        (?P<v1>{_NUM})(?![a-z0-9])
        (?:\s*(?:-|a|au|jusqu'au|jusqu'a)\s*(?:verset\s+)?(?P<v2>{_NUM})(?![a-z0-9]))?
    |   # « Matthieu 18 21 à 35 » : une simple espace, mais suivie d'une fin de passage
        \s+(?P<v1b>\d{{1,3}})\s*(?:-|a|au)\s*(?P<v2b>\d{{1,3}})(?![a-z0-9])
    )?""",
    re.VERBOSE,
)
_INTRO_BEFORE_RE = re.compile(r"(?:evangile|livre|epitre|lettre|prophete|psaume)\s+(?:de|d'|selon|du|aux|a)\s*$")


@dataclass(frozen=True)
class Reference:
    book: str
    chapter: int
    verse_start: int | None = None
    verse_end: int | None = None
    ordinal: int | None = None

    def __str__(self):
        name = f"{self.ordinal} {self.book}" if self.ordinal else self.book
        text = f"{name} {self.chapter}"
        if self.verse_start:
            text += f":{self.verse_start}"
            if self.verse_end and self.verse_end > self.verse_start:
                text += f"-{self.verse_end}"
        return text


def find_references(text):
    """Références bibliques citées, dans l'ordre où elles apparaissent."""
    folded = fold(text)
    found = []
    for match in _REFERENCE_RE.finditer(folded):
        pattern = next(p for i, (_n, p, _a) in enumerate(_BOOKS) if match.group(f"b{i}"))
        book, ambiguous = _BOOK_BY_PATTERN[pattern]
        chapter = parse_number(match.group("chap"))
        if not chapter or chapter > 150:
            continue
        v1 = match.group("v1") or match.group("v1b")
        v2 = match.group("v2") or match.group("v2b")
        verse_start = parse_number(v1) if v1 else None
        verse_end = parse_number(v2) if v2 else None
        ordinal = _ORDINALS.get(match.group("ord")) if match.group("ord") else None
        if ambiguous and not (
            match.group("chapkw") or verse_start or ordinal or _INTRO_BEFORE_RE.search(folded[: match.start()])
        ):
            continue  # « Marc 3 » sans rien d'autre : sans doute un prénom
        found.append(Reference(book, chapter, verse_start, verse_end, ordinal))
    return found


# --- Annonce du thème ------------------------------------------------------------

_ANNOUNCE_RES = [
    re.compile(
        r"\b(?:le|notre|mon|ce|du) (?:theme|sujet)\b[^.!?;:\n]{0,50}?"
        r"(?:\s*:\s*|\s+(?:est|sera|c'est|s'intitule)\s+|,\s*c'est\s+)"
    ),
    re.compile(
        r"\b(?:le )?titre (?:de|du) (?:mon |ce |notre |la )?(?:message|predication|meditation|enseignement)"
        r"\s*(?:est|c'est|:|,)\s*"
    ),
    re.compile(r"\b(?:message|predication|enseignement|meditation) (?:intitulee?|qui s'intitule|s'intitule)\s*:?\s*"),
    re.compile(
        r"\bnous (?:allons|voulons|aimerions|voudrions|vous proposons de) (?:ensemble )?"
        r"(?:parler|mediter|reflechir|nous arreter|nous pencher|etudier) (?:ensemble )?(?:de |d'|du |des |sur )"
    ),
    re.compile(
        r"\bje (?:voudrais|veux|vais|souhaite|aimerais|desire) (?:ce matin |ce soir |aujourd'hui )?(?:vous )?"
        r"(?:parler|partager|entretenir) (?:avec vous )?(?:ce matin |ce soir |aujourd'hui )?(?:de |d'|du |des |sur )"
    ),
    re.compile(r"\bmeditons (?:ensemble )?(?:sur |le |la )"),
]
_END_OF_CLAUSE = re.compile(r"[.!?;…\n]| (?:et nous|car|parce que|puisque)\b")
_FILLERS = re.compile(r"^(?:eh bien|euh|donc|alors|bien|tout simplement|simplement)[\s,]+")


def find_announcements(text, max_words=12):
    """Thèmes annoncés par l'orateur, du plus explicite au moins explicite."""
    folded = fold(text)
    found = []
    for regex in _ANNOUNCE_RES:
        for match in regex.finditer(folded):
            rest = folded[match.end():]
            end = _END_OF_CLAUSE.search(rest)
            stop = match.end() + (end.start() if end else len(rest))
            phrase = text[match.end():stop]
            phrase = _FILLERS.sub("", phrase.strip(" \t,:«»\"'“”-–"))
            words = phrase.split()
            if len(words) < 1 or len(words) > max_words * 2:
                continue
            phrase = " ".join(words[:max_words]).strip(" ,:«»\"'“”")
            if len(phrase) < 4:
                continue
            phrase = phrase[0].upper() + phrase[1:]
            if fold(phrase) not in {fold(p) for p in found}:
                found.append(phrase)
    return found


# --- Mots-clés ---------------------------------------------------------------------

_STOPWORDS = set(
    """
    a ai aie aient aies ait alors as au aucun aucune aupres aussi autre autres aux avaient avais avait avant avec
    avez aviez avions avoir avons ayant beaucoup bien bon bonne c ca car ce ceci cela celle celles celui cependant
    certain certaine certains ces cet cette ceux chacun chaque chez ci comme comment contre d dans de dedans dehors
    depuis des deja devant devrait dire disait dit doit donc dont du elle elles en encore entre es est et etaient
    etais etait etant ete etes etre eu eux fait faire fais faisait faut fois font furent fut grand grande ici il
    ils j je jusqu jusque l la le les leur leurs lors lorsque lui m ma mais me meme memes mes moi moins mon n ne
    ni non nos notre nous on ont ou oui par parce pas peu peut peuvent plus plutot pour pourquoi pouvez pouvons
    puis qu quand que quel quelle quelles quels qui quoi s sa sans se sera serait seront ses si sien soi soient
    soit son sont sous suis sur t ta tant te tes toi ton toujours tous tout toute toutes tres trop tu un une unes
    uns va vais vas venir vers veut veux vient voila voici vont vos votre vous vu y deux trois quatre cinq six sept
    huit neuf dix vingt cent premier premiere aujourd hui maintenant alors ainsi ensuite enfin voir vraiment
    chose choses quelque quelques rien tout fait dites disons allons allez aller avez savez savoir sais sait
    pouvoir vouloir devons devez doit doivent faut falloir peux pourrait pourrons voulez voulons veulent dis
    viens venez vient vu voyez voyons regardez ecoutez lisons lire lu lit lisez dite dits donne donner donnons
    mettre met mis prendre prend pris passe passer ete etre etes sommes serons serez ceux celle cela ca oh ah
    euh ben hein ok merci bienvenue bonjour bonsoir amen alleluia hallelujah dieu seigneur jesus christ
    eglise frere freres sœur sœurs soeur soeurs bien aimes aime matin soir culte ce jour parole bible verset
    versets chapitre chapitres texte passage moment temps vie annee annees gens personne personnes homme hommes
    soyez soyons sois devait devais devaient devra devrait pouvait pourrait voulait voulut lundi mardi mercredi
    jeudi vendredi samedi dimanche janvier fevrier mars avril mai juin juillet aout septembre octobre novembre
    decembre semaine prochain prochaine bonne heure heures minute minutes ensemble chaque autres beaucoup
    """.split()
)
_WORD_RE = re.compile(r"[a-zœæ]+")
_SUFFIXES = (
    "issements", "issement", "ations", "ation", "ements", "ement", "ateurs", "ateur", "iques", "ique",
    "ances", "ance", "ences", "ence", "ables", "able", "ions", "aient", "ait", "ais", "ant", "ent", "iez",
    "ons", "eront", "erons", "eras", "era", "erez", "ez", "er", "ees", "ee", "es", "e", "s", "x",
)


def _stem(word):
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    if len(word) > 4 and word[-1] == word[-2] and word[-1] not in "aeiou":
        word = word[:-1]  # « pardonn(er) » et « pardon » se rejoignent
    return word


_BOOK_WORDS = {w for _n, pattern, _a in _BOOKS for w in re.findall(r"[a-z]+", pattern)}


def find_keywords(text, limit=8):
    """Mots les plus fréquents (forme la plus courante de chaque famille de mots)."""
    folded = fold(text)
    families = Counter()
    forms = {}
    total = 0
    for match in _WORD_RE.finditer(folded):
        word = match.group()
        total += 1
        if len(word) < 3 or word in _STOPWORDS or word in _BOOK_WORDS or word in _NUMBER_WORDS:
            continue
        family = _stem(word)
        families[family] += 1
        forms.setdefault(family, Counter())[text[match.start():match.end()].lower()] += 1
    min_count = 2 if total >= 150 else 1
    keywords = []
    for family, count in families.most_common():
        if count < min_count or len(keywords) >= limit:
            break
        keywords.append(forms[family].most_common(1)[0][0])
    return keywords


# --- Synthèse ----------------------------------------------------------------------


@dataclass
class ThemeHints:
    announcements: list = field(default_factory=list)
    references: list = field(default_factory=list)  # [(référence, nombre de citations)]
    keywords: list = field(default_factory=list)
    word_count: int = 0
    speech_seconds: float | None = None

    @property
    def announced_theme(self):
        return self.announcements[0] if self.announcements else ""

    def reference_list(self, limit=6):
        return [ref for ref, _count in self.references[:limit]]

    def to_dict(self):
        return {
            "annonces": self.announcements,
            "references": [{"ref": ref, "citations": count} for ref, count in self.references],
            "mots_cles": self.keywords,
            "nb_mots": self.word_count,
            "parole_s": self.speech_seconds,
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            announcements=list(data.get("annonces") or []),
            references=[(item["ref"], item.get("citations", 1)) for item in data.get("references") or []],
            keywords=list(data.get("mots_cles") or []),
            word_count=data.get("nb_mots") or 0,
            speech_seconds=data.get("parole_s"),
        )

    def prompt_lines(self):
        """Ce que l'on transmet à l'IA, présenté comme des indices à vérifier."""
        lines = []
        if self.announcements:
            lines.append("Thème qui semble annoncé par l'orateur : " + " / ".join(self.announcements[:3]))
        if self.references:
            lines.append("Références bibliques repérées : " + ", ".join(self.reference_list()))
        if self.keywords:
            lines.append("Mots qui reviennent le plus : " + ", ".join(self.keywords))
        return lines


def analyze(text, segments=None):
    """Indices de thème d'une transcription (et de ses segments horodatés, s'il y en a)."""
    references = Counter()
    order = {}
    for ref in find_references(text):
        key = str(ref)
        references[key] += 1
        order.setdefault(key, len(order))
    speech_seconds = None
    if segments:
        speech_seconds = round(sum(max(0.0, s["end"] - s["start"]) for s in segments if s.get("text")), 1)
    return ThemeHints(
        announcements=find_announcements(text),
        references=sorted(references.items(), key=lambda item: (-item[1], order[item[0]])),
        keywords=find_keywords(text),
        word_count=len(_WORD_RE.findall(fold(text))),
        speech_seconds=speech_seconds,
    )
