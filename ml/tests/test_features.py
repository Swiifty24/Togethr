"""The shared feature builder must be bounded and match the model contract."""
import unittest

from activities.choices import BUDGET_KEYS, GROUP_SIZE_KEYS, INTEREST_KEYS
from ml.activity_catalog import ACTIVITY_TYPES, ACTIVITY_NAMES
from ml.features import CSV_COLUMNS, FEATURE_COLUMNS, build_features, build_raw, build_row

DAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
SLOTS = {"morning", "afternoon", "evening"}


class CatalogTests(unittest.TestCase):
    def test_about_thirty_activity_types(self):
        self.assertGreaterEqual(len(ACTIVITY_TYPES), 25)
        self.assertLessEqual(len(ACTIVITY_TYPES), 35)
        self.assertEqual(len(ACTIVITY_NAMES), len(set(ACTIVITY_NAMES)))

    def test_catalog_uses_stable_known_keys(self):
        for activity in ACTIVITY_TYPES:
            self.assertIn(activity["category"], INTEREST_KEYS, activity["name"])
            self.assertIn(activity["budget"], BUDGET_KEYS, activity["name"])
            self.assertIn(activity["group_size"], GROUP_SIZE_KEYS, activity["name"])
            self.assertIn(activity["indoor_outdoor"], ("indoor", "outdoor"), activity["name"])
            self.assertTrue(activity["best_days"] and set(activity["best_days"]) <= DAYS, activity["name"])
            self.assertTrue(activity["best_times"] and set(activity["best_times"]) <= SLOTS, activity["name"])


class FeatureTests(unittest.TestCase):
    def test_only_feature_columns_and_bounded_values(self):
        activity = ACTIVITY_TYPES[0]
        raw = build_raw(activity, {"interests": [activity["category"]], "budget": activity["budget"],
                                   "group_size": activity["group_size"], "availability": [],
                                   "area": "anywhere"})
        features = build_features(raw)
        self.assertEqual(set(features), set(FEATURE_COLUMNS))
        for name, value in features.items():
            self.assertGreaterEqual(value, 0.0, name)
            self.assertLessEqual(value, 1.0, name)

    def test_perfect_match_scores_one(self):
        activity = dict(ACTIVITY_TYPES[0])
        slots = [f"{day}_{slot}" for day in activity["best_days"] for slot in activity["best_times"]]
        raw = build_raw(activity, {"interests": [activity["category"]], "budget": activity["budget"],
                                   "availability": slots, "group_size": activity["group_size"],
                                   "area": ""})
        features = build_features(raw)
        self.assertEqual(features["interest_match"], 1.0)
        self.assertEqual(features["budget_fit"], 1.0)
        self.assertEqual(features["schedule_fit"], 1.0)
        self.assertEqual(features["group_fit"], 1.0)

    def test_blank_profile_is_neutral_not_crashing(self):
        raw = build_raw(ACTIVITY_TYPES[0], {})
        features = build_features(raw)
        self.assertEqual(features["interest_match"], 0.0)
        self.assertEqual(features["budget_fit"], 0.5)
        self.assertEqual(features["schedule_fit"], 0.5)
        self.assertEqual(features["group_fit"], 0.5)
        self.assertEqual(features["area_match"], 1.0)  # no area constraint on the activity

    def test_string_and_list_cells_parse_the_same(self):
        activity = ACTIVITY_TYPES[0]
        base = {"category": activity["category"], "activity_budget": activity["budget"],
                "activity_group_size": activity["group_size"], "indoor_outdoor": activity["indoor_outdoor"],
                "best_days": "mon|tue", "best_times": "morning", "activity_area": "anywhere",
                "user_budget": "", "user_area": "", "user_group_size": ""}
        as_string = build_features({**base, "user_interests": "movies|games-hangouts",
                                    "user_availability": "mon_morning,tue_morning"})
        as_list = build_features({**base, "user_interests": ["movies", "games-hangouts"],
                                  "user_availability": ["mon_morning", "tue_morning"]})
        self.assertEqual(as_string, as_list)

    def test_row_has_schema_order_and_label(self):
        row = build_row("p1", ACTIVITY_TYPES[0], {}, joined=1)
        self.assertEqual(list(row), CSV_COLUMNS)
        self.assertEqual(row["person_id"], "p1")
        self.assertEqual(row["joined"], 1)
        self.assertEqual(build_row("p1", ACTIVITY_TYPES[0], {})["joined"], "")
