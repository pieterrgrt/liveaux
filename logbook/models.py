from datetime import datetime, time, timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Coalesce, TruncDate
from django.urls import reverse
from django.utils import formats, timezone

from events.models import Event

_https_url = URLValidator(schemes=["https"])
LINK_ERROR = "Only https:// links are allowed."
MAX_DATE_END_DAYS = 14


def date_end_error(start, end, today=None):
    """Why an end date doesn't fit the date, or None when it does.

    An end date needs a date, can't be before it or in the future, and at most 14 days after it.
    """
    if not end:
        return None
    if not start:
        return "An end date needs a date."
    if end < start:
        return "The end date can't be before the date."
    if end > (today or timezone.localdate()):
        return "You can log it once it has happened."
    if (end - start).days > MAX_DATE_END_DAYS:
        return "An evening can last at most 14 days."
    return None


def validate_link(value):
    """A log entry's own link is https only: other schemes can run script or lead somewhere else."""
    if not value:
        return
    try:
        _https_url(value)
    except ValidationError:
        raise ValidationError(LINK_ERROR, code="invalid_link")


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
    date_end = models.DateField(null=True, blank=True, help_text="The last day of a multi-day visit.")
    rating = models.PositiveSmallIntegerField(
        choices=RATING_CHOICES,
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="1 to 10.",
    )
    note = models.CharField(max_length=280, blank=True)
    companions = models.CharField(max_length=200, blank=True, default="")
    link = models.URLField(
        max_length=300,
        blank=True,
        default="",
        db_default="",
        validators=[validate_link],
        help_text="A ticket, a review or a recording. Only https:// links.",
    )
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
        error = date_end_error(self.date, self.date_end)
        if error:
            raise ValidationError(error)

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
    def link_label(self):
        """The domain shown as the link text, never the full address."""
        if not self.link:
            return ""
        host = (urlsplit(self.link).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host or "link"

    @property
    def day(self):
        """The local date of the show."""
        return timezone.localtime(self.event.starts_at).date() if self.event else self.date

    @property
    def date_range(self):
        """A multi-day visit as one date range, such as "12–14 Aug 2026"; empty for a single day."""
        start = self.day
        end = self.date_end
        if not start or not end or end <= start:
            return ""
        if start.year != end.year:
            return f"{formats.date_format(start, 'j M Y')} – {formats.date_format(end, 'j M Y')}"
        if start.month != end.month:
            return f"{formats.date_format(start, 'j M')} – {formats.date_format(end, 'j M Y')}"
        return f"{start.day}–{formats.date_format(end, 'j M Y')}"

    def get_edit_url(self):
        return reverse("logbook:edit", args=[self.pk])


def find_duplicate(user, title, venue_name, date, exclude_pk=None, entries=None):
    """The user's log entry on `date` with the same title and venue, ignoring case.

    With `venue_name` None the venue is not compared, as in an import.
    `entries` may be the user's entries already loaded (grouped by day) instead of a query per row.
    """
    if not title or not date:
        return None
    title_key = title.strip().casefold()
    venue_key = None if venue_name is None else venue_name.strip().casefold()
    if entries is None:
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(date, time.min), tz)
        end = timezone.make_aware(datetime.combine(date + timedelta(days=1), time.min), tz)
        entries = (
            LogEntry.objects.filter(user=user)
            .filter(
                Q(event__isnull=True, date=date)
                | Q(event__isnull=False, event__starts_at__gte=start, event__starts_at__lt=end)
            )
            .select_related("event__venue")
        )
    for entry in entries:
        if exclude_pk is not None and entry.pk == exclude_pk:
            continue
        if entry.day != date:
            continue
        if (entry.display_title or "").strip().casefold() != title_key:
            continue
        if venue_key is not None and (entry.display_venue or "").strip().casefold() != venue_key:
            continue
        return entry
    return None
