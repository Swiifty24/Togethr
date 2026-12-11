from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User

STRONG = "Tr33house!Sky"


def make_user(username="newbie", **over):
    user = User.objects.create_user(username, f"{username}@example.com", STRONG, full_name="New Bie")
    user.email_verified = True
    user.is_active = True
    for field, value in over.items():
        setattr(user, field, value)
    user.save()
    return user


@override_settings(REQUIRE_INTERNET_CHECK=False)
class OnboardingAccessTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def login(self, identifier="newbie"):
        return self.client.post(reverse("accounts:login"), {"identifier": identifier, "password": STRONG})

    def test_login_required(self):
        r = self.client.get(reverse("onboarding"))
        self.assertRedirects(r, f"{reverse('accounts:login')}?next={reverse('onboarding')}")

    def test_pending_login_goes_to_onboarding(self):
        self.assertRedirects(self.login(), reverse("onboarding"))
        self.assertEqual(self.user.profile.onboarding_state, "pending")

    def test_login_redirects_home_once_done_or_skipped(self):
        for state in ("done", "skipped"):
            profile = self.user.profile
            profile.onboarding_state = state
            profile.save(update_fields=["onboarding_state"])
            self.client.logout()
            self.assertRedirects(self.login(), reverse("activities:home"), msg_prefix=state)

    def test_staff_is_never_sent_to_onboarding(self):
        make_user("staffy", is_staff=True)
        self.assertRedirects(self.login("staffy"), reverse("activities:home"))

    def test_done_user_cannot_reopen_the_wizard(self):
        self.client.force_login(self.user)
        profile = self.user.profile
        profile.onboarding_state = "done"
        profile.save(update_fields=["onboarding_state"])
        self.assertRedirects(self.client.get(reverse("onboarding")), reverse("activities:home"))

    def test_home_shows_reminder_until_done(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("activities:home")), "Finish your preferences")
        profile = self.user.profile
        profile.onboarding_state = "done"
        profile.save(update_fields=["onboarding_state"])
        self.assertNotContains(self.client.get(reverse("activities:home")), "Finish your preferences")

    def test_reminder_is_hidden_for_staff(self):
        self.client.force_login(make_user("staffy", is_staff=True))
        self.assertNotContains(self.client.get(reverse("activities:home")), "Finish your preferences")


@override_settings(REQUIRE_INTERNET_CHECK=False)
class OnboardingStepTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.url = reverse("onboarding")

    def post(self, **data):
        return self.client.post(self.url, data)

    def test_get_renders_step_one_with_skip(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Step 1 of 3")
        self.assertContains(r, "Skip for now")
        self.assertContains(r, "Pick up to 5")

    def test_skip_marks_skipped_and_goes_home(self):
        r = self.post(step=1, action="skip")
        self.assertRedirects(r, reverse("activities:home"))
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.onboarding_state, "skipped")

    def test_skip_is_available_from_every_step(self):
        for step in (1, 2, 3):
            r = self.post(step=step, action="skip")
            self.assertRedirects(r, reverse("activities:home"), msg_prefix=f"step {step}")

    def test_step_one_saves_interests_and_advances(self):
        r = self.post(step=1, interests=["movies", "food-drinks"])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["step"], 2)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.interests, ["movies", "food-drinks"])
        self.assertEqual(self.user.profile.onboarding_state, "pending")

    def test_more_than_five_interests_is_rejected(self):
        six = ["movies", "food-drinks", "sports-fitness", "outdoors-adventure", "volunteering", "other"]
        r = self.post(step=1, interests=six)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["step"], 1)
        self.assertContains(r, "Pick up to 5 interests.")
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.interests, [])

    def test_step_two_saves_places_setting_budget_and_time(self):
        r = self.post(
            step=2, location="Quezon City", setting_preference="outdoor",
            budget="budget_medium", usual_time="evening",
        )
        self.assertEqual(r.context["step"], 3)
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(
            (profile.location, profile.setting_preference, profile.budget, profile.usual_time),
            ("Quezon City", "outdoor", "budget_medium", "evening"),
        )

    def test_invalid_choice_is_rejected_with_red_text(self):
        r = self.post(step=2, budget="not-a-budget")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["step"], 2)
        self.assertContains(r, "Select a valid choice")
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.budget, "")

    def test_finish_saves_group_size_and_opt_out_then_goes_home(self):
        r = self.post(step=3, group_size="size_small")
        self.assertRedirects(r, reverse("activities:home"))
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(profile.group_size, "size_small")
        self.assertFalse(profile.use_in_suggestions)  # unchecked switch stays off
        self.assertEqual(profile.onboarding_state, "done")

    def test_finish_with_switch_on_keeps_suggestions(self):
        self.post(step=3, group_size="size_large", use_in_suggestions="1")
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.use_in_suggestions)
        self.assertEqual(self.user.profile.onboarding_state, "done")


@override_settings(REQUIRE_INTERNET_CHECK=False)
class RegistrationRedirectTests(TestCase):
    def test_verified_account_logs_in_to_onboarding(self):
        from .test_flows import last_code, register

        register(self.client)
        r = self.client.post(reverse("accounts:verify"), {"code": last_code()})
        self.assertContains(r, f"{reverse('accounts:login')}?next={reverse('onboarding')}")

        r = self.client.post(reverse("accounts:login"), {"identifier": "jessa", "password": STRONG})
        self.assertRedirects(r, reverse("onboarding"))
