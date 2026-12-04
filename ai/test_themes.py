from django.test import SimpleTestCase

from . import themes
from .services import merge_references
from .transcription import clean_segments


class ReferenceTests(SimpleTestCase):
    def refs(self, text):
        return [str(ref) for ref in themes.find_references(text)]

    def test_spoken_and_written_forms(self):
        cases = {
            "Ouvrons nos bibles dans Matthieu, chapitre 18, versets 21 à 35.": ["Matthieu 18:21-35"],
            "Ouvrons nos bibles dans Mathieu chapitre 18 versets 21 à 35.": ["Matthieu 18:21-35"],
            "lisons mathieu 18 21 a 35": ["Matthieu 18:21-35"],
            "l'évangile selon Matthieu au chapitre 6 à partir du verset 5": ["Matthieu 6:5"],
            "Jean 3.16 et Jean 3:16": ["Jean 3:16", "Jean 3:16"],
            "Ephésiens chapitre 4 verset 32": ["Éphésiens 4:32"],
            "Colossien 3 verset 13": ["Colossiens 3:13"],
            "La première épître de Jean, chapitre 1, verset 9": ["1 Jean 1:9"],
            "deuxième lettre aux Corinthiens chapitre 5 verset 17": ["2 Corinthiens 5:17"],
            "Romains 8 puis le Psaume 23": ["Romains 8", "Psaumes 23"],
            "Matthieu dix-huit, verset vingt-deux": ["Matthieu 18:22"],
            "Ésaïe 53, versets 4 à 6": ["Ésaïe 53:4-6"],
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.refs(text), expected)

    def test_first_names_are_not_references(self):
        for text in ("Marc 3 fois", "Il avait 18 ans", "Jean 2 enfants", "Pierre 3 a 5 ans", "l'exode 2026"):
            with self.subTest(text):
                self.assertEqual(self.refs(text), [])

    def test_number_words(self):
        self.assertEqual(themes.parse_number("quatre-vingt-dix-neuf"), 99)
        self.assertEqual(themes.parse_number("soixante dix"), 70)
        self.assertEqual(themes.parse_number("vingt et un"), 21)
        self.assertEqual(themes.parse_number("cent cinquante"), 150)
        self.assertIsNone(themes.parse_number("versets"))


class AnnouncementTests(SimpleTestCase):
    def test_ways_of_announcing_a_theme(self):
        cases = {
            "Le thème de notre message ce matin est pardonner comme Dieu nous a pardonné. Ouvrons":
                "Pardonner comme Dieu nous a pardonné",
            "Ce soir, nous allons méditer sur la prière qui change les choses.": "La prière qui change les choses",
            "Je voudrais vous parler ce matin de la persévérance dans l'épreuve.": "La persévérance dans l'épreuve",
            "Le sujet de cette soirée, c'est la fidélité de Dieu.": "La fidélité de Dieu",
            "Mon message s'intitule « Sept fois soixante-dix fois ».": "Sept fois soixante-dix fois",
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(themes.find_announcements(text)[0], expected)

    def test_nothing_announced(self):
        self.assertEqual(themes.find_announcements("Bonsoir à tous, ouvrons Matthieu 6. Prier, c'est parler au Père."), [])


class KeywordTests(SimpleTestCase):
    def test_word_families_and_stopwords(self):
        text = ("Le pardon. Pardonner à son frère. Il faut pardonner, car Dieu nous a pardonnés. "
                "Mes frères et sœurs, le Seigneur pardonne. La dette, la dette immense.")
        keywords = themes.find_keywords(text)
        self.assertEqual(keywords[0], "pardonner")
        self.assertIn("dette", keywords)
        for word in ("sœurs", "seigneur", "dieu", "frère"):
            self.assertNotIn(word, keywords)

    def test_hints_round_trip_and_prompt(self):
        hints = themes.analyze(
            "Le thème de ce matin est la grâce. Lisons Romains 5, verset 20. La grâce, toujours la grâce.",
            [{"start": 0, "end": 4.5, "text": "…"}, {"start": 5, "end": 7, "text": "…"}],
        )
        self.assertEqual(hints.announced_theme, "La grâce")
        self.assertEqual(hints.speech_seconds, 6.5)
        again = themes.ThemeHints.from_dict(hints.to_dict())
        self.assertEqual(again, hints)
        lines = hints.prompt_lines()
        self.assertIn("Thème qui semble annoncé par l'orateur : La grâce", lines)
        self.assertIn("Références bibliques repérées : Romains 5:20", lines)


class CleanSegmentsTests(SimpleTestCase):
    def test_phantom_phrases_and_loops_are_removed(self):
        segments = [
            {"start": 0, "end": 2, "text": "Bonjour église."},
            {"start": 10, "end": 13, "text": "Sous-titres réalisés par la communauté d'Amara.org"},
            {"start": 14, "end": 15, "text": "Sous-titrage ST' 501"},
            {"start": 16, "end": 17, "text": "Merci d'avoir regardé cette vidéo !"},
            {"start": 18, "end": 19, "text": "♪♪"},
            {"start": 20, "end": 21, "text": "Alléluia."},
            {"start": 21, "end": 22, "text": "Alléluia."},
            {"start": 22, "end": 23, "text": "Alléluia."},
            {"start": 23, "end": 24, "text": "Alléluia."},
            {"start": 30, "end": 32, "text": "Merci d'avoir regardé ce direct, à dimanche prochain."},
        ]
        kept = [s["text"] for s in clean_segments(segments)]
        self.assertEqual(
            kept,
            ["Bonjour église.", "Alléluia.", "Alléluia.", "Merci d'avoir regardé ce direct, à dimanche prochain."],
        )


class MergeReferencesTests(SimpleTestCase):
    def test_ai_references_are_normalized_and_may_be_more_precise(self):
        merged = merge_references(
            ["Matthieu 6:5", "Luc 5:16"], ["Matthieu 6:5-13", "Luc 5:16", "Mt 6", "Jean chapitre 3 verset 16"]
        )
        self.assertEqual(merged, ["Matthieu 6:5-13", "Luc 5:16", "Jean 3:16"])

    def test_a_reference_is_never_narrowed(self):
        self.assertEqual(merge_references(["Matthieu 18:21-35"], ["Matthieu 18:22"]), ["Matthieu 18:21-35"])
