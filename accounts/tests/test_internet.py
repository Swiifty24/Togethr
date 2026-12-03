from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import ActivityLog, EmailVerification, User
from accounts.services import (
    FALLBACK_HOST, INTERNET_CACHE_KEY, MAIL_DOWN_MESSAGE, OFFLINE_MESSAGE,
    internet_available,
)
from accounts.views import PENDING_SESSION_KEY

STRONG = "Tr33house!Sky"


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class InternetHelperTests(TestCase):
    def setUp(self):
        cache.clear()  # the helper caches for 10 seconds

    def test_no_internet_gives_the_offline_message(self):
        with patch("accounts.services.socket.create_connection", side_effect=OSError("no route")) as connect:
            self.assertEqual(internet_available(), (False, OFFLINE_MESSAGE))
        self.assertEqual(connect.call_count, 2)  # mail host, then fallback
        self.assertEqual(connect.call_args_list[0].kwargs["timeout"], 3)

    def test_mail_down_but_internet_up_gives_the_mail_message(self):
        def connect(address, timeout):
            if address[0] == settings.EMAIL_HOST:
                raise OSError("refused")
            self.assertEqual(address[0], FALLBACK_HOST)
            return FakeConnection()

        with patch("accounts.services.socket.create_connection", side_effect=connect):
            self.assertEqual(internet_available(), (False, MAIL_DOWN_MESSAGE))

    def test_mail_host_reachable_is_available(self):
        with patch("accounts.services.socket.create_connection", return_value=FakeConnection()):
            self.assertEqual(internet_available(), (True, ""))
        self.assertIsNotNone(cache.get(INTERNET_CACHE_KEY))

    def test_result_is_cached_for_ten_seconds(self):
        with patch("accounts.services.cache.set", wraps=cache.set) as store, \
                patch("accounts.services.socket.create_connection", return_value=FakeConnection()) as connect:
            self.assertEqual(internet_available(), (True, ""))
            self.assertEqual(internet_available(), (True, ""))
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(store.call_args.args[2], 10)

    @override_settings(REQUIRE_INTERNET_CHECK=False)
    def test_check_can_be_disabled_without_touching_the_socket(self):
        with patch("accounts.services.socket.create_connection", side_effect=OSError("no route")) as connect:
            self.assertEqual(internet_available(), (True, ""))
        connect.assert_not_called()


class OfflineViewTests(TestCase):
    """Views use the mocked helper, so these never wait for a real TCP check."""

    def setUp(self):
        cache.clear()

    def make_user(self, username="sam", enabled=False, verified=True):
        user = User.objects.create_user(username=username, email=f"{username}@example.com", password=STRONG)
        user.email_verified = verified
        user.is_active = True
        user.save(update_fields=["email_verified", "is_active"])
        if enabled:
            profile = user.profile
            profile.two_factor_enabled = True
            profile.save(update_fields=["two_factor_enabled"])
        return user

    def offline(self, message=OFFLINE_MESSAGE):
        return patch("accounts.views.internet_available", return_value=(False, message))

    def test_register_offline_creates_nothing(self):
        data = {"full_name": "New Person", "username": "newperson", "email": "new@example.com",
                "password1": STRONG, "password2": STRONG}
        with self.offline():
            r = self.client.post(reverse("accounts:register"), data)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, OFFLINE_MESSAGE)
        self.assertFalse(User.objects.filter(username="newperson").exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_offline_sends_nothing(self):
        user = self.make_user(verified=False)
        session = self.client.session
        session[PENDING_SESSION_KEY] = user.pk
        session.save()
        with self.offline():
            r = self.client.post(reverse("accounts:resend_code"))
        self.assertRedirects(r, reverse("accounts:verify"))
        self.assertFalse(EmailVerification.objects.filter(user=user).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_offline_sends_nothing(self):
        user = self.make_user()
        with self.offline():
            r = self.client.post(reverse("accounts:password_reset"), {"email": user.email})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, OFFLINE_MESSAGE)
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(ActivityLog.objects.filter(action=ActivityLog.PASSWORD_RESET_REQUESTED).exists())

    def test_password_reset_shows_mail_service_message(self):
        with self.offline(MAIL_DOWN_MESSAGE):
            r = self.client.post(reverse("accounts:password_reset"), {"email": "sam@example.com"})
        self.assertContains(r, "We can&#x27;t reach the email service right now.")

    def test_twofa_login_offline_does_not_start_a_pending_login(self):
        self.make_user(enabled=True)
        with self.offline():
            r = self.client.post(reverse("accounts:login"), {"identifier": "sam", "password": STRONG})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn("pending_twofa", self.client.session)
        self.assertEqual(len(mail.outbox), 0)

    def test_settings_toggle_offline_does_not_change_anything(self):
        user = self.make_user()
        self.client.force_login(user)
        with self.offline():
            r = self.client.post(reverse("members:settings"),
                                 {"twofa_action": "enable", "current_password": STRONG})
        self.assertRedirects(r, reverse("members:settings"))
        user.profile.refresh_from_db()
        self.assertFalse(user.profile.two_factor_enabled)
        self.assertNotIn("pending_twofa", self.client.session)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(REQUIRE_INTERNET_CHECK=False)
    def test_password_reset_still_works_when_the_check_is_disabled(self):
        self.make_user()
        with patch("accounts.services.socket.create_connection", side_effect=OSError("no route")):
            r = self.client.post(reverse("accounts:password_reset"), {"email": "sam@example.com"})
        self.assertRedirects(r, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
