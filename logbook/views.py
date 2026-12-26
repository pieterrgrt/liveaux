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

from . import exports, imports, shareimage
from .forms import DeleteLogForm, FreeLogEntryForm, LogEntryForm, LogImportForm
from .models import MAX_DATE_END_DAYS, LogEntry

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
            parsed_end = _valid_past_date(request.GET.get("date_end", ""))
            if (
                parsed_end
                and parsed_end >= parsed_date
                and (parsed_end - parsed_date).days <= MAX_DATE_END_DAYS
            ):
                initial["date_end"] = parsed_end
    form = FreeLogEntryForm(request.POST or None, instance=LogEntry(user=request.user), initial=initial)
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        messages.success(request, f"{entry.title} is in your log.")
        if request.POST.get("another"):
            params = {
                "date": entry.date.isoformat(),
                "date_end": entry.date_end.isoformat() if entry.date_end else "",
                "venue": entry.venue_name,
                "city": entry.city_name,
            }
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


@login_required
def delete(request, pk):
    entry = get_object_or_404(LogEntry.objects.select_related("event__venue__city"), pk=pk, user=request.user)
    if request.method != "POST":
        return render(request, "logbook/entry_delete.html", {"entry": entry})
    entry.delete()
    messages.success(request, f"{entry.display_title} is removed from your log.")
    return redirect("logbook:mine")


@login_required
def delete_all(request):
    """Empty the log. Check-ins, lists, reviews and the account stay."""
    form = DeleteLogForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        request.user.log_entries.all().delete()
        messages.success(request, "Your log is empty.")
        return redirect("logbook:mine")
    return render(request, "logbook/delete_all.html", {"form": form, "count": request.user.log_entries.count()})


PAGE_SIZE = 100


def _int_param(request, name, low, high):
    """An integer query parameter within [low, high], or None when missing or invalid."""
    try:
        value = int(request.GET.get(name, ""))
    except ValueError:
        return None
    return value if low <= value <= high else None


def _page_url(params, **changes):
    merged = {**params, **changes}
    query = urlencode({k: v for k, v in merged.items() if v not in (None, "")})
    return f"?{query}" if query else "?"


