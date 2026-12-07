"""Statistiques : production des vidéos et consommation de l'IA."""
import datetime
from decimal import Decimal

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ai.models import AIUsage
from productions import stats
from productions.models import SourceFile, Video, VideoEvent
from productions.templatetags.kodesh import dollars, heures, nombre

from . import factories

NOW = timezone.make_aware(datetime.datetime(2026, 12, 7, 12, 0))


class FormatTests(SimpleTestCase):
    def test_money_numbers_and_hours(self):
        self.assertEqual([dollars(v) for v in (0, None, Decimal("1.021926"), Decimal("0.003360"))],
                         ["0 $", "0 $", "1,02 $", "0,0034 $"])
        self.assertEqual(nombre(147826), "147 826")
        self.assertEqual([heures(v) for v in (40877, 300, 0)], ["11 h 21 min", "5 min", "0 min"])


class PeriodTests(TestCase):
    def test_periods_and_their_months(self):
        month = stats.period("mois", now=NOW)
        self.assertEqual(month.start.date(), datetime.date(2026, 12, 1))
        self.assertEqual(len(month.months), stats.MIN_MONTHS)
        year = stats.period("12mois", now=NOW)
        self.assertEqual([m.date() for m in (year.months[0], year.months[-1])],
                         [datetime.date(2026, 1, 1), datetime.date(2026, 12, 1)])
        self.assertEqual(stats.period("n'importe quoi", now=NOW).key, stats.DEFAULT_PERIOD)
        self.assertIsNone(stats.period("tout", now=NOW).start)


class StatsTests(TestCase):
    def setUp(self):
        self.admin = factories.administrator()

    def at(self, model, pk, moment):
        model.objects.filter(pk=pk).update(created_at=moment)

    def test_production(self):
        published = factories.video(user=self.admin, status=Video.Status.PUBLISHED)
        self.at(Video, published.pk, NOW - datetime.timedelta(days=20))
        event = VideoEvent.objects.create(video=published, action=VideoEvent.Action.PUBLISHED)
        self.at(VideoEvent, event.pk, NOW - datetime.timedelta(days=16))
        self.at(Video, factories.video(user=self.admin).pk, NOW)
        SourceFile.objects.create(batch=published.batch, video=published, file="sources/a.m4a", original_name="a",
                                  duration_seconds=5400)
        for action in (VideoEvent.Action.RENDER_FINISHED, VideoEvent.Action.RENDER_FINISHED,
                       VideoEvent.Action.RENDER_FINISHED, VideoEvent.Action.RENDER_FAILED):
            VideoEvent.objects.create(video=published, action=action)

        data = stats.production(stats.period("12mois", now=NOW))
        self.assertEqual((data["videos_created"], data["videos_published"]), (2, 1))
        self.assertEqual(data["median_days"], 4.0)
        self.assertEqual(data["deposited_seconds"], 5400)
        self.assertEqual(data["render_success"], 75)
        pipeline = {row["status"]: row["count"] for row in data["pipeline"]}
        self.assertEqual((pipeline["published"], pipeline["to_validate"]), (1, 1))
        december = data["chart"]["columns"][-1]
        self.assertEqual([s["value"] for s in december["segments"]], [1, 0], "créées en décembre, publiée en novembre")
        self.assertEqual([s["value"] for s in data["chart"]["columns"][-2]["segments"]], [1, 1])

    @override_settings(AI_MONTHLY_BUDGET=2)
    def test_ai_consumption(self):
        video = factories.video(user=self.admin, title="Le bon berger")
        rows = [
            ("transcription", "openai/whisper-large-v3", "0.90", 0, 0, 3600, NOW - datetime.timedelta(days=2)),
            ("metadata", "google/gemma", "0.004", 12000, 800, None, NOW - datetime.timedelta(days=3)),
            ("shorts", "google/gemma", "0.006", 10000, 600, None, NOW - datetime.timedelta(days=40)),
            ("metadata", "google/gemma", "0.5", 9000, 500, None, NOW - datetime.timedelta(days=500)),
            ("metadata", "simulation/redacteur", None, 9000, 500, None, NOW - datetime.timedelta(days=1)),
        ]
        for task, model, cost, prompt, completion, audio, moment in rows:
            usage = AIUsage.objects.create(video=video, task_key=task, model=model, prompt_tokens=prompt,
                                           completion_tokens=completion, audio_seconds=audio,
                                           cost=Decimal(cost) if cost else None)
            self.at(AIUsage, usage.pk, moment)
        VideoEvent.objects.create(video=video, action=VideoEvent.Action.AI_FAILED)

        data = stats.ai(stats.period("12mois", now=NOW), now=NOW)
        self.assertEqual(data["cost"], Decimal("0.910"), "ni l'année dernière, ni l'IA simulée")
        self.assertEqual((data["requests"], data["prompt_tokens"], data["simulated"]), (3, 22000, 1))
        self.assertEqual(data["audio_seconds"], 3600)
        tasks = {t["key"]: t for t in data["tasks"]}
        self.assertEqual((tasks["transcription"]["cost"], tasks["transcription"]["share"]), (Decimal("0.90"), 99))
        self.assertEqual(tasks["grouping"]["requests"], 0)
        self.assertEqual([row["model"] for row in data["models"]], ["openai/whisper-large-v3", "google/gemma"])
        self.assertEqual(data["top_videos"][0]["name"], "Le bon berger")
        self.assertEqual(data["month_cost"], Decimal("0.904"))
        self.assertEqual(data["budget_share"], 45)
        self.assertEqual(data["failures"], 1)
        december = data["chart"]["columns"][-1]
        self.assertEqual([float(s["value"]) for s in december["segments"]], [0.9, 0.004, 0, 0])


class StatsPageTests(TestCase):
    def test_only_for_administrators(self):
        self.client.force_login(factories.member())
        self.assertEqual(self.client.get(reverse("productions:statistics")).status_code, 403)

    def test_the_page(self):
        admin = factories.administrator()
        AIUsage.objects.create(task_key="metadata", model="google/gemma", cost=Decimal("0.0123"))
        self.client.force_login(admin)
        page = self.client.get(reverse("productions:statistics") + "?periode=mois")
        self.assertContains(page, "Dépense sur la période")
        self.assertContains(page, "0,01 $")
        self.assertContains(page, 'aria-current="true">Ce mois-ci')
        self.assertContains(page, 'href="/statistiques/"')
        self.assertContains(page, "AI_MONTHLY_BUDGET")
