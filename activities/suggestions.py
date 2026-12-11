"""Activity suggestions from the creator's own profile, plus optional invitees.

The creator's saved onboarding answers are always the baseline input, so ideas
work even for the first account in the system. Invitees the creator picks are
averaged in by `ml.recommender` only when they allow suggestion use; opted-out
people are dropped silently and never announced. Every preference stays
server-side: the endpoint returns aggregate output only.
"""
from accounts.models import User
from activities.choices import DAYS
from ml.activity_catalog import ACTIVITY_TYPES
from ml.recommender import CATALOG_CATEGORIES, recommend, suggest

from .models import Category

MAX_QUERY_LENGTH = 40
MAX_INVITEES = 30  # a browser can post an arbitrarily long id list
SOLO_BASIS_LABEL = "Based on your preferences"
MISSING_MODEL_NOTE = "Suggestions aren't available right now. You can still create your activity."
NO_MATCH_NOTE = "No close match. Try another word or pick a category."
NO_EXACT_MATCH_NOTE = "No exact match for '{query}'. Here are some ideas you might like."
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


def _usual_time_days(profile):
    """Onboarding asks a time of day only; expand it to every day for the model."""
    slot = (getattr(profile, "usual_time", "") or "").strip().lower()
    if slot not in {"morning", "afternoon", "evening"}:
        return []
    return [f"{day}_{slot}" for day, _ in DAYS]


def creator_preferences(user):
    """The creator's own baseline input, with onboarding answers included."""
    profile = _profile(user)
    prefs = user_preferences(user)
    # A saved availability grid wins; otherwise the onboarding time of day is used.
    prefs["availability"] = _as_list(getattr(profile, "availability", None)) or _usual_time_days(profile)
    # Own data on the creator's own page: the suggestions opt-out only hides a
    # person from other people's groups, never from their own baseline.
    prefs["use_in_suggestions"] = True
    return prefs


def creator_has_preferences(user):
    """True only when the creator saved at least one real answer.

    A brand-new or skipped profile (`onboarding_state` "pending"/"skipped") and a
    default "both" setting count as no preferences, so the caller shows the
    onboarding card and popularity-ranked ideas instead.
    """
    profile = _profile(user)
    if profile is None:
        return False
    return bool(
        _as_list(getattr(profile, "interests", None))
        or _as_list(getattr(profile, "availability", None))
        or (getattr(profile, "budget", "") or "").strip()
        or (getattr(profile, "group_size", "") or "").strip()
        or (getattr(profile, "location", "") or "").strip()
        or (getattr(profile, "usual_time", "") or "").strip()
        or (getattr(profile, "setting_preference", "") or "").strip() in ("indoor", "outdoor")
    )


def _parse_ids(raw_ids, limit=MAX_INVITEES):
    """Only integer ids, in posted order, capped; everything else is ignored."""
    if raw_ids is None:
        return []
    if isinstance(raw_ids, (str, int)):
        raw_ids = [raw_ids]
    ids, seen = [], set()
    for value in raw_ids:
        text = str(value).strip()
        if text.isdigit():
            pk = int(text)
            if pk not in seen:
                seen.add(pk)
                ids.append(pk)
        if len(ids) >= limit:
            break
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


def _basis(selected_count, needs_preferences):
    """Aggregate label only: never how many people were skipped or ignored."""
    if selected_count:
        label = (f"Based on you + {selected_count} friend" if selected_count == 1
                 else f"Based on you + {selected_count} friends")
    else:
        label = SOLO_BASIS_LABEL
    return {
        "basis": "group" if selected_count else "you",
        "basis_label": label,
        "friends": selected_count,       # selected by the creator, not "used"
        "needs_preferences": needs_preferences,
    }


def _run(preferences, context, category, query, top_n):
    if category or query:
        return suggest(preferences, context, category=category, query=query, top_n=top_n)
    return recommend(preferences, context, top_n=top_n), "ok"


def suggest_for_group(organizer, invitee_ids=None, group_size=None, area="", top_n=5,
                      category="", query=""):
    """Return (ok, suggestions, note, extra). Never raises; never exposes anyone.

    `extra` carries the aggregate basis label and the "no preferences yet" flag.
    """
    allowed_users = list(allowed_invitee_queryset(organizer))
    allowed_ids = {u.pk for u in allowed_users}

    # Server-side re-validation (same rule as the invite flow) + hard length cap.
    selected = [pk for pk in _parse_ids(invitee_ids) if pk in allowed_ids]
    selected_ids = set(selected)
    # Only chosen people are added; opted-out people are ignored silently.
    chosen = [u for u in allowed_users
              if u.pk in selected_ids and user_preferences(u)["use_in_suggestions"]]

    creator = creator_preferences(organizer)
    needs_preferences = not creator_has_preferences(organizer)
    preferences = [creator] + [user_preferences(user) for user in chosen]
    extra = _basis(len(selected), needs_preferences)

    context = {}
    area = (area or "").strip()
    if area:
        context["area"] = area
    elif creator["area"]:
        context["area"] = creator["area"]  # creator's own baseline area
    if group_size:
        band = group_size_band(group_size)
        if band:
            context["group_size"] = band

    # The creator's indoor/outdoor answer only steers their own solo ideas; a
    # mixed group is never filtered by one person's setting.
    setting = (getattr(_profile(organizer), "setting_preference", "") or "").strip().lower()
    if not chosen and setting in ("indoor", "outdoor"):
        context["indoor_outdoor"] = setting

    category = str(category or "").strip().lower()
    if category not in CATALOG_CATEGORIES:
        category = ""  # never trust a slug from the browser
    query = _clean_query(query)
    if category == "other" and not query:
        return False, [], OTHER_TEXT_NOTE, extra  # "Other" needs its own word

    try:
        suggestions, status = _run(preferences, context, category, query, top_n)
        if status == "ok" and not suggestions and "indoor_outdoor" in context:
            # A strict setting filter must never leave the creator with nothing.
            context.pop("indoor_outdoor")
            suggestions, status = _run(preferences, context, category, query, top_n)
    except Exception:
        return False, [], MISSING_MODEL_NOTE, extra  # recommender must never break the page
    if status == "none":
        return False, [], NO_MATCH_NOTE, extra
    if not suggestions:
        return False, [], MISSING_MODEL_NOTE, extra
    note = ""
    if status == "fallback":
        # Nothing exact; suggestions holds the closest or popularity-ranked ideas.
        extra["approximate"] = True
        note = NO_EXACT_MATCH_NOTE.format(query=query)
    return True, [_public_suggestion(s) for s in suggestions], note, extra
