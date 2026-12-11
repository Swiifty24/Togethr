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

    def test_too_few_preferences_friendly_note(self):
        # no other verified users; only organizer has preferences -> <3
        response = self.client.post(self.url, {"group_size": 3})
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(
            data["note"],
            "Not enough member preferences yet. At least 3 opted-in members need to "
            "share their interests, budget, availability or area.",
        )
        self.assertEqual(data["suggestions"], [])

    def test_missing_model_friendly_note_never_breaks(self):
        a = prefs_user("a"); b = prefs_user("b")  # organizer + 2 = 3 with prefs
        with mock.patch("activities.suggestions.recommend", return_value=[]):
            response = self.client.post(self.url, {"invitee_ids": [a.pk, b.pk], "group_size": 3})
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
        for entry in passed_users:
            self.assertNotIn("intruder", str(entry))

    def test_only_invalid_ids_do_not_fall_back_to_everyone(self):
        prefs_user("a"); prefs_user("b")  # 3rd verified user exists but not requested
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as mock_rec:
            response = self.client.post(self.url, {"invitee_ids": [99999, "bogus"]})
        data = response.json()
        # organizer alone < 3 with prefs -> note; invalid ids don't pull in others
        self.assertFalse(data["ok"])
        self.assertEqual(
            data["note"],
            "Not enough member preferences yet. At least 3 opted-in members need to "
            "share their interests, budget, availability or area.",
        )
        mock_rec.assert_not_called()

    def test_no_invitees_falls_back_to_invitable_members(self):
        prefs_user("a"); prefs_user("b")  # host's invitable members with preferences
        with mock.patch("activities.suggestions.recommend", return_value=FAKE) as mock_rec:
            response = self.client.post(self.url, {"group_size": 3})
        self.assertTrue(response.json()["ok"])
        self.assertTrue(mock_rec.called)
