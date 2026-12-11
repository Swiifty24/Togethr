"""Group-aware activity recommendations.

`recommend(users_preferences, group_context, top_n=3)` predicts each person's
chance of joining each activity type with the trained Random Forest
(ml/recommender_model.pkl), averages the probability across the whole group, and
returns the top N activity types with a short reason each. All preferences are
optional; blank profiles are scored with neutral defaults. Returns an empty list
(never crashes) if the model file is missing or cannot be loaded.

No personal identity is used or needed; nothing leaves the process.
"""
import math
import re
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
        "use_in_suggestions": bool(user.get("use_in_suggestions", True)),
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


# Keyword/synonym hints per catalog activity. They are only used to match a
# typed title or an "Other" category word against the catalog; the trained
# model still does all of the ranking. Nothing outside ACTIVITY_TYPES is ever
# suggested.
ACTIVITY_KEYWORDS = {
    "Movie Night": ("movie", "movies", "film", "cinema", "watch"),
    "Board Games Night": ("board games", "board game", "tabletop", "cards", "games night"),
    "Breakfast Club": ("breakfast", "brunch", "morning meal"),
    "Coffee & Chat": ("coffee", "cafe", "chat", "catch up", "talk"),
    "Street Food Crawl": ("street food", "food crawl", "eat", "eating", "food", "snack"),
    "Cooking Together": ("cooking", "cook", "bake", "baking", "kitchen"),
    "Hiking Trip": ("hike", "hiking", "trek", "mountain", "trail"),
    "Park Picnic": ("picnic", "park", "outdoor", "outdoors"),
    "Cycling Route": ("bike", "bicycle", "cycling", "ride", "rideout"),
    "Morning Run": ("run", "running", "jog", "jogging", "sprint"),
    "Badminton Session": ("badminton", "racket", "shuttlecock"),
    "Basketball Pickup": ("basketball", "hoops", "ball game"),
    "Yoga Class": ("yoga", "stretch", "stretching", "wellness"),
    "Study Group": ("study", "review", "exam", "homework"),
    "Library Reading Hour": ("read", "reading", "book", "books", "library"),
    "Coding Workshop": ("code", "coding", "programming", "tech", "hackathon"),
    "Museum Visit": ("museum", "exhibit", "history"),
    "Art Workshop": ("art", "arts", "craft", "crafts", "painting", "pottery"),
    "Gallery Walk": ("gallery", "exhibit", "art walk"),
    "Photo Walk": ("photo", "photos", "photography", "camera"),
    "Live Music Gig": ("live music", "gig", "band", "concert", "music"),
    "Karaoke Night": ("karaoke", "sing", "singing", "song", "songs", "music"),
    "Concert in the Park": ("concert", "music", "park", "band"),
    "Road Trip": ("road trip", "drive", "driving", "car"),
    "City Day Tour": ("tour", "city tour", "sightseeing", "travel"),
    "Weekend Getaway": ("getaway", "weekend", "travel", "trip", "vacation"),
    "Beach Cleanup": ("beach", "cleanup", "clean up", "volunteer", "coast"),
    "Community Food Drive": ("food drive", "donate", "donation", "volunteer", "charity"),
    "Tutoring Kids": ("tutor", "tutoring", "teach", "teaching", "volunteer", "kids"),
    "Casual Catch-up": ("catch up", "hangout", "hang out", "chat", "chill"),
}

OTHER_CATEGORY = "other"
MATCH_THRESHOLD = 0.5  # below this a typed word is "no close match"
MAX_CANDIDATES = 12     # keep model scoring cheap; only top_n are returned

CATALOG_CATEGORIES = tuple(dict.fromkeys(a["category"] for a in ACTIVITY_TYPES))
_WORD_RE = re.compile(r"[a-z0-9]+")
_MAX_QUERY_WORDS = 12


