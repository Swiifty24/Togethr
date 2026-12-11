"""Suggest-activity-ideas endpoint: privacy, auth, CSRF, rate limit, fallback."""
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone  # noqa: F401
from unittest import mock

from accounts.models import User
from activities.models import Category

STRONG = "Tr33house!Sky"
FAKE = [{"name": "Movie Night", "category": "movies", "score": 0.91,
         "reason": "Fits most of the group's availability"}]


def make_user(username, verified=True, active=True, **prefs):
    user = User.objects.create_user(username=username, email=f"{username}@example.com",
                                    password=STRONG, email_verified=verified, is_active=active)
    profile = user.profile
    for key, value in prefs.items():
        setattr(profile, key, value)
    profile.save()
    return user


def prefs_user(username, **prefs):
    base = {"interests": ["movies"], "budget": "budget_low", "availability": ["sat_evening"],
            "group_size": "size_small", "location": "Manila"}
    base.update(prefs)
    return make_user(username, **base)


class SuggestionEndpointTests(TestCase):
    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.organizer = prefs_user("org")
        self.url = reverse("activities:suggest_activities")
        self.client.force_login(self.organizer)

    def test_login_required(self):
        client = Client()
        response = client.post(self.url, {"group_size": 3})
        self.assertEqual(response.status_code, 302)  # redirect to login

    def test_requires_post(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)

    def test_csrf_protected(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.organizer)
        response = strict.post(self.url, {"group_size": 3})
        self.assertEqual(response.status_code, 403)

    def test_rate_limited(self):
        with mock.patch("activities.views.too_many", return_value=True):
            response = self.client.post(self.url, {"group_size": 3})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["note"], "Too many requests. Please wait a moment and try again.")

    def test_creator_alone_still_gets_suggestions(self):
        # The only account in the system: their own preferences are the baseline.
        self.assertEqual(User.objects.count(), 1)
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as recommend:
            response = self.client.post(self.url, {"group_size": 3})
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["basis"], "you")
        self.assertEqual(data["basis_label"], "Based on your preferences")
        self.assertEqual(data["friends"], 0)
        self.assertFalse(data["needs_preferences"])
        self.assertEqual(len(recommend.call_args.args[0]), 1)  # creator only

    def test_missing_model_friendly_note_never_breaks(self):
        with mock.patch("activities.suggestions.recommend", return_value=[]):
            response = self.client.post(self.url, {"group_size": 3})
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(data["note"], "Suggestions aren't available right now. You can still create your activity.")

    def test_top3_aggregate_suggestions_fill_fields(self):
        a = prefs_user("a"); b = prefs_user("b")
        with mock.patch("activities.suggestions.recommend", return_value=FAKE):
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk], "group_size": 3, "area": "Manila"})
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["basis_label"], "Based on you + 2 friends")
        self.assertEqual(data["friends"], 2)
        self.assertEqual(len(data["suggestions"]), 1)
        s = data["suggestions"][0]
        self.assertEqual(s["title"], "Movie Night")
        self.assertEqual(s["name"], "Movie Night")
        self.assertEqual(s["category_key"], "movies")
        self.assertEqual(s["category_id"], Category.objects.get(slug="movies").pk)
        self.assertEqual(s["budget"], "budget_low")  # activity-level, fills Activity.budget
        self.assertEqual(s["reason"], "Fits most of the group's availability")
        self.assertNotIn("score", s)  # no counts/score revealing anyone

    def test_no_individual_preference_leakage(self):
        a = prefs_user("a", interests=["study-learning"], budget="budget_high",
                       availability=["mon_morning"], location="SECRETAREA", group_size="size_large")
        b = prefs_user("b")
        secret = ["study-learning", "budget_high", "mon_morning", "SECRETAREA", "size_large"]
        with mock.patch("activities.suggestions.recommend", return_value=FAKE):
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk]})
        body = response.content.decode("utf-8")
        self.assertTrue(response.json()["ok"])
        for value in secret:
            self.assertNotIn(value, body)
        self.assertNotIn("study-learning", body)
        self.assertNotIn("SECRETAREA", body)

    def test_invalid_invitee_ids_are_ignored_not_trusted(self):
        a = prefs_user("a"); b = prefs_user("b")
        intruder = make_user("intruder", verified=False, interests=["movies"])  # not invitable
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as mock_rec:
            response = self.client.post(self.url, {
                "invitee_ids": [a.pk, b.pk, intruder.pk, 99999, "not-a-number", str(self.organizer.pk)],
                "group_size": 3,
            })
        self.assertTrue(response.json()["ok"])
        passed_users = mock_rec.call_args.args[0]
        # Only organizer + the two valid invitees reach the recommender; intruder/unknown ids are dropped.
        self.assertEqual(len(passed_users), 3)
        self.assertEqual(response.json()["basis_label"], "Based on you + 2 friends")
        for entry in passed_users:
            self.assertNotIn("intruder", str(entry))

    def test_only_invalid_ids_leave_the_creator_alone(self):
        prefs_user("a"); prefs_user("b")  # other verified users exist but were not chosen
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as mock_rec:
            response = self.client.post(self.url, {"invitee_ids": [99999, "bogus"]})
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["friends"], 0)
        self.assertEqual(data["basis_label"], "Based on your preferences")
        self.assertEqual(len(mock_rec.call_args.args[0]), 1)  # invalid ids add nobody

    def test_no_invitees_means_creator_only(self):
        prefs_user("a"); prefs_user("b")  # other invitable members exist but were not selected
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as mock_rec:
            response = self.client.post(self.url, {"group_size": 3})
        self.assertTrue(response.json()["ok"])
        self.assertEqual(len(mock_rec.call_args.args[0]), 1)
        self.assertEqual(response.json()["basis_label"], "Based on your preferences")
