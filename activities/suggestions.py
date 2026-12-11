"""Group activity suggestions via ml.recommender, privacy-preserving.

The server re-validates every invitee id against the set the organizer may
actually invite (same rule as `activities.views.invite`: active, email-verified
users; never trust ids from the browser). Only aggregate output is returned;
no individual's preferences are ever exposed.
"""
from accounts.models import User
from ml.activity_catalog import ACTIVITY_TYPES
from ml.recommender import CATALOG_CATEGORIES, recommend, suggest

from .models import Category

MIN_PEOPLE_WITH_PREFERENCES = 3
MAX_QUERY_LENGTH = 40
FRIENDLY_NOTE = (
    "Not enough member preferences yet. At least 3 opted-in members need to "
    "share their interests, budget, availability or area."
)
MISSING_MODEL_NOTE = "Suggestions aren't available right now. You can still create your activity."
NO_MATCH_NOTE = "No close match. Try another word or pick a category."
OTHER_TEXT_NOTE = "Type your own category, then press Suggest ideas."
RATE_LIMIT_NOTE = "Too many requests. Please wait a moment and try again."

# Suggested-group-size bands matching activities.choices.GROUP_SIZE_CHOICES keys.
def group_size_band(count):
    if not count or count < 1:
        return None
    if count <= 4:
        return "size_small"
    if count <= 8:
        return "size_medium"
    return "size_large"


def allowed_invitee_queryset(organizer):
    """Exactly the users `organizer` may invite in `activities.views.invite`."""
    return (User.objects.filter(is_active=True, email_verified=True)
            .exclude(pk=organizer.pk).select_related("profile").order_by("full_name"))


def _profile(user):
    return getattr(user, "profile", None)


def _as_list(value):
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split("|") if p.strip()]


def user_preferences(user):
    """Server-side preferences for the model; never returned to anyone."""
    profile = _profile(user)
    return {
        "interests": _as_list(getattr(profile, "interests", None)),
        "budget": (getattr(profile, "budget", "") or ""),
        "availability": _as_list(getattr(profile, "availability", None)),
        "area": (getattr(profile, "location", "") or "").strip(),
        "group_size": (getattr(profile, "group_size", "") or ""),
        "use_in_suggestions": bool(getattr(profile, "use_in_suggestions", True)),
    }


def has_preferences(user):
    prefs = user_preferences(user)
    return bool(prefs["use_in_suggestions"] and (
        prefs["interests"] or prefs["availability"] or prefs["budget"]
        or prefs["group_size"] or prefs["area"]
    ))


def _parse_ids(raw_ids):
    """Only integer ids; everything else is ignored."""
    if raw_ids is None:
        return set()
    if isinstance(raw_ids, (str, int)):
        raw_ids = [raw_ids]
    ids = set()
    for value in raw_ids:
        text = str(value).strip()
        if text.isdigit():
            ids.add(int(text))
    return ids


def _clean_query(raw):
    """Free text from the browser: collapse whitespace, hard cap the length."""
    return " ".join(str(raw or "").split())[:MAX_QUERY_LENGTH]


def _match_percent(score):
    """Model probability -> coarse 5% bands; never exact, never 0 or 100."""
    try:
        percent = int(round(float(score or 0) * 100 / 5.0)) * 5
    except (TypeError, ValueError):
        percent = 0
    return max(5, min(95, percent))


def _public_suggestion(suggestion):
    """Aggregate-only fields safe to show; no counts, no individual detail."""
    name = suggestion.get("name", "")
    key = suggestion.get("category", "")
    by_name = {a["name"]: a for a in ACTIVITY_TYPES}
    info = by_name.get(name, {})
    category_id = Category.objects.filter(slug=key).values_list("pk", flat=True).first()
    return {
        "name": name,
        "title": name,
        "category": key,           # stable interest key
        "category_key": key,
        "category_id": category_id,  # value the create form's category select expects
        "budget": info.get("budget", ""),
        "reason": suggestion.get("reason", ""),
        "match": _match_percent(suggestion.get("score")),  # coarse band, aggregate only
    }


def suggest_for_group(organizer, invitee_ids=None, group_size=None, area="", top_n=5,
                      category="", query=""):
    """Return (ok, suggestions, note). Never raises; never exposes individuals."""
    allowed_users = list(allowed_invitee_queryset(organizer))
    allowed_ids = {u.pk for u in allowed_users}

    requested = _parse_ids(invitee_ids)
    chosen = requested & allowed_ids  # server-side re-validation; invalid ids ignored
    if not requested:
        others = allowed_users  # no invitees chosen yet -> host's friends/members (invite rule)
    else:
        others = [u for u in allowed_users if u.pk in chosen]  # only valid requested ids; no fallback

    group = [organizer] + others
    # Opted-out members are invisible to scoring and to the minimum-three check.
    opted_in_group = [u for u in group if user_preferences(u)["use_in_suggestions"]]
    people_with_prefs = sum(1 for u in opted_in_group if has_preferences(u))
    if people_with_prefs < MIN_PEOPLE_WITH_PREFERENCES:
        return False, [], FRIENDLY_NOTE

    context = {}
    area = (area or "").strip()
    if area:
        context["area"] = area
    else:
        host_area = user_preferences(organizer)["area"]
        if host_area and user_preferences(organizer)["use_in_suggestions"]:
            context["area"] = host_area
    if group_size:
        band = group_size_band(group_size)
        if band:
            context["group_size"] = band

    category = str(category or "").strip().lower()
    if category not in CATALOG_CATEGORIES:
        category = ""  # never trust a slug from the browser
    query = _clean_query(query)
    if category == "other" and not query:
        return False, [], OTHER_TEXT_NOTE  # "Other" needs its own word

    try:
        preferences = [user_preferences(u) for u in opted_in_group]
        if category or query:
            # Category/title-aware candidates, still ranked by the same model.
            suggestions, matched = suggest(
                preferences, context, category=category, query=query, top_n=top_n,
            )
            if not matched:
                return False, [], NO_MATCH_NOTE
        else:
            suggestions = recommend(preferences, context, top_n=top_n)
    except Exception:
        return False, [], MISSING_MODEL_NOTE  # recommender must never break the page
    if not suggestions:
        return False, [], MISSING_MODEL_NOTE
    return True, [_public_suggestion(s) for s in suggestions], ""
