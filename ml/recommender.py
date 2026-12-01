"""Group-aware activity recommendations.

`recommend(users_preferences, group_context, top_n=3)` predicts each person's
chance of joining each activity type with the trained Random Forest
(ml/recommender_model.pkl), averages the probability across the whole group, and
returns the top N activity types with a short reason each. All preferences are
optional; blank profiles are scored with neutral defaults. Returns an empty list
(never crashes) if the model file is missing or cannot be loaded.

No personal identity is used or needed; nothing leaves the process.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.activity_catalog import ACTIVITY_TYPES  # noqa: E402
from ml.features import FEATURE_COLUMNS, build_features, build_raw  # noqa: E402
from ml.paths import MODEL_PATH  # noqa: E402

# group_context key(s) that, when present, apply to everyone in the group.
# Personal tastes (interests/budget/availability/group_size) are never overridden.
SHARED_KEYS = ("area",)


def _load_bundle():
    """Load the saved model bundle, or None if missing/unloadable."""
    if not MODEL_PATH.is_file():
        return None
    try:
        import joblib
    except ImportError:
        return None
    try:
        bundle = joblib.load(MODEL_PATH)
    except (OSError, EOFError, ValueError, AttributeError, ModuleNotFoundError):
        return None
    if not isinstance(bundle, dict) or bundle.get("model") is None:
        return None
    return bundle


def _clean_user(user):
    """Tolerate None/missing keys and non-string values in a preferences dict."""
    user = user or {}
    return {
        "interests": user.get("interests") or [],
        "budget": (user.get("budget") or ""),
        "availability": user.get("availability") or [],
        "area": (user.get("area") or ""),
        "group_size": (user.get("group_size") or ""),
    }


def _positive_index(model):
    """Which column of predict_proba holds P(joined=1)?"""
    classes = list(getattr(model, "classes_", [0, 1]))
    return classes.index(1) if 1 in classes else len(classes) - 1


def _reason(features, is_outdoor):
    """Short, honest reason from the strongest matched signal."""
    # Concrete signals only; area_match is often constant and kept as a model feature.
    # Aggregate only: no counts, no detail that points at any one person.
    candidates = [
        ("interest_match", "Matches what most of the group enjoys"),
        ("schedule_fit", "Fits most of the group's availability"),
        ("budget_fit", "Fits the group's budget"),
        ("group_fit", "Suits the group's size"),
    ]
    best = max(candidates, key=lambda pair: features.get(pair[0], 0.0))
    if features.get(best[0], 0.0) >= 0.75:
        return best[1]
    if is_outdoor:
        return "A nice outdoors pick"
    return "A flexible pick for the group"


def recommend(users_preferences, group_context, top_n=3):
    """Return up to `top_n` {name, category, score, reason} dicts, or [] if no model.

    users_preferences: list of per-person dicts with optional keys
      interests[], budget, availability[], area, group_size. A single blank
      dict, an empty list, or None are all fine (treated as no preferences).
    group_context: optional dict; `area` applies to everyone for this plan;
      `category` filters the activity type's category; `indoor_outdoor` filters
      indoor/outdoor. Personal preferences are never overridden.
    """
    bundle = _load_bundle()
    if bundle is None:
        return []
    if top_n is None:
        top_n = 3
    top_n = max(0, int(top_n))
    if top_n == 0:
        return []

    model = bundle["model"]
    feature_columns = tuple(bundle.get("feature_columns") or FEATURE_COLUMNS)
    positive = _positive_index(model)

    if users_preferences is None:
        users = []
    elif isinstance(users_preferences, dict):
        users = [users_preferences]
    else:
        users = list(users_preferences)
    clean_users = [_clean_user(user) for user in users] or [_clean_user({})]

    context = dict(group_context or {})
    shared = {key: context[key] for key in SHARED_KEYS if context.get(key)}
    category_filter = (context.get("category") or "").strip().lower() or None
    place_filter = (context.get("indoor_outdoor") or "").strip().lower() or None

    merged_users = [{**user, **shared} for user in clean_users]
    scored = []
    group_size = len(merged_users)
    for activity in ACTIVITY_TYPES:
        if category_filter and activity["category"] != category_filter:
            continue
        if place_filter and activity["indoor_outdoor"] != place_filter:
            continue

        probabilities = []
        totals = {name: 0.0 for name in FEATURE_COLUMNS}
        for user in merged_users:
            features = build_features(build_raw(activity, user))
            row = [features[name] for name in feature_columns if name in features]
            if len(row) != len(feature_columns):
                row = [features[name] for name in FEATURE_COLUMNS]
            try:
                probability = float(model.predict_proba([row])[0][positive])
            except Exception:
                return []  # a broken model must never crash recommendations
            probabilities.append(probability)
            for name in FEATURE_COLUMNS:
                totals[name] += features[name]

        average = sum(probabilities) / len(probabilities) if probabilities else 0.0
        averaged = {name: totals[name] / group_size for name in FEATURE_COLUMNS}
        scored.append({
            "name": activity["name"],
            "category": activity["category"],
            "score": round(average, 3),
            "reason": _reason(averaged, averaged["is_outdoor"] >= 0.5),
        })

    scored.sort(key=lambda item: (-item["score"], item["name"]))
    return scored[:top_n]
