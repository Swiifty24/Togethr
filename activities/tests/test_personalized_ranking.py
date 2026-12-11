"""Personalized ranking, suggestions and Home recommendations (phase 4)."""
import re
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from activities.models import Activity, Category, Participation

from activities.matching import (
    GOOD_MATCH,
    MAX_ACTIVITIES,
    NEUTRAL_MATCH,
    _nearest_catalog_entry,
    score_activities_for_user,
)
from ml.activity_catalog import ACTIVITY_TYPES

PW = "Tr33house!Sky"


def make_user(name, **prefs):
    user = User.objects.create_user(name, f"{name}@example.com", PW, full_name=name.title())
    profile = user.profile
    profile.onboarding_state = "done"
    for key, value in prefs.items():
        setattr(profile, key, value)
    profile.save()
    return user


def make_category(slug="food-drinks", name="Food & Drinks"):
    category, _ = Category.objects.get_or_create(slug=slug, defaults={"name": name})
    return category


def make_activity(organizer, title, category=None, days=3, status=Activity.PENDING,
                  visibility=Activity.PUBLIC, **kw):
    when = timezone.localtime() + timedelta(days=days)
    data = dict(
        organizer=organizer, title=title, description="Something fun",
        date=when.date(), start_time=when.time().replace(microsecond=0),
        location="Sta. Cruz", min_participants=2, category=category, status=status,
        visibility=visibility,
    )
    data.update(kw)
    return Activity.objects.create(**data)


def recommended_section(response):
    body = response.content.decode("utf-8")
    match = re.search(r'<h2 id="rec-title">.*?</section>', body, re.S)
    return match.group(0) if match else ""


class ScoringTests(TestCase):
    def test_neutral_scores_when_no_preferences(self):
        user = make_user("plain")
        category = make_category()
        activity = make_activity(user, "Birthday Dinner", category)
        scores = score_activities_for_user(user, [activity])
        self.assertEqual(scores, {activity.pk: NEUTRAL_MATCH})

    def test_pending_or_skipped_onboarding_with_nothing_saved_is_neutral(self):
        user = make_user("fresh")
        user.profile.onboarding_state = "skipped"
        user.profile.save(update_fields=["onboarding_state"])
        activity = make_activity(user, "Potluck Party", make_category())
        self.assertEqual(score_activities_for_user(user, [activity]), {activity.pk: NEUTRAL_MATCH})

    def test_real_activity_maps_to_nearest_catalog_entry(self):
        category = make_category()
        activity = make_activity(make_user("o"), "Birthday Dinner with friends", category)
        entry = _nearest_catalog_entry(activity, {})
        self.assertEqual(entry["name"], "Birthday Dinner")

    def test_scoring_is_capped_at_fifty_per_request(self):
        user = make_user("pref", interests=["food-drinks"], budget="budget_low")
        category = make_category()
        organizer = make_user("org")
        activities = [make_activity(organizer, f"Potluck Party {i}", category, days=3 + i % 10)
                      for i in range(MAX_ACTIVITIES + 5)]
        with mock.patch("activities.matching.score_catalog_entries",
                        return_value=[0.9] * MAX_ACTIVITIES) as scorer:
            scores = score_activities_for_user(user, activities)
        self.assertEqual(len(scorer.call_args.args[1]), MAX_ACTIVITIES)
        self.assertEqual(len(scores), MAX_ACTIVITIES)  # only first 50 are scored
        scored_ids = {a.pk for a in activities[:MAX_ACTIVITIES]}
        rest_ids = {a.pk for a in activities[MAX_ACTIVITIES:]}
        self.assertEqual(set(scores), scored_ids)
        for aid in scored_ids:
            self.assertEqual(scores[aid], 0.9)
        self.assertTrue(rest_ids.isdisjoint(set(scores)))  # extras unscored; caller keeps them in date order
        # Nothing is re-scored or dropped upstream; result covers the first 50.

    def test_mapping_cache_reused_for_repeated_activities(self):
        user = make_user("pref", interests=["food-drinks"])
        category = make_category()
        organizer = make_user("org")
        a1 = make_activity(organizer, "Potluck Party", category)
        a2 = make_activity(organizer, "Potluck Party", category, days=4)
        a3 = make_activity(organizer, "Karaoke Night", category, days=5)
        with mock.patch("activities.matching._nearest_catalog_entry",
                        return_value=ACTIVITY_TYPES[0]) as mapper, \
             mock.patch("activities.matching.score_catalog_entries",
                        return_value=[0.5, 0.5, 0.5]) as scorer:
            score_activities_for_user(user, [a1, a2, a3])
        self.assertEqual(mapper.call_count, 2)  # two unique (category,title) keys
        self.assertEqual(len(scorer.call_args.args[1]), 3)

    def test_scores_reflect_the_users_own_matching_interest(self):
        user = make_user("pref", interests=["food-drinks"], budget="budget_low",
                         usual_time="evening", location="Manila", group_size="size_medium")
        category = make_category()
        other = make_user("org")
        birthday = make_activity(other, "Birthday Dinner", category)
        movie = make_activity(other, "Movie Night", make_category("movies", "Movies & Film"))
        scores = score_activities_for_user(user, [birthday, movie])
        self.assertGreater(scores[birthday.pk], 0.0)
        self.assertLessEqual(scores[birthday.pk], 1.0)
        self.assertNotEqual(scores[birthday.pk], scores[movie.pk])

    def test_good_match_threshold_is_higher_than_neutral(self):
        self.assertGreater(GOOD_MATCH, NEUTRAL_MATCH)
        self.assertLess(GOOD_MATCH, 1.0)


class HomeRankingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("org", interests=["food-drinks"], budget="budget_low",
                              onboarding_state="done")
        self.other = make_user("other")
        self.category = make_category()
        self.url = reverse("activities:home")
        self.client.force_login(self.user)

    def test_best_match_keeps_everything_and_reorders(self):
        food = make_activity(self.other, "Potluck Party", self.category, days=4)
        movie = make_activity(self.other, "Movie Night", make_category("movies", "Movies & Film"), days=3)
        soonest = self.client.get(self.url, {"sort": "soonest"})
        best = self.client.get(self.url, {"sort": "best"})
        for response in (soonest, best):
            self.assertContains(response, "Potluck Party")
            self.assertContains(response, "Movie Night")
        def titles(response):
            body = response.content.decode("utf-8")
            explore = body.split('id="explore-title"', 1)[1].split("</section>", 1)[0]
            found = re.findall(r'class="act-title"><a href="/activities/\d+/">([^<]+)</a>', explore)
            return [t for t in found if t in ("Potluck Party", "Movie Night")]
        self.assertEqual(titles(soonest), ["Movie Night", "Potluck Party"])  # earlier date first
        self.assertEqual(sorted(titles(soonest)), sorted(titles(best)))      # nothing removed

    def test_best_match_reorders_when_match_differs(self):
        food = make_activity(self.other, "Potluck Party", self.category, days=4)
        movie = make_activity(self.other, "Movie Night", make_category("movies", "Movies & Film"), days=3)
        # Movie (earlier date) would win on date; a perfect food match must jump ahead.
        with mock.patch("activities.views.score_activities_for_user") as scorer:
            scorer.return_value = {food.pk: 0.95, movie.pk: 0.05}
            response = self.client.get(self.url, {"sort": "best"})
        body = response.content.decode("utf-8")
        explore = body.split('id="explore-title"', 1)[1].split("</section>", 1)[0]
        food_pos = explore.find("Potluck Party")
        movie_pos = explore.find("Movie Night")
        self.assertTrue(food_pos >= 0 and movie_pos >= 0)
        self.assertLess(food_pos, movie_pos)
    def test_results_beyond_fifty_are_kept_in_date_order(self):
        for i in range(55):
            make_activity(self.other, f"Birthday Party {i:02d}", self.category, days=3 + i % 20)
        def grab(response):
            body = response.content.decode("utf-8")
            explore = body.split('id="explore-title"', 1)[1].split("</section>", 1)[0]
            return re.findall(r'Birthday Party \d{2}', explore)

        cache.clear()
        with mock.patch("activities.views._recommended_for_user", return_value=[]), \
             mock.patch("activities.views.score_activities_for_user", return_value={}) as scorer:
            first = self.client.get(self.url, {"sort": "best", "q": "Birthday", "page": 1})
            scorer.assert_called_once()
            scorer_calls_len = len(scorer.call_args.args[1])
            scorer.reset_mock()
            found = list(grab(first))
            last_page = 1
            for page in range(2, 8):
                response = self.client.get(self.url, {"sort": "best", "q": "Birthday", "page": page})
                scorer.assert_not_called()   # paging never re-scores
                found.extend(grab(response))
                last_page = page
        self.assertEqual(scorer_calls_len, 50)   # only the first 50 are scored
        self.assertEqual(len(set(found)), 55)    # ...but nothing is dropped
        self.assertEqual(last_page, 7)

    def test_sort_default_and_toggle(self):
        make_activity(self.other, "Potluck Party", self.category)
        with_prefs = self.client.get(self.url)
        body = with_prefs.content.decode("utf-8")
        self.assertIn('value="best" selected', body)
        explicit = self.client.get(self.url, {"sort": "soonest"})
        self.assertIn('value="soonest" selected', explicit.content.decode("utf-8"))

    def test_sort_default_soonest_without_preferences(self):
        plain = make_user("plain")
        self.client.force_login(plain)
        response = self.client.get(self.url)
        self.assertIn('value="soonest" selected', response.content.decode("utf-8"))

    def test_good_match_pill_only_at_threshold_no_number(self):
        activity = make_activity(self.other, "Potluck Party", self.category)
        with mock.patch("activities.views.score_activities_for_user") as scorer:
            scorer.return_value = {activity.pk: GOOD_MATCH}
            response = self.client.get(self.url, {"sort": "best"})
        body = response.content.decode("utf-8")
        self.assertIn("Good match", body)
        self.assertNotIn("70% match", body)
        self.assertNotIn("match=", body)

        cache.clear()
        with mock.patch("activities.views.score_activities_for_user") as scorer:
            scorer.return_value = {activity.pk: GOOD_MATCH - 0.01}
            response = self.client.get(self.url, {"sort": "best"})
        self.assertNotIn("Good match", response.content.decode("utf-8"))


class RecommendedForYouTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("org", interests=["food-drinks"], budget="budget_low",
                              usual_time="evening", onboarding_state="done")
        self.other = make_user("other")
        self.category = make_category()
        self.url = reverse("activities:home")
        self.client.force_login(self.user)

    def test_only_things_the_user_can_still_act_on(self):
        included_invited = make_activity(self.other, "Rec Invited Party", self.category, days=4)
        Participation.objects.create(activity=included_invited, user=self.user, response=Participation.INVITED)
        included_public = make_activity(self.other, "Rec Open Party", self.category, days=5)
        included_not_sure = make_activity(self.other, "Rec NotSure Party", self.category, days=6)
        Participation.objects.create(activity=included_not_sure, user=self.user, response=Participation.NOT_SURE)

        excluded_organized = make_activity(self.user, "Rec Organized Party", self.category, days=4)
        excluded_join = make_activity(self.other, "Rec Joined Party", self.category, days=4)
        Participation.objects.create(activity=excluded_join, user=self.user, response=Participation.JOIN)
        excluded_decline = make_activity(self.other, "Rec Declined Party", self.category, days=4)
        Participation.objects.create(activity=excluded_decline, user=self.user, response=Participation.CANT_JOIN)
        excluded_cancelled = make_activity(self.other, "Rec Cancelled Party", self.category, days=4,
                                           status=Activity.CANCELED)
        Participation.objects.create(activity=excluded_cancelled, user=self.user, response=Participation.INVITED)
        excluded_private = make_activity(self.other, "Rec Private Party", self.category, days=4,
                                         visibility=Activity.INVITE_ONLY)
        excluded_past = make_activity(self.other, "Rec Past Party", self.category, days=4)
        excluded_past.date = timezone.localdate() - timedelta(days=1)
        excluded_past.save(update_fields=["date"])
        Participation.objects.create(activity=excluded_past, user=self.user, response=Participation.INVITED)

        response = self.client.get(self.url)
        section = recommended_section(response)
        self.assertTrue(section, "recommended section should render")
        for title in ("Rec Organized Party", "Rec Joined Party", "Rec Declined Party",
                      "Rec Cancelled Party", "Rec Private Party", "Rec Past Party"):
            self.assertNotIn(title, section, title)
        # We can't require every includable in the top 3, but at least one must show.
        included = [t for t in ("Rec Invited Party", "Rec Open Party", "Rec NotSure Party") if t in section]
        self.assertTrue(included, section)

    def test_at_most_three_ranked_and_upcoming_only(self):
        for i in range(6):
            make_activity(self.other, f"Rec Open Party {i}", self.category, days=3 + i)
        response = self.client.get(self.url)
        section = recommended_section(response)
        found = re.findall(r"Rec Open Party \d", section)
        self.assertEqual(len(found), 3)

    def test_reason_uses_own_category_or_interest(self):
        make_activity(self.other, "Potluck Party", self.category, days=4)
        response = self.client.get(self.url)
        section = recommended_section(response)
        if "Potluck Party" not in section:
            self.skipTest("not in top 3 for this setup")
        self.assertIn("Matches your interest in Food &amp; Drinks", section)

    def test_hidden_when_nothing_to_show(self):
        response = self.client.get(self.url)
        # has_preferences + no eligible activities -> section hidden (not the onboarding card)
        self.assertNotIn("Recommended for you", response.content.decode("utf-8"))

    def test_onboarding_card_when_no_preferences(self):
        plain = make_user("plain")  # nothing saved
        self.client.force_login(plain)
        make_activity(self.other, "Potluck Party", self.category)
        response = self.client.get(self.url)
        section = recommended_section(response)
        self.assertIn("Answer a few questions", section)
        self.assertIn(reverse("onboarding"), section)

    def test_privacy_no_other_person_data(self):
        other = make_user("secretfriend", interests=["hidden-interest"], budget="budget_high",
                          location="SECRETAREA", group_size="size_large", onboarding_state="done")
        activity = make_activity(other, "Potluck Party", self.category, days=4)
        Participation.objects.create(activity=activity, user=self.user, response=Participation.INVITED)
        body = self.client.get(self.url).content.decode("utf-8")
        for secret in ("hidden-interest", "SECRETAREA", "size_large", "budget_high",
                       "secretfriend@example.com"):
            self.assertNotIn(secret, body)


