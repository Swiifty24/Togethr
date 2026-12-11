"""Creator-first suggestions: solo baseline, group mode, fallback, privacy."""
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from activities.models import Category
from activities.tests.test_suggestions import FAKE, make_user, prefs_user


class CreatorBaselineTests(TestCase):
    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.url = reverse("activities:suggest_activities")

    def post(self, **fields):
        return self.client.post(self.url, fields)

    def test_single_user_in_the_system_gets_suggestions(self):
        organizer = prefs_user("solo")
        self.assertEqual(User.objects.count(), 1)
        self.client.force_login(organizer)
        data = self.post(category="movies").json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["suggestions"])
        self.assertEqual(data["basis"], "you")
        self.assertEqual(data["basis_label"], "Based on your preferences")
        self.assertFalse(data["needs_preferences"])

    def test_group_mode_adds_the_chosen_invitees(self):
        organizer = prefs_user("org")
        a = prefs_user("a", interests=["study-learning"])
        b = prefs_user("b")
        self.client.force_login(organizer)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.post(invitee_ids=[a.pk, b.pk]).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 3)  # creator + both chosen friends
        self.assertEqual(passed[0]["interests"], ["movies"])  # creator stays the baseline
        self.assertTrue(any("study-learning" in p["interests"] for p in passed[1:]))
        self.assertEqual(data["basis_label"], "Based on you + 2 friends")
        self.assertEqual(data["friends"], 2)

    def test_opted_out_invitee_is_ignored_silently(self):
        organizer = prefs_user("org")
        a = prefs_user("a")
        b = prefs_user("b", interests=["hidden-interest"])
        b.profile.use_in_suggestions = False
        b.profile.save(update_fields=["use_in_suggestions"])
        self.client.force_login(organizer)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.post(invitee_ids=[a.pk, b.pk]).json()
        self.assertTrue(data["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 2)  # creator + a only
        self.assertTrue(all("hidden-interest" not in person["interests"] for person in passed))
        # No note and no count about who was skipped.
        self.assertEqual(data["note"], "")
        self.assertEqual(data["basis_label"], "Based on you + 2 friends")

    def test_creator_without_preferences_still_gets_fallback_suggestions(self):
        # A skipped onboarding and a blank profile mean "no preferences".
        organizer = make_user("blank")
        self.assertEqual(organizer.profile.onboarding_state, "pending")
        self.client.force_login(organizer)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            data = self.post().json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["needs_preferences"])
        self.assertEqual(data["basis_label"], "Based on your preferences")
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 1)  # ranked on neutral, popularity-style input
        for key in ("interests", "availability"):
            self.assertEqual(passed[0][key], [])
        for key in ("budget", "area", "group_size"):
            self.assertEqual(passed[0][key], "")

    def test_privacy_check_never_exposes_people_or_skips(self):
        organizer = prefs_user("org")
        friend = make_user("secretfriend", interests=["hidden-interest"],
                           budget="budget_high", location="SECRETAREA")
        friend.profile.use_in_suggestions = False
        friend.profile.save(update_fields=["use_in_suggestions"])
        self.client.force_login(organizer)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE):
            response = self.post(invitee_ids=[friend.pk])
        data = response.json()
        body = response.content.decode("utf-8")
        for secret in ("secretfriend", "@example.com", "hidden-interest",
                       "budget_high", "SECRETAREA", "skipped", "ignored", "opted"):
            self.assertNotIn(secret, body)
        for key in ("skipped", "ignored", "opted_out", "people_skipped"):
            self.assertNotIn(key, data)
        self.assertEqual(data["friends"], 1)  # selected, not "used"
