import datetime

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from .models import Asset, ProductionTemplate
from .patterns import render_title


class RenderTitleTests(SimpleTestCase):
    PATTERN = "{titre} | {orateur} | Culte du {date}"

    def test_all_values(self):
        title = render_title(self.PATTERN, titre="La foi qui agit", orateur="Pasteur Jean", date=datetime.date(2026, 12, 6))
        self.assertEqual(title, "La foi qui agit | Pasteur Jean | Culte du 6 décembre 2026")

    def test_missing_values_drop_their_part(self):
        self.assertEqual(render_title(self.PATTERN, titre="La foi qui agit"), "La foi qui agit")
        self.assertEqual(
            render_title(self.PATTERN, titre="La foi", date=datetime.date(2026, 1, 4)), "La foi | Culte du 4 janvier 2026"
        )

    def test_unknown_variables_are_blank(self):
        self.assertEqual(render_title("{titre} | {serie}", titre="Grâce"), "Grâce")

    def test_youtube_limit(self):
        title = render_title(self.PATTERN, titre="mot " * 40, orateur="Pasteur Jean")
        self.assertLessEqual(len(title), 100)
        self.assertTrue(title.endswith("…"))


class ModelValidationTests(TestCase):
    def test_text_asset_needs_content(self):
        with self.assertRaises(ValidationError):
            Asset(name="Pied", kind=Asset.Kind.TEXT).full_clean()
        Asset(name="Pied", kind=Asset.Kind.TEXT, content="Abonnez-vous").full_clean()

    def test_file_asset_needs_file(self):
        with self.assertRaises(ValidationError):
            Asset(name="Logo", kind=Asset.Kind.LOGO).full_clean()

    def test_template_short_bounds(self):
        with self.assertRaises(ValidationError):
            ProductionTemplate(name="T", shorts_duration_max=200).full_clean()
        with self.assertRaises(ValidationError):
            ProductionTemplate(name="T", shorts_count_min=6, shorts_count_max=5).full_clean()
        ProductionTemplate(name="T").full_clean()
