from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import MinLengthValidator
from django.conf import settings
from django.template import loader

from activities.choices import BUDGET_CHOICES, GROUP_SIZE_CHOICES, INTERESTS, SETTING_CHOICES, SLOTS

from .models import User
from .services import is_login_locked
from .utils import get_client_ip

class StyledFormMixin:
    """Adds Togethr's CSS classes to every widget."""

    def style_fields(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput,)):
                widget.attrs.setdefault("class", "checkbox")
            elif isinstance(widget, forms.RadioSelect):
                pass
            elif isinstance(widget, forms.Select):
                widget.attrs.setdefault("class", "input select")
            else:
                widget.attrs.setdefault("class", "input")


def find_user(identifier):
    """Look a user up by username or e-mail, case-insensitively."""
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    return (
        User.objects.filter(username__iexact=identifier).first()
        or User.objects.filter(email__iexact=identifier).first()
    )


def identifier_taken(identifier, exclude_pk=None):
    """True when another account uses this text as either username or email.

    Login accepts both fields in one box, so letting a username match someone
    else's email would silently break that person's sign-in.
    """
    users = User.objects.all()
    if exclude_pk:
        users = users.exclude(pk=exclude_pk)
    identifier = (identifier or "").strip().lower()
    return (
        users.filter(username__iexact=identifier).exists()
        or users.filter(email__iexact=identifier).exists()
    )


class RegistrationForm(StyledFormMixin, forms.Form):
    # The register template shows these fields over three steps. It is still one
    # form and one POST; the step list only decides which panel is shown first.
    STEPS = (
        ("Account", ("full_name", "username")),
        ("Profile", ("email",)),
        ("Security", ("password1", "password2")),
    )

    full_name = forms.CharField(
        label="Full name", max_length=150, validators=[MinLengthValidator(2)],
        help_text="At least 2 characters. Shown on your profile and activities.",
        widget=forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Jessa Flores"}),
    )
    username = forms.CharField(
        label="Username", max_length=150, validators=[MinLengthValidator(5)],
        help_text="At least 5 characters. Letters, numbers and @ . + - _ only.",
        widget=forms.TextInput(attrs={"autocomplete": "username", "placeholder": "jessaflores"}),
    )
    email = forms.EmailField(
        label="Email address", max_length=254,
        help_text="Used for sign-in and account emails. Must be unique.",
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@gmail.com"}),
    )
    password1 = forms.CharField(
        label="Password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "data-password-input": ""}),
    )
    password2 = forms.CharField(
        label="Confirm password", strip=False,
        help_text="Enter the same password again to confirm it.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "data-password-confirm": ""}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].validators.extend(User._meta.get_field("username").validators)
        self.style_fields()

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())

    def first_step_with_errors(self):
        """1-based step to reopen when a POST fails (1 if nothing is wrong)."""
        for index, (_, names) in enumerate(self.STEPS, start=1):
            if any(name in self.errors for name in names):
                return index
        return 1

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if identifier_taken(username):
            raise ValidationError(
                "That username is already taken or is another account's email address."
            )
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if identifier_taken(email):
            raise ValidationError(
                "An account with this email address already exists (as an email or username). "
                "If you haven't verified it yet, log in and we'll send you a new code."
            )
        return email

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1:
            candidate = User(
                username=cleaned.get("username", ""),
                email=cleaned.get("email", ""),
                full_name=cleaned.get("full_name", ""),
            )
            try:
                password_validation.validate_password(password1, candidate)
            except ValidationError as exc:
                self.add_error("password1", exc)
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The two passwords don't match.")
        return cleaned

    def save(self):
        data = self.cleaned_data
        user = User(
            username=data["username"], email=data["email"], full_name=data["full_name"],
            is_active=False, email_verified=False,  # inactive until the e-mail code is confirmed
        )
        user.set_password(data["password1"])
        user.save()
        return user


