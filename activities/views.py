import calendar as pycal
import hashlib
import json
import re
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.models import User

from . import services
from .choices import INTERESTS
from .forms import ActivityForm, DiscoveryFilterForm
from .matching import (
    GOOD_MATCH,
    MAX_SUGGESTIONS,
    NEUTRAL_MATCH,
    _word_suggestions,
    recommendation_reason,
    score_activities_for_user,
)
from .models import Activity, Category, Participation
from .ratelimit import too_many
from .services import ActivityError
from .suggestions import (
    MISSING_MODEL_NOTE,
    NO_MATCH_NOTE,
    OTHER_TEXT_NOTE,
    RATE_LIMIT_NOTE,
    SOLO_BASIS_LABEL,
    allowed_invitee_queryset,
    creator_has_preferences,
    suggest_for_group,
)

TABS = [
    ("all", "All"), ("created", "Created by me"), ("joined", "Joined"),
    ("upcoming", "Upcoming"), ("completed", "Completed"), ("canceled", "Canceled"),
]

# Fields shown on each Create/Edit Activity step. Server errors reopen the
# earliest step containing an invalid field; client-side checks are only a hint.
ACTIVITY_STEP_FIELDS = (
    ("title", "category"),
    ("date", "start_time", "end_time", "location"),
    ("min_participants", "max_participants", "group_size", "budget"),
    ("description", "cover_image", "visibility", "remove_cover"),
)


def activity_start_step(form):
    """Return the 1-based step containing the first server-side error."""
    error_fields = set(form.errors)
    if not error_fields:
        return 1
    for number, fields in enumerate(ACTIVITY_STEP_FIELDS, start=1):
        if error_fields.intersection(fields):
            return number
    # Non-field errors, and any unexpected form errors, reopen safely at step 1.
    return 1


# ---- helpers ---------------------------------------------------------------
def _with_people(qs):
    return qs.select_related("organizer__profile", "category").with_counts()


def _attach_my_response(activities, user):
    activities = list(activities)
    mine = dict(Participation.objects.filter(user=user, activity_id__in=[a.pk for a in activities])
                .values_list("activity_id", "response"))
    labels = dict(Participation.RESPONSE_CHOICES)
    for a in activities:
        a.my_response = mine.get(a.pk)
        a.my_response_label = labels.get(a.my_response, "")
        a.is_mine = a.organizer_id == user.pk
    return activities


def _joined_ids(user):
    return Participation.objects.filter(user=user, response=Participation.JOIN).values("activity_id")


def _mine(user):
    """Activities the user organizes or has joined (sub-query, so counts stay correct)."""
    return Activity.objects.filter(Q(organizer=user) | Q(pk__in=_joined_ids(user)))


def _next(request, fallback):
    target = request.POST.get("next") or ""
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return fallback


def _get_visible(request, pk):
    activity = get_object_or_404(_with_people(Activity.objects.all()), pk=pk)
    user = request.user
    if activity.visibility == Activity.INVITE_ONLY and not (
        activity.organizer_id == user.pk or user.is_superuser
        or Participation.objects.filter(activity=activity, user=user).exists()
    ):
        raise Http404
    return activity


def _get_owned(request, pk):
    activity = get_object_or_404(_with_people(Activity.objects.all()), pk=pk)
    if activity.organizer_id != request.user.pk:
        raise Http404  # don't reveal other people's invite-only plans
    return activity


