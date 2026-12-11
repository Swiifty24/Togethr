import smtplib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.mail import EmailMultiAlternatives
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.forms import OnboardingPreferencesForm, VerificationCodeForm, ONBOARDING_STEP_FIELDS
from accounts.models import ActivityLog, Notification, User
from accounts.services import (
    EmailSendError, ResendThrottled, VerificationError,
    issue_verification_code, log_activity, notify, verify_code,
)
from accounts.utils import clear_twofa, mask_email, start_twofa
from accounts.views import issue_login_code, require_internet
from activities.models import Activity, Participation

from .forms import ChangePasswordForm, ProfileForm, TwoFactorToggleForm


@login_required
@never_cache
def profile(request):
    form = ProfileForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(ActivityLog.PROFILE_UPDATED, user=request.user, request=request, description="Profile updated")
        messages.success(request, "Your profile has been updated.")
        return redirect("members:profile")
    return render(request, "members/profile.html", {"form": form})


SETTINGS_TWOFA_TEST_SESSION_KEY = "settings_twofa_test_pending"


def _send_password_changed_email(user, request):
    """Send a security notice; a mail failure never undoes a completed password change."""
    if not require_internet(request):  # check connectivity before any outgoing email
        return False
    context = {"user": user, "site_name": settings.SITE_NAME}
    message = EmailMultiAlternatives(
        subject="Your password was changed",
        body=render_to_string("emails/password_changed.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    message.attach_alternative(render_to_string("emails/password_changed.html", context), "text/html")
    try:
        message.send(fail_silently=False)
    except (smtplib.SMTPException, OSError):
        messages.error(request, "Your password was changed, but we couldn't send the email notice.")
        return False
    return True


def _send_settings_test_code(request, user):
    """Send a test verification code using the shared expiry/cooldown/attempt rules."""
    if not require_internet(request):  # no test code while offline
        return False
    try:
        issue_verification_code(user, request=request)
    except ResendThrottled as exc:
        if exc.hourly:
            messages.warning(request, "You've requested too many codes. Please try again in about an hour.")
        else:
            messages.warning(request, f"Please wait {exc.wait_seconds} seconds before requesting another code.")
        return False
    except EmailSendError:
        messages.error(request, "We couldn't send the test code. Please try “Send a test code” in a moment.")
        return False
    messages.success(request, f"We sent a test code to {mask_email(user.email)}.")
    return True


def _is_last_active_admin(user):
    """Prevent removing the final active admin/superuser."""
    if not user.is_active or not (user.is_superuser or user.is_staff):
        return False
    other_admins = User.objects.filter(is_active=True).exclude(pk=user.pk)
    return not other_admins.filter(Q(is_superuser=True) | Q(is_staff=True)).exists()


def _deletion_blocking_activities(user):
    """Upcoming open activities with someone other than the organizer who joined."""
    today = timezone.localdate()
    candidates = (
        Activity.objects.filter(
            organizer=user,
            status__in=Activity.OPEN_STATUSES,
            date__gte=today,
        )
        .prefetch_related("participations")
        .order_by("date", "start_time", "pk")
    )
    blocked = []
    for activity in candidates:
        if activity.has_ended:
            continue
        if any(
            participation.response == Participation.JOIN and participation.user_id != user.pk
            for participation in activity.participations.all()
        ):
            blocked.append(activity)
    return blocked


def _render_settings(request, form=None, twofa_form=None, test_code_form=None, **extra):
    """Render Settings with shared context; extra keys carry safe error/status state."""
    form = form or ChangePasswordForm(request.user)
    twofa_form = twofa_form or TwoFactorToggleForm(request.user)
    test_code_form = test_code_form or VerificationCodeForm()
    # Settings renders its own live checklist + match line, not Django's raw help list.
    form.fields["new_password1"].help_text = ""
    form.fields["new_password2"].help_text = ""

    user_activity = request.user.activities
    recent_activity = user_activity.filter(action__in=ActivityLog.SECURITY_ACTIONS).order_by("-created_at", "-id")
    password_changes = user_activity.filter(
        action__in=[ActivityLog.PASSWORD_CHANGED, ActivityLog.PASSWORD_RESET],
    ).order_by("-created_at", "-id")
    verified_events = user_activity.filter(action__in=[
        ActivityLog.TWOFA_ENABLED,
        ActivityLog.TWOFA_TEST_VERIFIED,
        ActivityLog.TWOFA_LOGIN_VERIFIED,
    ]).order_by("-created_at", "-id")
    last_verified = verified_events.values_list("created_at", flat=True).first()
    test_verified = user_activity.filter(action=ActivityLog.TWOFA_TEST_VERIFIED).order_by(
        "-created_at", "-id",
    ).values_list("created_at", flat=True).first()
    test_pending = bool(request.session.get(SETTINGS_TWOFA_TEST_SESSION_KEY))

    context = {
        "form": form,
        "twofa_form": twofa_form,
        "test_code_form": test_code_form,
        "two_factor_enabled": request.user.profile.two_factor_enabled,
        "security_activity": recent_activity[:5],
        "last_password_changed": password_changes.first(),
        "twofa_dialog_open": False,
        "twofa_test_dialog_open": test_pending,
        "twofa_test_pending": test_pending,
        "twofa_last_verified": last_verified,
        "twofa_test_verified": test_verified,
        "active_tab": "security",
        "deletion_error": "",
        "deletion_blocked_activities": [],
        "use_in_suggestions": bool(getattr(request.user.profile, "use_in_suggestions", True)),
        "preferences_form": OnboardingPreferencesForm(user=request.user),
    }
    context.update(extra)
    return render(request, "members/settings.html", context)


@login_required
@never_cache
def settings_view(request):
    action = request.POST.get("twofa_action") if request.method == "POST" else None
    privacy_action = request.POST.get("privacy_action") if request.method == "POST" else None

    # Privacy preferences and account deletion are independent POSTs; never fall through to password change.
    if request.method == "POST" and privacy_action == "preferences":
        preferences_form = OnboardingPreferencesForm(request.POST, user=request.user)
        if preferences_form.is_valid():
            for step in ONBOARDING_STEP_FIELDS:
                preferences_form.save(step)
            profile = request.user.profile
            if profile.onboarding_state != "done":
                profile.onboarding_state = "done"
                profile.save(update_fields=["onboarding_state"])
            log_activity(ActivityLog.PROFILE_UPDATED, user=request.user, request=request,
                         description="Activity preferences updated")
            messages.success(request, "Your preferences are saved.")
            return redirect(reverse("members:settings") + "#settings-privacy")
        return _render_settings(
            request, form=ChangePasswordForm(request.user), twofa_form=TwoFactorToggleForm(request.user),
            active_tab="privacy", preferences_form=preferences_form,
        )

    if request.method == "POST" and privacy_action == "suggestions":
        profile = request.user.profile
        profile.use_in_suggestions = request.POST.get("use_in_suggestions") in ("1", "on", "true", "yes")
        profile.save(update_fields=["use_in_suggestions"])
        log_activity(ActivityLog.PROFILE_UPDATED, user=request.user, request=request,
                     description="Activity-suggestion preference updated")
        return redirect(reverse("members:settings") + "#settings-privacy")

    if request.method == "POST" and privacy_action == "delete_account":
        user = request.user
        password_ok = user.check_password(request.POST.get("current_password") or "")
        confirmation_ok = request.POST.get("confirmation") == "DELETE"
        error = ""
        blocked_activities = []
        if not password_ok:
            error = "Enter your current password to delete your account."
        elif not confirmation_ok:
            error = "Type DELETE to confirm that you want to delete your account."
        elif _is_last_active_admin(user):
            error = "At least one active Super Administrator must remain."
        else:
            blocked_activities = _deletion_blocking_activities(user)
            if blocked_activities:
                error = (
                    "You organize upcoming activities with other people joined. "
                    "Cancel or finish these first; nothing has been deleted:"
                )

        if error:
            return _render_settings(
                request, form=ChangePasswordForm(user), twofa_form=TwoFactorToggleForm(user),
                active_tab="privacy", deletion_error=error,
                deletion_blocked_activities=blocked_activities,
            )

        username = user.username
        with transaction.atomic():
            log_activity(
                ActivityLog.ACCOUNT_DELETED, user=user, actor=user, request=request,
                identifier=username, description=f"Account '{username}' self-deleted",
            )
            user.delete()
        logout(request)
        clear_twofa(request)
        messages.success(request, "Your account has been deleted.")
        return redirect("core:landing")

    form_is_password = request.method == "POST" and not action and not privacy_action
    if form_is_password:
        form = ChangePasswordForm(request.user, request.POST)
    else:
        form = ChangePasswordForm(request.user)

    twofa_form = TwoFactorToggleForm(request.user)
    if action in ("enable", "disable", "test"):
        twofa_form = TwoFactorToggleForm(request.user, request.POST)
    test_code_form = VerificationCodeForm(request.POST) if action == "test_verify" else VerificationCodeForm()

    if action == "disable":
        if twofa_form.is_valid():
            profile = request.user.profile
            profile.two_factor_enabled = False
            profile.save(update_fields=["two_factor_enabled"])
            clear_twofa(request)
            log_activity(ActivityLog.TWOFA_DISABLED, user=request.user, request=request,
                         description="Two-step sign-in turned off")
            notify(request.user, "Two-step sign-in turned off", "You can sign in with your password again.",
                   Notification.WARNING)
            messages.success(request, "Two-step sign-in is now off.")
            return redirect("members:settings")

    if action == "enable":
        if twofa_form.is_valid():
            profile = request.user.profile
            if not profile.two_factor_enabled:
                if not require_internet(request):  # no pending state or email while offline
                    return redirect("members:settings")
                start_twofa(request, request.user, "enable", next_url=reverse("members:settings"))
                # No setting change until the code step confirms it.
                issue_login_code(request, request.user)
                return redirect("accounts:twofa_code")

    if action == "test":
        if twofa_form.is_valid():
            if _send_settings_test_code(request, request.user):
                request.session[SETTINGS_TWOFA_TEST_SESSION_KEY] = True
                return redirect(reverse("members:settings") + "#settings-security")
        return _render_settings(
            request, form=form, twofa_form=twofa_form, test_code_form=test_code_form,
            twofa_test_dialog_open=True, active_tab="security",
        )

    if action == "test_verify":
        if test_code_form.is_valid():
            try:
                verify_code(request.user, test_code_form.cleaned_data["code"])
            except VerificationError as exc:
                test_code_form.add_error("code", exc.message)
            else:
                request.session.pop(SETTINGS_TWOFA_TEST_SESSION_KEY, None)
                log_activity(ActivityLog.TWOFA_TEST_VERIFIED, user=request.user, request=request,
                             description="Test code verified")
                messages.success(request, "Verified.")
                return redirect(reverse("members:settings") + "#settings-security")

    if not action and not privacy_action and request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)  # keep this session signed in
        log_activity(ActivityLog.PASSWORD_CHANGED, user=user, request=request, description="Password changed")
        notify(user, "Password changed", "Your password was updated successfully.", Notification.SUCCESS)
        _send_password_changed_email(user, request)
        messages.success(request, "Your password has been changed.")
        return redirect("members:settings")

    return _render_settings(
        request, form=form, twofa_form=twofa_form, test_code_form=test_code_form,
        twofa_dialog_open=action in ("enable", "disable") and bool(twofa_form.errors),
        twofa_test_dialog_open=(
            bool(request.session.get(SETTINGS_TWOFA_TEST_SESSION_KEY))
            or action in ("test", "test_verify")
        ),
    )


@login_required
@never_cache
def notifications(request):
    page = Paginator(request.user.notifications.all(), 20).get_page(request.GET.get("page"))
    return render(request, "members/notifications.html", {"page": page})


@login_required
@never_cache
@require_POST
def notification_open(request, pk):
    """Mark one notification read and go where it points."""
    note = get_object_or_404(Notification, pk=pk, user=request.user)
    if not note.is_read:
        note.is_read = True
        note.save(update_fields=["is_read"])
    target = note.url
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect("members:notifications")


@login_required
@require_POST
def notifications_read(request):
    request.user.notifications.filter(is_read=False).update(is_read=True)
    messages.success(request, "All notifications marked as read.")
    return redirect("members:notifications")
