from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Coalesce, TruncDate
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from events.models import Event

MAX_DATE_END_DAYS = 14


class LogEntry(models.Model):
    """A show someone went to. Private unless the user makes their log public.

    Either it points at an event in the agenda, or it is a free entry with its own title and date
    (an evening out that isn't in the agenda).
    """

    RATING_CHOICES = [(n, str(n)) for n in range(10, 0, -1)]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="log_entries")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="log_entries", null=True, blank=True)
    # A free entry, without an event.
    title = models.CharField(max_length=200, blank=True, help_text="What or who you saw.")
    category = models.ForeignKey(
        "events.Category",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="free_log_entries",
        help_text="Only for a free entry.",
    )
    venue_name = models.CharField("venue", max_length=200, blank=True)
    city_name = models.CharField("city", max_length=100, blank=True)
    date = models.DateField(null=True, blank=True)
    date_end = models.DateField(null=True, blank=True, help_text="Only for a visit that lasts several days.")
    rating = models.PositiveSmallIntegerField(
        choices=RATING_CHOICES,
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="1 to 10.",
    )
    note = models.CharField(max_length=280, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Newest first: the day of the event, or the date of a free entry.
        ordering = [Coalesce(TruncDate("event__starts_at"), "date").desc(), "-created_at"]
        verbose_name_plural = "log entries"
        constraints = [models.UniqueConstraint(fields=["user", "event"], name="unique_log_entry")]

    def __str__(self):
        return f"{self.user} at {self.event or self.title}"

    def clean(self):
        if self.event_id is None and not (self.title and self.date):
            raise ValidationError("A log entry needs an event, or a title and a date.")
        if self.date_end:
            if self.date is None:
                raise ValidationError({"date_end": "An end date needs a start date."})
            if self.date_end < self.date:
                raise ValidationError({"date_end": "The end can't be before the start."})
            if (self.date_end - self.date).days > MAX_DATE_END_DAYS:
                raise ValidationError({"date_end": f"An end date can be at most {MAX_DATE_END_DAYS} days after the date."})

    @property
    def is_free(self):
        return self.event_id is None

    @property
    def display_title(self):
        return self.event.title if self.event else self.title

    @property
    def display_category(self):
        return self.event.category if self.event else self.category

    @property
    def display_venue(self):
        return self.event.venue.name if self.event else self.venue_name

    @property
    def display_city(self):
        return str(self.event.venue.city) if self.event else self.city_name

    @property
    def day(self):
        """The local date of the show."""
        return timezone.localtime(self.event.starts_at).date() if self.event else self.date

    @property
    def display_dates(self):
        """The date range for a multi-day visit, like "12–14 Aug 2026", or None."""
        if not self.date_end or self.day is None or self.date_end <= self.day:
            return None
        start, end = self.day, self.date_end
        if (start.year, start.month) == (end.year, end.month):
            return f"{start.day}–{end.day} {date_format(end, 'M Y')}"
        if start.year == end.year:
            return f"{date_format(start, 'j M')} – {date_format(end, 'j M Y')}"
        return f"{date_format(start, 'j M Y')} – {date_format(end, 'j M Y')}"

    def get_edit_url(self):
        return reverse("logbook:edit", args=[self.pk])
