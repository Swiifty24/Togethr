"""Occasion words match; smarter matching keeps category scope and privacy."""
from django.test import TestCase
from django.urls import reverse

from activities.models import Category
from activities.tests.test_suggestions import make_user, prefs_user

PUBLIC_KEYS = {"name", "title", "category", "category_key", "category_id", "budget",
               "reason", "match"}


class OccasionMatchingTests(TestCase):
    """End-to-end against the real trained model + catalog."""

    def setUp(self):
        Category.objects.get_or_create(slug="movies", defaults={"name": "Movies & Film"})
        self.organizer = prefs_user("org")
        self.client.force_login(self.organizer)
        self.url = reverse("activities:suggest_activities")

    def query(self, word, category="other"):
        return self.client.post(self.url, {"category": category, "query": word}).json()

    def titles(self, data):
        return [s["title"] for s in data["suggestions"]]

    def test_occasion_words_return_at_least_one_sensible_result(self):
        checks = [
            ("birthday", ("Birthday",)),
            ("bday", ("Birthday",)),
            ("birthdays", ("Birthday",)),
            ("kareoke", ("Karaoke", "Videoke")),
            ("videoke", ("Karaoke", "Videoke")),
            ("anniversary", ("Anniversary",)),
            ("graduation", ("Graduation",)),
            ("despedida", ("Despedida",)),
        ]
        for word, expected in checks:
            data = self.query(word)
            self.assertTrue(data["ok"], word)
            self.assertTrue(data["suggestions"], word)
            titles = self.titles(data)
            self.assertTrue(
                any(any(keyword in title for keyword in expected) for title in titles),
                f"{word!r} returned no sensible result: {titles[:5]}",
            )

    def test_nonsense_word_returns_closest_ideas_fallback(self):
        data = self.query("asdfgh")
        self.assertTrue(data["ok"])
        self.assertEqual(data["code"], "approximate")
        self.assertTrue(data["suggestions"])
        self.assertEqual(set(data["suggestions"][0]), PUBLIC_KEYS)
        self.assertEqual(data["note"],
                         "No exact match for 'asdfgh'. Here are some ideas you might like.")

    def test_real_category_filters_first(self):
        data = self.query("birthday", category="music-events")
        self.assertTrue(data["ok"])
        self.assertTrue(data["suggestions"])
        self.assertEqual({s["category_key"] for s in data["suggestions"]}, {"music-events"})

    def test_other_card_searches_the_whole_catalog(self):
        data = self.query("karaoke", category="other")
        self.assertTrue(data["ok"])
        self.assertTrue(any(s["category_key"] != "other" for s in data["suggestions"]))
        self.assertTrue(any("Karaoke" in title for title in self.titles(data)))

    def test_no_individual_data_leaks(self):
        secret = make_user("secretfriend", interests=["hidden-interest"],
                           location="SECRETAREA", group_size="size_large")
        response = self.client.post(self.url, {"category": "other", "query": "birthday",
                                               "invitee_ids": [secret.pk]})
        data = response.json()
        self.assertTrue(data["ok"])
        body = response.content.decode("utf-8")
        for value in ("secretfriend", "@example.com", "hidden-interest",
                      "SECRETAREA", "size_large"):
            self.assertNotIn(value, body)
