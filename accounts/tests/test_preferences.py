from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from activities.choices import (
    AVAILABILITY_CHOICES, AVAILABILITY_KEYS, BUDGET_KEYS, GROUP_SIZE_KEYS, INTEREST_KEYS,
)
from activities.models import Activity, Category
from members.forms import ProfileForm

STRONG = "Tr33house!Sky"
PRIVACY_NOTE = "Used only to suggest activities. Other members never see your individual preferences."


def make_user(username="sam"):
    return User.objects.create_user(username=username, email=f"{username}@example.com", password=STRONG)


class ChoiceKeysTests(TestCase):
    def test_keys_are_stable_unique_and_complete(self):
        self.assertEqual(len(AVAILABILITY_CHOICES), 21)
        self.assertEqual(len(set(AVAILABILITY_KEYS)), 21)
        for keys in (INTEREST_KEYS, BUDGET_KEYS, GROUP_SIZE_KEYS):
            self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("movies", INTEREST_KEYS)
        self.assertIn("sat_evening", AVAILABILITY_KEYS)
        self.assertIn("budget_low", BUDGET_KEYS)
        self.assertIn("size_small", GROUP_SIZE_KEYS)

    def test_every_category_has_an_interest_and_the_reverse(self):
        category_slugs = set(Category.objects.values_list("slug", flat=True))
        self.assertEqual(category_slugs, set(INTEREST_KEYS))


class ProfilePreferenceTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.url = reverse("members:profile")

    def post_profile(self, **extra):
        data = {"full_name": "Sam Rivera", "username": "samrivera"}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_preferences_can_all_be_blank(self):
        r = self.post_profile()
        self.assertRedirects(r, self.url)
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual((profile.interests, profile.availability, profile.budget, profile.group_size),
                         ([], [], "", ""))

    def test_valid_keys_are_saved_and_shown_only_to_the_owner(self):
        r = self.post_profile(
            interests=["sports-fitness", "movies"], availability=["sat_evening", "mon_morning"],
            budget="budget_medium", group_size="size_small",
        )
        self.assertRedirects(r, self.url)
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(profile.interests, ["movies", "sports-fitness"])  # canonical order
        self.assertEqual(profile.availability, ["mon_morning", "sat_evening"])
        self.assertEqual((profile.budget, profile.group_size), ("budget_medium", "size_small"))

        page = self.client.get(self.url)
        self.assertContains(page, PRIVACY_NOTE)
        self.assertContains(page, "Movies &amp; Film")
        self.assertContains(page, "Saturday")
        self.assertContains(page, "Saturday Evening")
        self.assertContains(page, 'for="id_availability_17"')  # labels are properly associated

        # Another signed-in member only ever gets their own profile page.
        other = make_user("lee")
        other.profile.interests = ["study-learning"]
        other.profile.save(update_fields=["interests"])
        self.client.force_login(other)
        page = self.client.get(self.url)
        self.assertEqual(page.context["form"].initial["interests"], ["study-learning"])
        self.assertNotContains(page, "sam@example.com")  # the other member's details stay private

    def test_invalid_keys_are_rejected_without_changing_the_profile(self):
        form = ProfileForm({"full_name": "Sam Rivera", "username": "samrivera",
                            "interests": ["movies", "not-a-real-interest"],
                            "availability": ["sat_night"], "budget": "budget_free",
                            "group_size": "size_huge"},
                           user=self.user)
        self.assertFalse(form.is_valid())
        for field in ("interests", "availability", "budget", "group_size"):
            self.assertIn(field, form.errors)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.interests, [])

    def test_invalid_post_through_the_view_does_not_save(self):
        r = self.post_profile(interests=["not-a-real-interest"], budget="budget_free")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select a valid choice")
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.interests, [])
        self.assertEqual(self.user.profile.budget, "")


class ActivityPreferenceTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.url = reverse("activities:create")
        self.category = Category.objects.first().pk
        self.day = (timezone.localdate() + timedelta(days=5)).isoformat()

    def activity_data(self, **extra):
        data = {"title": "Dinner and a movie", "description": "Plan", "category": self.category,
                "date": self.day, "start_time": "18:00", "location": "City centre",
                "min_participants": 2, "visibility": "public"}
        data.update(extra)
        return data

    def test_new_fields_are_optional_and_saved(self):
        r = self.client.post(self.url, self.activity_data(budget="budget_low", group_size="size_medium"))
        activity = Activity.objects.get(title="Dinner and a movie")
        self.assertRedirects(r, reverse("activities:detail", args=[activity.pk]))
        self.assertEqual((activity.budget, activity.group_size), ("budget_low", "size_medium"))

        blank = self.client.post(self.url, self.activity_data(title="No budget given"))
        other = Activity.objects.get(title="No budget given")
        self.assertRedirects(blank, reverse("activities:detail", args=[other.pk]))
        self.assertEqual((other.budget, other.group_size), ("", ""))

    def test_invalid_budget_or_group_size_is_rejected(self):
        r = self.client.post(self.url, self.activity_data(budget="budget_free", group_size="size_huge"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select a valid choice")
        self.assertFalse(Activity.objects.filter(title="Dinner and a movie").exists())

    def test_form_labels_separate_minimum_from_expected_group_size(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Minimum participants")
        self.assertContains(page, "Expected group size")
        self.assertContains(page, "Estimated budget per person")
        self.assertContains(page, "not your expected group size")
