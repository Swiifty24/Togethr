"""Match real activities to catalog entries and score them for ONE user.

Privacy: only the logged-in user's own profile is read; outputs are aggregate
match floats (0..1), never per-person data. Nothing is stored. Results are
capped at the first ``MAX_ACTIVITIES`` activities per call. The
real-activity -> catalog mapping and query-word expansion are memoized per
request so repeated lookups stay cheap.
"""
import re

from ml.activity_catalog import ACTIVITY_TYPES
from ml.recommender import _concept, _similarity, score_catalog_entries

from .suggestions import creator_has_preferences, creator_preferences

MAX_ACTIVITIES = 50
NEUTRAL_MATCH = 0.5      # returned when the creator has no saved preferences
GOOD_MATCH = 0.7         # pill threshold; the number itself is never shown
MAX_SUGGESTIONS = 5

_WORD_RE = re.compile(r"[a-z0-9]+")

CATALOG = list(ACTIVITY_TYPES)


def _activity_id(activity):
    return getattr(activity, "pk", None) or getattr(activity, "id", None)


def _category_key(activity):
    if not getattr(activity, "category_id", None):
        return ""
    category = getattr(activity, "category", None)
    slug = getattr(category, "slug", "") or ""
    return slug.strip().lower()


def _activity_key(activity):
    """Cache key for one real activity (category + normalized title)."""
    return (_category_key(activity), (getattr(activity, "title", "") or "").strip().lower())


def _cached_concept(word, cache):
    if word not in cache:
        cache[word] = _concept(word)
    return cache[word]


def _nearest_catalog_entry(activity, concept_cache=None):
    """Best catalog match by category + title keywords; never returns None."""
    concept_cache = concept_cache if concept_cache is not None else {}
    category_key = _category_key(activity)
    title = (getattr(activity, "title", "") or "").lower()
    raw_words = _WORD_RE.findall(title)

    if raw_words:
        concepts = [_cached_concept(word, concept_cache) for word in raw_words]
        scored = []
        for entry in CATALOG:
            title_score = _similarity(entry, concepts, raw_words)
            category_score = 0.35 if category_key and entry["category"] == category_key else 0.0
            scored.append((title_score + category_score, title_score, entry))
        scored.sort(key=lambda pair: (-pair[0], -pair[1], pair[2]["name"]))
        return scored[0][2]

    in_category = [a for a in CATALOG if a["category"] == category_key]
    return (in_category or CATALOG)[0]


def score_activities_for_user(user, activities, limit=MAX_ACTIVITIES):
    """Return {activity_id: match 0..1}; neutral when no preferences; capped."""
    activities = list(activities or [])[:limit]
    ids = [_activity_id(a) for a in activities]
    result = {aid: NEUTRAL_MATCH for aid in ids if aid is not None}
    if not result:
        return {}

    # No saved answers -> every score is neutral; suggestions still work.
    if not creator_has_preferences(user):
        return result

    user_preferences = creator_preferences(user)

    concept_cache = {}   # per-request query-word expansion cache
    mapping_cache = {}   # per-request real-activity -> catalog cache

    mapped_ids, mapped_entries = [], []
    for activity in activities:
        aid = _activity_id(activity)
        if aid is None:
            continue
        key = _activity_key(activity)
        if key not in mapping_cache:
            mapping_cache[key] = _nearest_catalog_entry(activity, concept_cache)
        mapped_ids.append(aid)
        mapped_entries.append(mapping_cache[key])

    scores = score_catalog_entries(user_preferences, mapped_entries)
    if not scores:  # model unavailable/broken -> neutral, never crash
        return result

    for aid, score in zip(mapped_ids, scores):
        try:
            result[aid] = max(0.0, min(1.0, float(score)))
        except (TypeError, ValueError):
            result[aid] = NEUTRAL_MATCH
    return result


def _category_name(activity):
    category = getattr(activity, "category", None)
    if not category:
        return ""
    return (getattr(category, "name", "") or "").strip()


def recommendation_reason(user, activity):
    """One honest line from the matching category/interest; no personal leaks."""
    profile = getattr(user, "profile", None)
    interests = [str(v) for v in (getattr(profile, "interests", None) or [])]
    key = _category_key(activity)

    if key and key in interests:
        name = _category_name(activity) or key.replace("-", " ").title()
        return f"Matches your interest in {name}"

    # Fall back to another of the creator's own matching signals, if any.
    try:
        from ml.features import build_features, build_raw
        entry = _nearest_catalog_entry(activity, {})
        features = build_features(build_raw(entry, creator_preferences(user)))
        if features.get("schedule_fit", 0.0) >= 0.75:
            return "Fits your usual time"
        if features.get("budget_fit", 0.0) >= 0.75:
            return "Fits your budget"
        if features.get("group_fit", 0.0) >= 0.75:
            return "Fits your usual group size"
        if features.get("area_match", 0.0) >= 0.75:
            return "Matches your usual area"
    except Exception:
        pass
    return "Matches your preferences"


def _word_suggestions(query, limit=MAX_SUGGESTIONS):
    """Up to `limit` plain-string suggestions from catalog names + keywords."""
    query = query.strip().lower()
    if len(query) < 2:
        return []

    originals = {}   # lowercase -> original string
    for activity in CATALOG:
        originals.setdefault(activity["name"].lower(), activity["name"])
        for keyword in activity.get("keywords") or []:
            originals.setdefault(str(keyword).lower(), str(keyword))

    out, seen = [], set()

    def add(lowered):
        if lowered in seen or lowered not in originals:
            return
        seen.add(lowered)
        out.append(originals[lowered])

    for lowered in originals:
        if lowered.startswith(query):
            add(lowered)
    if len(out) < limit:
        for lowered in originals:
            if query in lowered:
                add(lowered)
    if len(out) < limit:
        try:
            import difflib
            for lowered in difflib.get_close_matches(query, list(originals), n=limit, cutoff=0.75):
                add(lowered)
        except Exception:
            pass
    return out[:limit]
