"""Deciding on reports, and telling the people involved (DSA art. 16(4), 16(5) and 17).

Every way of hiding a review, comment or event (the admin, the report list, the button on the page)
goes through `hide`, so the writer always hears why, and every reporter hears what was decided.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from django.utils.text import Truncator

from events.models import Event, EventSubmission, Page
from library.models import MediaList

from .models import Comment, Report

User = get_user_model()

BY_A_PERSON = "A person made this decision, not a program."


def redress():
    return (
        f"If you disagree, reply to this email or write to {settings.CONTACT_EMAIL} within six months, and say why. "
        "A person will look at it again and send you a new decision. You can also go to court at any time.\n\n"
        "Our terms of use: https://liveaux.eu/terms/"
    )


def _reporter_redress():
    return (
        f"If you disagree, reply to this email or write to {settings.CONTACT_EMAIL} and say why. "
        "You can also go to court. If you think we broke the Digital Services Act, "
        "you can complain to the Digital Services Coordinator of your country."
    )


def send(to, subject, body):
    """True when the email went out. Without a mail server nothing would arrive, so nothing is tried."""
    if not to or not settings.EMAIL_CAN_SEND:
        return False
    # liveaux sends from an address nobody reads; an answer goes to the contact address.
    message = EmailMessage(" ".join(subject.split()), body, None, [to], reply_to=[settings.CONTACT_EMAIL])
    return bool(message.send(fail_silently=True))


def kind_of(content):
    if isinstance(content, Event):
        return "event"
    if isinstance(content, User):
        return "profile"
    if isinstance(content, MediaList):
        return "list"
    if isinstance(content, Page):
        return str(content.kind_label)
    return "comment" if isinstance(content, Comment) else "review"


def author_of(content):
    """Who wrote it. An event that came in without an account behind it has nobody, and a page has members."""
    if isinstance(content, Event):
        return content.created_by
    if isinstance(content, User):
        return content
    if isinstance(content, Page):
        return None
    return content.user


def owners_of(content):
    """Everyone who has to hear what was done with it: the writer, or the members of a page."""
    if isinstance(content, Page):
        return [m.user for m in content.memberships.select_related("user")]
    author = author_of(content)
    return [author] if author else []


def _excerpt(content):
    if isinstance(content, Event):
        return content.title
    if isinstance(content, User):
        return content.public_name
    if isinstance(content, (MediaList, Page)):
        return content.name
    return Truncator(content.body).words(30)


def confirm_receipt(report, url):
    """Art. 16(4): the reporter hears that the report arrived. Returns whether the email went out.

    Anyone can fill in any address, so this quotes nothing that a visitor wrote: it can't carry spam.
    """
    return send(
        report.contact_email,
        "We got your report",
        f"Thanks for your report about this {kind_of(report.target)} on liveaux:\n{url}\n\n"
        "A person at liveaux will read it. We'll email you what we decide.\n\n"
        f"Didn't report anything? Then someone filled in your address. Email {settings.CONTACT_EMAIL}.",
    )


def _settle(reports, status, by, **decision):
    """Close these reports and tell each reporter (art. 16(5))."""
    Report.objects.filter(pk__in=[r.pk for r in reports]).update(
        status=status, resolved_at=timezone.now(), resolved_by=by, **decision
    )


def _tell_reporters(reports, status):
    for report in reports:
        kind = kind_of(report.target)
        outcome = {
            Report.Status.HIDDEN: f"We hid this {kind}. Only staff can see it now.",
            Report.Status.ACTIONED: f"We changed or removed something on this {kind}.",
            Report.Status.DISMISSED: f"We looked at this {kind} and left it up: we found no reason to take it down.",
        }[status]
        told = send(
            report.contact_email,
            "About your report",
            f'You reported this {kind} on liveaux:\n\n"{_excerpt(report.target)}"\n\n{outcome} {BY_A_PERSON}\n\n{_reporter_redress()}',
        )
        if told and not report.reporter_id:
            # Their name and address were only there to tell them this.
            Report.objects.filter(pk=report.pk).update(reporter_name="", reporter_email="")


def hide(content, by, note, ground=Report.Ground.ILLEGAL, provision="", reported_by_email=False):
    """Hide a review, comment or event, settle its open reports, and tell the writer (art. 17) and the reporters.

    A profile, list or page can't be hidden as a whole: see `act`.

    Returns whether the writer was emailed.
    """
    if not hasattr(content, "is_hidden"):
        return act(content, by, note, ground, provision, reported_by_email)
    with transaction.atomic():
        was_hidden = content.is_hidden
        content.is_hidden = True
        content.save(update_fields=["is_hidden"])
        reports = list(content.reports.filter(status=Report.Status.OPEN).select_related("reporter"))
        _settle(reports, Report.Status.HIDDEN, by, ground=ground, provision=provision, decision_note=note)
    _tell_reporters(reports, Report.Status.HIDDEN)
    author = author_of(content)
    if was_hidden or author is None:
        return False
    kind = kind_of(content)
    rule = Report.Ground(ground).label + (f", {provision}" if provision else "")
    found = "Someone reported it." if reports or reported_by_email else "We came across it ourselves."
    return send(
        author.email,
        f"We hid your {kind}",
        f'We hid your {kind} on liveaux:\n\n"{_excerpt(content)}"\n\n'
        f"Rule: {rule}.\nWhat we saw: {note}\n\n"
        f"How we found it: {found} {BY_A_PERSON}\n"
        f"It is hidden everywhere on liveaux, not deleted, until we show it again.\n\n{redress()}",
    )


def act(content, by, note, ground=Report.Ground.ILLEGAL, provision="", reported_by_email=False):
    """Record a change staff made by hand to a profile, list or page: `note` says what they saw and changed.

    Settles the open reports and tells the owners (art. 17) and the reporters. Returns whether an owner was emailed.
    """
    with transaction.atomic():
        reports = list(content.reports_about.filter(status=Report.Status.OPEN) if isinstance(content, User)
                       else content.reports.filter(status=Report.Status.OPEN))
        _settle(reports, Report.Status.ACTIONED, by, ground=ground, provision=provision, decision_note=note)
    _tell_reporters(reports, Report.Status.ACTIONED)
    kind = kind_of(content)
    rule = Report.Ground(ground).label + (f", {provision}" if provision else "")
    found = "Someone reported it." if reports or reported_by_email else "We came across it ourselves."
    told = [
        send(
            owner.email,
            f"We changed your {kind}",
            f'We changed or removed something on your {kind} on liveaux:\n\n"{_excerpt(content)}"\n\n'
            f"Rule: {rule}.\nWhat we saw and did: {note}\n\n"
            f"How we found it: {found} {BY_A_PERSON}\n\n{redress()}",
        )
        for owner in owners_of(content)
    ]
    return any(told)


def dismiss(reports, by):
    """Close open reports without taking anything down, and tell each reporter. Returns how many."""
    reports = list(
        reports.filter(status=Report.Status.OPEN).select_related("reporter", *Report.TARGETS)
    )
    _settle(reports, Report.Status.DISMISSED, by)
    _tell_reporters(reports, Report.Status.DISMISSED)
    return len(reports)


def explain_rejection(submission):
    """Art. 17 for an event that was sent in and not published. Returns whether the email went out."""
    ground = EventSubmission.Ground(submission.rejection_ground).label
    return send(
        submission.submitted_by.email,
        f"About your event {submission.title}",
        f"We didn't publish {submission.title}.\n\nRule: {ground}.\nWhat we saw: {submission.review_note}\n\n"
        f"{BY_A_PERSON}\n\n{redress()}",
    )
