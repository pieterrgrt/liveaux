from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.mail import mail_admins
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from events.models import Artist, Event, Promoter, Venue
from library.models import Item, MediaList

from . import moderation, services
from .forms import CommentForm, DecisionForm, ReportForm, ReviewForm
from .models import Comment, Like, Report, Review

SLOW_DOWN = "You're posting a lot in a short time. Wait a minute and try again."


def _set_side(request, side):
    """The page takes the colour of what it is about: Live for events, Aux for the library."""
    request.liveaux_side = side


def _back(request, fallback):
    """Back to where the form was, if that is on liveaux; otherwise to `fallback`."""
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback)


def _item_or_event(request, kind, pk):
    if kind == "item":
        item = get_object_or_404(Item, pk=pk)
        if not item.visible_to(request.user):
            raise Http404
        return item
    if kind == "event":
        return get_object_or_404(Event.objects.visible_to(request.user), pk=pk)
    raise Http404


def _visible_review(request, pk):
    return get_object_or_404(Review.objects.visible_to(request.user).with_numbers(), pk=pk)


def _errors(form):
    return " ".join(e for errors in form.errors.values() for e in errors)


# Reviews


@login_required
def write_review(request, kind, pk):
    target = _item_or_event(request, kind, pk)
    _set_side(request, services.side_of(target))
    user = request.user
    mine = Review.objects.filter(user=user, **{kind: target}).first()
    if mine and mine.is_hidden:
        messages.error(request, "Your review was hidden by a moderator, so it can't be changed.")
        return redirect(target)
    if not services.can_review(target):
        messages.error(request, "You can review an event once it has started.")
        return redirect(target)

    form = ReviewForm(
        request.POST or None, instance=mine, user=user, score=mine.score if mine else services.own_score(user, target)
    )
    if request.method == "POST":
        if not mine and services.too_fast(user, "review"):
            messages.error(request, SLOW_DOWN)
            return redirect(target)
        if form.is_valid():
            form.save_name()
            review = form.save(commit=False)
            review.user = user
            setattr(review, kind, target)
            try:
                with transaction.atomic():
                    review.save()
            except IntegrityError:  # posted twice at once: the first one stands
                return redirect(target)
            services.save_score(user, target, form.cleaned_data["score"])
            messages.success(request, "Your review is up." if not mine else "Your review is saved.")
            return redirect(f"{target.get_absolute_url()}#reviews")
    return render(request, "social/review_form.html", {"form": form, "target": target, "kind": kind, "review": mine})


