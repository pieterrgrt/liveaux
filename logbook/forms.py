from django import forms
from django.utils import timezone

from events.models import City, Venue

from .models import MAX_DATE_END_DAYS, LogEntry

SUGGESTIONS = 300  # most names per list; the browser filters them as you type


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
        fields = ["title", "category", "venue_name", "city_name", "date", "date_end", "rating", "note"]
        labels = {
            "title": "What or who",
            "category": "Kind",
            "venue_name": "Venue",
            "city_name": "City",
            "date_end": "End date (optional)",
            "rating": "Your rating",
            "note": "Note",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "date_end": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 3, "maxlength": 280}),
            "venue_name": forms.TextInput(attrs={"list": "venue-suggestions", "autocomplete": "off"}),
            "city_name": forms.TextInput(attrs={"list": "city-suggestions", "autocomplete": "off"}),
        }
        help_texts = {
            "title": "A band, a play, an exhibition, a film.",
            "date_end": "For a festival or a weekend.",
            "note": "A few words to remember it by. Max 280 characters.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].required = True
        self.fields["category"].required = False
        self.fields["category"].empty_label = "—"
        self.fields["date"].required = True
        self.fields["date_end"].required = False

    def suggestions(self):
        """Venue and city names to pick from: the ones in liveaux and the ones from your own free entries."""
        own = LogEntry.objects.filter(user_id=self.instance.user_id, event__isnull=True)
        venues = {*Venue.objects.values_list("name", flat=True), *own.exclude(venue_name="").values_list("venue_name", flat=True)}
        cities = {*City.objects.values_list("name", flat=True), *own.exclude(city_name="").values_list("city_name", flat=True)}
        return {
            "venues": sorted(venues, key=str.casefold)[:SUGGESTIONS],
            "cities": sorted(cities, key=str.casefold)[:SUGGESTIONS],
        }

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date and date > timezone.localdate():
            raise forms.ValidationError("You can log it once it has happened.")
        return date

    def clean_date_end(self):
        date = self.cleaned_data.get("date")
        date_end = self.cleaned_data["date_end"]
        if not date_end:
            return date_end
        if not date:
            raise forms.ValidationError("An end date needs a start date.")
        if date_end < date:
            raise forms.ValidationError("The end can't be before the start.")
        if date_end > timezone.localdate():
            raise forms.ValidationError("The end date can't be in the future.")
        if (date_end - date).days > MAX_DATE_END_DAYS:
            raise forms.ValidationError(f"The end can be at most {MAX_DATE_END_DAYS} days after the start.")
        return date_end


class LogImportForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 2 * 1024 * 1024:
            raise forms.ValidationError("That file is too big. 2 MB at most.")
        return file


class DeleteLogForm(forms.Form):
    WORD = "delete"

    # A phone would make it "Delete".
    confirm = forms.CharField(
        label='Type "delete" to confirm',
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "none", "spellcheck": "false"}),
    )

    def clean_confirm(self):
        if self.cleaned_data["confirm"] != self.WORD:
            raise forms.ValidationError('Type the word "delete" to empty your log.')
        return self.WORD