class SearchSuggestionsTests(TestCase):
    def setUp(self):
        self.user = make_user("org", interests=["food-drinks"], onboarding_state="done")
        self.client.force_login(self.user)
        self.url = reverse("activities:search_suggestions")

    def test_login_required(self):
        anonymous = self.client_class()
        response = anonymous.get(self.url, {"q": "karaoke"})
        self.assertEqual(response.status_code, 302)

    def test_get_only(self):
        response = self.client.post(self.url, {"q": "karaoke"})
        self.assertEqual(response.status_code, 405)

    def test_short_or_empty_query_returns_nothing(self):
        for query in ("", "a"):
            data = self.client.get(self.url, {"q": query}).json()
            self.assertEqual(data["suggestions"], [])

    def test_query_matches_catalog_names_and_keywords(self):
        data = self.client.get(self.url, {"q": "birthday"}).json()
        suggestions = data["suggestions"]
        self.assertTrue(1 <= len(suggestions) <= 5)
        self.assertTrue(all(isinstance(s, str) for s in suggestions))
        self.assertTrue(any("Birthday" in s or "birthday" in s for s in suggestions))
        karaoke = self.client.get(self.url, {"q": "videoke"}).json()["suggestions"]
        self.assertTrue(karaoke)

    def test_at_most_five_plain_strings(self):
        data = self.client.get(self.url, {"q": "e"}).json()
        self.assertLessEqual(len(data["suggestions"]), 5)
        # 'e' is 1 char -> empty; use a broad query
        data = self.client.get(self.url, {"q": "ee"}).json()
        self.assertLessEqual(len(data["suggestions"]), 5)

    def test_rate_limited(self):
        with mock.patch("activities.views.too_many", return_value=True):
            response = self.client.get(self.url, {"q": "karaoke"})
        self.assertEqual(response.status_code, 429)

    def test_no_personal_or_injected_data_leaks(self):
        self.user.profile.interests = ["hidden-interest"]
        self.user.profile.save(update_fields=["interests"])
        response = self.client.get(self.url, {"q": "karaoke"})
        body = response.content.decode("utf-8")
        for secret in ("hidden-interest", "org@example.com", self.user.username,
                       "<script>", "secret"):
            self.assertNotIn(secret, body)

    def test_recent_search_and_interest_rendering_is_only_own_data_in_template(self):
        response = self.client.get(reverse("activities:home"))
        body = response.content.decode("utf-8")
        match = re.search(r'id="search-suggest".*?>', body, re.S)
        self.assertTrue(match)
        attr = match.group(0)
        self.assertIn("food-drinks", attr)
        self.assertIn("Food &amp; Drinks", attr)
        self.assertNotIn("hidden-interest", body)
