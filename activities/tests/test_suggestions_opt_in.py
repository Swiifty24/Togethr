from unittest import mock

from django.test import TestCase
from django.urls import reverse

from activities.models import Category

from activities.tests.test_suggestions import FAKE, STRONG, prefs_user


class SuggestionsOptInTests(TestCase):
    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.organizer = prefs_user("org")
        self.url = reverse("activities:suggest_activities")
        self.client.force_login(self.organizer)

    def set_suggestions_opt_in(self, user, enabled):
        profile = user.profile
        profile.use_in_suggestions = enabled
        profile.save(update_fields=["use_in_suggestions"])

    def test_profile_default_is_opted_in(self):
        self.assertTrue(self.organizer.profile.use_in_suggestions)

    def test_opted_out_people_do_not_count_toward_minimum_three(self):
        a = prefs_user("a")
        b = prefs_user("b")
        self.set_suggestions_opt_in(b, False)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["ok"])
        self.assertEqual(
            response.json()["note"],
            "Not enough member preferences yet. At least 3 opted-in members need to "
            "share their interests, budget, availability or area.",
        )
        recommend.assert_not_called()

    def test_opted_in_people_count_and_opted_out_people_are_not_passed_to_recommender(self):
        a = prefs_user("a")
        b = prefs_user("b")
        self.set_suggestions_opt_in(b, False)
        b.profile.interests = ["study-learning"]
        b.profile.save(update_fields=["interests"])
        # A separate opted-in member shows filtering without changing the minimum check.
        c = prefs_user("c")
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk, c.pk]})
        self.assertTrue(response.json()["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 3)  # organizer + a + c; b is omitted
        self.assertTrue(all(person["use_in_suggestions"] for person in passed))
        self.assertTrue(all("study-learning" not in person["interests"] for person in passed))

    def test_opted_out_organizer_preferences_do_not_count_or_contribute(self):
        a = prefs_user("a")
        b = prefs_user("b")
        c = prefs_user("c")
        self.set_suggestions_opt_in(self.organizer, False)
        self.organizer.profile.interests = ["music-events"]
        self.organizer.profile.save(update_fields=["interests"])
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk, c.pk]})
        self.assertTrue(response.json()["ok"])  # a + b + c are enough; organizer is not
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 3)
        self.assertTrue(all("music-events" not in person["interests"] for person in passed))
        # Opted-out organizer preferences are excluded, but explicit shared context can still apply.
        self.assertEqual(len(passed), len([person for person in passed if person["use_in_suggestions"]]))

    def test_opted_out_organizer_alone_does_not_lower_an_opted_in_group(self):
        self.set_suggestions_opt_in(self.organizer, False)
        a = prefs_user("a")
        b = prefs_user("b")
        c = prefs_user("c")
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk, c.pk]})
        self.assertTrue(response.json()["ok"])
        passed = recommend.call_args.args[0]
        self.assertEqual(len(passed), 3)
        self.assertTrue(all(person["use_in_suggestions"] for person in passed))
