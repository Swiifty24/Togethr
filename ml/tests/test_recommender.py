"""Recommender tests that need no scikit-learn / joblib install (model is mocked)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ml import recommender
from ml.activity_catalog import ACTIVITY_TYPES
from ml.features import FEATURE_COLUMNS

FIELDS = {"name", "category", "score", "reason"}


class FakeModel:
    """Minimal stand-in for a trained classifier."""

    classes_ = [0, 1]

    def predict_proba(self, rows):
        return [[0.4, 0.6] for _ in rows]


def fake_bundle():
    return {"model": FakeModel(), "feature_columns": list(FEATURE_COLUMNS),
            "sklearn_version": "test", "activity_names": [a["name"] for a in ACTIVITY_TYPES]}


class MissingModelTests(unittest.TestCase):
    def test_missing_model_returns_empty_list_never_crashes(self):
        missing = Path(tempfile.gettempdir()) / "no_such_recommender_model_987654.pkl"
        if missing.exists():
            missing.unlink()
        with mock.patch.object(recommender, "MODEL_PATH", missing):
            self.assertEqual(recommender.recommend([], {}, top_n=3), [])
            self.assertEqual(recommender.recommend([{}], None, top_n=5), [])
            self.assertEqual(recommender.recommend(None, None, top_n=3), [])

    def test_top_n_zero_returns_empty_list(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            self.assertEqual(recommender.recommend([{}], {}, top_n=0), [])

    def test_unloadable_model_returns_empty_list(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=None):
            self.assertEqual(recommender.recommend([{}], {}, top_n=3), [])


class BlankProfileTests(unittest.TestCase):
    def test_blank_profiles_do_not_crash_and_return_top_n(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            results = recommender.recommend([{}, {}], {}, top_n=3)
        self.assertEqual(len(results), 3)
        for item in results:
            self.assertEqual(set(item), FIELDS)
            self.assertTrue(item["name"])
            self.assertTrue(item["reason"])
            self.assertGreaterEqual(item["score"], 0.0)
            self.assertLessEqual(item["score"], 1.0)
        # Constant probability -> stable alphabetical ordering.
        self.assertEqual([i["name"] for i in results], sorted(i["name"] for i in results))

    def test_single_dict_none_users_and_none_context(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            self.assertEqual(len(recommender.recommend({}, None, top_n=3)), 3)
            self.assertEqual(len(recommender.recommend([], None, top_n=3)), 3)
            self.assertEqual(len(recommender.recommend(None, None, top_n=3)), 3)

    def test_top_n_limits_results(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            self.assertEqual(len(recommender.recommend([{}], {}, top_n=1)), 1)
            self.assertEqual(len(recommender.recommend([{}], {}, top_n=10)), 10)

    def test_group_context_filters_category(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            results = recommender.recommend([{}], {"category": "movies"}, top_n=5)
        self.assertTrue(results)
        self.assertTrue(all(item["category"] == "movies" for item in results))

    def test_unknown_category_filter_returns_empty_list(self):
        with mock.patch.object(recommender, "_load_bundle", return_value=fake_bundle()):
            self.assertEqual(recommender.recommend([{}], {"category": "not-a-category"}, top_n=3), [])
