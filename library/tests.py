import datetime
import re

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


class AdminIconsTests(SimpleTestCase):
    """Les icônes recolorées de static/admin/img/ doivent suivre Django et la palette."""

    def test_icons_are_up_to_date(self):
        from .admin_theme import OUTPUT_DIR, build_icons

        for filename, svg in build_icons().items():
            with self.subTest(filename):
                self.assertEqual(
                    (OUTPUT_DIR / filename).read_text(encoding="utf-8"),
                    svg,
                    "Icônes à régénérer : python manage.py recolor_admin_icons",
                )

    def test_icons_use_the_palette(self):
        from .admin_theme import build_icons, palette

        colors = set(palette().values()) | {"#ffffff"}
        for filename, svg in build_icons().items():
            with self.subTest(filename):
                used = {color.lower() for color in re.findall(r"#[0-9a-fA-F]{6}\b", svg)}
                self.assertLessEqual(used, colors)


class IntroOutroAudioTests(TestCase):
    def test_an_audio_needs_the_video_it_goes_with(self):
        from django.core.exceptions import ValidationError

        jingle = Asset.objects.create(name="Jingle", kind=Asset.Kind.JINGLE, file="assets/jingle.mp3")
        template = ProductionTemplate(name="Culte", outro_audio=jingle)
        with self.assertRaises(ValidationError) as caught:
            template.full_clean()
        self.assertIn("outro_audio", caught.exception.message_dict)

    def test_the_preview_shows_which_sound_goes_with_the_intro(self):
        from django.urls import reverse

        from productions.tests import factories

        intro = Asset.objects.create(name="Intro 2026", kind=Asset.Kind.INTRO, file="assets/intro.mp4")
        music = Asset.objects.create(name="Louange douce", kind=Asset.Kind.MUSIC, file="assets/louange.mp3")
        template = ProductionTemplate.objects.create(name="Culte", intro=intro, intro_audio=music)
        self.client.force_login(factories.member())
        page = self.client.get(reverse("library:template_preview", args=[template.pk]))
        self.assertContains(page, "Son : Louange douce")


class TemplatePreviewTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        from django.core.files.base import ContentFile
        from django.test import override_settings

        from productions.tests import factories

        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.member = factories.member()
        logo = Asset(name="Logo de l'église", kind=Asset.Kind.LOGO)
        logo.file.save("logo.png", ContentFile(b"png"), save=False)
        logo.save()
        intro = Asset(name="Intro 2026", kind=Asset.Kind.INTRO)
        intro.file.save("intro.mp4", ContentFile(b"mp4"), save=False)
        intro.save()
        footer = Asset.objects.create(name="Pied", kind=Asset.Kind.TEXT, content="Retrouvez-nous sur kodesh.example.org")
        self.template = ProductionTemplate.objects.create(
            name="Culte", logo=logo, intro=intro, description_footer=footer, logo_position="bottom_left",
            visual_style=ProductionTemplate.VisualStyle.WAVEFORM, fixed_tags="Église de la Grâce",
        )
        self.factories = factories

    def test_template_list_and_preview(self):
        from django.urls import reverse

        self.client.force_login(self.member)
        page = self.client.get(reverse("library:template_list"))
        self.assertContains(page, reverse("library:template_preview", args=[self.template.pk]))
        page = self.client.get(self.template.get_absolute_url())
        self.assertContains(page, "Déroulé de la vidéo")
        self.assertContains(page, "<video", msg_prefix="l'intro se regarde")
        self.assertContains(page, 'class="frame-logo logo-bottom_left"')
        self.assertContains(page, 'class="waveform"')
        self.assertContains(page, "Aucune outro")
        self.assertContains(page, "Retrouvez-nous sur kodesh.example.org")
        self.assertContains(page, "La grâce qui relève", msg_prefix="exemple de titre")
        self.assertContains(page, "Église de la Grâce")

    def test_preview_with_a_video_uses_its_information(self):
        from django.urls import reverse

        video = self.factories.video(user=self.member, tpl=self.template, title="Pardonner comme Dieu",
                                     description="Un message sur le pardon.", tags="pardon, grâce")
        self.client.force_login(self.member)
        page = self.client.get(reverse("productions:video_preview", args=[video.pk]))
        self.assertContains(page, "Pardonner comme Dieu")
        self.assertContains(page, "Un message sur le pardon.")
        self.assertNotContains(page, "La grâce qui relève")

    def test_login_required(self):
        page = self.client.get(self.template.get_absolute_url())
        self.assertEqual(page.status_code, 302)
