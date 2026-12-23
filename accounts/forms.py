from allauth.account.forms import ResetPasswordForm as AllauthResetPasswordForm
from allauth.account.forms import SignupForm as AllauthSignupForm
from django import forms
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import User


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["display_name", "log_is_public", "library_is_public"]
        labels = {"display_name": "Name"}
        help_texts = {"display_name": "Shown to people you manage pages with, and on your log, library and lists if you make them public."}


class DeleteAccountForm(forms.Form):
    password = forms.CharField(widget=forms.PasswordInput, help_text="To make sure it's really you.")
    confirm = forms.BooleanField(label="I understand this deletes my account and my log for good.")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("That's not your password.")
        return password


class SignupForm(AllauthSignupForm):
    """Terms only count when people were pointed to them and agreed when signing up (§ 305 BGB)."""

    terms = forms.BooleanField(error_messages={"required": "You need to agree to the terms of use to have an account."})
    field_order = ["email", "password1", "password2", "terms"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["terms"].label = format_html(
            '<span>I\'m 16 or older and I agree to the <a href="{}" target="_blank">terms of use</a>.</span>', reverse("terms")
        )

    def save(self, request):
        user = super().save(request)
        if user:  # None when the address already has an account; allauth then emails its owner
            user.terms_version = settings.TERMS_VERSION
            user.terms_accepted_at = timezone.now()
            user.save(update_fields=["terms_version", "terms_accepted_at"])
        return user


class ResetPasswordForm(AllauthResetPasswordForm):
    """Without a mail server a reset link can't arrive, so say so instead of pretending it was sent."""

    def clean_email(self):
        if not settings.EMAIL_CAN_SEND:
            raise forms.ValidationError(
                "liveaux can't send email yet, so a reset link wouldn't arrive. "
                f"Write to {settings.CONTACT_EMAIL} and we'll help you back in."
            )
        return super().clean_email()
