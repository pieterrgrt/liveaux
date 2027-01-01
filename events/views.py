import binascii
import json
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.mail import mail_admins
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from library import ical
from logbook.models import LogEntry
from logbook.visits import visits_for

from .forms import EventSubmissionForm
from .models import PAGE_MODELS, Category, City, Event, Venue


def get_page(kind, pk):
    model = PAGE_MODELS.get(kind)
    if model is None:
        raise Http404
    return get_object_or_404(model, pk=pk)


def _chips(request, param, options, all_label, current=None):
    """Filter links that change one query parameter and keep the others.

    `options` are (value, label) pairs. Returns dicts with label, href and active for the template.
    """
    if current is None:
        current = request.GET.get(param, "")

    def href(value):
        query = request.GET.copy()
        query.pop(param, None)
        if value:
            query[param] = value
        elif param == "city":
            query[param] = ""  # an explicit empty city turns off the home city
        if param == "city":
            query.pop("district", None)  # districts belong to a city
        if param == "when":
            query.pop("date", None)  # a picked date and a period exclude each other
        return f"?{query.urlencode()}" if query else request.path

    chips = [{"label": all_label, "href": href(""), "active": not current}]
    chips += [{"label": label, "href": href(value), "active": value == current} for value, label in options]
    return chips


def _date_period(request, now):
    """Start and end of the period asked for with `when` or `date`, and the picked day.

    Unknown values and a date that is not YYYY-MM-DD are ignored.
    """
    local_now = timezone.localtime(now)
    day = None
    raw = request.GET.get("date", "")
    if raw:
        try:
            day = datetime.strptime(raw, "%Y-%m-%d").date()
            if day.strftime("%Y-%m-%d") != raw:
                day = None
            else:
                start = timezone.make_aware(datetime.combine(day, time.min))
                end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
                return start, end, day
        except (ValueError, OverflowError):
            day = None

    when = request.GET.get("when", "")

    if when == "today":
        start = timezone.make_aware(datetime.combine(local_now.date(), time.min))
        end = timezone.make_aware(datetime.combine(local_now.date() + timedelta(days=1), time.min))
    elif when == "weekend":
        weekday = local_now.weekday()
        if weekday in (4, 5, 6) and (weekday != 4 or local_now.time() >= time(17, 0)):
            friday = local_now.date() - timedelta(days=weekday - 4)
            start = now
        else:
            friday = local_now.date() + timedelta(days=(4 - weekday) % 7)
            start = timezone.make_aware(datetime.combine(friday, time(17, 0)))
        end = timezone.make_aware(datetime.combine(friday + timedelta(days=3), time.min))
    elif when == "week":
        start, end = now, now + timedelta(days=7)
    else:
        return None, None, None
    return start, end, None


PRICE_FILTERS = {
    "free": {"price": 0},
    "10": {"price__lte": 10},
    "25": {"price__lte": 25},
}


