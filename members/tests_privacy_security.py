import re
from datetime import time, timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import ActivityLog
from activities.models import Activity, Participation

from .views import SETTINGS_TWOFA_TEST_SESSION_KEY


User = get_user_model()
STRONG = "Tr33house!Sky"
NEW_STRONG = "Another#Pass42"


def last_code():
    match = re.search(r"\b(\d{6})\b", mail.outbox[-1].body)
    if match is None:
        raise AssertionError("No six-digit verification code in last email")
    return match.group(1)


@override_settings(REQUIRE_INTERNET_CHECK=False)
class PasswordChangeSecurityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="passworduser", email="passworduser@example.com", password=STRONG,
            full_name="Password User", email_verified=True, is_active=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("members:settings")
        mail.outbox.clear()

    def change_password(self):
        return self.client.post(self.url, {
            "old_password": STRONG,
            "new_password1": NEW_STRONG,
            "new_password2": NEW_STRONG,
        })

    def test_password_change_stays_signed_in_logs_activity_and_sends_email(self):
        session_user_id = self.client.session.get("_auth_user_id")
        session_auth_hash = self.client.session.get("_auth_user_hash")
        response = self.change_password()
        self.assertRedirects(response, self.url)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_STRONG))
        self.assertFalse(self.user.check_password(STRONG))
        self.assertEqual(self.client.session.get("_auth_user_id"), session_user_id)
        self.assertNotEqual(self.client.session.get("_auth_user_hash"), session_auth_hash)
        self.assertEqual(self.client.get(reverse("activities:home")).status_code, 200)
        self.assertTrue(ActivityLog.objects.filter(
            user=self.user, action=ActivityLog.PASSWORD_CHANGED,
        ).exists())

        self.assertEqual(len(mail.outbox), 1)
        notice = mail.outbox[0]
        self.assertEqual(notice.subject, "Your password was changed")
        self.assertEqual(notice.to, [self.user.email])
        self.assertIn("password was changed", notice.body)
        self.assertIn("Your password was changed", notice.alternatives[0][0])

    def test_password_change_email_checks_internet_before_send(self):
        message = mock.Mock()
        with (
            mock.patch("members.views.require_internet", return_value=True) as internet_check,
            mock.patch("members.views.EmailMultiAlternatives", return_value=message) as message_class,
        ):
            self.change_password()
        internet_check.assert_called_once()
        request = internet_check.call_args.args[0]
        self.assertEqual(request.method, "POST")
        message_class.assert_called_once()
        message.send.assert_called_once_with(fail_silently=False)
        message.attach_alternative.assert_called_once()

    def test_password_change_email_is_skipped_offline_but_password_still_changes(self):
        with (
            mock.patch("members.views.require_internet", return_value=False) as internet_check,
            mock.patch("members.views.EmailMultiAlternatives") as message_class,
        ):
            response = self.change_password()
        self.assertRedirects(response, self.url)
        internet_check.assert_called_once()
        message_class.assert_not_called()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_STRONG))
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.PASSWORD_CHANGED).exists())


