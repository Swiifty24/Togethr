import smtplib

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .decorators import anonymous_required
from .forms import (
    LoginForm, OnboardingPreferencesForm, PasswordResetConfirmForm, PasswordResetRequestForm,
    RegistrationForm, VerificationCodeForm, ONBOARDING_STEP_FIELDS, identifier_taken,
)
from .models import ActivityLog, Notification, User
from .services import (
    EmailSendError, ResendThrottled, VerificationError, internet_available, issue_verification_code,
    log_activity, notify, password_reset_throttled, resend_wait_seconds, verify_code,
)
from .utils import (
    clear_twofa, get_client_ip, home_url_for, mask_email, pending_twofa, start_twofa,
)

PENDING_SESSION_KEY = "pending_verification_user_id"


def _pending_user(request):
    """The unverified account this browser session is allowed to verify (and no other)."""
    pk = request.session.get(PENDING_SESSION_KEY)
    if not pk:
        return None
    return User.objects.filter(pk=pk, email_verified=False).first()


def require_internet(request):
    """Call before any state change that sends an email. Shows one safe message."""
    available, message = internet_available()
    if not available:
        messages.error(request, message)
    return available


def _send_code(request, user, *, quiet_throttle=False):
    """Issue a code and tell the user what happened. Returns True if one was sent."""
    try:
        issue_verification_code(user, request=request)
    except ResendThrottled as exc:
        if not quiet_throttle:
            if exc.hourly:
                messages.warning(request, "You've requested too many codes. Please try again in about an hour.")
            else:
                messages.warning(
                    request, f"Please wait {exc.wait_seconds} seconds before requesting another code."
                )
        return False
    except EmailSendError:
        messages.error(
            request,
            "We couldn't send the email right now. Please try “Resend code” in a moment. "
            "If this keeps happening, contact support.",
        )
        return False
    return True


@anonymous_required
def register(request):
    form = RegistrationForm(request.POST or None)
    # Offline: no account, no session and no code are created.
    if request.method == "POST" and require_internet(request) and form.is_valid():
        user = form.save()
        log_activity(
            ActivityLog.REGISTERED, user=user, request=request,
            description="Account registered; waiting for email verification",
        )
        request.session[PENDING_SESSION_KEY] = user.pk
        if _send_code(request, user):
            messages.success(request, f"We sent a 6-digit code to {mask_email(user.email)}.")
        return redirect("accounts:verify")
    # A failed POST reopens the step that holds the first error, so a taken
    # username sends the user back to step 1 instead of an empty-looking form.
    return render(request, "accounts/register.html", {
        "form": form,
        "start_step": form.first_step_with_errors() if request.method == "POST" else 1,
    })


# The registration lookup endpoints are only a convenience for the page: the
# final POST validates the whole form again.
CHECK_LIMIT = 30  # per IP per minute, per lookup; normal typing stays far below it
CHECK_WINDOW = 60  # seconds


def _rate_limited(request, name):
    """Shared per-IP throttle for the username and email lookup endpoints."""
    ip = get_client_ip(request) or "unknown"
    cache_key = f"accounts:{name}-check:{ip}"
    count = cache.get(cache_key, 0)
    if count >= CHECK_LIMIT:
        return True
    cache.set(cache_key, count + 1, CHECK_WINDOW)
    return False


def _check_value(request, name, *, empty_message, taken_message, available_message):
    """Validate with the real form field, then reuse the form's taken check."""
    if _rate_limited(request, name):
        return JsonResponse({
            name: "", "available": False,
            "message": f"Too many {name} checks. Please wait a minute and try again.",
        }, status=429)

    value = (request.GET.get(name) or "").strip()
    if not value:
        return JsonResponse({name: value, "available": False, "message": empty_message})

    field = RegistrationForm().fields[name]
    try:
        value = field.clean(value)
    except ValidationError as exc:
        return JsonResponse({name: value, "available": False, "message": " ".join(exc.messages)})

    if identifier_taken(value):
        return JsonResponse({name: value, "available": False, "message": taken_message})
    return JsonResponse({name: value, "available": True, "message": available_message})


