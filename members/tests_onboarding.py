from django.test import TestCase
from django.urls import reverse

from accounts.models import User

STRONG = "Tr33house!Sky"


class SettingsPreferencesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("prefs", "prefs@example.com", STRONG, full_name="Prefs User")
        self.client.force_login(self.user)
        self.url = reverse("members:settings")

    def post(self, **data):
        data.setdefault("privacy_action", "preferences")
        return self.client.post(self.url, data, follow=True)

    def test_settings_shows_the_same_questions_and_privacy_note(self):
        r = self.client.get(self.url)
        for text in ("Your activity preferences", "What do you enjoy?",
                     "Nobody sees your individual answers."):
            self.assertContains(r, text)

    def test_save_stores_every_answer_marks_done_and_shows_success(self):
        r = self.post(
            interests=["movies", "food-drinks"],
            location="Quezon City",
            setting_preference="outdoor",
            budget="budget_medium",
            usual_time="evening",
            group_size="size_medium",
            use_in_suggestions="1",
        )
        self.assertContains(r, "Your preferences are saved.")
        self.assertContains(r, "alert-success")
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(profile.interests, ["movies", "food-drinks"])
        self.assertEqual(
            (profile.location, profile.setting_preference, profile.budget, profile.usual_time),
            ("Quezon City", "outdoor", "budget_medium", "evening"),
        )
        self.assertEqual(profile.group_size, "size_medium")
        self.assertTrue(profile.use_in_suggestions)
        self.assertEqual(profile.onboarding_state, "done")

    def test_opt_out_is_saved(self):
        self.post(group_size="size_small")
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.use_in_suggestions)

    def test_editing_replaces_previous_answers(self):
        profile = self.user.profile
        profile.interests = ["movies"]
        profile.budget = "budget_low"
        profile.save(update_fields=["interests", "budget"])
        self.post(interests=["volunteering"], budget="budget_high")
        profile.refresh_from_db()
        self.assertEqual(profile.interests, ["volunteering"])
        self.assertEqual(profile.budget, "budget_high")

    def test_invalid_choice_is_rejected_and_nothing_changes(self):
        self.post(setting_preference="space")
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.setting_preference, "both")

    def test_ordinary_suggestion_toggle_still_works(self):
        r = self.client.post(self.url, {"privacy_action": "suggestions"}, follow=True)
        self.assertContains(r, "Settings")
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.use_in_suggestions)