def _log_page(request, owner, is_own):
    all_entries = _entries(owner, is_own)
    entries = all_entries
    years = _years(entries)
    q = request.GET.get("q", "").strip()[:100] if is_own else ""
    soort = stad = ""
    jaar = vanaf = None
    oldest_first = False
    if is_own:
        categories = {}
        cities = {}
        for e in all_entries:
            category = e.display_category
            if category:
                categories[category.slug] = category.name
            if e.display_city:
                cities.setdefault(e.display_city.casefold(), e.display_city)
        soort = request.GET.get("soort", "").strip()
        if soort not in categories:
            soort = ""
        stad = request.GET.get("stad", "").strip()[:100]
        if stad.casefold() not in cities:
            stad = ""
        jaar = _int_param(request, "jaar", 1900, 9999)
        vanaf = _int_param(request, "vanaf", 1, 10)
        oldest_first = request.GET.get("volgorde") == "oud"
        if soort:
            entries = [e for e in entries if e.display_category and e.display_category.slug == soort]
        if stad:
            entries = [e for e in entries if e.display_city.casefold() == stad.casefold()]
        if jaar:
            entries = [e for e in entries if e.year == jaar]
        if vanaf:
            entries = [e for e in entries if e.rating and e.rating >= vanaf]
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
    if oldest_first:
        entries = entries[::-1]
    total = len(entries)
    page_count = max(1, -(-total // PAGE_SIZE))
    try:
        page = int(request.GET.get("pagina", "1"))
    except ValueError:
        page = 1
    page = min(max(page, 1), page_count)
    entries = entries[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]

    params = {"q": q, "soort": soort, "stad": stad, "jaar": jaar, "vanaf": vanaf, "volgorde": "oud" if oldest_first else ""}
    filtering = bool(soort or stad or jaar or vanaf)
    context = {
        "owner": owner,
        "entries": entries,
        "total": total,
        "years": years,
        "is_own": is_own,
        "q": q,
        "filtering": filtering,
        "oldest_first": oldest_first,
        "sort_url": _page_url(params, volgorde="" if oldest_first else "oud"),
        "prev_url": _page_url(params, pagina=page - 1 if page > 2 else None) if page > 1 else "",
        "next_url": _page_url(params, pagina=page + 1) if page < page_count else "",
        "page": page,
        "page_count": page_count,
        "log_count": len(all_entries),
        "public_count": sum(1 for e in all_entries if not (e.event and e.event.is_hidden)),
    }
    if is_own:
        def chips(options, key, active):
            return [
                {"label": label, "url": _page_url(params, **{key: "" if value == active else value, "pagina": None}), "active": value == active}
                for value, label in options
            ]

        category_options = sorted(categories.items(), key=lambda kv: kv[1])
        city_options = sorted(((c, c) for c in cities.values()), key=lambda kv: kv[0].casefold())
        context["category_chips"] = chips(category_options, "soort", soort) if len(category_options) > 1 else []
        context["city_chips"] = chips(city_options, "stad", stad) if len(city_options) > 1 else []
        context["clear_url"] = _page_url({"q": q, "volgorde": params["volgorde"]})
        if not q and not filtering and page == 1:
            today = timezone.localdate()
            context["on_this_day"] = [
                e
                for e in all_entries
                if e.day.year < today.year and (e.day.month, e.day.day) == (today.month, today.day)
            ]
    return render(request, "logbook/log.html", context)


@login_required
def mine(request):
    return _log_page(request, request.user, is_own=True)


@login_required
def export_csv(request):
    year = _int_param(request, "jaar", 1900, 9999)
    response = HttpResponse(exports.export_csv(request.user, year), content_type="text/csv; charset=utf-8")
    name = f"liveaux-log-{year}.csv" if year else "liveaux-log.csv"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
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


def _compared(entries, before):
    """The year before in numbers, and in words how many more or fewer events this year has."""
    difference = len(entries) - len(before)
    year = before[0].year
    if difference:
        text = f"{abs(difference)} {'more' if difference > 0 else 'fewer'} than {year}"
    else:
        text = f"Same as {year}"
    return {
        "year": year,
        "count": len(before),
        "venue_count": len({e.display_venue for e in before if e.display_venue}),
        "city_count": len({e.display_city.casefold() for e in before if e.display_city}),
        "text": text,
    }


def _new_venues(entries, earlier):
    """Venues of this year that are in no year before, by first visit; nothing without a year before."""
    if not earlier:
        return []
    known = {e.display_venue.casefold() for e in earlier}
    new = {}
    for e in sorted(entries, key=_sort_key):
        key = e.display_venue.casefold()
        if key and key not in known:
            new.setdefault(key, (e.display_venue, e.day))
    return list(new.values())


def _seen_more_than_once(entries):
    titles = Counter(e.display_title.casefold() for e in entries)
    names = {}
    for e in entries:
        names.setdefault(e.display_title.casefold(), e.display_title)
    return [(names[key], count) for key, count in titles.most_common(5) if count > 1]


def year_stats(entries, earlier=()):
    """Numbers for a year overview. `entries` are LogEntry objects from one year, `earlier` those from the years before."""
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
    weekdays = Counter(e.day.weekday() for e in entries)
    before = [e for e in earlier if e.year == entries[0].year - 1] if entries else []
    enough = len(entries) >= 5  # with fewer, the busiest month says nothing
    # max() keeps the first of equals: the earliest month, and the first day from Monday.
    top_month = max(range(1, 13), key=lambda m: months[m]) if enough else None
    top_weekday = max(range(7), key=lambda d: weekdays[d]) if enough else None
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
        "previous": _compared(entries, before) if before else None,
        "new_venues": _new_venues(entries, earlier),
        "ratings": sorted(Counter(ratings).items(), reverse=True) if len(ratings) >= 3 else [],
        "repeated": _seen_more_than_once(entries),
        "busiest_month": (calendar.month_name[top_month], months[top_month]) if enough else None,
        "busiest_weekday": calendar.day_name[top_weekday] if enough else None,
        "first": min(entries, key=_sort_key, default=None),
        "latest": max(entries, key=_sort_key, default=None),
    }


def _year_page(request, owner, year, is_own):
    all_entries = _entries(owner, is_own)
    entries = [e for e in all_entries if e.year == year]
    if not entries and not is_own:
        raise Http404
    home_count = None
    if is_own or owner.library_is_public:
        home_count = Play.objects.filter(user=owner, played_at__year=year).count()
    return render(
        request,
        "logbook/year.html",
        {
            "owner": owner,
            "year": year,
            "years": _years(all_entries),
            "entries": sorted(entries, key=_sort_key),
            "stats": year_stats(entries, [e for e in all_entries if e.year < year]),
            "is_own": is_own,
            "home_count": home_count,
            # What the share image counts: the same for the owner as for visitors.
            "public_count": sum(1 for e in entries if not (e.event and e.event.is_hidden)),
        },
    )


@login_required
def my_year(request, year):
    return _year_page(request, request.user, year, is_own=True)


def year_image(request, pk, year, size):
    """The picture of a public year, for link previews and stories. 404 unless the owner made the log public."""
    owner = _public_owner(pk)
    entries = [e for e in _entries(owner, is_own=False) if e.year == year]
    if not entries:
        raise Http404
    aux = None
    if owner.library_is_public:
        aux = Play.objects.filter(user=owner, played_at__year=year).count() or None
    png = shareimage.render_year(size, year, owner.public_name, len(entries), aux, shareimage.titles_for(entries))
    response = HttpResponse(png, content_type="image/png")
    response["Cache-Control"] = "public, max-age=60"
    if request.GET.get("download"):
        response["Content-Disposition"] = f'attachment; filename="liveaux-{year}-{size}.png"'
    return response


def log_image(request, pk, size):
    """The picture of a whole public log, for link previews and stories. 404 unless the owner made the log public."""
    owner = _public_owner(pk)
    entries = _entries(owner, is_own=False)
    if not entries:
        raise Http404
    aux = None
    if owner.library_is_public:
        aux = Play.objects.filter(user=owner).count() or None
    png = shareimage.render_log(
        size,
        owner.public_name,
        len(entries),
        aux,
        _years(entries),
        shareimage.titles_for(entries),
    )
    response = HttpResponse(png, content_type="image/png")
    response["Cache-Control"] = "public, max-age=60"
    if request.GET.get("download"):
        response["Content-Disposition"] = f'attachment; filename="liveaux-log-{size}.png"'
    return response


def public_year(request, pk, year):
    owner = _public_owner(pk)
    return _year_page(request, owner, year, is_own=owner == request.user)
