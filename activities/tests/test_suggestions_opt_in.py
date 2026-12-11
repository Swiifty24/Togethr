"""Group mode: only chosen, opted-in friends are averaged in; nothing leaks."""
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from activities.models import Category
from activities.tests.test_suggestions import FAKE, make_user, prefs_user


class SuggestionsGroupModeTests(TestCase):
    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.organizer = prefs_user("org")
        self.url = reverse("activities:suggest_activities")
        self.client.force_login(self.organizer)

    def set_suggestions_opt_in(self, user, enabled):
        profile = user.profile
        profile.use_in_suggestions = enabled
        profile.save(update_fields=["use_in_suggestions"])

    def test_creator_preferences_are_the_baseline(self):
        # One account only: no invitees are needed for suggestions to work.
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.client.post(self.url, {}).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 1)
        self.assertEqual(passed[0]["interests"], ["movies"])
        self.assertEqual(passed[0]["budget"], "budget_low")

    def test_group_mode_adds_chosen_opted_in_friends(self):
        a = prefs_user("a", interests=["study-learning"])
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.client.post(self.url, {"invitee_ids": [a.pk]}).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 2)  # creator + the one chosen friend
        self.assertIn("study-learning", passed[1]["interests"])
        self.assertEqual(data["basis_label"], "Based on you + 1 friend")

    def test_opted_out_invitee_is_ignored_without_leaking(self):
        a = prefs_user("a")
        b = prefs_user("b", interests=["hidden-interest"])
        self.set_suggestions_opt_in(b, False)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk]})
        data = response.json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 2)  # creator + a; b contributes nothing
        self.assertTrue(all("hidden-interest" not in person["interests"] for person in passed))
        # The label counts who was selected, never how many were skipped.
        self.assertEqual(data["basis_label"], "Based on you + 2 friends")
        body = response.content.decode("utf-8")
        for secret in ("hidden-interest", "b@example.com", "@b", "skipped", "ignored"):
            self.assertNotIn(secret, body)

    def test_creator_opted_out_still_uses_their_own_preferences(self):
        self.set_suggestions_opt_in(self.organizer, False)
        self.organizer.profile.interests = ["music-events"]
        self.organizer.profile.save(update_fields=["interests"])
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.client.post(self.url, {}).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 1)
        self.assertIn("music-events", passed[0]["interests"])

    def test_posted_invitee_ids_are_capped(self):
        friends = [make_user(f"friend{i}") for i in range(35)]
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.client.post(self.url, {"invitee_ids": [f.pk for f in friends]}).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 31)  # creator + at most 30 invited people
        self.assertEqual(data["friends"], 30)
