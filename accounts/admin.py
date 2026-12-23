from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from . import suspension
from .models import User


class SuspensionActionForm(ActionForm):
    """Shown next to the action menu: why, sent to the account holder (DSA art. 17)."""

    reason = forms.CharField(required=False, label="Why (emailed)", widget=forms.TextInput(attrs={"size": 50}))
    urgent = forms.ChoiceField(
        required=False,
        label="Suspend without waiting, because",
        choices=[("", "—"), *[(key, text) for key, text in suspension.URGENT.items()]],
    )


def _others(request, queryset):
    """Staff accounts are not suspended here: take away their staff status first."""
    staff = queryset.filter(is_staff=True).count()
    if staff:
        messages.warning(request, f"{staff} staff account(s) skipped.")
    return queryset.filter(is_staff=False)


def _reason(request):
    reason = request.POST.get("reason", "").strip()
    if not reason:
        messages.error(request, "Nothing done. Fill in “Why” next to the action: they have to hear it.")
    return reason


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["email"]
    list_display = ["email", "display_name", "is_active", "suspension_notice_at", "is_staff", "date_joined"]
    search_fields = ["email", "display_name"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Profile", {"fields": ["display_name", "log_is_public", "library_is_public"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]}),
        ("Suspension", {"fields": ["suspension_notice_at", "suspension_reason"]}),
        ("Dates", {"fields": ["last_login", "date_joined", "terms_version", "terms_accepted_at"]}),
    ]
    # is_active changes through the actions only, so that nobody is suspended without hearing why.
    readonly_fields = ["is_active", "suspension_notice_at", "suspension_reason", "terms_version", "terms_accepted_at"]
    add_fieldsets = [
        (None, {"classes": ["wide"], "fields": ["email", "password1", "password2"]}),
    ]
    actions = ["warn", "suspend", "lift"]
    action_form = SuspensionActionForm

    @admin.action(description=f"Warn: suspension in {suspension.NOTICE_DAYS} days (emails why)", permissions=["change"])
    def warn(self, request, queryset):
        reason = _reason(request)
        if not reason:
            return
        for user in _others(request, queryset).filter(is_active=True):
            if suspension.warn(user, reason):
                messages.success(request, f"{user.email} is warned. Suspend after {suspension.NOTICE_DAYS} days at the earliest.")
            else:
                messages.error(request, f"{user.email}: the email didn't go out, so there is no warning yet.")

    @admin.action(description="Suspend (emails the decision)", permissions=["change"])
    def suspend(self, request, queryset):
        reason = _reason(request)
        if not reason:
            return
        urgent = request.POST.get("urgent", "")
        if urgent and urgent not in suspension.URGENT:
            urgent = ""
        for user in _others(request, queryset).filter(is_active=True):
            result = suspension.suspend(user, reason, urgent)
            if result == "done":
                messages.success(request, f"{user.email} is suspended and was emailed why.")
            elif result == "early":
                messages.error(request, f"{user.email}: warn them first and wait {suspension.NOTICE_DAYS} days, or pick an urgent reason.")
            elif urgent:
                messages.warning(request, f"{user.email} is suspended, but the email didn't go out: write to them.")
            else:
                messages.error(request, f"{user.email}: the email didn't go out, so they are not suspended.")

    @admin.action(description="Lift the warning or suspension (emails them)", permissions=["change"])
    def lift(self, request, queryset):
        for user in queryset:
            if user.is_active and not user.suspension_notice_at:
                continue
            told = suspension.lift(user)
            messages.success(request, f"{user.email}: lifted{'' if told else ', but the email did not go out'}.")