@anonymous_required
@require_GET
@never_cache
def check_username(request):
    return _check_value(
        request, "username",
        empty_message="Enter a username to check.",
        taken_message="That username is already taken or is another account's email address.",
        available_message="That username is available.",
    )


@anonymous_required
@require_GET
@never_cache
def check_email(request):
    return _check_value(
        request, "email",
        empty_message="Enter an email address to check.",
        taken_message="An account with this email already exists.",
        available_message="That email address is available.",
    )


@anonymous_required
@never_cache
def verify_email(request):
    user = _pending_user(request)
    if user is None:
        request.session.pop(PENDING_SESSION_KEY, None)
        messages.info(request, "Sign in to continue verifying your email, or create an account.")
        return redirect("accounts:login")

    form = VerificationCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            verify_code(user, form.cleaned_data["code"])
        except VerificationError as exc:
            form.add_error("code", exc.message)
        else:
            request.session.pop(PENDING_SESSION_KEY, None)
            log_activity(ActivityLog.EMAIL_VERIFIED, user=user, request=request, description="Email verified")
            notify(
                user, "Welcome to Togethr!",
                "Your email is verified and your account is ready.", Notification.SUCCESS,
            )
            return render(request, "accounts/verify_success.html", {"verified_user": user})

    latest = user.verifications.first()
    expires_in = 0
    if latest and latest.consumed_at is None:
        expires_in = max(0, int((latest.expires_at - timezone.now()).total_seconds()))
    return render(request, "accounts/verify_email.html", {
        "form": form,
        "masked_email": mask_email(user.email),
        "expires_in": expires_in,
        "resend_wait": resend_wait_seconds(user),
    })


@anonymous_required
@require_POST
def resend_code(request):
    user = _pending_user(request)
    if user is None:
        messages.info(request, "Sign in to continue verifying your email.")
        return redirect("accounts:login")
    if not require_internet(request):
        return redirect("accounts:verify")
    if _send_code(request, user):
        messages.success(request, f"A new code is on its way to {mask_email(user.email)}. Older codes no longer work.")
    return redirect("accounts:verify")


def _twofa_on(user):
    """Two-step sign-in is opt-in, per user, and off by default."""
    return user.profile.two_factor_enabled


def issue_login_code(request, user):
    """Issue a code with the shared helpers; a send failure never locks the user out."""
    if not require_internet(request):
        return False
    try:
        issue_verification_code(user, request=request)
    except (ResendThrottled, EmailSendError):
        messages.error(request, "We couldn't send your login code. Use “Resend code” to try again.")
        return False
    messages.info(request, f"We sent a 6-digit code to {mask_email(user.email)}.")
    return True


def _twofa_context(request):
    """Validate the short-lived pending record before showing/using a code page."""
    pending = pending_twofa(request)
    if not pending:
        return None, None
    user = User.objects.filter(pk=pending.get("pk")).first()
    if user is None:
        clear_twofa(request)
        return None, None
    if pending.get("purpose") == "enable":
        if not request.user.is_authenticated or request.user.pk != user.pk:
            clear_twofa(request)
            return None, None
    elif request.user.is_authenticated:  # a signed-in browser must not switch accounts here
        clear_twofa(request)
        return None, None
    return pending, user


