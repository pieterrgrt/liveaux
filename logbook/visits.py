"""What a user already logged at a venue or of an artist."""

from django.db.models import Q


def visits_for(user, kind, obj):
    """The user's own log entries at a venue or of an artist, newest first.

    A venue counts by the event's venue and by a free entry whose venue name matches without case.
    """
    entries = user.log_entries.select_related(
        "event__venue__city", "event__category", "category"
    ).prefetch_related("event__artists")
    if kind == "venue":
        name = obj.name.casefold()
        entries = entries.filter(Q(event__venue=obj) | Q(event__isnull=True))
        return [entry for entry in entries if entry.display_venue and entry.display_venue.casefold() == name]
    if kind == "artist":
        return list(entries.filter(event__artists=obj))
    return []
