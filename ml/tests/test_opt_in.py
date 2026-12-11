import unittest
from unittest import mock

from ml import recommender
from ml.activity_catalog import ACTIVITY_TYPES
from ml.features import FEATURE_COLUMNS


class InterestModel:
    classes_ = [0, 1]

    def predict_proba(self, rows):
        probability = rows[0][0]  # interest_match is the first shared feature.
        return [[1.0 - probability, probability]]


def fake_bundle():
    return {
        "model": InterestModel(),
        "feature_columns": list(FEATURE_COLUMNS),
        "sklearn_version": "test",
        "activity_names": [activity["name"] for activity in ACTIVITY_TYPES],
    }


class OptInRecommenderTests(unittest.TestCase):
    def test_explicitly_opted_out_person_returns_no_recommendations(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            result = recommender.recommend([{"use_in_suggestions": False, "interests": ["movies"]}], {}, top_n=3)
        self.assertEqual(result, [])

    def test_opted_out_person_cannot_change_scoring_and_opted_in_person_remains(self):
        opted_in = {"use_in_suggestions": True, "interests": []}
        opted_out = {
            "use_in_suggestions": False,
            "interests": ["movies", "music-events", "food-drinks"],
            "budget": "budget_high",
            "availability": ["mon_morning"],
            "area": "Manila",
            "group_size": "size_large",
        }
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            without = recommender.recommend([opted_in], {}, top_n=10)
            with_opted_out = recommender.recommend([opted_in, opted_out], {}, top_n=10)
        self.assertEqual(with_opted_out, without)

    def test_missing_flag_keeps_backward_compatible_opted_in_default(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            result = recommender.recommend([{}], {}, top_n=1)
        self.assertEqual(len(result), 1)