@never_cache
def twofa_code(request):
    pending, user = _twofa_context(request)
    if pending is None:
        messages.info(request, "Sign in to continue.")
        return redirect("accounts:login")

    form = VerificationCodeForm(request.POST or None)
    latest = user.verifications.first()
    expires_in = 0
    if latest and latest.consumed_at is None:
        expires_in = max(0, int((latest.expires_at - timezone.now()).total_seconds()))
    has_code = user.verifications.filter(consumed_at__isnull=True).exists()

    if request.method == "POST" and form.is_valid():
        try:
            verify_code(user, form.cleaned_data["code"])
        except VerificationError as exc:
            form.add_error("code", exc.message)
            log_activity(ActivityLog.TWOFA_LOGIN_FAILED, user=user, request=request,
                         identifier=user.username, description=exc.message)
        else:
            clear_twofa(request)
            log_activity(ActivityLog.TWOFA_LOGIN_VERIFIED, user=user, request=request,
                         description="Login code verified")
            if pending.get("purpose") == "enable":
                profile = user.profile
                profile.two_factor_enabled = True
                profile.save(update_fields=["two_factor_enabled"])
                log_activity(ActivityLog.TWOFA_ENABLED, user=user, request=request,
                             description="Two-step sign-in turned on")
                notify(user, "Two-step sign-in turned on",
                       "You'll need an email code after entering your password from now on.",
                       Notification.SUCCESS)
                messages.success(request, "Two-step sign-in is now on.")
                return redirect("members:settings")

            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            if not pending.get("remember"):
                request.session.set_expiry(0)
            log_activity(ActivityLog.LOGIN, user=user, request=request, description="Signed in with a login code")
            messages.success(request, f"Welcome back, {user.get_short_name()}!")
            return redirect(pending.get("next") or home_url_for(user))

    return render(request, "accounts/twofa_code.html", {
        "form": form,
        "masked_email": mask_email(user.email),
        "expires_in": expires_in,
        "resend_wait": resend_wait_seconds(user),
        "has_code": has_code,
        "is_enable": pending.get("purpose") == "enable",
    })


@require_POST
@never_cache
def twofa_resend(request):
    pending, user = _twofa_context(request)
    if pending is None:
        return redirect("accounts:login")
    if issue_login_code(request, user):
        messages.success(request, f"A new code is on its way to {mask_email(user.email)}. Older codes no longer work.")
    return redirect("accounts:twofa_code")


@require_POST
@never_cache
def twofa_cancel(request):
    pending = pending_twofa(request)
    purpose = pending.get("purpose") if pending else "login"
    clear_twofa(request)
    messages.info(request, "Code sign-in cancelled.")
    return redirect("members:settings" if purpose == "enable" else "accounts:login")


def _safe_next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


@anonymous_required
def login_view(request):
    form = LoginForm(request.POST or None, request=request)
    if request.method == "POST":
        if form.is_valid():
            user = form.user
            if _twofa_on(user):
                # The code needs email, so check before saving any pending state.
                if not require_internet(request):
                    return render(request, "accounts/login.html", {"form": form, "next": _safe_next(request)})
                start_twofa(
                    request, user, "login", next_url=_safe_next(request),
                    remember=bool(form.cleaned_data.get("remember_me")),
                )
                # No login() until the code is checked; 2FA OFF keeps the old path.
                issue_login_code(request, user)
                return redirect("accounts:twofa_code")
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            if not form.cleaned_data["remember_me"]:
                request.session.set_expiry(0)  # session ends when the browser closes
            log_activity(ActivityLog.LOGIN, user=user, request=request, description="Signed in")
            messages.success(request, f"Welcome back, {user.get_short_name()}!")
            return redirect(_safe_next(request) or home_url_for(user))

        identifier = (request.POST.get("identifier") or "").strip().lower()
        if form.failed_credentials:
            log_activity(
                ActivityLog.LOGIN_FAILED, request=request, identifier=identifier,
                description="Incorrect username/email or password",
            )
        elif form.unverified_user:
            # Correct password, but the email was never confirmed: resume verification.
            if not require_internet(request):
                return render(request, "accounts/login.html", {"form": form, "next": _safe_next(request)})
            request.session[PENDING_SESSION_KEY] = form.unverified_user.pk
            if _send_code(request, form.unverified_user, quiet_throttle=True):
                messages.info(request, "Please verify your email first. We've sent you a new code.")
            else:
                messages.info(request, "Please verify your email first. Enter the code we sent you.")
            return redirect("accounts:verify")
    return render(request, "accounts/login.html", {"form": form, "next": _safe_next(request)})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        log_activity(ActivityLog.LOGOUT, user=request.user, request=request, description="Signed out")
    clear_twofa(request)
    logout(request)
    messages.success(request, "You've been signed out.")
    return redirect("core:landing")


