from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from events.models import Event
from library import services
from library import views as library_views
from library.models import Status
from library.sources import used_sources


def _week():
    now = timezone.now()
    return Event.objects.overlapping(now, now + timedelta(days=7)).select_related("venue__city", "category")


def _mine(week, user):
    return week.filter(
        Q(saved_by=user) | Q(venue__followers=user) | Q(promoter__followers=user) | Q(artists__followers=user)
    ).distinct()


# The front page is an evening from six to five: per hour, something liveaux can keep for you.
EVENING = [
    ("18", "aux", "An album or a podcast"),
    ("19", "aux", "An episode, a chapter, a game"),
    ("20", "live", "A play, a dance piece, a reading"),
    ("21", "live", "A concert"),
    ("22", "live", "A film at the cinema"),
    ("23", "live", "A club night"),
    ("00", "live", "The same club night"),
    ("01", "live", "A second venue, so a second entry"),
    ("02", "live", "Something that isn't in the agenda"),
    ("03", "live", "Who was playing, while you remember"),
    ("04", "live", "A rating, 1 to 10"),
    ("05", "aux", "A line about it, then an album"),
]


def home(request):
    """The front page: an evening to slide through, then this week's agenda and your log."""
    now = timezone.now()
    week = _week()
    evening = [{"time": time, "side": side, "what": what, "now": time == "23"} for time, side, what in EVENING]
    context = {
        "evening": evening,
        "evening_now": next(hour for hour in evening if hour["now"]),
        "event_count": week.count(),
        "events": week.filter(Q(starts_at__gte=now) | Q(ends_at__gte=now))[:4],
    }
    if request.user.is_authenticated:
        user = request.user
        context["saved_count"] = _mine(week, user).count()
        next_up = services.up_next(user)[:1]
        context["next_up"] = next_up[0] if next_up else None
        context["in_progress_count"] = user.library_entries.filter(status=Status.IN_PROGRESS).count()
        context["recent_log"] = user.log_entries.select_related("event__venue__city", "event__category")[:3]
    return render(request, "home.html", context)


def live(request):
    """Live: out in the city. Your week first when you're logged in, then everything else on."""
    now = timezone.now()
    week = _week()
    upcoming = week.filter(Q(starts_at__gte=now) | Q(ends_at__gte=now))
    context = {"event_count": week.count()}
    if request.user.is_authenticated:
        user = request.user
        mine = _mine(upcoming, user)
        context.update(
            my_week=mine[:12],
            events=upcoming.exclude(pk__in=mine.values("pk"))[:12],
            to_log=Event.objects.started()
            .filter(saved_by=user, starts_at__gte=now - timedelta(days=14))
            .exclude(log_entries__user=user)
            .select_related("venue")[:3],
            recent_log=user.log_entries.select_related("event__venue__city", "event__category")[:4],
        )
    else:
        context["events"] = upcoming[:20]
    return render(request, "live.html", context)


def aux(request):
    """Aux: at home. Your library; without an account, what it is and how to start one."""
    if request.user.is_authenticated:
        return library_views.index(request)
    return render(request, "aux.html")


def privacy(request):
    return render(request, "privacy.html", {"contact_email": settings.CONTACT_EMAIL, "sources": used_sources()})


def sources(request):
    """Where details in the library come from, under which licence, and where rights holders can write to."""
    return render(request, "sources.html", {"contact_email": settings.CONTACT_EMAIL, "sources": used_sources()})
