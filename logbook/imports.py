"""Import free log entries from a CSV file.

Same columns as the log's own export: date, title, category, venue, city, rating, note.
Only date and title are required; category and unknown columns are ignored.
"""

import csv
import io
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from .models import LogEntry

MAX_ROWS = 5000


class ImportFailed(Exception):
    pass


def _clean(value, max_length):
    return (value or "").strip()[:max_length]


def _day(value):
    value = (value or "").strip()
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _rating(value):
    try:
        rating = int((value or "").strip())
    except ValueError:
        return None
    return rating if 1 <= rating <= 10 else None


def import_csv(user, uploaded):
    """Import uploaded CSV as free log entries for `user`. Returns (created, skipped) or raises ImportFailed."""
    try:
        text = uploaded.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFailed("liveaux doesn't recognise this file. It needs at least the columns date and title.")
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        raise ImportFailed("liveaux doesn't recognise this file. It needs at least the columns date and title.")
    header = rows[0] if rows else None
    names = [(name or "").strip().lower() for name in header or []]
    if "date" not in names or "title" not in names:
        raise ImportFailed("liveaux doesn't recognise this file. It needs at least the columns date and title.")
    index = {name: i for i, name in enumerate(names)}
    today = timezone.localdate()
    # Agenda entries count too, so re-importing your own export doesn't double them.
    existing = {
        (entry.day, entry.display_title.casefold())
        for entry in LogEntry.objects.filter(user=user).select_related("event")
    }
    created = skipped = 0
    with transaction.atomic():
        for number, row in enumerate(rows[1:]):
            if number >= MAX_ROWS:
                break

            def cell(name):
                i = index.get(name)
                return row[i] if i is not None and i < len(row) else ""

            day = _day(cell("date"))
            title = _clean(cell("title"), LogEntry._meta.get_field("title").max_length)
            if day is None or day > today or not title or (day, title.casefold()) in existing:
                skipped += 1
                continue
            LogEntry.objects.create(
                user=user,
                title=title,
                venue_name=_clean(cell("venue"), LogEntry._meta.get_field("venue_name").max_length),
                city_name=_clean(cell("city"), LogEntry._meta.get_field("city_name").max_length),
                date=day,
                rating=_rating(cell("rating")),
                note=_clean(cell("note"), LogEntry._meta.get_field("note").max_length),
            )
            existing.add((day, title.casefold()))
            created += 1
    return created, skipped
