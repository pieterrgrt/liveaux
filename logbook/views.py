import calendar
from collections import Counter
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.views.decorators.http import require_POST

from events.models import Event
from library.models import Play

from . import exports, imports
from .forms import FreeLogEntryForm, LogEntryForm, LogImportForm
from .models import LogEntry

IMPORT_PROBLEMS = 20  # skipped rows shown before an import


def _entries(user, is_own=True):
    """The user's log entries, newest first, each with `year`: the local year of the show.

    Others don't see entries for events that a moderator hid.
    """
    entries = user.log_entries if is_own else user.log_entries.exclude(event__is_hidden=True)
    entries = list(
        entries.select_related("event__venue__city", "event__category", "category").prefetch_related("event__artists")
    )
    for entry in entries:
        entry.year = entry.day.year
    return entries


def _sort_key(entry):
    return (entry.day, entry.event.starts_at if entry.event else entry.created_at)


def _years(entries):
    """Years with at least one logged event, newest first."""
    return sorted({e.year for e in entries}, reverse=True)


@require_POST
@login_required
def attended(request, pk):
    event = get_object_or_404(Event.objects.visible_to(request.user), pk=pk)
    if not event.has_started:
        messages.error(request, "You can add an event to your log once it has started.")
        return redirect(event)
    entry, created = LogEntry.objects.get_or_create(user=request.user, event=event)
    if created:
        messages.success(request, f"{event.title} is in your log. Add a rating or a note if you like.")
    return redirect(entry.get_edit_url())


def _valid_past_date(value):
    """Parse a YYYY-MM-DD date from a query string, ignoring malformed or future dates."""
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if len(value) != 10 or parsed > timezone.localdate():
        return None
    return parsed


@login_required
def add(request):
    """Log an evening out that isn't in the agenda."""
    initial = {}
    if request.method == "GET":
        initial["venue_name"] = request.GET.get("venue", "")[:200]
        initial["city_name"] = request.GET.get("city", "")[:100]
        parsed_date = _valid_past_date(request.GET.get("date", ""))
        if parsed_date:
            initial["date"] = parsed_date
    form = FreeLogEntryForm(request.POST or None, instance=LogEntry(user=request.user), initial=initial)
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        messages.success(request, f"{entry.title} is in your log.")
        if request.POST.get("another"):
            params = {"date": entry.date.isoformat(), "venue": entry.venue_name, "city": entry.city_name}
            query = urlencode({key: value for key, value in params.items() if value})
            return redirect(f"{reverse('logbook:add')}?{query}")
        return redirect("logbook:mine")
    return render(request, "logbook/entry_form.html", {"form": form, "entry": None})


@login_required
def import_view(request):
    """Two steps: a file shows what will happen, "confirm" saves it. In between the plan is in the session."""
    waiting = request.session.pop("log_import", None)  # any other visit drops a plan that wasn't confirmed
    if request.method == "POST" and "confirm" in request.POST:
        # The id keeps a page in another tab from importing a file it didn't show.
        if not waiting or waiting["id"] != request.POST["confirm"]:
            messages.error(request, "There is no import to confirm. Choose the file again.")
            return redirect("logbook:import")
        created, skipped = imports.save_plan(request.user, imports.ImportPlan(rows=waiting["rows"]))
        messages.success(request, f"Import done: {created} added, {skipped} skipped.")
        return redirect("logbook:mine")

    form = LogImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            plan = imports.parse_csv(request.user, form.cleaned_data["file"])
        except imports.ImportFailed as error:
            form.add_error("file", str(error))
        else:
            plan_id = ""
            if plan.new_count:
                plan_id = get_random_string(16)
                request.session["log_import"] = {"id": plan_id, "rows": plan.rows}
            context = {
                "plan": plan,
                "plan_id": plan_id,
                "problems": plan.problems[:IMPORT_PROBLEMS],
                "max_rows": imports.MAX_ROWS,
            }
            return render(request, "logbook/import_preview.html", context)
    return render(request, "logbook/import.html", {"form": form})


