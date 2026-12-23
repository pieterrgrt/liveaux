from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.utils.html import format_html
from django.utils.text import Truncator

from . import moderation
from .forms import DecisionForm
from .models import Comment, Like, Report, Review


def _short(text, words=16):
    return Truncator(text).words(words)


class DecisionActionForm(ActionForm):
    """Shown next to the action menu: why something is hidden, sent to its writer (DSA art. 17)."""

    ground = forms.ChoiceField(choices=Report.Ground.choices, required=False, label="Why")
    provision = forms.CharField(required=False, label="Which law (if illegal)", widget=forms.TextInput(attrs={"size": 16}))
    note = forms.CharField(required=False, label="What you saw", widget=forms.TextInput(attrs={"size": 40}))
    reported_by_email = forms.BooleanField(required=False, label="Reported by email")


def _decision(request):
    """The ground and the facts from the action form, or None (with a message) when the facts are missing."""
    form = DecisionForm(request.POST)
    if form.is_valid():
        return form.cleaned_data
    messages.error(request, "Nothing is hidden yet. Fill in “What you saw” next to the action, and which law if it is illegal: the writer has to hear why.")
    return None


def _report_hidden(request, count, told):
    messages.success(request, f"{count} hidden. Only staff can see it now. Writers emailed: {told} of {count}.")


@admin.action(description="Hide from everyone but staff (the writer is emailed why)")
def hide_selected(modeladmin, request, queryset):
    decision = _decision(request)
    if decision is None:
        return
    contents = list(queryset.filter(is_hidden=False))
    told = sum(moderation.hide(content, request.user, **decision) for content in contents)
    _report_hidden(request, len(contents), told)


@admin.action(description="Show again")
def show_selected(modeladmin, request, queryset):
    count = queryset.update(is_hidden=False)
    messages.success(request, f"{count} visible again.")


class CommentInline(admin.TabularInline):
    model = Comment
    fk_name = "review"
    extra = 0
    fields = ["user", "body", "is_hidden", "created_at"]
    readonly_fields = ["user", "is_hidden", "created_at"]


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["__str__", "excerpt", "contains_spoilers", "is_hidden", "created_at"]
    list_filter = ["is_hidden", "contains_spoilers", ("item", admin.EmptyFieldListFilter)]
    search_fields = ["body", "user__email", "user__display_name", "item__title", "event__title"]
    autocomplete_fields = ["user", "item"]
    raw_id_fields = ["event"]
    # Hiding goes through the action, so that the writer hears why.
    readonly_fields = ["is_hidden", "created_at", "updated_at"]
    date_hierarchy = "created_at"
    actions = [hide_selected, show_selected]
    action_form = DecisionActionForm
    inlines = [CommentInline]

    @admin.display(description="Review")
    def excerpt(self, obj):
        return _short(obj.body)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ["user", "excerpt", "on", "is_hidden", "created_at"]
    list_filter = ["is_hidden"]
    search_fields = ["body", "user__email", "user__display_name"]
    autocomplete_fields = ["user", "item"]
    raw_id_fields = ["review", "event"]
    readonly_fields = ["is_hidden", "created_at"]
    date_hierarchy = "created_at"
    actions = [hide_selected, show_selected]
    action_form = DecisionActionForm

    @admin.display(description="Comment")
    def excerpt(self, obj):
        return _short(obj.body)

    @admin.display(description="On")
    def on(self, obj):
        return obj.target


@admin.register(Like)
class LikeAdmin(admin.ModelAdmin):
    list_display = ["user", "review", "created_at"]
    search_fields = ["user__email", "review__body"]
    raw_id_fields = ["user", "review"]


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ["created_at", "what", "content", "reason", "who", "good_faith", "status"]
    list_filter = ["status"]
    search_fields = ["reason", "review__body", "comment__body", "event__title", "reporter_email"]
    raw_id_fields = ["reporter", "review", "comment", "event", "resolved_by"]
    readonly_fields = ["status", "ground", "provision", "decision_note", "created_at", "resolved_at", "resolved_by", "link"]
    actions = ["hide_content", "dismiss", "erase_reporters"]
    action_form = DecisionActionForm

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("reporter", "review__user", "comment__user", "event__created_by")

    @admin.display(description="What")
    def what(self, obj):
        return moderation.kind_of(obj.target).capitalize()

    @admin.display(description="Reporter")
    def who(self, obj):
        if obj.reporter:
            return obj.reporter
        if obj.reporter_email:
            return f"{obj.reporter_name} <{obj.reporter_email}> (no account)"
        return "No account"

    @admin.display(description="Content")
    def content(self, obj):
        target = obj.target
        hidden = " (hidden)" if target.is_hidden else ""
        if obj.event_id:
            return f"{target}{hidden}"
        return f"{target.user.public_name}: {_short(target.body, 20)}{hidden}"

    @admin.display(description="On the site")
    def link(self, obj):
        return format_html('<a href="{}">{}</a>', obj.target.get_absolute_url(), "Open")

    @admin.action(description="Hide: take it down (writer and reporters are emailed)")
    def hide_content(self, request, queryset):
        decision = _decision(request)
        if decision is None:
            return
        # One decision per thing: every open report on it is settled with it.
        contents = {(type(r.target), r.target.pk): r.target for r in queryset}
        told = sum(moderation.hide(content, request.user, **decision) for content in contents.values())
        _report_hidden(request, len(contents), told)

    @admin.action(description="Dismiss: nothing wrong with it (reporters are emailed)")
    def dismiss(self, request, queryset):
        count = moderation.dismiss(queryset, request.user)
        messages.success(request, f"{count} report{'s' if count != 1 else ''} dismissed.")

    @admin.action(description="Erase the name and address of reporters without an account (settled reports)")
    def erase_reporters(self, request, queryset):
        """Normally this happens once they are emailed; this is for when that email could not be sent."""
        count = (
            queryset.filter(reporter=None).exclude(status=Report.Status.OPEN).exclude(reporter_email="")
            .update(reporter_name="", reporter_email="")
        )
        messages.success(request, f"{count} erased.")