class VerificationCodeForm(StyledFormMixin, forms.Form):
    code = forms.RegexField(
        regex=r"^\d{6}$", label="Verification code", strip=True,
        error_messages={"invalid": "Enter the 6-digit code from your email."},
        widget=forms.TextInput(attrs={
            "inputmode": "numeric", "autocomplete": "one-time-code", "maxlength": "6",
            "placeholder": "000000", "pattern": "[0-9]{6}", "data-code-input": "",
        }),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        self.fields["code"].widget.attrs["class"] = "input code-input"


class LoginForm(StyledFormMixin, forms.Form):
    identifier = forms.CharField(
        label="Username or email", max_length=254,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = forms.CharField(
        label="Password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    remember_me = forms.BooleanField(label="Remember me", required=False)

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = None
        self.unverified_user = None
        self.failed_credentials = False
        self.style_fields()

    def clean(self):
        cleaned = super().clean()
        identifier, password = cleaned.get("identifier"), cleaned.get("password")
        if not identifier or not password:
            return cleaned

        ip = get_client_ip(self.request) if self.request else None
        if is_login_locked(identifier.strip().lower(), ip):
            raise ValidationError(
                "Too many failed attempts. Please wait %(minutes)s minutes and try again.",
                code="locked", params={"minutes": settings.LOGIN_LOCKOUT_MINUTES},
            )

        user = find_user(identifier)
        if user is None:
            User().set_password(password)  # equalise timing so unknown names aren't detectable
        if user is None or not user.check_password(password):
            self.failed_credentials = True
            raise ValidationError("Incorrect username/email or password.", code="invalid_login")

        # Password is correct from here on, so it is safe to explain account state.
        if not user.email_verified:
            self.unverified_user = user
            raise ValidationError("Please verify your email address before signing in.", code="unverified")
        if not user.is_active:
            raise ValidationError(
                "This account has been deactivated. Contact an administrator for help.", code="inactive"
            )
        self.user = user
        return cleaned


class PasswordResetRequestForm(StyledFormMixin, PasswordResetForm):
    email = forms.EmailField(
        label="Email address", max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True, "placeholder": "you@gmail.com"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()

    def send_mail(self, subject_template_name, email_template_name, context,
                  from_email, to_email, html_email_template_name=None):
        """Send the reset email, letting SMTP errors reach PasswordResetRequestView."""
        subject = "".join(loader.render_to_string(subject_template_name, context).splitlines())
        body = loader.render_to_string(email_template_name, context)
        message = EmailMultiAlternatives(subject, body, from_email, [to_email])
        if html_email_template_name:
            message.attach_alternative(
                loader.render_to_string(html_email_template_name, context), "text/html"
            )
        message.send(fail_silently=False)


class PasswordResetConfirmForm(StyledFormMixin, SetPasswordForm):
    """Django's SetPasswordForm already runs every validator in AUTH_PASSWORD_VALIDATORS."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        self.fields["new_password1"].widget.attrs["data-password-input"] = ""
        self.fields["new_password2"].widget.attrs["data-password-confirm"] = ""

ONBOARDING_STEP_FIELDS = {
    1: ("interests",),
    2: ("location", "setting_preference", "budget", "usual_time"),
    3: ("group_size", "use_in_suggestions"),
}


class OnboardingPreferencesForm(StyledFormMixin, forms.Form):
    """One set of questions, shared by the onboarding wizard and Settings."""

    MAX_INTERESTS = 5

    interests = forms.MultipleChoiceField(
        label="What do you enjoy?", choices=INTERESTS, required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    location = forms.CharField(
        label="Favorite places or areas", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. Quezon City, nearby cafes", "data-geo-input": ""}),
    )
    setting_preference = forms.ChoiceField(
        label="Preferred setting", required=False,
        choices=[("", "No preference")] + list(SETTING_CHOICES),
    )
    budget = forms.ChoiceField(
        label="Budget per person", required=False,
        choices=[("", "Not sure")] + list(BUDGET_CHOICES),
    )
    usual_time = forms.ChoiceField(
        label="Usual time of day", required=False,
        choices=[("", "Varies")] + list(SLOTS),
    )
    group_size = forms.ChoiceField(
        label="Who do you usually hang out with?", required=False,
        choices=[("", "Not sure")] + list(GROUP_SIZE_CHOICES),
    )
    use_in_suggestions = forms.BooleanField(
        label="Use my answers for activity suggestions", required=False, initial=True,
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        profile = user.profile
        kwargs.setdefault("initial", {
            "interests": profile.interests or [],
            "location": profile.location,
            "setting_preference": profile.setting_preference or "",
            "budget": profile.budget or "",
            "usual_time": profile.usual_time or "",
            "group_size": profile.group_size or "",
            "use_in_suggestions": profile.use_in_suggestions,
        })
        super().__init__(*args, **kwargs)
        self.style_fields()
        self.fields["interests"].widget.attrs["class"] = "pref-checks"

    @property
    def selected_interests(self):
        return set(self["interests"].value() or [])

    def clean_interests(self):
        chosen = self.cleaned_data.get("interests") or []
        ordered = [key for key, _ in INTERESTS if key in chosen]  # allowed keys only, stable order
        if len(ordered) > self.MAX_INTERESTS:
            raise ValidationError(f"Pick up to {self.MAX_INTERESTS} interests.")
        return ordered

    def save(self, step):
        """Save only the fields shown on this step, so later steps are not blanked."""
        fields = ONBOARDING_STEP_FIELDS[step]
        profile = self.user.profile
        for name in fields:
            setattr(profile, name, self.cleaned_data[name])
        profile.save(update_fields=list(fields))
