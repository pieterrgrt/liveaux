"""Import free log entries from a CSV file, in two steps: read the file into a plan, then save the plan.

Same columns as the log's own export: date, date_end, title, category, venue, city, rating, note.
Only date and title are required; unknown columns are ignored.
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import islice

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from events.models import Category

from .models import MAX_DATE_END_DAYS, LogEntry

MAX_ROWS = 5000
DELIMITERS = ",;\t"
DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%Y"]  # day first
UNRECOGNISED = "liveaux doesn't recognise this file. It needs at least the columns date and title."

NEW, DUPLICATE, INVALID = "new", "duplicate", "invalid"


class ImportFailed(Exception):
    pass


@dataclass
class ImportPlan:
    """What an import will do. The rows are plain dicts that fit in a session: dates are ISO strings."""

    rows: list = field(default_factory=list)
    truncated: bool = False  # the file has more than MAX_ROWS rows

    def count(self, status):
        return sum(row["status"] == status for row in self.rows)

    @property
    def new_count(self):
        return self.count(NEW)

    @property
    def duplicate_count(self):
        return self.count(DUPLICATE)

    @property
    def invalid_count(self):
        return self.count(INVALID)

    @property
    def problems(self):
        return [row for row in self.rows if row["status"] != NEW]


def _clean(value, max_length):
    # PostgreSQL refuses NUL characters in text.
    return value.replace("\x00", "").strip()[:max_length]


def _clean_field(name, value):
    return _clean(value, LogEntry._meta.get_field(name).max_length)


def _day(value):
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date()
        except ValueError:
            continue
    return None


def _rating(value):
    try:
        rating = int(value.strip())
    except ValueError:
        return None
    return rating if 1 <= rating <= 10 else None


def _delimiter(text):
    """The separator, guessed from the header line only: titles and notes are full of commas."""
    header = text.split("\n", 1)[0][:1000]
    try:
        return csv.Sniffer().sniff(header, delimiters=DELIMITERS).delimiter
    except csv.Error:
        return ","


def _logged(user):
    """(day, title) of everything in the log. Agenda entries count too, so your own export doesn't double them."""
    return {
        (entry.day, entry.display_title.casefold())
        for entry in LogEntry.objects.filter(user=user).select_related("event")
    }


def parse_csv(user, uploaded):
    """Read an uploaded CSV into an ImportPlan for `user`, without saving anything. Raises ImportFailed."""
    try:
        text = uploaded.read().decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text), delimiter=_delimiter(text))
        names = [name.strip().lower() for name in next(reader, [])]
        # Numbered as in a spreadsheet: the header is row 1. Empty lines aren't rows.
        numbered = ((n, row) for n, row in enumerate(reader, start=2) if any(cell.strip() for cell in row))
        rows = list(islice(numbered, MAX_ROWS + 1))
    except (UnicodeDecodeError, csv.Error):
        raise ImportFailed(UNRECOGNISED)
    if "date" not in names or "title" not in names:
        raise ImportFailed(UNRECOGNISED)
    index = {name: i for i, name in enumerate(names)}
    today = timezone.localdate()
    categories = {category.name.casefold(): category.name for category in Category.objects.all()}
    logged = _logged(user)
    in_file = set()
    plan = ImportPlan(truncated=len(rows) > MAX_ROWS)
    for number, row in rows[:MAX_ROWS]:

        def cell(name):
            i = index.get(name)
            return row[i] if i is not None and i < len(row) else ""

        written_date = _clean(cell("date"), 40)
        day = _day(written_date)
        written_date_end = _clean(cell("date_end"), 40)
        date_end = _day(written_date_end) if written_date_end else None
        title = _clean_field("title", cell("title"))
        key = (day, title.casefold())
        if day is None:
            status, reason = INVALID, "date not recognised" if written_date else "no date"
        elif day > today:
            status, reason = INVALID, "date is in the future"
        elif not title:
            status, reason = INVALID, "no title"
        elif written_date_end and date_end is None:
            status, reason = INVALID, "end date not recognised"
        elif date_end and date_end < day:
            status, reason = INVALID, "end date is before the date"
        elif date_end and date_end > today:
            status, reason = INVALID, "end date is in the future"
        elif date_end and (date_end - day).days > MAX_DATE_END_DAYS:
            status, reason = INVALID, f"end date is more than {MAX_DATE_END_DAYS} days after the date"
        elif key in logged:
            status, reason = DUPLICATE, "already in your log"
        elif key in in_file:
            status, reason = DUPLICATE, "same day and title as an earlier row"
        else:
            status, reason = NEW, ""
            in_file.add(key)
        plan.rows.append(
            {
                "number": number,
                "date": day.isoformat() if day else written_date,
                "date_end": date_end.isoformat() if date_end else "",
                "title": title,
                "category": categories.get(cell("category").strip().casefold(), ""),
                "venue": _clean_field("venue_name", cell("venue")),
                "city": _clean_field("city_name", cell("city")),
                "rating": _rating(cell("rating")),
                "note": _clean_field("note", cell("note")),
                "status": status,
                "reason": reason,
            }
        )
    return plan


def save_plan(user, plan):
    """Save the new rows of `plan` as free log entries for `user`. Returns (created, skipped)."""
    categories = {category.name: category for category in Category.objects.all()}
    entries = []
    with transaction.atomic():
        # One import at a time per user, so pressing the button twice doesn't add everything twice.
        get_user_model().objects.select_for_update().get(pk=user.pk)
        logged = _logged(user)  # the log may have changed since the plan was made
        for row in plan.rows:
            if row["status"] != NEW:
                continue
            day = date.fromisoformat(row["date"])
            if (day, row["title"].casefold()) in logged:
                continue
            entries.append(
                LogEntry(
                    user=user,
                    title=row["title"],
                    category=categories.get(row["category"]),
                    venue_name=row["venue"],
                    city_name=row["city"],
                    date=day,
                    date_end=date.fromisoformat(row["date_end"]) if row.get("date_end") else None,
                    rating=row["rating"],
                    note=row["note"],
                )
            )
        LogEntry.objects.bulk_create(entries, batch_size=500)
    return len(entries), len(plan.rows) - len(entries)
