from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import ActivityLog

from .forms import ChangePasswordForm


User = get_user_model()
STRONG = "Tr33house!Sky"


class SettingsRenderingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="settingsuser",
            email="settingsuser@example.com",
            password=STRONG,
            full_name="Settings User",
            email_verified=True,
            is_active=True,
        )
        self.client.force_login(self.user)
        self.url = reverse("members:settings")

    def render_settings(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response, response.content.decode()

    def test_three_tabs_and_all_sections_render_without_requiring_js(self):
        response, html = self.render_settings()
        self.assertContains(response, "Settings")
        for label in ("Security", "Account", "Privacy"):
            self.assertContains(response, f">{label}</a>")
        for panel in ("settings-security", "settings-account", "settings-privacy"):
            self.assertIn(f'id="{panel}"', html)
            self.assertNotRegex(html, rf'id="{panel}"[^>]*\shidden(?:\s|=|>)')
        # The complete password form and current-password dialog are rendered server-side.
        for name in ("old_password", "new_password1", "new_password2", "current_password", "twofa_action"):
            self.assertIn(f'name="{name}"', html)
        self.assertIn('value="enable"', html)
        self.assertIn("<dialog", html)

    def test_password_form_keeps_fields_confirmation_order_and_one_live_checklist(self):
        response, html = self.render_settings()
        old_password = html.index('name="old_password"')
        new_password = html.index('name="new_password1"')
        confirmation = html.index('name="new_password2"')
        checklist = html.index("data-password-rules")
        self.assertLess(old_password, new_password)
        self.assertLess(new_password, confirmation)
        self.assertLess(confirmation, checklist)
        # Confirmation is the next field after the new password, before any checklist.
        self.assertNotIn("data-password-rules", html[new_password:confirmation])
        self.assertEqual(html.count("data-password-rules"), 1)
        self.assertEqual(html.count("data-match-status"), 1)
        password_js = open("static/js/password.js", encoding="utf-8").read()
        self.assertIn("Passwords match.", password_js)
        raw_help = str(ChangePasswordForm(self.user).fields["new_password1"].help_text or "")
        if raw_help:
            self.assertNotIn(raw_help, html)
            self.assertNotIn(raw_help.replace("<ul>", "&lt;ul&gt;").replace("</ul>", "&lt;/ul&gt;"), html)
            self.assertNotIn(raw_help.replace("<li>", "&lt;li&gt;").replace("</li>", "&lt;/li&gt;"), html)
        self.assertIn("data-password-input", html)
        self.assertIn("data-password-confirm", html)

    def test_password_neutral_focus_and_match_styles_are_scoped(self):
        css = open("static/css/settings.css", encoding="utf-8").read()
        self.assertIn(".settings-password-form .field.has-error .input:focus", css)
        self.assertIn("border-color: var(--text-secondary);", css)
        self.assertIn("box-shadow: none;", css)
        self.assertNotIn("border-color: var(--danger); box-shadow: var(--focus-danger);", css)

    def test_two_step_status_chip_off_and_on_and_dialog_reuses_existing_post(self):
        response, html = self.render_settings()
        self.assertIn("settings-status is-off", html)
        self.assertRegex(html, r'settings-status is-off"\s*>\s*Off\s*<')
        self.assertNotIn("settings-status is-on", html)
        self.assertNotIn("badge-member", html)
        self.assertNotIn("dot-logout", html)
        self.assertIn('role="switch"', html)
        self.assertIn('aria-checked="false"', html)
        self.assertIn('name="twofa_action" value="enable"', html)
        self.assertIn('name="current_password"', html)
        self.assertNotIn('name="password"', html)

        self.user.profile.two_factor_enabled = True
        self.user.profile.save(update_fields=["two_factor_enabled"])
        response, html = self.render_settings()
        self.assertIn("settings-status is-on", html)
        self.assertIn("Two-step sign-in: On", html)
        self.assertNotIn("settings-status is-off", html)
        self.assertNotIn("badge-primary", html)
        self.assertIn('aria-checked="true"', html)
        self.assertIn('name="twofa_action" value="disable"', html)

    def test_two_step_invalid_password_reopens_dialog_with_field_error_and_live_region(self):
        response = self.client.post(self.url, {"twofa_action": "enable", "current_password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["twofa_form"].errors)
        self.assertTrue(response.context["twofa_dialog_open"])
        self.assertContains(response, "Enter your current password to change two-step sign-in.")
        self.assertContains(response, 'role="alert" aria-live="assertive"')

    def test_recent_activity_last_five_single_event_and_time_no_duplicate_or_signout_dot(self):
        now = timezone.now()
        for number in range(7):
            ActivityLog.objects.create(
                user=self.user, actor=self.user, action=ActivityLog.LOGIN,
                description="Signed in", created_at=now - timedelta(minutes=number + 1),
            )
        ActivityLog.objects.create(
            user=self.user, actor=self.user, action=ActivityLog.LOGOUT,
            description="Signed out", created_at=now,
        )
        response, html = self.render_settings()
        events = list(response.context["security_activity"])
        self.assertEqual(len(events), 5)
        self.assertEqual(events[0].action, ActivityLog.LOGOUT)
        start = html.index('id="recent-activity"')
        end = html.index("</ul>", start)
        recent_html = html[start:end]
        self.assertNotIn("activity-dot", recent_html)
        self.assertNotIn("dot-logout", recent_html)
        self.assertNotIn("activity-desc", recent_html)
        self.assertNotIn("Signed in\n", recent_html)
        # One event + one time per rendered row; no second identical description.
        self.assertEqual(recent_html.count("settings-activity-title"), 5)
        self.assertEqual(recent_html.count("settings-activity-time"), 5)
        self.assertEqual(recent_html.count(" ago</time>"), 5)
        self.assertIn("Signed out", recent_html)
        self.assertIn("Signed in", recent_html)
        self.assertNotIn("description", recent_html)

    def test_last_password_changed_shows_time_when_activity_log_is_available(self):
        response, html = self.render_settings()
        self.assertIsNone(response.context["last_password_changed"])
        self.assertNotIn("Last changed", html)

        ActivityLog.objects.create(
            user=self.user, actor=self.user, action=ActivityLog.PASSWORD_CHANGED,
            description="Password changed", created_at=timezone.now() - timedelta(minutes=12),
        )
        response, html = self.render_settings()
        self.assertIsNotNone(response.context["last_password_changed"])
        self.assertIn("Last changed", html)
        self.assertIn("minutes ago", html)
        # The log's duplicate description is not rendered as a second line.
        self.assertNotIn("Password changed\n", html)

    def test_account_is_read_only_role_hidden_for_regular_users_and_shown_for_admins(self):
        response, html = self.render_settings()
        account_start = html.index('id="settings-account"')
        account_end = html.index('id="settings-privacy"')
        account_html = html[account_start:account_end]
        for value in (self.user.username, self.user.email):
            self.assertIn(value, account_html)
        self.assertIn("Member since", account_html)
        self.assertIn("Last sign-in", account_html)
        self.assertNotIn("<form", account_html)
        self.assertNotIn("<dt>Role</dt>", account_html)
        self.assertNotIn("Super Administrator", account_html)

        self.user.is_superuser = True
        self.user.is_staff = True
        self.user.save(update_fields=["is_superuser", "is_staff"])
        response, html = self.render_settings()
        self.assertIn("<dt>Role</dt>", html)
        self.assertIn("Super Administrator", html)

    def test_privacy_tab_preferences_danger_zone_and_honest_note(self):
        response, html = self.render_settings()
        privacy_start = html.index('id="settings-privacy"')
        privacy_html = html[privacy_start:]
        privacy_panel = privacy_html[:privacy_html.index("<dialog")]
        self.assertIn("How we use your preferences", privacy_panel)
        self.assertIn("Preferences are only used for activity suggestions.", privacy_panel)
        self.assertIn("Nobody sees your individual choices.", privacy_panel)
        self.assertIn(f'href="{reverse("members:profile")}"', privacy_panel)
        self.assertIn("Profile preferences", privacy_panel)
        self.assertIn("Use my preferences for activity suggestions", privacy_panel)
        self.assertIn('name="use_in_suggestions"', privacy_panel)
        self.assertIn('value="1" checked', privacy_panel)
        self.assertIn('value="suggestions"', privacy_panel)
        self.assertIn("Delete my account", privacy_panel)
        self.assertIn("settings-danger-zone", privacy_panel)
        self.assertIn('name="current_password"', privacy_panel)
        self.assertIn('name="confirmation"', privacy_panel)
        self.assertIn("Type DELETE to confirm", privacy_panel)
        self.assertIn('value="delete_account"', privacy_panel)
        self.assertIn("<form", privacy_panel)
        self.assertNotIn('role="switch"', privacy_panel)
