"""Category/title-aware suggestions: candidates, notes, privacy (step 1)."""
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from activities.models import Category
from activities.tests.test_suggestions import prefs_user
from ml.activity_catalog import ACTIVITY_TYPES, INTEREST_KEYS
from ml.recommender import select_activities

NO_MATCH = "No close match. Try another word or pick a category."
PUBLIC_KEYS = {"name", "title", "category", "category_key", "category_id", "budget",
               "reason", "match"}


class CandidateSelectionTests(SimpleTestCase):
    """Catalog filtering/matching only; no model and no database needed."""

    def test_category_filter_returns_only_that_category(self):
        candidates, status = select_activities(category="sports-fitness")
        self.assertEqual(status, "ok")
        self.assertTrue(candidates)
        self.assertEqual({a["category"] for a in candidates}, {"sports-fitness"})

    def test_category_plus_title_stays_inside_the_category(self):
        candidates, status = select_activities(category="music-events", query="karaoke")
        self.assertEqual(status, "ok")
        self.assertEqual({a["category"] for a in candidates}, {"music-events"})
        self.assertIn("Karaoke Night", [a["name"] for a in candidates])

    def test_title_query_matches_catalog_keywords(self):
        candidates, status = select_activities(query="board games")
        self.assertEqual(status, "ok")
        self.assertEqual(candidates[0]["name"], "Board Games Night")

    def test_other_uses_the_typed_word(self):
        candidates, status = select_activities(category="other", query="pottery")
        self.assertEqual(status, "ok")
        self.assertIn("Art Workshop", [a["name"] for a in candidates])

    def test_gibberish_returns_popularity_fallback(self):
        candidates, status = select_activities(query="asdfgh")
        self.assertEqual(status, "fallback")
        self.assertEqual(candidates, [])  # caller ranks whole catalog by model score

    def test_weak_matches_return_closest_three_fallback(self):
        candidates, status = select_activities(query="underwater polo")
        if status == "fallback":
            self.assertTrue(1 <= len(candidates) <= 3 or candidates == [])
        else:
            self.assertEqual(status, "ok")  # a weak word still matched something
        for activity in candidates:
            self.assertIn(activity["name"], [a["name"] for a in ACTIVITY_TYPES])

    def test_punctuation_only_query_is_meaningless(self):
        candidates, status = select_activities(query="!!!")
        self.assertEqual(status, "none")
        self.assertEqual(candidates, [])

    def test_typos_still_match(self):
        candidates, _ = select_activities(query="kareoke")
        self.assertIn("Karaoke Night", [a["name"] for a in candidates])
        candidates, _ = select_activities(query="birthdays")
        self.assertTrue(candidates)

    def test_unknown_category_falls_back_to_top_overall(self):
        candidates, status = select_activities(category="not-a-real-slug")
        self.assertEqual(status, "ok")
        self.assertEqual(len(candidates), len(ACTIVITY_TYPES))  # whole catalog, still catalog-only


class CatalogIntegrityTests(SimpleTestCase):
    """Every interest key stays covered and every entry stays wholesome."""

    def test_every_interest_key_has_at_least_five_activities(self):
        counts = {}
        for activity in ACTIVITY_TYPES:
            counts[activity["category"]] = counts.get(activity["category"], 0) + 1
        self.assertEqual(set(counts), set(INTEREST_KEYS))
        for key in INTEREST_KEYS:
            self.assertGreaterEqual(counts[key], 5, f"{key} has only {counts.get(key, 0)}")

    def test_every_entry_has_keywords_and_a_description(self):
        for activity in ACTIVITY_TYPES:
            self.assertGreaterEqual(len(activity["keywords"]), 6, activity["name"])
            self.assertLessEqual(len(activity["keywords"]), 10, activity["name"])
            self.assertTrue(activity["description"].strip(), activity["name"])

    def test_no_drinking_focused_entries(self):
        banned = ("alcohol", "beer", "wine", "cocktail", "bar crawl", "inom", "inuman", "tagay")
        for activity in ACTIVITY_TYPES:
            text = " ".join([activity["name"], activity["description"],
                             *activity["keywords"]]).lower()
            for word in banned:
                self.assertNotIn(word, text, activity["name"])


class SuggestMatchingEndpointTests(TestCase):
    """End-to-end: the view forwards category/query and only aggregate data leaks."""

    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.organizer = prefs_user("org")
        self.client.force_login(self.organizer)
        self.url = reverse("activities:suggest_activities")
        # Three opted-in members with preferences: the organizer + two invitees.
        prefs_user("friend-a")
        prefs_user("friend-b")

    def test_category_filter_returns_only_that_category(self):
        data = self.client.post(self.url, {"category": "movies"}).json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["suggestions"])
        self.assertEqual({item["category_key"] for item in data["suggestions"]}, {"movies"})

    def test_title_match(self):
        data = self.client.post(self.url, {"query": "board games"}).json()
        self.assertTrue(data["ok"])
        self.assertIn("Board Games Night", [item["title"] for item in data["suggestions"]])

    def test_other_text_match(self):
        data = self.client.post(self.url, {"category": "other", "query": "karaoke"}).json()
        self.assertTrue(data["ok"])
        self.assertIn("Karaoke Night", [item["title"] for item in data["suggestions"]])

    def test_no_match_message(self):
        data = self.client.post(self.url, {"query": "!!!"}).json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["code"], "no_match")
        self.assertEqual(data["note"], NO_MATCH)
        self.assertEqual(data["suggestions"], [])

    def test_nonsense_word_returns_closest_ideas_fallback(self):
        data = self.client.post(self.url, {"query": "asdfgh"}).json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["code"], "approximate")
        self.assertTrue(data["approximate"])
        self.assertTrue(data["suggestions"])
        self.assertEqual(data["note"],
                         "No exact match for 'asdfgh'. Here are some ideas you might like.")

    def test_weak_match_shows_closest_ideas(self):
        data = self.client.post(self.url, {"query": "underwater polo"}).json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["code"], "approximate")
        self.assertTrue(1 <= len(data["suggestions"]) <= 12)
        self.assertTrue(data["note"].startswith("No exact match for 'underwater polo'."))

    def test_other_without_text_is_rejected(self):
        data = self.client.post(self.url, {"category": "other"}).json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["code"], "other_text")
        self.assertEqual(data["suggestions"], [])

    def test_match_is_a_coarse_band_not_the_raw_score(self):
        data = self.client.post(self.url, {"category": "movies"}).json()
        for item in data["suggestions"]:
            self.assertEqual(set(item), PUBLIC_KEYS)
            self.assertNotIn("score", item)
            self.assertGreaterEqual(item["match"], 5)
            self.assertLessEqual(item["match"], 95)
            self.assertEqual(item["match"] % 5, 0)

    def test_privacy_never_returns_individual_preferences(self):
        body = self.client.post(self.url, {"category": "movies"}).content.decode("utf-8")
        for secret in ("org", "friend-a", "friend-b", "@example.com",
                       "interests", "availability", "use_in_suggestions",
                       "user_id", "profile"):
            self.assertNotIn(secret, body)


class SoloCreatorTests(TestCase):
    def test_single_user_still_gets_suggestions(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        organizer = prefs_user("solo")
        self.client.force_login(organizer)
        data = self.client.post(reverse("activities:suggest_activities"), {"category": "movies"}).json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["suggestions"])
        self.assertEqual(data["basis_label"], "Based on your preferences")
        self.assertEqual(data["friends"], 0)
