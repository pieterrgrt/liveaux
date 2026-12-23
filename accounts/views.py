import json

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from events.models import Event

from .forms import DeleteAccountForm, ProfileForm


@login_required
def dashboard(request):
    user = request.user
    upcoming = Event.objects.on_now_or_later().select_related("venue", "category")

    saved = upcoming.filter(saved_by=user)
    from_follows = (
        upcoming.filter(
            Q(venue__followers=user) | Q(promoter__followers=user) | Q(artists__followers=user)
        )
        .exclude(saved_by=user)
        .distinct()[:20]
    )
    # Saved events that have started but aren't in the log yet: "were you there?"
    to_log = (
        Event.objects.started()
        .filter(saved_by=user)
        .exclude(log_entries__user=user)
        .select_related("venue")
        .order_by("-starts_at")[:5]
    )
    pages = [
        *user.managed_venues.all(),
        *user.managed_promoters.all(),
        *user.managed_artists.all(),
    ]
    following = [
        *user.followed_venues.all(),
        *user.followed_promoters.all(),
        *user.followed_artists.all(),
    ]
    return render(
        request,
        "accounts/dashboard.html",
        {
            "saved": saved,
            "from_follows": from_follows,
            "to_log": to_log,
            "recent_log": user.log_entries.select_related("event__venue__city", "event__category")[:5],
            "log_count": user.log_entries.count(),
            "library_count": user.library_entries.count(),
            "play_count": user.plays.count(),
            "pages": pages,
            "following": following,
            "submissions": user.event_submissions.select_related("venue", "event")[:10],
        },
    )


@login_required
def settings_view(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your settings are saved.")
        return redirect("accounts:settings")
    return render(request, "accounts/settings.html", {"form": form})


@require_POST
@login_required
def agree_terms(request):
    """For accounts from before the terms of use. New accounts agree when signing up."""
    request.user.agree_to_terms()
    messages.success(request, "Thank you. That's noted.")
    return redirect("accounts:dashboard")


@login_required
def delete_account(request):
    form = DeleteAccountForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        user = request.user
        logout(request)
        user.delete()  # cascades to log entries, memberships, submissions, email addresses, reviews, comments, likes
        messages.success(request, "Your account and everything in it is deleted. Take care.")
        return redirect("home")
    return render(request, "accounts/delete.html", {"form": form})


def _local(dt):
    return timezone.localtime(dt).isoformat() if dt else None


@login_required
def export_data(request):
    """Everything liveaux stores about the user, as a JSON download."""
    user = request.user
    data = {
        "exported_at": _local(timezone.now()),
        "account": {
            "email": user.email,
            "name": user.display_name,
            "log_is_public": user.log_is_public,
            "library_is_public": user.library_is_public,
            "joined": _local(user.date_joined),
            "last_login": _local(user.last_login),
            "terms_version": user.terms_version.isoformat() if user.terms_version else None,
            "terms_accepted_at": _local(user.terms_accepted_at),
            "suspension_warning_at": _local(user.suspension_notice_at),
            "suspension_reason": user.suspension_reason,
            "email_addresses": [
                {"email": a.email, "verified": a.verified, "primary": a.primary}
                for a in user.emailaddress_set.all()
            ],
        },
        "log": [
            {
                "event": e.display_title,
                "category": e.display_category.name if e.display_category else "",
                "venue": e.display_venue,
                "city": e.display_city,
                "date": _local(e.event.starts_at) if e.event else (e.date.isoformat() if e.date else None),
                "rating": e.rating,
                "note": e.note,
                "logged_at": _local(e.created_at),
            }
            for e in user.log_entries.select_related("event__venue", "event__category", "category")
        ],
        "saved_events": [
            {"event": e.title, "venue": e.venue.name, "date": _local(e.starts_at)}
            for e in user.saved_events.select_related("venue")
        ],
        "following": {
            "venues": [p.name for p in user.followed_venues.all()],
            "promoters": [p.name for p in user.followed_promoters.all()],
            "artists": [p.name for p in user.followed_artists.all()],
        },
        "manages": {
            "venues": [p.name for p in user.managed_venues.all()],
            "promoters": [p.name for p in user.managed_promoters.all()],
            "artists": [p.name for p in user.managed_artists.all()],
        },
        "library": [
            {
                "title": e.item.title,
                "kind": e.item.media_type,
                "year": e.item.year,
                "source": e.item.source,
                "source_id": e.item.source_id,
                "status": e.status,
                "score": e.score,
                "progress": e.progress,
                "repeats": e.repeats,
                "started_on": e.started_on.isoformat() if e.started_on else None,
                "finished_on": e.finished_on.isoformat() if e.finished_on else None,
                "notes": e.notes,
            }
            for e in user.library_entries.select_related("item")
        ],
        "check_ins": [
            {
                "title": p.item.title,
                "kind": p.item.media_type,
                "episode": p.episode.code if p.episode else None,
                "at": _local(p.played_at),
                "minutes": p.minutes,
                "via": p.via,
                "note": p.note,
            }
            for p in user.plays.select_related("item", "episode")
        ],
        "lists": [
            {
                "name": lst.name,
                "description": lst.description,
                "public": lst.is_public,
                "smart_rules": lst.rules if lst.is_smart else None,
                "items": [str(i) for i in lst.get_items()],
            }
            for lst in user.media_lists.all()
        ],
        "collection": [
            {"title": str(c.item), "format": c.format, "resolution": c.resolution, "note": c.note}
            for c in user.copies.select_related("item")
        ],
        "reviews": [
            {
                "on": str(r.target),
                "kind": r.item.media_type if r.item_id else "event",
                "score": r.score,
                "review": r.body,
                "contains_spoilers": r.contains_spoilers,
                "hidden_by_moderator": r.is_hidden,
                "written_at": _local(r.created_at),
                "updated_at": _local(r.updated_at),
            }
            for r in user.reviews.with_numbers()
        ],
        "comments": [
            {
                "on": str(c.target),
                "on_review_by": c.review.user.public_name if c.review_id else None,
                "comment": c.body,
                "hidden_by_moderator": c.is_hidden,
                "at": _local(c.created_at),
            }
            for c in user.comments.select_related("review__user", "review__item", "review__event", "item", "event")
        ],
        "liked_reviews": [
            {"review": str(like.review), "at": _local(like.created_at)}
            for like in user.review_likes.select_related("review__user", "review__item", "review__event")
        ],
        "reports": [
            {
                "about": next(f for f in r.TARGETS if getattr(r, f"{f}_id")),
                "reason": r.reason,
                "status": r.status,
                "at": _local(r.created_at),
            }
            for r in user.reports.all()
        ],
        "event_submissions": [
            {"title": s.title, "venue": s.venue_name, "date": _local(s.starts_at), "status": s.status}
            for s in user.event_submissions.select_related("venue")
        ],
    }
    response = HttpResponse(
        json.dumps(data, indent=2, ensure_ascii=False), content_type="application/json; charset=utf-8"
    )
    response["Content-Disposition"] = 'attachment; filename="liveaux-data.json"'
    return response
