from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from accounts.views import CHECK_LIMIT

STRONG = "Tr33house!Sky"


def post_register(client, **over):
    data = {"full_name": "Jessa Flores", "username": "jessa", "email": "Jessa@Example.com",
            "password1": STRONG, "password2": STRONG}
    data.update(over)
    return client.post(reverse("accounts:register"), data)


class CheckUsernameTests(TestCase):
    def setUp(self):
        cache.clear()  # the throttle is cached per IP; keep tests independent

    def check(self, username):
        return self.client.get(reverse("accounts:check_username"), {"username": username})

    def test_free_username_is_available(self):
        r = self.check("saraflores")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["available"])

    def test_taken_username_is_case_insensitive(self):
        User.objects.create_user(username="Jessa", email="owner@example.com")
        for candidate in ["jessa", "JESSA", "JeSsA"]:
            self.assertFalse(self.check(candidate).json()["available"], candidate)

    def test_username_matching_another_accounts_email_is_taken(self):
        User.objects.create_user(username="owner", email="Jessa@Example.com")
        self.assertFalse(self.check("jessa@example.com").json()["available"])

    def test_short_username_explains_the_rule(self):
        data = self.check("abc").json()
        self.assertFalse(data["available"])
        self.assertIn("5 characters", data["message"])

    def test_empty_username_is_not_available(self):
        self.assertFalse(self.check("").json()["available"])

    def test_get_only(self):
        r = self.client.post(reverse("accounts:check_username"), {"username": "saraflores"})
        self.assertEqual(r.status_code, 405)

    def test_rate_limit_is_generous_but_there(self):
        for _ in range(CHECK_LIMIT):
            self.assertEqual(self.check("saraflores").status_code, 200)
        r = self.check("saraflores")
        self.assertEqual(r.status_code, 429)
        self.assertFalse(r.json()["available"])


class CheckEmailTests(TestCase):
    def setUp(self):
        cache.clear()  # the shared throttle is cached per IP

    def check(self, email):
        return self.client.get(reverse("accounts:check_email"), {"email": email})

    def test_free_email_is_available(self):
        r = self.check("new@example.com")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["email"], "new@example.com")
        self.assertTrue(data["available"])
        self.assertTrue(data["message"])

    def test_taken_email_is_case_insensitive_and_trimmed(self):
        User.objects.create_user(username="owner", email="Jessa@Example.com")
        for candidate in ["jessa@example.com", "  JESSA@EXAMPLE.COM  "]:
            data = self.check(candidate).json()
            self.assertFalse(data["available"], candidate)
            self.assertIn("already exists", data["message"])

    def test_email_matching_another_accounts_username_is_taken(self):
        User.objects.create_user(username="owner@example.com", email="owner@example.com")
        data = self.check("Owner@Example.com").json()
        self.assertFalse(data["available"])
        self.assertIn("already exists", data["message"])

    def test_bad_format_is_rejected_before_the_taken_check(self):
        data = self.check("not-an-email").json()
        self.assertFalse(data["available"])
        self.assertIn("valid email", data["message"])

    def test_empty_email_is_not_available(self):
        data = self.check("").json()
        self.assertFalse(data["available"])
        self.assertIn("email", data)

    def test_get_only(self):
        r = self.client.post(reverse("accounts:check_email"), {"email": "new@example.com"})
        self.assertEqual(r.status_code, 405)

    def test_rate_limit_is_generous_but_there(self):
        for _ in range(CHECK_LIMIT):
            self.assertEqual(self.check("new@example.com").status_code, 200)
        r = self.check("new@example.com")
        self.assertEqual(r.status_code, 429)
        self.assertFalse(r.json()["available"])


@override_settings(REQUIRE_INTERNET_CHECK=False)
class RegisterStepTests(TestCase):
    def test_page_renders_every_step_for_browsers_without_javascript(self):
        r = self.client.get(reverse("accounts:register"))
        self.assertEqual(r.status_code, 200)
        for step in ('data-step="1"', 'data-step="2"', 'data-step="3"'):
            self.assertContains(r, step)
        # No panel starts hidden, and the real submit button is present.
        self.assertNotContains(r, 'data-step="2" hidden')
        self.assertNotContains(r, 'data-step="3" hidden')
        self.assertContains(r, "Create account")
        self.assertContains(r, 'data-check-username-url="%s"' % reverse("accounts:check_username"))
        self.assertContains(r, 'data-check-email-url="%s"' % reverse("accounts:check_email"))
        self.assertContains(r, 'data-email-status')

    def test_taken_username_reopens_step_one(self):
        User.objects.create_user(username="taken1", email="taken@example.com")
        r = post_register(self.client, username="TAKEN1", email="other@example.com")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "already taken")
        self.assertEqual(r.context["start_step"], 1)
        self.assertFalse(User.objects.filter(username__iexact="TAKEN1", email="other@example.com").exists())

    def test_duplicate_email_is_rejected_on_final_post_and_reopens_step_two(self):
        User.objects.create_user(username="taken1", email="taken@example.com")
        r = post_register(self.client, username="newperson", email="Taken@Example.com")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "An account with this email address already exists")
        self.assertEqual(r.context["start_step"], 2)
        self.assertEqual(User.objects.count(), 1)

    def test_password_error_reopens_step_three(self):
        r = post_register(self.client, password1="weak", password2="weak")
        self.assertEqual(r.context["start_step"], 3)

    def test_one_final_post_still_creates_the_account(self):
        r = post_register(self.client)
        self.assertRedirects(r, reverse("accounts:verify"))
        self.assertTrue(User.objects.filter(username="jessa", email="jessa@example.com").exists())
