from datetime import timedelta
from io import BytesIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from activities.forms import ActivityForm, MAX_IMAGE_MB
from activities.models import Activity, Category

PW = "Tr33house!Sky"
ROOT = Path(__file__).resolve().parents[2]

STEP_NAMES = [
    "What are you planning?",
    "When and where?",
    "Who is coming?",
    "Make it yours",
]
CREATE_FIELDS = [
    "title", "category", "date", "start_time", "end_time", "location",
    "min_participants", "max_participants", "group_size", "budget",
    "description", "cover_image", "visibility",
]
STEP_FIELDS = {
    1: ["title", "category"],
    2: ["date", "start_time", "end_time", "location"],
    3: ["min_participants", "max_participants", "group_size", "budget"],
    4: ["description", "cover_image", "visibility"],
}


def make_user(name="stepper"):
    return User.objects.create_user(
        name, f"{name}@example.com", PW, full_name=name.title(), email_verified=True, is_active=True
    )


def make_activity(organizer, **changes):
    when = timezone.localtime() + timedelta(days=3)
    data = {
        "organizer": organizer,
        "title": "Sunset hike",
        "description": "Bring water",
        "date": when.date(),
        "start_time": when.time().replace(microsecond=0),
        "location": "Sta. Cruz",
        "min_participants": 2,
        "category": Category.objects.first(),
    }
    data.update(changes)
    return Activity.objects.create(**data)


def post_data(category=None, **changes):
    future = timezone.localdate() + timedelta(days=5)
    data = {
        "title": "Board games",
        "description": "Bring one",
        "category": (category or Category.objects.first()).pk,
        "date": future.isoformat(),
        "start_time": "18:00",
        "end_time": "21:00",
        "location": "My place",
        "min_participants": 2,
        "max_participants": "",
        "group_size": "size_small",
        "budget": "budget_low",
        "visibility": Activity.PUBLIC,
    }
    data.update(changes)
    return data


def edit_data(activity, **changes):
    data = {
        "title": activity.title,
        "description": activity.description,
        "category": activity.category_id,
        "date": activity.date.isoformat(),
        "start_time": activity.start_time.strftime("%H:%M"),
        "end_time": activity.end_time.strftime("%H:%M") if activity.end_time else "",
        "location": activity.location,
        "min_participants": activity.min_participants,
        "max_participants": activity.max_participants or "",
        "group_size": activity.group_size,
        "budget": activity.budget,
        "visibility": activity.visibility,
    }
    data.update(changes)
    return data


class CreateActivityStepTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)

    def create_page(self):
        response = self.client.get(reverse("activities:create"))
        self.assertEqual(response.status_code, 200)
        return response

    def test_four_steps_render_every_existing_field_and_full_no_js_form(self):
        response = self.create_page()
        html = response.content.decode()

        for number, name in enumerate(STEP_NAMES, start=1):
            self.assertContains(response, f'data-step="{number}"')
            self.assertContains(response, name)
            self.assertNotContains(response, f'data-step="{number}" hidden')
        for name in CREATE_FIELDS:
            self.assertIn(f'name="{name}"', html, name)
            self.assertIn(f'name="{name}"', html, name)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, "Post activity")
        self.assertContains(response, "Step 1 of 4")
        self.assertContains(response, 'aria-live="assertive"')
        self.assertContains(response, 'aria-live="polite"')

    def test_form_class_field_names_endpoint_and_privacy_copy_are_unchanged(self):
        response = self.create_page()
        self.assertContains(response, 'class="card form-card activity-step-form"')
        self.assertContains(response, 'id="activity-suggest"')
        self.assertContains(response, 'data-endpoint="%s"' % reverse("activities:suggest_activities"))
        self.assertContains(response, "Need ideas?")
        self.assertNotContains(response, "Suggest activity ideas")
        self.assertContains(response, "We use your preferences (and anyone you pick). Nobody sees anyone's individual choices.")
        step_one = response.content.decode().split('data-step="1"', 1)[1].split('data-step="2"', 1)[0]
        self.assertNotIn("Pick invitees", step_one)
        self.assertNotIn("Pick people", step_one)
        self.assertNotIn("Invitees", step_one)
        self.assertContains(response, "suggest-invitees")
        self.assertContains(response, "suggest-group-size")
        self.assertContains(response, "suggest-area")
        self.assertContains(response, "suggest-run")
        self.assertContains(response, "suggest-results")

    def test_need_ideas_area_is_prefilled_from_profile_location_when_present(self):
        self.user.profile.location = "Zamboanga City"
        self.user.profile.save(update_fields=["location"])
        response = self.create_page()
        self.assertRegex(
            response.content.decode(),
            r'id="suggest-area"[^>]*value="Zamboanga City"',
        )

    def test_category_cards_use_real_categories_slugs_ids_and_neutral_fallback(self):
        custom = Category.objects.create(name="Alien Club", slug="alien-club")
        response = self.create_page()
        html = response.content.decode()

        self.assertIn(f'data-category-id="{custom.pk}"', html)
        self.assertIn('data-category-slug="alien-club"', html)
        self.assertIn("Alien Club", html)
        for category in Category.objects.all():
            self.assertIn(f'data-category-id="{category.pk}"', html)
            self.assertIn(f'data-category-slug="{category.slug}"', html)
        self.assertIn('<select name="category" class="input select" required id="id_category">', html)
        self.assertIn('<svg class="icon" aria-hidden="true"><use href="#i-activity"/></svg>', html)
        js = (ROOT / "static/js/create_activity_steps.js").read_text(encoding="utf-8")
        icons = (ROOT / "templates/includes/_icons.html").read_text(encoding="utf-8")
        self.assertIn("CATEGORY_ICONS[card.getAttribute(\"data-category-slug\") || \"\"] || CATEGORY_ICON_FALLBACK", js)
        self.assertIn('var CATEGORY_ICON_FALLBACK = "i-activity"', js)
        known_slugs = [
            "movies", "outdoors-adventure", "food-drinks", "sports-fitness", "games-hangouts",
            "arts-culture", "music-events", "study-learning", "travel-road-trips", "volunteering", "other",
        ]
        for slug in known_slugs:
            icon_name = f"i-category-{slug}"
            self.assertIn(f'"{slug}": "{icon_name}"', js, slug)
            self.assertIn(f'id="{icon_name}"', icons, slug)
        self.assertIn('id="i-activity"', icons)  # neutral fallback

    def test_new_oversized_upload_is_still_rejected(self):
        upload = SimpleUploadedFile(
            "too-big.png", b"x" * (MAX_IMAGE_MB * 1024 * 1024 + 1), "image/png"
        )
        form = ActivityForm()
        form.cleaned_data = {"cover_image": upload}
        with self.assertRaises(ValidationError):
            form.clean_cover_image()

    def test_group_size_uses_real_select_and_2_4_5_8_9_pills(self):
        response = self.create_page()
        self.assertContains(response, 'name="group_size"')
        self.assertContains(response, "size_small")
        self.assertContains(response, "size_medium")
        self.assertContains(response, "size_large")
        self.assertContains(response, ">2-4</button>")
        self.assertContains(response, ">5-8</button>")
        self.assertContains(response, ">9+</button>")
        self.assertContains(response, "2-4")
        self.assertContains(response, "5-8")
        self.assertContains(response, "9+")

    def test_summary_and_live_preview_use_text_content_never_inner_html(self):
        js = (ROOT / "static/js/create_activity_steps.js").read_text(encoding="utf-8")
        suggestions = (ROOT / "static/js/activity_suggestions.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("innerHTML =", suggestions)
        self.assertNotIn(".innerHTML", suggestions)
        self.assertIn("summaryBody.textContent = \"\"", js)
        self.assertIn("previewBody.textContent = \"\"", js)
        self.assertIn("el.textContent = String(text)", js)
        self.assertIn('makeElement("dt", "", label)', js)
        self.assertIn('makeElement("dd", "", content || "—")', js)
        self.assertIn("document.createElement", js)
        self.assertIn("img.src = data.coverUrl", js)

    def test_per_step_next_checks_only_current_step_with_existing_browser_rules(self):
        js = (ROOT / "static/js/create_activity_steps.js").read_text(encoding="utf-8")
        self.assertIn("function validateStep(step)", js)
        self.assertIn("invalidFieldsIn(step)", js)
        self.assertIn("el.checkValidity()", js)
        self.assertIn("invalidFieldsIn(form)", js)  # final safety net; server remains authoritative
        self.assertIn("if (!validateStep(steps[current])) return", js)
        self.assertNotIn("setCustomValidity", js)

    def test_focus_keyboard_progress_and_aria_live_hooks(self):
        js = (ROOT / "static/js/create_activity_steps.js").read_text(encoding="utf-8")
        for needle in [
            "focusFirstField(steps[current])", "invalid[0].focus()", 'event.key !== "Enter"',
            'tag === "BUTTON" || tag === "TEXTAREA"', "event.preventDefault();\n    goNext();",
            "errorBox.textContent", 'name.setAttribute("aria-current", "step")',
        ]:
            self.assertIn(needle, js)
        response = self.create_page()
        for number, _ in enumerate(STEP_NAMES, start=1):
            self.assertContains(response, f'data-step-name="{number}"')

    def test_live_preview_is_side_column_desktop_only_and_mobile_first(self):
        response = self.create_page()
        self.assertContains(response, 'data-live-preview')
        css = (ROOT / "static/css/create_activity_steps.css").read_text(encoding="utf-8")
        self.assertIn(".activity-live-preview { display: none;", css)
        self.assertIn("@media (min-width: 1024px)", css)
        self.assertIn(".activity-live-preview { display: block;", css)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", css)
        self.assertIn("min-height: 44px", css)
        self.assertNotIn("@media (min-width: 1024px) {\n  .activity-live-preview { display: none;", css)


class ActivityStepServerValidationTests(TestCase):
    def setUp(self):
        self.user = make_user("serverstep")
        self.client.force_login(self.user)

    def invalid_post(self, **changes):
        return self.client.post(reverse("activities:create"), post_data(**changes))

    def test_server_error_on_step_one_reopens_step_one(self):
        response = self.invalid_post(title="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["start_step"], 1)
        self.assertContains(response, "This field is required.")

    def test_server_error_on_step_two_reopens_step_two(self):
        response = self.invalid_post(date="not-a-date")
        self.assertEqual(response.context["start_step"], 2)
        self.assertIn("date", response.context["form"].errors)

    def test_server_error_on_step_three_reopens_step_three(self):
        response = self.invalid_post(min_participants=0)
        self.assertEqual(response.context["start_step"], 3)
        self.assertIn("min_participants", response.context["form"].errors)

    def test_server_error_on_step_four_reopens_step_four(self):
        response = self.invalid_post(visibility="")
        self.assertEqual(response.context["start_step"], 4)
        self.assertIn("visibility", response.context["form"].errors)

    def test_earliest_server_error_step_wins(self):
        response = self.invalid_post(title="", date="not-a-date", visibility="")
        self.assertEqual(response.context["start_step"], 1)

    def test_one_final_post_without_javascript_only_form_fields_is_validated_on_server(self):
        invalid = self.invalid_post(max_participants=1, min_participants=4)
        self.assertEqual(invalid.context["start_step"], 3)
        self.assertContains(invalid, "can&#x27;t be lower")

        valid = self.invalid_post()
        made = Activity.objects.get(title="Board games")
        self.assertRedirects(valid, reverse("activities:detail", args=[made.pk]))


class EditActivityStepTests(TestCase):
    def setUp(self):
        self.organizer = make_user("organizer")
        self.activity = make_activity(
            self.organizer,
            max_participants=4,
            end_time=(timezone.localtime() + timedelta(hours=3)).time().replace(microsecond=0),
            group_size="size_medium",
            budget="budget_medium",
            visibility=Activity.INVITE_ONLY,
        )
        self.activity.end_time = None
        self.activity.save(update_fields=["end_time"])
        self.client.force_login(self.organizer)

    def edit_url(self):
        return reverse("activities:edit", args=[self.activity.pk])

    def test_edit_prefills_every_available_field_and_all_steps(self):
        response = self.client.get(self.edit_url())
        html = response.content.decode()

        for number, name in enumerate(STEP_NAMES, start=1):
            self.assertContains(response, f'data-step="{number}"')
            self.assertNotContains(response, f'data-step="{number}" hidden')
        for name in CREATE_FIELDS:
            self.assertIn(f'name="{name}"', html, name)

        self.assertContains(response, f'value="{self.activity.title}"')
        self.assertContains(response, self.activity.description)
        self.assertContains(response, f'value="{self.activity.location}"')
        self.assertContains(response, f'value="{self.activity.date.isoformat()}"')
        self.assertContains(response, f'value="{self.activity.start_time.strftime("%H:%M:%S")}"')
        self.assertContains(response, f'value="{self.activity.min_participants}"')
        self.assertContains(response, f'value="{self.activity.max_participants}"')
        self.assertIn(f'<option value="{self.activity.category_id}" selected>', html)
        self.assertIn('<option value="size_medium" selected>', html)
        self.assertIn('<option value="budget_medium" selected>', html)
        self.assertRegex(html, r'value="invite_only"[^>]*checked')
        self.assertContains(response, "Save")
        self.assertNotContains(response, "Post activity")
        self.assertContains(response, 'data-is-edit="true"')

    def test_edit_invalid_server_error_reopens_earlier_step_without_losing_valid_fields(self):
        response = self.client.post(self.edit_url(), edit_data(self.activity, title="", description="Still here"))
        self.assertEqual(response.context["start_step"], 1)
        self.assertContains(response, "Still here")
        self.assertEqual(response.context["form"].data["description"], "Still here")

    def test_edit_keeps_existing_cover_when_no_new_file_is_chosen(self):
        original_cover = "activity_covers/existing-cover.jpg"
        self.activity.cover_image = original_cover
        self.activity.save(update_fields=["cover_image"])

        get_response = self.client.get(self.edit_url())
        self.assertContains(get_response, "Current image")
        self.assertContains(get_response, original_cover)
        self.assertContains(get_response, 'name="remove_cover"')
        self.assertContains(get_response, 'data-current-cover')
        self.assertContains(get_response, original_cover)
        self.assertContains(get_response, 'name="cover_image"')

        response = self.client.post(self.edit_url(), edit_data(self.activity))
        self.assertEqual(response.status_code, 302, response.context["form"].errors if response.context else None)
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.cover_image.name, original_cover)

    def test_remove_cover_clears_existing_cover_when_no_replacement_is_chosen(self):
        original_cover = "activity_covers/existing-cover.jpg"
        self.activity.cover_image = original_cover
        self.activity.save(update_fields=["cover_image"])

        payload = edit_data(self.activity)
        payload["remove_cover"] = "on"
        response = self.client.post(self.edit_url(), payload)

        self.assertEqual(response.status_code, 302, response.context["form"].errors if response.context else None)
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.cover_image.name, "")

    def test_replacement_is_kept_with_or_without_remove_cover(self):
        original_cover = "activity_covers/existing-cover.jpg"
        output = BytesIO()
        Image.new("RGB", (1, 1)).save(output, format="PNG")
        replacement_bytes = output.getvalue()

        for checked in (False, True):
            with self.subTest(remove_cover=checked):
                self.activity.cover_image = original_cover
                payload = edit_data(self.activity)
                if checked:
                    payload["remove_cover"] = "on"
                upload = SimpleUploadedFile("replacement.png", replacement_bytes, content_type="image/png")
                form = ActivityForm(payload, {"cover_image": upload}, instance=self.activity)

                self.assertTrue(form.is_valid(), form.errors)
                saved = form.save(commit=False)
                self.assertEqual(saved.cover_image.name, "replacement.png")

    def test_invalid_edit_with_remove_cover_leaves_existing_cover_unchanged(self):
        original_cover = "activity_covers/existing-cover.jpg"
        self.activity.cover_image = original_cover
        self.activity.save(update_fields=["cover_image"])

        payload = edit_data(self.activity, title="")
        payload["remove_cover"] = "on"
        response = self.client.post(self.edit_url(), payload)

        self.assertEqual(response.status_code, 200)
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.cover_image.name, original_cover)
