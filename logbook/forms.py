from django import forms
from django.utils import timezone

from events.models import Category, City, Venue

from .models import LogEntry, date_end_error, validate_link

SUGGESTIONS = 300  # most names per list; the browser filters them as you type

LINK_HELP = "A ticket, a review or a recording. Only https:// links."


class LinkField(forms.URLField):
    """Like URLField (which adds https:// to a bare address), with only our own https check."""

    default_validators = [validate_link]


def suggestions_for(user_id):
    """Venue and city names to pick from: the ones in liveaux and the ones from your own free entries."""
    own = LogEntry.objects.filter(user_id=user_id, event__isnull=True)
    venues = {*Venue.objects.values_list("name", flat=True), *own.exclude(venue_name="").values_list("venue_name", flat=True)}
    cities = {*City.objects.values_list("name", flat=True), *own.exclude(city_name="").values_list("city_name", flat=True)}
    return {
        "venues": sorted(venues, key=str.casefold)[:SUGGESTIONS],
        "cities": sorted(cities, key=str.casefold)[:SUGGESTIONS],
    }


class LogEntryForm(forms.ModelForm):
    class Meta:
        model = LogEntry
        fields = ["rating", "note", "companions", "link"]
        labels = {"rating": "Your rating", "note": "Note", "companions": "With", "link": "Link"}
        widgets = {"note": forms.Textarea(attrs={"rows": 3, "maxlength": 280})}
        help_texts = {"note": "A few words to remember it by. Max 280 characters.", "link": LINK_HELP}
        field_classes = {"link": LinkField}


class FreeLogEntryForm(forms.ModelForm):
    """An evening out that isn't in the agenda: you fill in what, where and when yourself."""

    class Meta:
        model = LogEntry
        fields = ["title", "category", "venue_name", "city_name", "date", "date_end", "rating", "note", "companions", "link"]
        labels = {
            "title": "What or who",
            "category": "Kind",
            "venue_name": "Venue",
            "city_name": "City",
            "date_end": "End date",
            "rating": "Your rating",
            "note": "Note",
            "companions": "With",
            "link": "Link",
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
            "note": "A few words to remember it by. Max 280 characters.",
            "link": LINK_HELP,
        }
        field_classes = {"link": LinkField}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].required = True
        self.fields["category"].required = False
        self.fields["category"].empty_label = "—"
        self.fields["date"].required = True

    def suggestions(self):
        """Venue and city names to pick from: the ones in liveaux and the ones from your own free entries."""
        return suggestions_for(self.instance.user_id)

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date and date > timezone.localdate():
            raise forms.ValidationError("You can log it once it has happened.")
        return date

    def clean_date_end(self):
        end = self.cleaned_data.get("date_end")
        error = date_end_error(self.cleaned_data.get("date"), end)
        if error:
            raise forms.ValidationError(error)
        return end


class LogImportForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 2 * 1024 * 1024:
            raise forms.ValidationError("That file is too big. 2 MB at most.")
        return file


class BulkLogForm(forms.Form):
    """Change or remove several of your own log entries at once."""

    ACTIONS = [("category", "Set kind"), ("place", "Set venue and city"), ("delete", "Delete")]

    action = forms.ChoiceField(choices=ACTIONS)
    category = forms.ModelChoiceField(queryset=Category.objects.order_by("name"), required=False)
    venue_name = forms.CharField(
        max_length=200, required=False, widget=forms.TextInput(attrs={"list": "venue-suggestions", "autocomplete": "off"})
    )
    city_name = forms.CharField(
        max_length=100, required=False, widget=forms.TextInput(attrs={"list": "city-suggestions", "autocomplete": "off"})
    )

    def clean(self):
        data = super().clean()
        action = data.get("action")
        if action == "category" and not data.get("category"):
            self.add_error("category", "Choose a kind.")
        if action == "place" and not (data.get("venue_name") or data.get("city_name")):
            self.add_error("venue_name", "Fill in a venue or a city.")
        return data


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