@require_POST
@login_required
def delete_review(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    target = review.target
    review.delete()
    where = "library" if review.kind == "item" else "log"
    messages.success(request, f"Your review is deleted. Your score stays in your {where}.")
    return redirect(target)


def review_detail(request, pk):
    review = _visible_review(request, pk)
    _set_side(request, review.side)
    user = request.user
    services.mark_liked(user, [review])
    comments = review.comments.visible_to(user).select_related("user")
    return render(
        request,
        "social/review_detail.html",
        {
            "review": review,
            "target": review.target,
            "comments": comments,
            "comment_form": CommentForm(user=user) if user.is_authenticated else None,
            "can_see_target": review.event_id is not None or user.is_authenticated,
            "meta_title": f"{review.target.title}, reviewed by {review.user.public_name}",
            "meta_description": "Contains spoilers." if review.contains_spoilers else review.body,
        },
    )


@require_POST
@login_required
def like(request, pk):
    review = get_object_or_404(Review.objects.filter(is_hidden=False), pk=pk)
    if review.user_id == request.user.pk:
        messages.error(request, "You can't like your own review.")
    else:
        deleted, _ = Like.objects.filter(user=request.user, review=review).delete()
        if not deleted:
            Like.objects.get_or_create(user=request.user, review=review)
    return _back(request, review)


# Comments


@require_POST
@login_required
def add_comment(request, kind, pk):
    if kind == "review":
        target = get_object_or_404(Review.objects.visible_to(request.user), pk=pk)
    else:
        target = _item_or_event(request, kind, pk)
    if services.too_fast(request.user, "comment"):
        messages.error(request, SLOW_DOWN)
        return _back(request, target)
    form = CommentForm(request.POST, user=request.user)
    if not form.is_valid():
        messages.error(request, _errors(form))
        return _back(request, target)
    form.save_name()
    comment = form.save(commit=False)
    comment.user = request.user
    setattr(comment, kind, target)
    comment.save()
    return redirect(comment.get_absolute_url())


@require_POST
@login_required
def delete_comment(request, pk):
    comment = get_object_or_404(Comment, pk=pk, user=request.user)
    target = comment.target
    comment.delete()
    messages.success(request, "Your comment is deleted.")
    return _back(request, target)


# Moderation


# What can be reported: the name in the URL, and the model and Report field behind it.
REPORTABLE = {
    "review": (Review, "review"),
    "comment": (Comment, "comment"),
    "event": (Event, "event"),
    "profile": (get_user_model(), "person"),
    "list": (MediaList, "media_list"),
    "venue": (Venue, "venue"),
    "promoter": (Promoter, "promoter"),
    "artist": (Artist, "artist"),
}
HIDEABLE = ("review", "comment", "event")


def _content(kind, pk):
    if kind not in REPORTABLE:
        raise Http404
    return get_object_or_404(REPORTABLE[kind][0], pk=pk)


def _page_of(content, kind):
    """The page something is on: comments don't have one of their own."""
    return content.target if kind == "comment" else content


def _side_of(content, kind):
    if kind in ("event", "venue", "promoter", "artist"):
        return "live"
    if kind == "list":
        return "aux"
    if kind == "profile":
        return None
    about = content.target
    return services.side_of(about.target if isinstance(about, Review) else about)


@require_POST
@user_passes_test(lambda u: u.is_staff)
def hide(request, kind, pk):
    """Staff hide (or show again) a review, comment or event, straight from the page.

    Hiding takes two steps: the first click asks why, because the writer has to hear that.
    """
    if kind not in HIDEABLE:
        raise Http404
    content = _content(kind, pk)
    page_of = _page_of(content, kind)
    if content.is_hidden:
        content.is_hidden = False
        content.save(update_fields=["is_hidden"])
        messages.success(request, "Visible again.")
        return _back(request, page_of)
    form = DecisionForm(request.POST if "note" in request.POST else None)
    if form.is_bound and form.is_valid():
        told = moderation.hide(content, request.user, **form.cleaned_data)
        messages.success(
            request,
            "Hidden. Only staff can see it now. "
            + ("The writer was emailed why." if told else "The writer could not be emailed."),
        )
        return _back(request, page_of)
    _set_side(request, _side_of(content, kind))
    return render(
        request,
        "social/hide_form.html",
        {"form": form, "content": content, "kind": kind, "page_of": page_of, "next": request.POST.get("next", "")},
    )


def _may_see(user, content, kind):
    """Whether the page this is on is open to this visitor."""
    if user.is_staff:
        return True
    if kind == "profile":
        return content.is_active and (
            content.log_is_public or content.library_is_public or content.reviews.visible_to(user).exists()
        )
    if kind == "list":
        return content.visible_to(user)
    if kind in ("venue", "promoter", "artist"):
        return True
    if content.is_hidden:
        return False
    if kind == "event":
        return True
    review = content if kind == "review" else content.review
    if review is not None:
        return Review.objects.visible_to(user).filter(pk=review.pk).exists()
    if content.item:
        return content.item.visible_to(user)
    return not content.event.is_hidden


def _save_report(request, form, kind, content):
    """Stores the report; returns None when this person already reported this."""
    user = request.user
    report = form.save(commit=False)
    field = REPORTABLE[kind][1]
    setattr(report, field, content)
    if user.is_authenticated:
        report.reporter = user
        mine = Report.objects.filter(reporter=user, **{field: content})
        if kind not in HIDEABLE:  # a profile or page changes: report it again once the last one is settled
            mine = mine.filter(status=Report.Status.OPEN)
    else:
        mine = Report.objects.filter(
            reporter=None, reporter_email__iexact=report.reporter_email, status=Report.Status.OPEN, **{field: content}
        )
    if report.contact_email and mine.exists():
        return None
    try:
        with transaction.atomic():
            report.save()
    except IntegrityError:  # sent twice at once: the first one stands
        return None
    return report


def report(request, kind, pk):
    """Anyone can report what others can see, also without an account (DSA art. 16)."""
    content = _content(kind, pk)
    user = request.user
    if not _may_see(user, content, kind):
        raise Http404
    page_of = _page_of(content, kind)
    _set_side(request, _side_of(content, kind))
    if user.is_authenticated and user in moderation.owners_of(content):
        messages.error(request, "That's yours. You can change or delete it instead.")
        return redirect(page_of.get_absolute_url())
    form = ReportForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        if user.is_authenticated:
            slow_down = services.too_fast(user, "report")
        else:
            slow_down = services.too_many_anonymous_reports(form.cleaned_data["reporter_email"])
        if slow_down:
            form.add_error(None, f"We got a lot of reports just now. Try again in an hour, or email {settings.CONTACT_EMAIL}.")
        else:
            saved = None if form.looks_automatic else _save_report(request, form, kind, content)
            if saved:
                url = request.build_absolute_uri(content.get_absolute_url())
                moderation.confirm_receipt(saved, url)
                mail_admins(
                    f"New report on liveaux: {kind}",
                    f"{url}\n\nDecide in the admin: {request.build_absolute_uri(reverse('admin:social_report_changelist'))}",
                    fail_silently=True,
                )
            messages.success(request, _thanks(user, form))
            return redirect(page_of.get_absolute_url())
    return render(
        request, "social/report_form.html", {"form": form, "content": content, "kind": kind, "page_of": page_of}
    )


def _thanks(user, form):
    thanks = "Thanks, we got your report. Someone at liveaux will have a look."
    if not (user.is_authenticated or form.cleaned_data.get("reporter_email")):
        return thanks
    if settings.EMAIL_CAN_SEND:
        return f"{thanks} We'll email you what we decide."
    return f"{thanks} We can't send email right now: write to {settings.CONTACT_EMAIL} to hear what we decided."


# People


def person(request, pk):
    """Someone's reviews. Reviews are public by nature, even when their log and library are private."""
    owner = get_object_or_404(get_user_model(), pk=pk, is_active=True)
    reviews = owner.reviews.visible_to(request.user).with_numbers().order_by("-created_at")
    return render(
        request,
        "social/person.html",
        {
            "owner": owner,
            "reviews": services.mark_liked(request.user, reviews[:100]),
            "review_count": reviews.count(),
            "is_own": owner == request.user,
            "reportable": _may_see(request.user, owner, "profile"),
        },
    )