def _best_match_page(user, queryset, query, page_number, page_size=9):
    """Sort the first 50 matches by match score; append the rest by date.

    Nothing is ever removed. Results are cached per query (aggregate match
    flags only) so paging back/forth does not re-score.
    """
    key_query = query.copy()
    key_query.pop("page", None)
    digest = hashlib.sha256(key_query.urlencode().encode("utf-8")).hexdigest()
    cache_key = f"home:best-order:{user.pk}:{digest}"

    cached = cache.get(cache_key)
    if cached is None:
        matches = list(queryset)
        first50, rest = matches[:50], matches[50:]
        match_scores = score_activities_for_user(user, first50)
        scored_first = sorted(
            first50,
            key=lambda a: (-match_scores.get(a.pk, NEUTRAL_MATCH), a.date, a.start_time, a.pk),
        )
        ordered_ids = [a.pk for a in scored_first] + [a.pk for a in rest]
        good_match_ids = [a.pk for a in scored_first
                          if match_scores.get(a.pk, 0.0) >= GOOD_MATCH]
        cache.set(cache_key, {"ids": ordered_ids, "good_match": good_match_ids}, timeout=120)
    else:
        ordered_ids = cached.get("ids") or []
        good_match_ids = cached.get("good_match") or []

    paginator = Paginator(ordered_ids, page_size)
    page = paginator.get_page(page_number)
    ids_page = list(page.object_list)
    if ids_page:
        fetched = _with_people(Activity.objects.filter(pk__in=ids_page))
        by_id = {a.pk: a for a in fetched}
        items = []
        for pk in ids_page:
            activity = by_id.get(pk)
            if activity is None:
                continue
            activity.good_match = pk in good_match_ids
            items.append(activity)
        page.object_list = _attach_my_response(items, user)
    else:
        page.object_list = []
    return page


def _recommended_for_user(user, today, limit=3):
    """Up to `limit` upcoming activities the user can still act on, ranked by match."""
    participated_ids = Participation.objects.filter(user=user).values("activity_id")
    already_acted = Participation.objects.filter(
        user=user, response__in=[Participation.JOIN, Participation.CANT_JOIN],
    ).values("activity_id")

    pool_queryset = (
        _with_people(Activity.objects.filter(status__in=Activity.OPEN_STATUSES, date__gte=today))
        .filter(Q(visibility=Activity.PUBLIC) | Q(pk__in=participated_ids))
        .exclude(Q(organizer=user) | Q(pk__in=already_acted))
        .distinct()
        .order_by("date", "start_time", "pk")
    )
    pool = [a for a in pool_queryset if not a.has_ended][:50]
    if not pool:
        return []

    match_scores = score_activities_for_user(user, pool)
    pool.sort(key=lambda a: (-match_scores.get(a.pk, NEUTRAL_MATCH), a.date, a.start_time, a.pk))
    top = _attach_my_response(pool[:limit], user)
    for a in top:
        a.recommendation_reason = recommendation_reason(user, a)
    return top


def _user_interests_json(user):
    """The logged-in user's own interest keys + human-readable names, nothing else."""
    profile = getattr(user, "profile", None)
    saved = [v for v in (getattr(profile, "interests", None) or []) if isinstance(v, str)]
    labels = dict(INTERESTS)
    interests = [
        {"key": key, "name": labels.get(key, key.replace("-", " ").title())}
        for key in saved
    ]
    return json.dumps(interests[:MAX_SUGGESTIONS])  # chips: at most 5; own data only