@login_required
def edit(request, pk):
    entry = get_object_or_404(LogEntry.objects.select_related("event__venue"), pk=pk, user=request.user)
    form_class = FreeLogEntryForm if entry.is_free else LogEntryForm
    form = form_class(request.POST or None, instance=entry)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("logbook:mine")
    return render(request, "logbook/entry_form.html", {"form": form, "entry": entry})


@require_POST
@login_required
def delete(request, pk):
    entry = get_object_or_404(LogEntry, pk=pk, user=request.user)
    entry.delete()
    messages.success(request, f"{entry.display_title} is removed from your log.")
    return redirect("logbook:mine")


def _log_page(request, owner, is_own):
    entries = _entries(owner, is_own)
    years = _years(entries)
    q = request.GET.get("q", "").strip()[:100] if is_own else ""
    if q:
        needle = q.casefold()
        entries = [
            e
            for e in entries
            if any(
                needle in (value or "").casefold()
                for value in (e.display_title, e.display_venue, e.display_city, e.note)
            )
        ]
    return render(
        request,
        "logbook/log.html",
        {"owner": owner, "entries": entries, "years": years, "is_own": is_own, "q": q},
    )


@login_required
def mine(request):
    return _log_page(request, request.user, is_own=True)


@login_required
def export_csv(request):
    response = HttpResponse(exports.export_csv(request.user), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="liveaux-log.csv"'
    return response


def _public_owner(pk):
    owner = get_object_or_404(get_user_model(), pk=pk, is_active=True)
    if not owner.log_is_public:
        raise Http404
    return owner


def public(request, pk):
    owner = _public_owner(pk)
    if owner == request.user:
        return redirect("logbook:mine")
    return _log_page(request, owner, is_own=False)


def year_stats(entries):
    """Numbers for a year overview. `entries` are LogEntry objects from one year."""
    # Venues and cities count by name, so a free entry at a venue in the agenda counts with it.
    venues = Counter(e.display_venue for e in entries if e.display_venue)
    venue_links = {e.event.venue.name: e.event.venue.get_absolute_url() for e in entries if e.event}
    categories = Counter(e.display_category for e in entries if e.display_category)
    cities = Counter()
    city_names = {}
    for e in entries:
        if e.display_city:
            key = e.display_city.casefold()
            city_names.setdefault(key, e.display_city)
            cities[key] += 1
    artists = Counter(artist for e in entries if e.event for artist in e.event.artists.all())
    ratings = [e.rating for e in entries if e.rating]
    months = Counter(e.day.month for e in entries)
    busiest = max(months.values(), default=0)
    return {
        "count": len(entries),
        "venue_count": len(venues),
        "city_count": len(cities),
        "top_venues": [(name, venue_links.get(name), count) for name, count in venues.most_common(5)],
        "top_cities": [(city_names[key], count) for key, count in cities.most_common(5)],
        "categories": categories.most_common(),
        "top_artists": artists.most_common(5),
        "average_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "best": sorted((e for e in entries if e.rating), key=lambda e: (-e.rating, _sort_key(e)))[:5],
        "months": [
            {
                "number": m,
                "name": calendar.month_abbr[m],
                "count": months[m],
                "percent": round(100 * months[m] / busiest) if busiest else 0,
            }
            for m in range(1, 13)
        ],
        "first": min(entries, key=_sort_key, default=None),
        "latest": max(entries, key=_sort_key, default=None),
    }


def _year_page(request, owner, year, is_own):
    all_entries = _entries(owner, is_own)
    entries = [e for e in all_entries if e.year == year]
    if not entries and not is_own:
        raise Http404
    home_count = Play.objects.filter(user=owner, played_at__year=year).count() if is_own else None
    return render(
        request,
        "logbook/year.html",
        {
            "owner": owner,
            "year": year,
            "years": _years(all_entries),
            "entries": sorted(entries, key=_sort_key),
            "stats": year_stats(entries),
            "is_own": is_own,
            "home_count": home_count,
        },
    )


@login_required
def my_year(request, year):
    return _year_page(request, request.user, year, is_own=True)


def public_year(request, pk, year):
    owner = _public_owner(pk)
    return _year_page(request, owner, year, is_own=owner == request.user)
