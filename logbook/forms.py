from django import forms
from django.utils import timezone

from .models import LogEntry


class LogEntryForm(forms.ModelForm):
    class Meta:
        model = LogEntry
        fields = ["rating", "note"]
        labels = {"rating": "Your rating", "note": "Note"}
        widgets = {"note": forms.Textarea(attrs={"rows": 3, "maxlength": 280})}
        help_texts = {"note": "A few words to remember it by. Max 280 characters."}


class FreeLogEntryForm(forms.ModelForm):
    """An evening out that isn't in the agenda: you fill in what, where and when yourself."""

    class Meta:
        model = LogEntry
        fields = ["title", "venue_name", "city_name", "date", "rating", "note"]
        labels = {"title": "What or who", "venue_name": "Venue", "city_name": "City", "rating": "Your rating", "note": "Note"}
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 3, "maxlength": 280}),
        }
        help_texts = {
            "title": "A band, a play, an exhibition, a film.",
            "note": "A few words to remember it by. Max 280 characters.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].required = True
        self.fields["date"].required = True

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date and date > timezone.localdate():
            raise forms.ValidationError("You can log it once it has happened.")
        return date