@override_settings(REQUIRE_INTERNET_CHECK=False)
class SuggestionPrivacyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="privacyuser", email="privacyuser@example.com", password=STRONG,
            full_name="Privacy User", email_verified=True, is_active=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("members:settings")

    def test_use_in_suggestions_defaults_true_and_toggle_posts_without_touching_password(self):
        profile = self.user.profile
        self.assertTrue(profile.use_in_suggestions)
        response, html = self.client.get(self.url), None
        html = response.content.decode()
        self.assertIn('name="use_in_suggestions"', html)
        self.assertIn("checked", html[html.index('name="use_in_suggestions"') - 200:html.index('name="use_in_suggestions"') + 50])

        response = self.client.post(self.url, {"privacy_action": "suggestions"})
        self.assertRedirects(response, reverse("members:settings") + "#settings-privacy", fetch_redirect_response=False)
        profile.refresh_from_db()
        self.assertFalse(profile.use_in_suggestions)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(STRONG))

        self.client.post(self.url, {"privacy_action": "suggestions", "use_in_suggestions": "1"})
        profile.refresh_from_db()
        self.assertTrue(profile.use_in_suggestions)

    def test_use_in_suggestions_label_and_privacy_are_honest(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Use my preferences for activity suggestions")
        self.assertContains(response, "How we use your preferences")
        self.assertContains(response, "Preferences are only used for activity suggestions.")
        self.assertContains(response, "Nobody sees your individual choices.")
        self.assertContains(response, reverse("members:profile"))
        privacy = response.content.decode().split('id="settings-privacy"', 1)[1].split("<dialog", 1)[0]
        self.assertNotIn("No new privacy", privacy)
        self.assertNotIn('role="switch" name="use_in_suggestions"', privacy)


class AccountDeletionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="deleteuser", email="deleteuser@example.com", password=STRONG,
            full_name="Delete User", email_verified=True, is_active=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("members:settings")
        self.user_id = self.user.pk
        self.username = self.user.username

    def post_delete(self, password=STRONG, confirmation="DELETE"):
        return self.client.post(self.url, {
            "privacy_action": "delete_account",
            "current_password": password,
            "confirmation": confirmation,
        })

    def test_current_password_and_typed_confirmation_required_and_get_cannot_delete(self):
        self.client.get(self.url, {"privacy_action": "delete_account", "current_password": STRONG, "confirmation": "DELETE"})
        self.assertTrue(User.objects.filter(pk=self.user_id).exists())

        response = self.post_delete(password="Wrong-pass1!")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter your current password")
        self.assertTrue(User.objects.filter(pk=self.user_id).exists())

        response = self.post_delete(confirmation="delete")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Type DELETE")
        self.assertTrue(User.objects.filter(pk=self.user_id).exists())

    def test_successful_delete_removes_user_logs_out_and_audit_logs(self):
        response = self.post_delete()
        self.assertRedirects(response, reverse("core:landing"))
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get(reverse("members:profile")).status_code, 302)

        event = ActivityLog.objects.get(action=ActivityLog.ACCOUNT_DELETED, identifier=self.username)
        self.assertEqual(event.identifier, self.username)
        self.assertIsNone(event.user_id)
        self.assertIsNone(event.actor_id)
        self.assertIn("self-deleted", event.description)

    def test_last_active_admin_or_superuser_cannot_be_deleted(self):
        admin = User.objects.create_superuser(
            username="onlyadmin", email="onlyadmin@example.com", password=STRONG, full_name="Only Admin",
        )
        admin.email_verified = True
        admin.is_active = True
        admin.save(update_fields=["email_verified", "is_active"])
        self.client.force_login(admin)

        response = self.post_delete()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "At least one active Super Administrator must remain.")
        self.assertTrue(User.objects.filter(pk=admin.pk).exists())
        self.assertFalse(ActivityLog.objects.filter(action=ActivityLog.ACCOUNT_DELETED, identifier="onlyadmin").exists())

    def test_upcoming_organized_activities_with_other_people_joined_block_deletion_and_are_listed(self):
        other = User.objects.create_user(
            username="joinedfriend", email="joinedfriend@example.com", password=STRONG,
            full_name="Joined Friend", email_verified=True, is_active=True,
        )
        activity = Activity.objects.create(
            organizer=self.user,
            title="Shared Sunday picnic",
            description="Bring a dish.",
            location="Park",
            date=timezone_localdate_tomorrow(),
            start_time=time(10, 0),
            min_participants=1,
            status=Activity.PENDING,
        )
        Participation.objects.create(activity=activity, user=other, response=Participation.JOIN)

        response = self.post_delete()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You organize upcoming activities with other people joined.")
        self.assertContains(response, "Cancel or finish these first")
        self.assertContains(response, "Shared Sunday picnic")
        self.assertContains(response, reverse("activities:detail", args=[activity.pk]))
        self.assertContains(response, reverse("activities:cancel", args=[activity.pk]))
        self.assertContains(response, "Cancel")
        self.assertTrue(User.objects.filter(pk=self.user_id).exists())
        self.assertTrue(Activity.objects.filter(pk=activity.pk).exists())

    def test_upcoming_activity_without_other_people_joined_does_not_trigger_this_guard(self):
        Activity.objects.create(
            organizer=self.user, title="Solo planning", description="Mine", location="Home",
            date=timezone_localdate_tomorrow(), start_time=time(10, 0), min_participants=1,
        )
        response = self.post_delete()
        self.assertRedirects(response, reverse("core:landing"))
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())


