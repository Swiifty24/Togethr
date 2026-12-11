import re
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import ActivityLog, User
from accounts.services import EmailSendError, resend_wait_seconds
from accounts.utils import TWOFA_SESSION_KEY, TWOFA_TIMEOUT_SECONDS

STRONG = "Tr33house!Sky"


def make_user(username="sam", enabled=False):
    user = User.objects.create_user(username=username, email=f"{username}@example.com", password=STRONG)
    user.email_verified = True
    user.is_active = True
    user.save(update_fields=["email_verified", "is_active"])
    # Keep these tests about two-step sign-in; onboarding has its own tests.
    profile = user.profile
    profile.onboarding_state = "done"
    profile.save(update_fields=["onboarding_state"])
    if enabled:
        profile = user.profile
        profile.two_factor_enabled = True
        profile.save(update_fields=["two_factor_enabled"])
    return user


def last_code():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


def login_post(client, username="sam", password=STRONG, **extra):
    data = {"identifier": username, "password": password}
    data.update(extra)
    return client.post(reverse("accounts:login"), data)


def submit_code(client, code):
    return client.post(reverse("accounts:twofa_code"), {"code": code})


class TwoFactorDefaultsTests(TestCase):
    def test_two_factor_is_off_by_default_and_login_is_unchanged(self):
        user = make_user()
        self.assertFalse(user.profile.two_factor_enabled)
        r = login_post(self.client)
        self.assertRedirects(r, reverse("activities:home"))
        self.assertIn("_auth_user_id", self.client.session)
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)


@override_settings(REQUIRE_INTERNET_CHECK=False)
class TwoFactorSettingsTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.url = reverse("members:settings")

    def turn_on(self, password=STRONG):
        return self.client.post(self.url, {"twofa_action": "enable", "current_password": password})

    def test_enabling_requires_the_current_password(self):
        r = self.turn_on("Wrong-pass1!")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Enter your current password")
        self.assertFalse(self.user.profile.two_factor_enabled)
        self.assertEqual(len(mail.outbox), 0)
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)

    def test_enabling_is_confirmed_with_a_code(self):
        r = self.turn_on()
        self.assertRedirects(r, reverse("accounts:twofa_code"))
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.two_factor_enabled)  # not on until confirmed
        self.assertEqual(self.client.session[TWOFA_SESSION_KEY]["purpose"], "enable")
        self.assertEqual(len(mail.outbox), 1)

        r = submit_code(self.client, last_code())
        self.assertRedirects(r, reverse("members:settings"))
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.two_factor_enabled)
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)
        self.assertTrue(ActivityLog.objects.filter(action=ActivityLog.TWOFA_ENABLED, user=self.user).exists())

    def test_wrong_code_does_not_turn_it_on(self):
        self.turn_on()
        right = last_code()
        wrong = "999999" if right != "999999" else "000000"
        r = submit_code(self.client, wrong)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "attempts left")
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.two_factor_enabled)

    def test_disabling_requires_the_current_password(self):
        profile = self.user.profile
        profile.two_factor_enabled = True
        profile.save(update_fields=["two_factor_enabled"])

        bad = self.client.post(self.url, {"twofa_action": "disable", "current_password": "Wrong-pass1!"})
        self.assertEqual(bad.status_code, 200)
        profile.refresh_from_db()
        self.assertTrue(profile.two_factor_enabled)

        good = self.client.post(self.url, {"twofa_action": "disable", "current_password": STRONG})
        self.assertRedirects(good, reverse("members:settings"))
        profile.refresh_from_db()
        self.assertFalse(profile.two_factor_enabled)

    def test_send_failure_leaves_the_setting_off(self):
        with patch("accounts.views.issue_verification_code", side_effect=EmailSendError("nope")):
            r = self.turn_on()
        self.assertRedirects(r, reverse("accounts:twofa_code"))
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.two_factor_enabled)
        self.assertEqual(len(mail.outbox), 0)


@override_settings(REQUIRE_INTERNET_CHECK=False)
class TwoFactorLoginTests(TestCase):
    def setUp(self):
        self.user = make_user(enabled=True)
        self.code_url = reverse("accounts:twofa_code")

    def test_correct_password_shows_code_step_before_login(self):
        r = login_post(self.client)
        self.assertRedirects(r, self.code_url)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.session[TWOFA_SESSION_KEY]["purpose"], "login")
        page = self.client.get(self.code_url)
        self.assertContains(page, "Enter your login code")
        self.assertContains(page, "Resend code")
        self.assertContains(page, "Back to log in")

        r = submit_code(self.client, last_code())
        self.assertRedirects(r, reverse("activities:home"))
        self.assertIn("_auth_user_id", self.client.session)
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)
        self.assertTrue(ActivityLog.objects.filter(action=ActivityLog.LOGIN, user=self.user).exists())

    def test_next_redirect_is_kept_after_the_code(self):
        target = reverse("members:profile")
        login_post(self.client, next=target)
        r = submit_code(self.client, last_code())
        self.assertRedirects(r, target)

    def test_wrong_code_keeps_user_signed_out(self):
        login_post(self.client)
        right = last_code()
        wrong = "999999" if right != "999999" else "000000"
        r = submit_code(self.client, wrong)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "attempts left")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cancel_clears_the_pending_login(self):
        login_post(self.client)
        r = self.client.post(reverse("accounts:twofa_cancel"))
        self.assertRedirects(r, reverse("accounts:login"))
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_clears_the_pending_login(self):
        login_post(self.client)
        r = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(r, reverse("core:landing"))
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)

    def test_pending_state_expires_after_ten_minutes(self):
        login_post(self.client)
        session = self.client.session
        pending = session[TWOFA_SESSION_KEY]
        pending["expires_at"] -= TWOFA_TIMEOUT_SECONDS + 1
        session[TWOFA_SESSION_KEY] = pending
        session.save()

        r = self.client.get(self.code_url)
        self.assertRedirects(r, reverse("accounts:login"))
        self.assertNotIn(TWOFA_SESSION_KEY, self.client.session)
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(VERIFICATION_RESEND_COOLDOWN_SECONDS=60)
    def test_resend_shows_cooldown_and_does_not_spam(self):
        login_post(self.client)
        wait = resend_wait_seconds(self.user)
        self.assertGreater(wait, 0)
        page = self.client.get(self.code_url)
        self.assertContains(page, f'data-resend-wait="{wait}"')

        self.client.post(reverse("accounts:twofa_resend"))
        self.assertEqual(len(mail.outbox), 1)  # cooldown blocks an immediate resend

    def test_send_failure_does_not_log_in_or_lock_the_account(self):
        with patch("accounts.views.issue_verification_code", side_effect=EmailSendError("nope")):
            r = login_post(self.client)
        self.assertRedirects(r, self.code_url)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(ActivityLog.objects.filter(action=ActivityLog.LOGIN_FAILED, user=self.user).exists())
        page = self.client.get(self.code_url)
        self.assertContains(page, "couldn't send your login code")

        # A retry is allowed and a correct code still signs in.
        login_post(self.client)
        r = submit_code(self.client, last_code())
        self.assertRedirects(r, reverse("activities:home"))
        self.assertIn("_auth_user_id", self.client.session)