def event_list(request):
    events = Event.objects.on_now_or_later().select_related("venue__city", "category")
    cities = City.objects.all()
    categories = Category.objects.all()

    if "city" in request.GET:
        city_slug = request.GET.get("city", "")
    elif request.user.is_authenticated and request.user.home_city_id:
        city_slug = request.user.home_city.slug
    else:
        city_slug = ""
    city = cities.filter(slug=city_slug).first()
    venues = Venue.objects.all()
    if city:
        events = events.filter(venue__city=city)
        venues = venues.filter(city=city)

    category = categories.filter(slug=request.GET.get("category", "")).first()
    if category:
        events = events.filter(category=category)

    district = request.GET.get("district", "")
    if district:
        events = events.filter(venue__district=district)

    price = request.GET.get("price", "")
    if price in PRICE_FILTERS:
        events = events.filter(**PRICE_FILTERS[price])
    else:
        price = ""

    q = request.GET.get("q", "").strip()[:100]
    if q:
        events = events.filter(
            Q(title__icontains=q)
            | Q(artists__name__icontains=q)
            | Q(venue__name__icontains=q)
            | Q(promoter__name__icontains=q)
        ).distinct()

    now = timezone.now()
    begin, end, day = _date_period(request, now)
    if begin is not None:
        events = events.overlapping(begin, end)

    districts = venues.exclude(district="").order_by("district").values_list("district", flat=True).distinct()
    query = request.GET.copy()
    query.pop("q", None)
    clear_search_url = f"{request.path}?{query.urlencode()}" if query else request.path
    query = request.GET.copy()
    query.pop("when", None)
    query.pop("date", None)
    clear_date_url = f"{request.path}?{query.urlencode()}" if query else request.path
    query = request.GET.copy()
    query.pop("price", None)
    clear_price_url = f"{request.path}?{query.urlencode()}" if query else request.path
    requested_when = request.GET.get("when", "")
    current_when = requested_when if requested_when in ("today", "weekend", "week") and not day else ""
    when_chips = _chips(
        request, "when", [("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days")], "Any date"
    )
    if day:
        for chip in when_chips:
            chip["active"] = False
    elif requested_when not in ("today", "weekend", "week"):
        for chip, value in zip(when_chips, ("", "today", "weekend", "week")):
            chip["active"] = not value
    return render(
        request,
        "events/event_list.html",
        {
            "on_now": events.filter(starts_at__lt=now).order_by("ends_at"),
            "events": events.filter(starts_at__gte=now),
            "current_city": city,
            "current_category": category,
            "current_district": district,
            "q": q,
            "clear_search_url": clear_search_url,
            "clear_date_url": clear_date_url,
            "clear_price_url": clear_price_url,
            "period_active": begin is not None,
            "price_active": bool(price),
            "current_price": price,
            "price_chips": _chips(
                request, "price", [("free", "Free"), ("10", "Up to €10"), ("25", "Up to €25")], "Any price"
            ),
            "current_date": day.strftime("%Y-%m-%d") if day else "",
            "current_when": current_when,
            "when_chips": when_chips,
            "city_chips": _chips(
                request,
                "city",
                [(c.slug, c.name) for c in cities],
                "All cities",
                current=city.slug if city else "",
            )
            if len(cities) > 1
            else [],
            "category_chips": _chips(request, "category", [(c.slug, c.name) for c in categories], "Everything"),
            "district_chips": _chips(
                request, "district", [(d, d) for d in districts], f"All of {city.name}" if city else "All districts"
            ),
        },
    )


def this_week(request):
    """/week/ goes to your home city when you have one, else the first city."""
    city = None
    if request.user.is_authenticated and request.user.home_city_id:
        city = request.user.home_city
    if city is None:
        city = City.objects.first()
    if city is None:
        return redirect("events:event_list")
    return redirect(city)


def city_week(request, slug):
    """What's on in one city from today through the next six days.

    Things that run for days (exhibitions, festivals) are listed once, above the days.
    """
    city = get_object_or_404(City, slug=slug)
    today = timezone.localdate()
    start = timezone.make_aware(datetime.combine(today, time.min))
    end = start + timedelta(days=7)
    events = (
        Event.objects.overlapping(start, end)
        .filter(venue__city=city)
        .select_related("venue", "category")
        .order_by("starts_at")
    )
    category = Category.objects.filter(slug=request.GET.get("category", "")).first()
    if category:
        events = events.filter(category=category)

    running = []
    days = {today + timedelta(days=n): [] for n in range(7)}
    for event in events:
        if event.is_multi_day:
            running.append(event)
        else:
            days[timezone.localdate(event.starts_at)].append(event)
    return render(
        request,
        "events/city_week.html",
        {
            "city": city,
            "current_category": category,
            "city_links": [
                {"label": c.name, "href": c.get_absolute_url(), "active": c == city} for c in City.objects.all()
            ],
            "category_chips": _chips(
                request, "category", [(c.slug, c.name) for c in Category.objects.all()], "Everything"
            ),
            "running": running,
            "days": [{"date": d, "events": e} for d, e in days.items()],
            "count": len(events),
            "today": today,
            "last_day": today + timedelta(days=6),
        },
    )


def event_detail(request, pk):
    event = get_object_or_404(Event.objects.visible_to(request.user).select_related("venue__city", "promoter", "category"), pk=pk)
    more_at_venue = event.venue.upcoming_events().exclude(pk=event.pk)[:3]
    user = request.user
    is_saved = user.is_authenticated and event.saved_by.filter(pk=user.pk).exists()
    log_entry = event.log_entries.filter(user=user).first() if user.is_authenticated else None
    return render(
        request,
        "events/event_detail.html",
        {
            "event": event,
            "artists": event.artists.all(),
            "more_at_venue": more_at_venue,
            "is_saved": is_saved,
            "log_entry": log_entry,
            "can_edit": event.can_edit(request.user),
        },
    )


def event_ics(request, pk):
    event = get_object_or_404(Event.objects.visible_to(request.user).select_related("venue__city"), pk=pk)
    response = HttpResponse(
        ical.render_event(event, host=request.get_host()), content_type="text/calendar; charset=utf-8"
    )
    response["Content-Disposition"] = f'attachment; filename="liveaux-{event.pk}.ics"'
    return response