def timezone_localdate_tomorrow():
    from django.utils import timezone
    return timezone.localdate() + timedelta(days=1)


@override_settings(
    REQUIRE_INTERNET_CHECK=False,
    VERIFICATION_RESEND_COOLDOWN_SECONDS=60,
    VERIFICATION_MAX_SENDS_PER_HOUR=5,
    VERIFICATION_MAX_ATTEMPTS=5,
)
class SettingsTwoFactorVerificationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="twofauser", email="twofauser@example.com", password=STRONG,
            full_name="Two Factor User", email_verified=True, is_active=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("members:settings")
        mail.outbox.clear()

    def send_test_code(self, password=STRONG):
        return self.client.post(self.url, {"twofa_action": "test", "current_password": password})

    def verify_test_code(self, code):
        return self.client.post(self.url, {"twofa_action": "test_verify", "code": code})

    def test_current_password_and_internet_check_are_required(self):
        with mock.patch("members.views.require_internet", return_value=False) as internet_check:
            response = self.send_test_code()
        internet_check.assert_called_once()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.assertNotIn(SETTINGS_TWOFA_TEST_SESSION_KEY, self.client.session)

        response = self.send_test_code(password="Wrong-pass1!")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter your current password")
        self.assertEqual(len(mail.outbox), 0)

    def test_test_code_works_and_renders_verified_with_date_and_time_and_logs_event(self):
        response = self.send_test_code()
        self.assertRedirects(response, reverse("members:settings") + "#settings-security", fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        code = last_code()

        response = self.verify_test_code(code)
        self.assertRedirects(response, reverse("members:settings") + "#settings-security", fetch_redirect_response=False)
        event = ActivityLog.objects.get(user=self.user, action=ActivityLog.TWOFA_TEST_VERIFIED)
        self.assertNotIn(SETTINGS_TWOFA_TEST_SESSION_KEY, self.client.session)
        self.assertNotIn(code, event.description)

        rendered = self.client.get(reverse("members:settings"))
        self.assertContains(rendered, "Verified")
        self.assertContains(rendered, "Verified <time")
        self.assertContains(rendered, event.created_at.strftime("%b"))
        self.assertContains(rendered, "Two-step sign-in: On, last verified") if self.user.profile.two_factor_enabled else None
        self.assertContains(rendered, "datetime=")

    def test_wrong_code_fails_without_verified_event(self):
        self.send_test_code()
        right = last_code()
        wrong = "999999" if right != "999999" else "000000"
        response = self.verify_test_code(wrong)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "attempts left")
        self.assertFalse(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_TEST_VERIFIED).exists())

    def test_expired_code_fails_without_verified_event(self):
        self.send_test_code()
        code = last_code()
        verification = self.user.verifications.first()
        verification.expires_at = timezone.now() - timedelta(seconds=1)
        verification.save(update_fields=["expires_at"])

        response = self.verify_test_code(code)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This code has expired")
        self.assertFalse(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_TEST_VERIFIED).exists())

    def test_cooldown_applies_to_send_test_code(self):
        self.send_test_code()
        sent = len(mail.outbox)
        response = self.send_test_code()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please wait")
        self.assertContains(response, "seconds before requesting another code")
        self.assertEqual(len(mail.outbox), sent)

    def test_attempt_limit_applies_and_correct_code_can_no_longer_verify(self):
        self.send_test_code()
        right = last_code()
        wrong = "999999" if right != "999999" else "000000"
        response = None
        for _ in range(settings.VERIFICATION_MAX_ATTEMPTS):
            response = self.verify_test_code(wrong)
        self.assertContains(response, "Too many incorrect attempts")
        response = self.verify_test_code(right)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no active code")
        self.assertFalse(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_TEST_VERIFIED).exists())

    def test_two_step_on_and_off_events_are_logged(self):
        self.client.post(self.url, {"twofa_action": "enable", "current_password": STRONG})
        code = last_code()
        self.client.post(reverse("accounts:twofa_code"), {"code": code})
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_ENABLED).exists())

        response = self.client.post(self.url, {"twofa_action": "disable", "current_password": STRONG})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_DISABLED).exists())

    def test_status_off_grey_on_green_and_last_verified_come_from_activity_log(self):
        rendered = self.client.get(self.url)
        self.assertContains(rendered, "settings-status is-off")
        self.assertContains(rendered, "Off")
        self.assertNotContains(rendered, "settings-status is-on")

        self.user.profile.two_factor_enabled = True
        self.user.profile.save(update_fields=["two_factor_enabled"])
        verified_at = timezone.now() - timedelta(minutes=12)
        ActivityLog.objects.create(user=self.user, action=ActivityLog.TWOFA_TEST_VERIFIED, created_at=verified_at)
        rendered = self.client.get(self.url)
        self.assertContains(rendered, "settings-status is-on")
        self.assertContains(rendered, "Two-step sign-in: On, last verified")
        self.assertContains(rendered, verified_at.strftime("%b"))
        self.assertNotContains(rendered, "settings-status is-off")
        css = open("static/css/settings.css", encoding="utf-8").read()
        self.assertIn(".settings-status.is-off { background: var(--bg); color: var(--text-secondary);", css)
        self.assertIn(".settings-status.is-on { background: var(--success-bg); color: var(--success-text);", css)


