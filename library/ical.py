"""A calendar feed (iCalendar, RFC 5545) of new episodes, releases and saved events."""

from datetime import timedelta
from datetime import timezone as dt_timezone

from django.utils import timezone


def _escape(text):
    return str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line):
    """Lines longer than 75 octets continue on the next line, starting with a space."""
    encoded = line.encode()
    if len(encoded) <= 75:
        return line
    parts, current = [], b""
    for char in line:
        b = char.encode()
        if len(current) + len(b) > 74:
            parts.append(current.decode())
            current = b""
        current += b
    parts.append(current.decode())
    return "\r\n ".join(parts)


def _utc(dt):
    return dt.astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _vevent(uid, title, description, url, now, event=None, day=None, location=None):
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}"]
    if event is not None and not event.is_multi_day:
        end = event.ends_at or event.starts_at + timedelta(hours=2)
        lines += [f"DTSTART:{_utc(event.starts_at)}", f"DTEND:{_utc(end)}"]
    elif event is not None:
        start = timezone.localdate(event.starts_at)
        end = timezone.localdate(event.ends_at) + timedelta(days=1)
        lines += [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"]
    else:
        lines += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
    lines += [
        f"SUMMARY:{_escape(title)}",
        f"DESCRIPTION:{_escape(description)}",
        f"URL:{url}",
    ]
    if location:
        lines.append(f"LOCATION:{_escape(location)}")
    lines.append("END:VEVENT")
    return lines


def _calendar(lines):
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def render(days, host):
    now = _utc(timezone.now())
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//liveaux//library//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:liveaux",
    ]
    for day, rows in days:
        for row in rows:
            lines += _vevent(
                uid=f"{row['uid']}@{host}",
                title=row["title"],
                description=row["label"] + " · " + row["detail"],
                url=f"https://{host}{row['url']}",
                now=now,
                event=row.get("event"),
                day=day,
            )
    lines.append("END:VCALENDAR")
    return _calendar(lines)


def _event_lines(event, host, now):
    venue = event.venue
    location = ", ".join(part for part in (venue.name, venue.address, venue.city.name) if part)
    return _vevent(
        uid=f"event-{event.pk}@{host}",
        title=event.title,
        description=event.description[:500],
        url=f"https://{host}{event.get_absolute_url()}",
        now=now,
        event=event,
        location=location,
    )


def render_event(event, host):
    """A calendar file for one event, to download from its page."""
    now = _utc(timezone.now())
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//liveaux//events//EN",
        "CALSCALE:GREGORIAN",
    ]
    lines += _event_lines(event, host, now)
    lines.append("END:VCALENDAR")
    return _calendar(lines)


def render_events(events, host):
    """A calendar feed of events, each with the same UID as its own calendar file."""
    now = _utc(timezone.now())
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//liveaux//events//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:liveaux saved",
    ]
    for event in events:
        lines += _event_lines(event, host, now)
    lines.append("END:VCALENDAR")
    return _calendar(lines)
