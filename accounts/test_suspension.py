from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import suspension
from .models import User


@override_settings(EMAIL_CAN_SEND=True)
class SuspensionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("fan@example.com", "pw")

    def test_warning_first_then_fourteen_days(self):
        self.assertEqual(suspension.suspend(self.user, "Spam"), "early")
        self.assertTrue(suspension.warn(self.user, "Spam"))
        self.assertEqual(suspension.suspend(self.user, "Spam"), "early")
        self.assertEqual((self.user.is_active, len(mail.outbox)), (True, 1))
        self.user.suspension_notice_at = timezone.now() - timedelta(days=suspension.NOTICE_DAYS)
        self.assertEqual(suspension.suspend(self.user, "Spam"), "done")
        self.assertFalse(User.objects.get().is_active)
        self.assertIn("Spam", mail.outbox[-1].body)

    def test_urgent_case_needs_no_warning(self):
        self.assertEqual(suspension.suspend(self.user, "Bot", "bot"), "done")
        self.assertIn(suspension.URGENT["bot"], mail.outbox[-1].body)

    def test_lifting_restores_and_tells(self):
        suspension.suspend(self.user, "Bot", "bot")
        self.assertTrue(suspension.lift(self.user))
        user = User.objects.get()
        self.assertEqual((user.is_active, user.suspension_reason), (True, ""))

    @override_settings(EMAIL_CAN_SEND=False)
    def test_without_mail_no_warning_and_no_suspension(self):
        self.assertFalse(suspension.warn(self.user, "Spam"))
        self.user.suspension_notice_at = timezone.now() - timedelta(days=20)
        self.assertEqual(suspension.suspend(self.user, "Spam"), "unsent")
        self.assertTrue(self.user.is_active)

    def test_admin_action_asks_why_and_skips_staff(self):
        staff = User.objects.create_superuser("mod@example.com", "pw")
        self.client.force_login(staff, backend="django.contrib.auth.backends.ModelBackend")
        url = reverse("admin:accounts_user_changelist")
        data = {"action": "suspend", "urgent": "bot", "_selected_action": [self.user.pk, staff.pk]}
        self.client.post(url, {**data, "reason": ""})
        self.assertTrue(User.objects.get(pk=self.user.pk).is_active)
        self.client.post(url, {**data, "reason": "Bot"})
        self.assertFalse(User.objects.get(pk=self.user.pk).is_active)
        self.assertTrue(User.objects.get(pk=staff.pk).is_active)
