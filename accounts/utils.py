from django.conf import settings
from django.urls import reverse
from django.utils import timezone

# A short-lived, purpose-specific session record for the email code step.
TWOFA_SESSION_KEY = "pending_twofa"
TWOFA_TIMEOUT_SECONDS = 600  # 10 minutes


def start_twofa(request, user, purpose, next_url="", remember=True):
    """Remember which user/code step is pending and when that state expires."""
    expires_at = timezone.now().timestamp() + TWOFA_TIMEOUT_SECONDS
    request.session[TWOFA_SESSION_KEY] = {
        "pk": user.pk, "purpose": purpose,
        "next": next_url, "remember": remember, "expires_at": expires_at,
    }


def pending_twofa(request):
    """Return the pending record, or None (and drop it) when expired."""
    data = request.session.get(TWOFA_SESSION_KEY)
    if not data:
        return None
    if data.get("expires_at", 0) <= timezone.now().timestamp():
        clear_twofa(request)
        return None
    return data


def clear_twofa(request):
    request.session.pop(TWOFA_SESSION_KEY, None)


def needs_onboarding(user):
    """New accounts chose "pending"; staff and the administrator never see the wizard."""
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return False
    profile = getattr(user, "profile", None)
    return bool(profile and profile.onboarding_state == "pending")


def home_url_for(user):
    """Where a signed-in user lands, according to their role and onboarding state."""
    if user.is_superuser:
        return reverse("adminpanel:home")
    if needs_onboarding(user):
        return reverse("onboarding")
    return reverse("activities:home")


def get_client_ip(request):
    """
    REMOTE_ADDR by default. X-Forwarded-For is only honoured when
    TRUST_PROXY_HEADERS=True, because otherwise clients could spoof it to dodge
    the login rate limit.
    """
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
        if forwarded:
            return forwarded.split(",")[0].strip() or None
    return request.META.get("REMOTE_ADDR") or None


def mask_email(email):
    local, _, domain = email.partition("@")
    if not domain:
        return email
    return f"{local[:1]}{'*' * max(len(local) - 1, 2)}@{domain}"