# ---- Home: discovery -------------------------------------------------------
@login_required
@never_cache
def home(request):
    services.sync_statuses()
    user = request.user
    today = timezone.localdate()
    filters = DiscoveryFilterForm(request.GET or None)
    if filters.is_bound:
        filters.is_valid()

    base = _with_people(Activity.objects.discoverable().filter(date__gte=today).exclude(organizer=user))
    explore = base
    if filters.is_bound:
        d = filters.cleaned_data
        if d.get("q"):
            explore = explore.filter(Q(title__icontains=d["q"]) | Q(description__icontains=d["q"]))
        if d.get("category"):
            explore = explore.filter(category=d["category"])
        if d.get("date"):
            explore = explore.filter(date=d["date"])
        if d.get("location"):
            explore = explore.filter(location__icontains=d["location"])
        if d.get("availability") == "open":
            explore = explore.filter(Q(max_participants__isnull=True) | Q(joined_count__lt=F("max_participants")))
    ordered_stream = explore.order_by("date", "start_time", "pk")

    has_preferences = creator_has_preferences(user)
    sort = (request.GET.get("sort") or "").strip().lower()
    if sort not in ("best", "soonest"):
        sort = "best" if has_preferences else "soonest"

    query = request.GET.copy()
    query.pop("page", None)

    if sort == "best":
        page = _best_match_page(user, ordered_stream, query, request.GET.get("page"), page_size=9)
    else:
        page = Paginator(ordered_stream, 9).get_page(request.GET.get("page"))
        page.object_list = _attach_my_response(list(page.object_list), user)

    upcoming = _attach_my_response(
        _with_people(_mine(user).filter(status__in=Activity.OPEN_STATUSES, date__gte=today)).order_by("date", "start_time")[:4],
        user,
    )

    recommended = _recommended_for_user(user, today, limit=3) if has_preferences else []

    querystring = query.urlencode()
    profile = request.user.profile
    return render(request, "activities/home.html", {
        "filters": filters, "filters_active": filters.is_bound and filters.is_active,
        "categories": Category.objects.all(), "page": page, "upcoming": upcoming,
        "recommended": recommended, "has_preferences": has_preferences,
        "sort": sort, "querystring": querystring,
        "user_interests_json": _user_interests_json(user),
        # Calm nudge until the onboarding questions are answered; staff never see it.
        "show_onboarding_reminder": (
            not request.user.is_staff and not request.user.is_superuser
            and profile.onboarding_state != "done"
        ),
    })


# ---- My activities ---------------------------------------------------------
@login_required
@never_cache
def my_activities(request):
    services.sync_statuses()
    user, today = request.user, timezone.localdate()
    tab = request.GET.get("tab", "all")
    if tab not in dict(TABS):
        tab = "all"
    if tab == "created":
        qs = Activity.objects.filter(organizer=user)
    elif tab == "joined":
        qs = Activity.objects.filter(pk__in=_joined_ids(user)).exclude(organizer=user)
    else:
        qs = _mine(user)
    if tab == "upcoming":
        qs = qs.filter(status__in=Activity.OPEN_STATUSES, date__gte=today)
    elif tab == "completed":
        qs = qs.filter(status=Activity.COMPLETED)
    elif tab == "canceled":
        qs = qs.filter(status=Activity.CANCELED)
    past_first = tab in ("completed", "canceled")
    qs = _with_people(qs).order_by("-date", "-start_time") if past_first else _with_people(qs).order_by("date", "start_time")
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    page.object_list = _attach_my_response(page.object_list, user)
    return render(request, "activities/my_activities.html", {"tabs": TABS, "tab": tab, "page": page})


# ---- Create / edit / cancel -----------------------------------------------
def _invitation_user_ids(raw_values):
    """Return unique integer ids; report malformed non-empty values."""
    ids, seen, valid_format = [], set(), True
    for raw in raw_values:
        text = str(raw).strip()
        if not text:
            valid_format = False
            continue
        try:
            pk = int(text)
        except ValueError:
            valid_format = False
            continue
        if pk < 1:
            valid_format = False
            continue
        if pk in seen:
            continue
        seen.add(pk)
        ids.append(pk)
    return ids, valid_format


@login_required
@never_cache
def create(request):
    form = ActivityForm(request.POST or None, request.FILES or None)
    invitable_users = list(allowed_invitee_queryset(request.user))
    start_step = activity_start_step(form) if request.method == "POST" else 1

    if request.method == "POST" and form.is_valid():
        requested_ids, valid_format = _invitation_user_ids(request.POST.getlist("invitee_ids"))
        allowed_by_id = {person.pk: person for person in invitable_users}
        disallowed_ids = [pk for pk in requested_ids if pk not in allowed_by_id]
        if not valid_format or disallowed_ids:
            form.add_error(None, "Choose only people you're allowed to invite.")
            start_step = 3
        else:
            invited_users = [allowed_by_id[pk] for pk in requested_ids]
            with transaction.atomic():
                activity = form.save(commit=False)
                activity.organizer = request.user
                activity.save()
                services.invite_users(activity, request.user, invited_users)
            messages.success(request, "Activity created!")
            return redirect("activities:detail", pk=activity.pk)

    return render(request, "activities/activity_form.html", {
        "form": form,
        "activity": None,
        "invitable_users": invitable_users,
        "categories": Category.objects.all(),
        "start_step": start_step,
    })


