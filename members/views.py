from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import ActivityLog, Notification
from accounts.services import log_activity, notify
from accounts.utils import clear_twofa, start_twofa
from accounts.views import issue_login_code, require_internet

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


@login_required
@never_cache
def settings_view(request):
    # One settings page, two independent forms: the toggle uses twofa_action.
    action = request.POST.get("twofa_action") if request.method == "POST" else None
    form = ChangePasswordForm(request.user, request.POST or None) if not action else ChangePasswordForm(request.user)
    twofa_form = TwoFactorToggleForm(request.user, request.POST) if action else TwoFactorToggleForm(request.user)

    if action and twofa_form.is_valid():
        profile = request.user.profile
        if action == "disable":
            profile.two_factor_enabled = False
            profile.save(update_fields=["two_factor_enabled"])
            clear_twofa(request)
            log_activity(ActivityLog.TWOFA_DISABLED, user=request.user, request=request,
                         description="Two-step sign-in turned off")
            notify(request.user, "Two-step sign-in turned off", "You can sign in with your password again.",
                   Notification.WARNING)
            messages.success(request, "Two-step sign-in is now off.")
            return redirect("members:settings")
        if action == "enable" and not profile.two_factor_enabled:
            if not require_internet(request):  # no pending state or email while offline
                return redirect("members:settings")
            start_twofa(request, request.user, "enable", next_url=reverse("members:settings"))
            # No setting change until the code step confirms it.
            issue_login_code(request, request.user)
            return redirect("accounts:twofa_code")
    elif not action and request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)  # keep this session signed in
        log_activity(ActivityLog.PASSWORD_CHANGED, user=user, request=request, description="Password changed")
        notify(user, "Password changed", "Your password was updated successfully.", Notification.SUCCESS)
        messages.success(request, "Your password has been changed.")
        return redirect("members:settings")

    security_activity = request.user.activities.filter(action__in=ActivityLog.SECURITY_ACTIONS)[:8]
    return render(request, "members/settings.html", {
        "form": form,
        "twofa_form": twofa_form,
        "two_factor_enabled": request.user.profile.two_factor_enabled,
        "security_activity": security_activity,
    })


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
