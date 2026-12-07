from django.core.exceptions import PermissionDenied
from django.test import TestCase

from productions import workflow
from productions.models import Gap, Video

from . import factories

S = Video.Status


class WorkflowTests(TestCase):
    def setUp(self):
        self.member = factories.member()
        self.admin = factories.administrator()
        self.video = factories.video(user=self.member, title="La foi qui agit")

    def set_status(self, status, **fields):
        Video.objects.filter(pk=self.video.pk).update(status=status, **fields)
        self.video.refresh_from_db()

    def test_member_cannot_approve(self):
        self.set_status(S.TO_APPROVE)
        with self.assertRaises(PermissionDenied):
            workflow.approve(self.video, user=self.member)

    def test_admin_approves(self):
        self.set_status(S.TO_APPROVE)
        video = workflow.approve(self.video, user=self.admin)
        self.assertEqual(video.status, S.APPROVED)
        self.assertEqual(video.approved_by, self.admin)
        self.assertIsNotNone(video.approved_at)
        self.assertTrue(video.events.filter(action="approved", user=self.admin).exists())

    def test_cannot_approve_without_title(self):
        self.set_status(S.TO_APPROVE, title="")
        with self.assertRaises(workflow.WorkflowError):
            workflow.approve(self.video, user=self.admin)

    def test_approve_requires_to_approve_status(self):
        with self.assertRaises(workflow.WorkflowError):
            workflow.approve(self.video, user=self.admin)

    def test_send_back_requires_comment(self):
        self.set_status(S.TO_APPROVE)
        with self.assertRaises(workflow.WorkflowError):
            workflow.send_back(self.video, user=self.admin, comment="  ")
        video = workflow.send_back(self.video, user=self.admin, comment="Corriger le titre")
        self.assertEqual(video.status, S.SENT_BACK)
        self.assertEqual(video.events.first().comment, "Corriger le titre")

    def test_resubmit_needs_a_render(self):
        self.set_status(S.SENT_BACK)
        with self.assertRaises(workflow.WorkflowError):
            workflow.resubmit(self.video, user=self.member)
        self.set_status(S.SENT_BACK, output="renders/v.mp4")
        self.assertEqual(workflow.resubmit(self.video, user=self.member).status, S.TO_APPROVE)

    def test_render_blocked_by_pending_gaps(self):
        covering = factories.source(self.video, "20261201_101500.m4a")
        gap = Gap.objects.create(video=self.video, start=600, end=660, covered_by=covering)
        self.assertFalse(workflow.can_start_render(self.video))
        with self.assertRaises(workflow.WorkflowError):
            workflow.start_render(self.video, user=self.member)
        workflow.decide_gap(gap, Gap.Decision.FILL, user=self.member)
        self.assertTrue(workflow.can_start_render(self.video))
        self.assertEqual(workflow.start_render(self.video, user=self.member).status, S.RENDERING)

    def test_uncovered_gap_cannot_be_filled(self):
        gap = Gap.objects.create(video=self.video, start=10, end=20)
        with self.assertRaises(workflow.WorkflowError):
            workflow.decide_gap(gap, Gap.Decision.FILL, user=self.member)
        workflow.decide_gap(gap, Gap.Decision.CUT, user=self.member)
        gap.refresh_from_db()
        self.assertEqual(gap.decision, Gap.Decision.CUT)
        self.assertEqual(gap.decided_by, self.member)

    def test_render_lifecycle(self):
        self.set_status(S.RENDERING)
        self.assertEqual(workflow.render_finished(self.video).status, S.TO_APPROVE)
        self.set_status(S.RENDERING)
        video = workflow.render_failed(self.video, "ffmpeg a échoué")
        self.assertEqual(video.status, S.TO_VALIDATE, "on corrige puis on relance, sans rester bloqué")
        self.assertEqual(video.error_message, "ffmpeg a échoué")
        self.assertEqual(video.events.first().task, "render")

    def test_publish_only_after_approval(self):
        with self.assertRaises(workflow.WorkflowError):
            workflow.mark_published(self.video, user=self.member)
        self.set_status(S.APPROVED)
        video = workflow.mark_published(self.video, user=self.member, youtube_url="https://youtu.be/abc")
        self.assertEqual(video.status, S.PUBLISHED)
        self.assertEqual(video.youtube_url, "https://youtu.be/abc")