@override_settings(REQUIRE_INTERNET_CHECK=False)
class LoginCodeActivityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="logincode", email="logincode@example.com", password=STRONG,
            full_name="Login Code", email_verified=True, is_active=True,
        )
        profile = self.user.profile
        profile.two_factor_enabled = True
        profile.save(update_fields=["two_factor_enabled"])
        self.login_url = reverse("accounts:login")
        mail.outbox.clear()

    def pending_login(self):
        self.client.logout()
        mail.outbox.clear()
        response = self.client.post(self.login_url, {"identifier": self.user.username, "password": STRONG})
        self.assertRedirects(response, reverse("accounts:twofa_code"), fetch_redirect_response=False)
        return last_code()

    def test_login_code_verified_is_logged_on_success(self):
        code = self.pending_login()
        response = self.client.post(reverse("accounts:twofa_code"), {"code": code})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_LOGIN_VERIFIED).exists())
        self.assertFalse(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_LOGIN_FAILED).exists())

    def test_login_code_failed_is_logged_for_wrong_and_expired_codes(self):
        code = self.pending_login()
        wrong = "999999" if code != "999999" else "000000"
        response = self.client.post(reverse("accounts:twofa_code"), {"code": wrong})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_LOGIN_FAILED).exists())
        self.assertFalse(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_LOGIN_VERIFIED).exists())

    def test_login_code_expired_is_logged(self):
        code = self.pending_login()
        verification = self.user.verifications.first()
        verification.expires_at = timezone.now() - timedelta(seconds=1)
        verification.save(update_fields=["expires_at"])
        response = self.client.post(reverse("accounts:twofa_code"), {"code": code})
        self.assertContains(response, "This code has expired")
        self.assertTrue(ActivityLog.objects.filter(user=self.user, action=ActivityLog.TWOFA_LOGIN_FAILED).exists())


# Keep timezone import local to avoid shadowing the model field named ``time``.
from django.utils import timezone  # noqa: E402