def _singular(word):
    """Tiny plural stemmer: movies -> movie, games -> game (class stays class)."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text):
    return [_singular(word) for word in _WORD_RE.findall(str(text or "").lower())]


def _activity_text(activity):
    parts = [activity["name"], activity["category"].replace("-", " ")]
    # Catalog entries carry their own keywords; the map above is a fallback for
    # any entry (or caller-provided dict) that does not.
    parts.extend(activity.get("keywords") or ACTIVITY_KEYWORDS.get(activity["name"], ()))
    return " ".join(parts).lower()


def _activity_terms(activity):
    return set(_tokens(_activity_text(activity)))


def _build_idf():
    """Inverse document frequency over the catalog so rare words count more."""
    counts = {}
    for activity in ACTIVITY_TYPES:
        for term in _activity_terms(activity):
            counts[term] = counts.get(term, 0) + 1
    total = max(len(ACTIVITY_TYPES), 1)
    return {term: math.log((total + 1) / (count + 1)) + 1.0 for term, count in counts.items()}


_IDF = _build_idf()


def _similarity(activity, query_words):
    """0..1 query/keyword overlap for one activity (rare words weigh more)."""
    words = set(query_words)
    if not words:
        return 0.0
    terms = _activity_terms(activity)
    total = sum(_IDF.get(word, 1.0) for word in words) or 1.0
    matched = sum(_IDF.get(word, 1.0) for word in words & terms)
    score = matched / total
    if " ".join(query_words) in _activity_text(activity):
        score = max(score, 0.9)
    return score


def select_activities(category=None, query=None):
    """Pick catalog candidates for a category card and/or typed text.

    Returns (activities, matched). `matched` is False only when typed text was
    given and nothing in the catalog is close. Unknown category keys are
    ignored. Never returns anything outside ACTIVITY_TYPES.
    """
    category = (category or "").strip().lower()
    if category and category != OTHER_CATEGORY and category not in CATALOG_CATEGORIES:
        category = ""
    words = _tokens(query)[:_MAX_QUERY_WORDS]

    if not words:
        if category and category != OTHER_CATEGORY:
            return [a for a in ACTIVITY_TYPES if a["category"] == category], True
        return list(ACTIVITY_TYPES), True  # no choices yet: top overall

    if category and category != OTHER_CATEGORY:
        # Whole category stays eligible; the typed title only re-orders it.
        pool = [a for a in ACTIVITY_TYPES if a["category"] == category]
        pool.sort(key=lambda a: (-_similarity(a, words), a["name"]))
        return pool, True

    scored = sorted(
        ((_similarity(a, words), a) for a in ACTIVITY_TYPES),
        key=lambda pair: (-pair[0], pair[1]["name"]),
    )
    close = [activity for score, activity in scored if score >= MATCH_THRESHOLD]
    if not close:
        return [], False
    return close[:MAX_CANDIDATES], True


def _score(users_preferences, group_context, activities, top_n):
    """Model-score `activities` for the group; [] when the model is unavailable."""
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
        provided_users = []
        has_provided_users = False
    elif isinstance(users_preferences, dict):
        provided_users = [users_preferences]
        has_provided_users = True
    else:
        provided_users = list(users_preferences)
        has_provided_users = bool(provided_users)

    clean_users = [_clean_user(user) for user in provided_users]
    # People who turned personalization off contribute no preferences at all.
    clean_users = [user for user in clean_users if user["use_in_suggestions"]]
    if has_provided_users and not clean_users:
        return []
    clean_users = clean_users or [_clean_user({})]

    context = dict(group_context or {})
    shared = {key: context[key] for key in SHARED_KEYS if context.get(key)}
    category_filter = (context.get("category") or "").strip().lower() or None
    place_filter = (context.get("indoor_outdoor") or "").strip().lower() or None

    merged_users = [{**user, **shared} for user in clean_users]
    scored = []
    group_size = len(merged_users)
    for activity in activities:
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


def recommend(users_preferences, group_context, top_n=3):
    """Return up to `top_n` {name, category, score, reason} dicts, or [] if no model.

    users_preferences: list of per-person dicts with optional keys
      interests[], budget, availability[], area, group_size. A single blank
      dict, an empty list, or None are all fine (treated as no preferences).
    group_context: optional dict; `area` applies to everyone for this plan;
      `category` filters the activity type's category; `indoor_outdoor` filters
      indoor/outdoor. Personal preferences are never overridden.
    """
    return _score(users_preferences, group_context, ACTIVITY_TYPES, top_n)


def suggest(users_preferences, group_context, category=None, query=None, top_n=5):
    """Category/text-aware suggestions, ranked by the same trained model.

    Candidates come from `select_activities`; the model then scores each of
    them for the group exactly like `recommend`. Returns (scored, matched):
    `matched` is False only when the typed text had no close catalog match.
    An empty list with matched=True means the model is unavailable.
    """
    candidates, matched = select_activities(category, query)
    if not candidates:
        return [], matched
    return _score(users_preferences, group_context, candidates, top_n), matched