# --------------------------------------------------------------------------
# Password reset (Django's secure token mechanism, with Togethr's templates)
# --------------------------------------------------------------------------
class PasswordResetRequestView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset.html"
    form_class = PasswordResetRequestForm
    email_template_name = "emails/password_reset.txt"
    html_email_template_name = "emails/password_reset.html"
    subject_template_name = "emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(home_url_for(request.user))
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if not require_internet(self.request):
            return self.form_invalid(form)  # no token, log entry or email is created
        email = form.cleaned_data["email"].strip().lower()
        ip = get_client_ip(self.request)
        if password_reset_throttled(email, ip):
            # Behave exactly as if it worked so attackers learn nothing.
            return redirect(self.success_url)
        log_activity(
            ActivityLog.PASSWORD_RESET_REQUESTED, request=self.request, identifier=email,
            description="Password reset requested",
        )
        try:
            return super().form_valid(form)
        except (smtplib.SMTPException, OSError):
            form.add_error(None, "We couldn't send the email right now. Please try again in a few minutes.")
            return self.form_invalid(form)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = PasswordResetConfirmForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        user = form.user
        log_activity(
            ActivityLog.PASSWORD_RESET, user=user, request=self.request, description="Password reset via email link"
        )
        notify(user, "Your password was reset", "If this wasn't you, contact an administrator.", Notification.WARNING)
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"

# --------------------------------------------------------------------------
# Onboarding: three short questions after registration
# --------------------------------------------------------------------------
ONBOARDING_TOTAL_STEPS = 3


def _onboarding_step(raw):
    try:
        step = int(raw)
    except (TypeError, ValueError):
        return 1
    return min(max(step, 1), ONBOARDING_TOTAL_STEPS)


def _first_error_step(form, fallback):
    """Reopen the step that actually holds an invalid answer."""
    for step in sorted(ONBOARDING_STEP_FIELDS):
        if any(form[name].errors for name in ONBOARDING_STEP_FIELDS[step]):
            return step
    return fallback


@login_required
@never_cache
def onboarding(request):
    """Three-step preferences wizard; every step offers a visible Skip."""
    if request.user.is_staff or request.user.is_superuser:
        return redirect(home_url_for(request.user))
    if request.user.profile.onboarding_state == "done":
        return redirect(home_url_for(request.user))

    step = 1
    if request.method == "POST":
        step = _onboarding_step(request.POST.get("step"))
        if request.POST.get("action") == "skip":
            profile = request.user.profile
            profile.onboarding_state = "skipped"
            profile.save(update_fields=["onboarding_state"])
            log_activity(ActivityLog.PROFILE_UPDATED, user=request.user, request=request,
                         description="Skipped the onboarding questions")
            messages.info(request, "No problem. You can answer these questions anytime from Settings.")
            return redirect("activities:home")

        form = OnboardingPreferencesForm(request.POST, user=request.user)
        if form.is_valid():
            form.save(step)
            if step >= ONBOARDING_TOTAL_STEPS:
                profile = request.user.profile
                profile.onboarding_state = "done"
                profile.save(update_fields=["onboarding_state"])
                log_activity(ActivityLog.PROFILE_UPDATED, user=request.user, request=request,
                             description="Finished the onboarding questions")
                messages.success(request, "Saved. We'll use this to suggest activities your group might like.")
                return redirect("activities:home")
            step += 1
        else:
            step = _first_error_step(form, step)
    else:
        form = OnboardingPreferencesForm(user=request.user)

    return render(request, "accounts/onboarding.html", {
        "pform": form,
        "step": step,
        "total_steps": ONBOARDING_TOTAL_STEPS,
        "interests": form.fields["interests"].choices,
    })
