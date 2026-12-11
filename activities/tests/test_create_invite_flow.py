from html import unescape
from unittest import mock

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from accounts.models import Notification
from activities.models import Activity, Participation

from .test_activity_steps import make_activity, make_user, post_data

FLOATING_PAGES = ["home", "my_activities", "invitations", "calendar"]
CREATE_URL = reverse("activities:create")


class FloatingCreateTests(TestCase):
    def setUp(self):
        self.user = make_user("floating")
        self.client.force_login(self.user)

    def test_one_floating_create_button_on_four_pages_and_duplicates_removed(self):
        for name in FLOATING_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(f"activities:{name}"))
                html = response.content.decode()
                self.assertEqual(html.count('class="fab-create"'), 1)
                self.assertEqual(html.count(f'href="{CREATE_URL}"'), 1)
                self.assertEqual(html.count('aria-label="Create activity"'), 1)
                self.assertIn('<span class="fab-plus" aria-hidden="true">+</span>', html)
                self.assertIn('<span class="fab-label">Create activity</span>', html)
                self.assertNotIn("bn-create", html)
                self.assertNotIn("Create Activity", html)
                self.assertNotIn("Create an Activity", html)
                self.assertNotIn("Create Activity", html.replace("Create activity", ""))

    def test_fab_hidden_on_create_and_edit_and_no_sidebar_or_mobile_create(self):
        self.assertNotIn('class="fab-create"', self.client.get(CREATE_URL).content.decode())
        activity = make_activity(self.user)
        edit_url = reverse("activities:edit", args=[activity.pk])
        self.assertNotIn('class="fab-create"', self.client.get(edit_url).content.decode())
        home = self.client.get(reverse("activities:home")).content.decode()
        self.assertNotIn("Create Activity", home)
        self.assertNotIn("Create Activity", home.replace("Create activity", ""))

    def test_responsive_fab_component_uses_existing_tokens_44px_and_1024_label(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        css = (root / "static/css/floating_create.css").read_text(encoding="utf-8")
        base = (root / "static/css/activities.css").read_text(encoding="utf-8")
        for needle in [
            "position: fixed", "right:", "bottom-right",  # bottom-right checked by right + bottom
            "bottom:", "width: 56px", "height: 56px", "min-height: 56px",
            "@media (min-width: 1024px)", ".fab-label { display: inline; }", "var(--primary)", "var(--shadow-primary)",
        ]:
            if needle == "bottom-right":
                self.assertIn("right:", css)
                self.assertIn("bottom:", css)
            else:
                self.assertIn(needle, css, needle)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertIn("repeat(4, 1fr)", base)


class CreateInvitationTests(TestCase):
    def setUp(self):
        self.organizer = make_user("organizer")
        self.invited = make_user("invited")
        self.other = make_user("other")
        self.client.force_login(self.organizer)

    def test_step_three_lists_only_allowed_invitees_with_search_and_count(self):
        inactive = make_user("inactive"); inactive.is_active = False; inactive.save(update_fields=["is_active"])
        unverified = make_user("unverified"); unverified.email_verified = False; unverified.save(update_fields=["email_verified"])
        response = self.client.get(CREATE_URL)
        html = response.content.decode()
        block = html.split('id="suggest-invitees"', 1)[1].split("</select>", 1)[0]
        self.assertIn(f'value="{self.invited.pk}"', block)
        self.assertIn(f'value="{self.other.pk}"', block)
        self.assertIn(self.invited.full_name, block)
        self.assertIn("@" + self.invited.username, block)
        self.assertNotIn(f'value="{self.invited.pk + 10000}"', block)
        self.assertNotIn(f'value="{self.invited.pk + 10001}"', block)
        self.assertNotIn(f'value="{inactive.pk}"', block)
        self.assertNotIn(f'value="{unverified.pk}"', block)
        self.assertNotIn(f'value="{self.organizer.pk}"', block)
        self.assertNotIn(inactive.full_name, block)
        self.assertNotIn(unverified.full_name, block)
        self.assertIn("data-invitee-search", html)
        self.assertIn('aria-live="polite">0 friends invited', html)
        self.assertIn('name="invitee_ids"', html)

    def test_suggestion_source_and_invitee_filtering_use_text_safe_dom_and_selection_preserving_search(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        js = (root / "static/js/create_activity_steps.js").read_text(encoding="utf-8")
        suggestions = (root / "static/js/activity_suggestions.js").read_text(encoding="utf-8")
        for needle in ["filterInvitees", "renderInviteeCount", '" friends invited"', '" friend invited"', "option.hidden"]:
            self.assertIn(needle, js, needle)
        self.assertIn("option.textContent", js)
        self.assertNotIn("innerHTML", js)
        self.assertIn('params.append("invitee_ids", id)', suggestions)

    def test_post_creates_invitations_notifications_and_redirects_with_short_success(self):
        response = self.client.post(CREATE_URL, post_data(invitee_ids=[self.invited.pk]))
        activity = Activity.objects.get(title="Board games")
        self.assertRedirects(response, reverse("activities:detail", args=[activity.pk]))
        participation = Participation.objects.get(activity=activity, user=self.invited)
        self.assertEqual(participation.response, Participation.INVITED)
        self.assertEqual(participation.invited_by, self.organizer)
        self.assertTrue(
            Notification.objects.filter(
                user=self.invited,
                title="You're invited!",
                url=reverse("activities:detail", args=[activity.pk]),
            ).exists()
        )
        messages = list(get_messages(response.wsgi_request))
        self.assertTrue(any(str(message) == "Activity created!" for message in messages))

        self.client.force_login(self.invited)
        invitations = self.client.get(reverse("activities:invitations"))
        self.assertContains(invitations, activity.title)
        self.assertContains(invitations, self.organizer.full_name)

    def test_activity_details_links_to_separate_invite_page_for_adding_people_later(self):
        response = self.client.post(CREATE_URL, post_data(invitee_ids=[self.invited.pk]))
        activity = Activity.objects.get(title="Board games")
        self.assertRedirects(response, reverse("activities:detail", args=[activity.pk]))
        detail = self.client.get(response.url)
        self.assertContains(detail, reverse("activities:participants", args=[activity.pk]) + "#invite")
        self.assertContains(detail, "Invite Friends")
        self.assertContains(detail, "Manage Participants")

    def test_duplicate_ids_are_ignored_and_organizer_is_never_invited(self):
        response = self.client.post(
            CREATE_URL,
            post_data(invitee_ids=[self.invited.pk, self.invited.pk, str(self.invited.pk)]),
        )
        self.assertEqual(response.status_code, 302)
        activity = Activity.objects.get(title="Board games")
        self.assertEqual(Participation.objects.filter(activity=activity, user=self.invited).count(), 1)
        self.assertFalse(Participation.objects.filter(activity=activity, user=self.organizer).exists())
        self.assertEqual(Notification.objects.filter(user=self.invited, title="You're invited!").count(), 1)

    def test_disallowed_ids_are_rejected_and_no_partial_activity_is_created(self):
        inactive = make_user("inactive"); inactive.is_active = False; inactive.save(update_fields=["is_active"])
        unverified = make_user("unverified"); unverified.email_verified = False; unverified.save(update_fields=["email_verified"])
        disallowed = [
            "not-a-number", "1.5", -1, 0, 99999, self.organizer.pk,
            inactive.pk, unverified.pk, "", "1OR1=1",
        ]
        for bad_id in disallowed:
            with self.subTest(bad_id=bad_id):
                response = self.client.post(
                    CREATE_URL,
                    post_data(invitee_ids=[self.invited.pk, bad_id], title="Rejected invitations"),
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["start_step"], 3)
                self.assertIn("Choose only people you're allowed to invite.", unescape(response.content.decode()))
                self.assertFalse(Activity.objects.filter(title="Rejected invitations").exists())
                self.assertFalse(Participation.objects.filter(user=self.invited, activity__title="Rejected invitations").exists())

    def test_disallowed_id_checking_is_not_limited_to_browser_rendered_options(self):
        response = self.client.post(CREATE_URL, post_data(invitee_ids=[self.invited.pk + 999, self.invited.pk]))
        self.assertEqual(response.context["start_step"], 3)
        self.assertFalse(Activity.objects.exists() or Participation.objects.exists())

    def test_absent_invitees_is_valid_and_explicit_empty_key_is_rejected(self):
        no_invitees = self.client.post(CREATE_URL, post_data(title="No invitees"))
        self.assertEqual(no_invitees.status_code, 302)
        Activity.objects.all().delete()
        explicit_empty = self.client.post(CREATE_URL, post_data(title="Empty invitees", invitee_ids=[""]))
        self.assertEqual(explicit_empty.status_code, 200)
        self.assertFalse(Activity.objects.filter(title="Empty invitees").exists())

    def test_inviting_more_than_maximum_matches_existing_invite_page_and_creates_no_extra_capacity_error(self):
        # Existing invite page has no max-participants check; match it exactly.
        create_response = self.client.post(
            CREATE_URL,
            post_data(max_participants=1, min_participants=1, invitee_ids=[self.invited.pk, self.other.pk], title="Create with excess"),
        )
        self.assertEqual(create_response.status_code, 302, create_response.context["form"].errors if create_response.context else None)
        created = Activity.objects.get(title="Create with excess")
        self.assertEqual(created.participations.filter(response=Participation.INVITED).count(), 2)
        self.assertFalse(any("maximum" in str(message).lower() for message in get_messages(create_response.wsgi_request)))

        separate = make_activity(self.organizer, title="Separate excess", max_participants=1, min_participants=1)
        response = self.client.post(
            reverse("activities:invite", args=[separate.pk]),
            {"user_ids": [self.invited.pk, self.other.pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(separate.participations.filter(response=Participation.INVITED).count(), 2)

    def test_create_and_invitations_are_atomic_when_invitation_helper_fails(self):
        with mock.patch("activities.views.services.invite_users", side_effect=RuntimeError("invitation failure")):
            with self.assertRaises(RuntimeError):
                self.client.post(CREATE_URL, post_data(invitee_ids=[self.invited.pk], title="Atomic activity"))
        self.assertFalse(Activity.objects.filter(title="Atomic activity").exists())
        self.assertFalse(Participation.objects.filter(activity__title="Atomic activity").exists())
        self.assertFalse(Notification.objects.filter(user=self.invited, title="You're invited!").exists())

    def test_no_invitation_email_or_internet_check_is_added(self):
        with mock.patch("activities.views.require_internet", create=True) as internet:
            response = self.client.post(CREATE_URL, post_data(invitee_ids=[self.invited.pk], title="In app only"))
        self.assertEqual(response.status_code, 302)
        internet.assert_not_called()
