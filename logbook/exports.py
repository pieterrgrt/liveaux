"""Take a logbook out as a CSV file."""

import csv
import io

EXPORT_COLUMNS = ["date", "title", "category", "venue", "city", "rating", "note", "link"]


def export_csv(user, year=None):
    """The whole log, or only the shows of one (local) year."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=EXPORT_COLUMNS)
    writer.writeheader()
    entries = user.log_entries.select_related("event__venue__city", "event__category", "category")
    for entry in sorted(entries, key=lambda e: e.day):
        if year and entry.day.year != year:
            continue
        writer.writerow(
            {
                "date": entry.day.isoformat(),
                "title": entry.display_title,
                "category": entry.display_category.name if entry.display_category else "",
                "venue": entry.display_venue,
                "city": entry.display_city,
                "rating": entry.rating or "",
                "note": entry.note,
                "link": entry.link,
            }
        )
    return out.getvalue()