def saved_feed_salt(user):
    """A password change makes old saved-event feed links stop working."""
    return f"saved-feed:{user.password[-12:]}"


def saved_feed_token(user):
    return signing.dumps(user.pk, salt=saved_feed_salt(user))


def _user_for_saved_feed(token):
    # The salt depends on the user's password, so read the user id first and check the signature after.
    try:
        payload = token.rsplit(":", 2)[0]
        pk = json.loads(signing.b64_decode(payload.encode()))
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise Http404
    if not isinstance(pk, int) or isinstance(pk, bool):
        raise Http404
    user = get_user_model().objects.filter(pk=pk, is_active=True).first()
    if user is None:
        raise Http404
    try:
        signed_pk = signing.loads(token, salt=saved_feed_salt(user))
    except (signing.BadSignature, ValueError, TypeError):
        raise Http404
    if signed_pk != user.pk:
        raise Http404
    return user


@login_required
def saved_events(request):
    user = request.user
    saved = Event.objects.visible_to(user).filter(saved_by=user).select_related("venue", "category")
    now = timezone.now()
    current = Q(starts_at__gte=now) | Q(ends_at__gte=now)
    coming_up = saved.filter(current).order_by("starts_at")
    logged = LogEntry.objects.filter(user=user, event=OuterRef("pk"))
    past = (
        saved.exclude(current)
        .annotate(is_logged=Exists(logged))
        .order_by("-starts_at")[:50]
    )
    feed_url = request.build_absolute_uri(reverse("events:saved_feed", args=[saved_feed_token(user)]))
    return render(
        request,
        "events/saved_events.html",
        {"coming_up": coming_up, "past": past, "feed_url": feed_url},
    )


def saved_feed(request, token):
    user = _user_for_saved_feed(token)
    events = (
        Event.objects.visible_to(user)
        .filter(saved_by=user)
        .on_now_or_later()
        .select_related("venue__city")
        .order_by("starts_at")
    )
    response = HttpResponse(
        ical.render_events(events, host=request.get_host()), content_type="text/calendar; charset=utf-8"
    )
    response["Content-Disposition"] = 'inline; filename="liveaux-saved.ics"'
    response["Cache-Control"] = "private, max-age=900"
    return response


def page_detail(request, kind, pk):
    page = get_page(kind, pk)
    is_following = request.user.is_authenticated and page.followers.filter(pk=request.user.pk).exists()
    context = {
        "page": page,
        "events": page.upcoming_events(),
        "is_following": is_following,
        "is_member": page.is_member(request.user),
    }
    if request.user.is_authenticated and kind in ("venue", "artist"):
        my_visits = visits_for(request.user, kind, page)
        if my_visits:
            query = {"zaal": page.name} if kind == "venue" else {"q": page.name}
            context["my_visits"] = my_visits
            context["my_visits_url"] = f"{reverse('logbook:mine')}?{urlencode(query)}"
    return render(request, "events/page_detail.html", context)


def _back(request, fallback):
    """Redirect to the page the form was posted from, if it is on this site."""
    next_url = request.POST.get("next", "")
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(fallback)


@require_POST
@login_required
def toggle_save(request, pk):
    event = get_object_or_404(Event.objects.visible_to(request.user), pk=pk)
    if event.saved_by.filter(pk=request.user.pk).exists():
        event.saved_by.remove(request.user)
    else:
        event.saved_by.add(request.user)
    return _back(request, event)


@require_POST
@login_required
def toggle_follow(request, kind, pk):
    page = get_page(kind, pk)
    if page.followers.filter(pk=request.user.pk).exists():
        page.followers.remove(request.user)
    else:
        page.followers.add(request.user)
    return _back(request, page)


@login_required
def submit_event(request):
    form = EventSubmissionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        submission = form.save(commit=False)
        submission.submitted_by = request.user
        submission.save()
        mail_admins(
            f"New event to review: {submission.title}",
            f"{request.user.email} ({submission.relation}) submitted {submission.title} "
            f"at {submission.venue_name} on {timezone.localtime(submission.starts_at):%d-%m-%Y %H:%M}.\n\n"
            f"Review it in the admin: {request.build_absolute_uri('/admin/events/eventsubmission/')}",
            fail_silently=True,
        )
        messages.success(request, "Thanks! We'll check your event and publish it soon. You can follow its status here.")
        return redirect("accounts:dashboard")
    return render(request, "events/submit.html", {"form": form})