def _suggestion_code(note):
    """Small machine-readable status so the UI can colour the state correctly."""
    if not note:
        return "ok"
    if note == MISSING_MODEL_NOTE:
        return "no_model"
    if note == NO_MATCH_NOTE:
        return "no_match"
    if note == OTHER_TEXT_NOTE:
        return "other_text"
    if note == RATE_LIMIT_NOTE:
        return "rate_limited"
    return "error"


@login_required
@require_POST
def suggest_activities(request):
    """Login-required, rate-limited JSON endpoint for create-page suggestions.

    Re-validates invitee ids against what the organizer may invite; filters the
    catalog by the chosen category and/or typed text; returns aggregate
    top-5 suggestions only; never breaks the page on a missing model.
    """
    key = f"suggest_activities:{request.user.pk}"
    if too_many(key, limit=20, window_seconds=60):
        return JsonResponse({"ok": False, "code": "rate_limited",
                             "note": RATE_LIMIT_NOTE, "suggestions": []}, status=429)

    data = {}
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
            if not isinstance(data, dict):
                data = {}
        except (ValueError, UnicodeDecodeError):
            data = {}

    def field(name, default=""):
        if request.POST.get(name) not in (None, ""):
            return request.POST.get(name)
        value = data.get(name, default)
        return value if value not in (None, "") else default

    invitee_ids = request.POST.getlist("invitee_ids")
    if not invitee_ids:
        invitee_ids = request.POST.getlist("user_ids")
    if not invitee_ids:
        raw = data.get("invitee_ids") or data.get("user_ids") or []
        invitee_ids = raw if isinstance(raw, list) else [raw]

    raw_group = field("group_size", "")
    try:
        group_size = int(raw_group) if str(raw_group).strip() else None
    except (TypeError, ValueError):
        group_size = None
    if group_size is not None and group_size < 0:
        group_size = None

    raw_category = str(field("category", "") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{1,40}", raw_category):
        raw_category = ""  # only a plain slug ever reaches the catalog filter

    try:
        ok, suggestions, note, extra = suggest_for_group(
            request.user,
            invitee_ids=invitee_ids,
            group_size=group_size,
            area=str(field("area", "") or ""),
            top_n=5,
            category=raw_category,
            query=str(field("query", "") or ""),
        )
    except Exception:
        ok, suggestions, note = False, [], MISSING_MODEL_NOTE
        extra = {"basis": "you", "basis_label": SOLO_BASIS_LABEL,
                 "friends": 0, "needs_preferences": False}

    payload = {
        "ok": ok,
        "code": ("approximate" if extra.get("approximate") else _suggestion_code(note)),
        "suggestions": suggestions,
        "note": note,
    }
    payload.update(extra or {})
    return JsonResponse(payload)


@login_required
@require_GET
def search_suggestions(request):
    """Autocomplete for the Home search box: plain strings, catalog-only.

    GET + login required, rate limited, query trimmed/capped. Returns up to 5
    matches from catalog activity names + keywords; nothing personal.
    """
    key = f"search_suggestions:{request.user.pk}"
    if too_many(key, limit=60, window_seconds=60):
        return JsonResponse({"suggestions": [], "note": RATE_LIMIT_NOTE}, status=429)

    raw = str(request.GET.get("q", "") or "")
    query = " ".join(raw.split())[:40]
    suggestions = _word_suggestions(query, limit=MAX_SUGGESTIONS) if len(query) >= 2 else []
    return JsonResponse({"suggestions": suggestions})


@login_required
@never_cache
def edit(request, pk):
    activity = _get_owned(request, pk)
    if activity.status not in Activity.OPEN_STATUSES or activity.has_ended:
        messages.error(request, "This activity can't be edited any more.")
        return redirect("activities:detail", pk=pk)
    before = {f: getattr(activity, f) for f in ("date", "start_time", "end_time", "location")}
    form = ActivityForm(request.POST or None, request.FILES or None, instance=activity)
    if request.method == "POST" and form.is_valid():
        activity = form.save()
        labels = []
        if before["date"] != activity.date or before["start_time"] != activity.start_time or before["end_time"] != activity.end_time:
            labels.append("date or time")
        if before["location"] != activity.location:
            labels.append("location")
        services.recalculate_status(activity)
        services.notify_changes(activity, labels)
        messages.success(request, "Your changes were saved.")
        return redirect("activities:detail", pk=pk)
    return render(request, "activities/activity_form.html", {
        "form": form,
        "activity": activity,
        "invitable_users": allowed_invitee_queryset(request.user),
        "categories": Category.objects.all(),
        "start_step": activity_start_step(form) if request.method == "POST" else 1,
    })


@login_required
@never_cache
def cancel(request, pk):
    activity = _get_owned(request, pk)
    if request.method == "POST":
        try:
            services.cancel_activity(activity, request.user)
        except ActivityError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "The activity was canceled and everyone involved was notified.")
        return redirect("activities:detail", pk=pk)
    return render(request, "activities/activity_cancel.html", {"activity": activity})


