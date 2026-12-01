"""The single shared feature builder used by training, surveys AND prediction.

Training, `survey_to_dataset.py`, `make_dataset.py` and `recommender.py` all call
`build_features(raw)` on the same raw column names, so a model trained offline
sees exactly the features produced at inference time.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from activities.choices import BUDGET_KEYS, GROUP_SIZE_KEYS  # noqa: E402

PERSON_COLUMN = "person_id"
LABEL_COLUMN = "joined"

RAW_COLUMNS = [
    "person_id", "activity_type", "category",
    "activity_budget", "activity_group_size", "indoor_outdoor", "best_days", "best_times",
    "activity_area", "user_interests", "user_budget", "user_availability", "user_area",
    "user_group_size",
]
FEATURE_COLUMNS = [
    "interest_match", "budget_fit", "schedule_fit", "group_fit", "area_match", "is_outdoor",
]
CSV_COLUMNS = RAW_COLUMNS + FEATURE_COLUMNS + [LABEL_COLUMN]

_BUDGET_ORDER = {key: index for index, key in enumerate(BUDGET_KEYS)}
_GROUP_ORDER = {key: index for index, key in enumerate(GROUP_SIZE_KEYS)}


def _clean_str(value):
    """Treat None, NaN, and 'nan' as empty; always return a stripped string."""
    if value is None:
        return ""
    if isinstance(value, float) and value != value:  # NaN != NaN
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none") else text


def _values(value):
    """Accept a list, a 'a|b' CSV cell, or a Google Forms 'a, b' string."""
    if value is None:
        return []
    if isinstance(value, float) and value != value:
        return []
    if isinstance(value, (list, tuple, set)):
        return [cleaned.lower() for item in value if (cleaned := _clean_str(item))]
    text = _clean_str(value).lower()
    if not text:
        return []
    return [part.strip().lower() for part in text.replace("|", ",").split(",") if part.strip()]


def _band_fit(user_key, activity_key, order, neutral=0.5):
    """1.0 same band, 0.5 adjacent, 0.0 far; neutral when unknown/blank."""
    user_key = _clean_str(user_key).lower()
    activity_key = _clean_str(activity_key).lower()
    if not user_key or user_key not in order or activity_key not in order:
        return neutral
    distance = abs(order[user_key] - order[activity_key])
    return {0: 1.0, 1: 0.5}.get(distance, 0.0)


def build_raw(activity, user):
    """Raw columns for one (activity, person) pair; person_id/joined added by caller."""
    return {
        "activity_type": activity["name"],
        "category": activity["category"],
        "activity_budget": activity["budget"],
        "activity_group_size": activity["group_size"],
        "indoor_outdoor": activity["indoor_outdoor"],
        "best_days": "|".join(activity["best_days"]),
        "best_times": "|".join(activity["best_times"]),
        "activity_area": (activity.get("area") or "anywhere"),
        "user_interests": "|".join(_values(user.get("interests"))),
        "user_budget": (user.get("budget") or ""),
        "user_availability": "|".join(_values(user.get("availability"))),
        "user_area": str(user.get("area") or "").strip().lower(),
        "user_group_size": (user.get("group_size") or ""),
    }


def build_features(raw):
    """THE feature builder. Returns only FEATURE_COLUMNS, values 0.0-1.0.

    Safe for blank cells AND for pandas NaN values read from a CSV.
    """
    interests = set(_values(raw.get("user_interests")))
    availability = set(_values(raw.get("user_availability")))
    days = _values(raw.get("best_days"))
    slots = _values(raw.get("best_times"))
    activity_slots = [f"{day}_{slot}" for day in days for slot in slots]

    if activity_slots:
        schedule = (sum(slot in availability for slot in activity_slots) / len(activity_slots)
                    if availability else 0.5)
    else:
        schedule = 0.5

    activity_area = _clean_str(raw.get("activity_area")).lower()
    area = _clean_str(raw.get("user_area")).lower()
    if not activity_area or activity_area == "anywhere":
        area_fit = 1.0
    elif not area:
        area_fit = 0.5
    else:
        area_fit = 1.0 if area == activity_area else 0.0

    category = _clean_str(raw.get("category")).lower()
    return {
        "interest_match": 1.0 if category in interests else 0.0,
        "budget_fit": _band_fit(raw.get("user_budget"), raw.get("activity_budget"), _BUDGET_ORDER),
        "schedule_fit": round(schedule, 4),
        "group_fit": _band_fit(raw.get("user_group_size"), raw.get("activity_group_size"), _GROUP_ORDER),
        "area_match": area_fit,
        "is_outdoor": 1.0 if _clean_str(raw.get("indoor_outdoor")) == "outdoor" else 0.0,
    }


def build_row(person_id, activity, user, joined=None):
    """Full ordered CSV row: raw columns + derived features + optional label."""
    raw = build_raw(activity, user)
    row = {PERSON_COLUMN: person_id, **raw, **build_features(raw)}
    row[LABEL_COLUMN] = "" if joined is None else int(joined)
    return {name: row[name] for name in CSV_COLUMNS}
