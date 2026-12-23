import re

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.core.mail import send_mail
from django.urls import reverse

from social import moderation
from social.admin import DecisionActionForm, hide_selected, show_selected

from .models import (
    Artist,
    ArtistMember,
    Category,
    City,
    Event,
    EventSubmission,
    Promoter,
    PromoterMember,
    Venue,
    VenueMember,
)


class VenueMemberInline(admin.TabularInline):
    model = VenueMember
    extra = 1
    autocomplete_fields = ["user"]


class PromoterMemberInline(admin.TabularInline):
    model = PromoterMember
    extra = 1
    autocomplete_fields = ["user"]


class ArtistMemberInline(admin.TabularInline):
    model = ArtistMember
    extra = 1
    autocomplete_fields = ["user"]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "position"]
    list_editable = ["position"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    prepopulated_fields = {"slug": ["name"]}
    search_fields = ["name"]


@admin.register(Venue)
class VenueAdmin(admin.ModelAdmin):
    list_display = ["name", "district", "city"]
    list_filter = ["city"]
    search_fields = ["name", "district"]
    inlines = [VenueMemberInline]
    exclude = ["followers"]


@admin.register(Promoter)
class PromoterAdmin(admin.ModelAdmin):
    list_display = ["name"]
    search_fields = ["name"]
    inlines = [PromoterMemberInline]
    exclude = ["followers"]


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    list_display = ["name", "hometown"]
    search_fields = ["name"]
    inlines = [ArtistMemberInline]
    exclude = ["followers"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "venue", "starts_at", "ends_at", "price", "is_hidden"]
    list_filter = ["is_hidden", "category", "venue__city", "venue"]
    search_fields = ["title", "venue__name"]
    date_hierarchy = "starts_at"
    autocomplete_fields = ["venue", "promoter", "artists"]
    exclude = ["saved_by"]
    readonly_fields = ["created_by", "is_hidden"]
    actions = [hide_selected, show_selected]
    action_form = DecisionActionForm

    # Someone else's event, or one people wrote about, is hidden so they hear why (DSA art. 17), not deleted.
    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.holds_others_words(request.user):
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)  # the bulk action doesn't ask per event
        return actions


def _notify(submission, subject, body):
    send_mail(subject, body, None, [submission.submitted_by.email], fail_silently=True)


class RejectionActionForm(ActionForm):
    """Shown next to the action menu: why an event isn't published, sent to who sent it in (DSA art. 17)."""

    ground = forms.ChoiceField(
        choices=[("", "Why, when rejecting"), *EventSubmission.Ground.choices], required=False, label="Why"
    )


@admin.register(EventSubmission)
class EventSubmissionAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "venue_name", "starts_at", "submitted_by", "status", "created_at"]
    list_filter = ["status", "category"]
    search_fields = ["title", "venue__name", "new_venue_name", "submitted_by__email"]
    autocomplete_fields = ["venue"]
    readonly_fields = ["submitted_by", "status", "rejection_ground", "event", "created_at", "reviewed_at"]
    actions = ["approve", "reject"]
    action_form = RejectionActionForm
    fieldsets = [
        ("Review", {"fields": ["status", "review_note", "rejection_ground", "event", "submitted_by", "created_at", "reviewed_at"]}),
        ("Venue", {"fields": ["venue", "new_venue_name", "new_venue_address", "new_venue_district", "new_venue_city"]}),
        (
            "Event",
            {"fields": ["title", "category", "starts_at", "ends_at", "price", "ticket_url", "description", "relation"]},
        ),
    ]

    @admin.action(description="Approve and publish selected submissions")
    def approve(self, request, queryset):
        approved = 0
        for submission in queryset.filter(status=EventSubmission.PENDING).select_related("submitted_by"):
            if submission.venue is None and submission.new_venue_city is None:
                self.message_user(request, f"{submission}: pick a venue or a city first.", messages.ERROR)
                continue
            event = submission.approve()
            url = request.build_absolute_uri(reverse("events:event_detail", args=[event.pk]))
            _notify(submission, f"{event.title} is on liveaux", f"Your event is published: {url}")
            approved += 1
        self.message_user(request, f"{approved} submission(s) approved and published.")

    @admin.action(description="Reject selected submissions (pick why; the submitter is emailed)")
    def reject(self, request, queryset):
        ground = request.POST.get("ground")
        if ground not in EventSubmission.Ground.values:
            self.message_user(request, "Nothing is rejected yet. Pick why, next to the action.", messages.ERROR)
            return
        rejected = told = 0
        for submission in queryset.filter(status=EventSubmission.PENDING).select_related("submitted_by"):
            if not submission.review_note.strip():
                self.message_user(
                    request, f"{submission}: write a review note first. The submitter has to hear why.", messages.ERROR
                )
                continue
            if ground == EventSubmission.Ground.ILLEGAL and not re.search(r"§|\bart(icle\b|\.)?\s*\d", submission.review_note, re.I):
                self.message_user(
                    request, f"{submission}: name the law it breaks in the review note, e.g. § 185 StGB.", messages.ERROR
                )
                continue
            submission.reject(ground=ground)
            told += moderation.explain_rejection(submission)
            rejected += 1
        self.message_user(request, f"{rejected} submission(s) rejected. Submitters emailed: {told} of {rejected}.")