# ---- Detail, participants --------------------------------------------------
@login_required
@never_cache
def detail(request, pk):
    services.sync_statuses()
    activity = _get_visible(request, pk)
    user = request.user
    mine = Participation.objects.filter(activity=activity, user=user).first()
    is_organizer = activity.organizer_id == user.pk
    people = activity.participations.select_related("user__profile")
    joined = [p for p in people if p.response == Participation.JOIN]
    return render(request, "activities/activity_detail.html", {
        "activity": activity, "my_part": mine, "is_organizer": is_organizer,
        "joined": joined[:12], "joined_total": len(joined),
        "can_respond": not is_organizer and activity.is_open and (mine is not None or activity.visibility == Activity.PUBLIC),
        "pending_replies": sum(1 for p in people if p.response == Participation.INVITED),
    })


@login_required
@never_cache
def participants(request, pk):
    services.sync_statuses()
    activity = _get_visible(request, pk)
    is_organizer = activity.organizer_id == request.user.pk
    people = list(activity.participations.select_related("user__profile"))
    groups = [
        ("Going", Participation.JOIN), ("Not sure", Participation.NOT_SURE),
        ("Waiting for a reply", Participation.INVITED), ("Can't join", Participation.CANT_JOIN),
    ]
    grouped = [(label, [p for p in people if p.response == key]) for label, key in groups]
    candidates, q = [], request.GET.get("q", "").strip()
    can_invite = is_organizer and activity.is_open
    if can_invite and len(q) >= 2:
        taken = [p.user_id for p in people] + [request.user.pk]
        candidates = list(
            User.objects.filter(is_active=True, email_verified=True)
            .filter(Q(username__icontains=q) | Q(full_name__icontains=q))
            .exclude(pk__in=taken).select_related("profile").order_by("full_name")[:10]
        )
    return render(request, "activities/participants.html", {
        "activity": activity, "grouped": grouped, "is_organizer": is_organizer, "can_invite": can_invite,
        "q": q, "candidates": candidates, "total": len(people),
    })


@login_required
@require_POST
def invite(request, pk):
    activity = _get_owned(request, pk)
    if not activity.is_open:
        messages.error(request, "This activity is no longer open for invitations.")
        return redirect("activities:participants", pk=pk)
    ids = [int(i) for i in request.POST.getlist("user_ids") if i.isdigit()]
    users = User.objects.filter(pk__in=ids, is_active=True, email_verified=True)
    count = services.invite_users(activity, request.user, users)
    if count:
        messages.success(request, f"Invited {count} {'person' if count == 1 else 'people'}.")
    else:
        messages.info(request, "Nobody new was invited. Pick at least one person from the search results.")
    return redirect("activities:participants", pk=pk)


@login_required
@require_POST
def remove_participant(request, pk, participation_pk):
    activity = _get_owned(request, pk)
    participation = get_object_or_404(Participation, pk=participation_pk, activity=activity)
    services.remove_participant(activity, participation)
    messages.success(request, f"{participation.user.get_full_name()} was removed.")
    return redirect("activities:participants", pk=pk)


# ---- Responding ------------------------------------------------------------
def _respond(request, pk, response, success):
    try:
        services.set_response(pk, request.user, response)
    except ActivityError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, success)
    return redirect(_next(request, redirect("activities:detail", pk=pk).url))


@login_required
@require_POST
def join(request, pk):
    return _respond(request, pk, Participation.JOIN, "You're in! See you there.")


@login_required
@require_POST
def respond(request, pk):
    response = request.POST.get("response", "")
    texts = {Participation.JOIN: "You're in! See you there.", Participation.CANT_JOIN: "Got it. You can't join.",
             Participation.NOT_SURE: "Marked as not sure. You can change this any time."}
    if response not in texts:
        messages.error(request, "Please choose Join, Can't Join or Not Sure.")
        return redirect("activities:detail", pk=pk)
    return _respond(request, pk, response, texts[response])


@login_required
@require_POST
def leave(request, pk):
    try:
        services.leave_activity(pk, request.user)
    except ActivityError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "You left the activity.")
    return redirect(_next(request, redirect("activities:detail", pk=pk).url))


# ---- Invitations -----------------------------------------------------------
@login_required
@never_cache
def invitations(request):
    services.sync_statuses()
    tab = request.GET.get("tab", "waiting")
    qs = Participation.objects.filter(user=request.user, invited_by__isnull=False).select_related(
        "activity__organizer__profile", "activity__category", "invited_by"
    ).annotate(
        activity_joined_count=Count(
            "activity__participations",
            filter=Q(activity__participations__response=Participation.JOIN),
            distinct=True,
        )
    )
    if tab == "waiting":
        qs = qs.filter(response=Participation.INVITED, activity__status__in=Activity.OPEN_STATUSES)
    else:
        tab = "all"
    page = Paginator(qs.order_by("-created_at"), 10).get_page(request.GET.get("page"))
    for item in page.object_list:
        item.activity.joined_count = item.activity_joined_count
    return render(request, "activities/invitations.html", {"page": page, "tab": tab})


# ---- Calendar --------------------------------------------------------------
@login_required
@never_cache
def calendar_view(request):
    services.sync_statuses()
    today = timezone.localdate()
    try:
        year, month = (int(x) for x in request.GET.get("month", "").split("-"))
        first = date(year, month, 1)
    except (ValueError, TypeError):
        first = today.replace(day=1)
    weeks_dates = pycal.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
    start, end = weeks_dates[0][0], weeks_dates[-1][-1]

    user = request.user
    responses = dict(Participation.objects.filter(user=user, activity__date__range=(start, end))
                     .values_list("activity_id", "response"))
    activities = Activity.objects.filter(date__range=(start, end)).filter(
        Q(organizer=user) | Q(pk__in=list(responses))
    ).exclude(status=Activity.CANCELED).select_related("category").order_by("start_time")
    by_day, agenda = {}, []
    for a in activities:
        if a.organizer_id == user.pk:
            kind = "organizer"
        else:
            kind = {"join": "joined", "not_sure": "maybe", "invited": "invited"}.get(responses.get(a.pk))
        if kind is None:
            continue
        a.kind = kind
        by_day.setdefault(a.date, []).append(a)
        if a.date.month == first.month:
            agenda.append(a)
    weeks = [[{"date": d, "in_month": d.month == first.month, "is_today": d == today, "items": by_day.get(d, [])}
              for d in week] for week in weeks_dates]
    return render(request, "activities/calendar.html", {
        "weeks": weeks, "month": first, "agenda": sorted(agenda, key=lambda a: (a.date, a.start_time)),
        "prev": _shift_month(first, -1), "next": _shift_month(first, 1), "today_month": today.replace(day=1),
        "weekdays": ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
    })


def _shift_month(first, delta):
    index = first.year * 12 + first.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)
