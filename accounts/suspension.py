"""Suspending an account as terms § 7 promise it: a warning with the reason, 14 days to answer, then a decision.

Each step is emailed (DSA art. 17). Nothing changes on the account when the email can't be sent, except
for the urgent cases in the terms, where the account is suspended first.
"""

from datetime import timedelta

from django.utils import timezone

from social import moderation

NOTICE_DAYS = 14

# Terms § 7: the only reasons to suspend first and hear afterwards.
URGENT = {
    "danger": "waiting would put someone in danger",
    "law": "the law or an authority requires it",
    "bot": "the account is clearly run by a program to send spam",
}


def notice_over(user):
    return user.suspension_notice_at is not None and timezone.now() >= user.suspension_notice_at + timedelta(days=NOTICE_DAYS)


def warn(user, reason):
    """Returns whether the warning went out; only then does the 14 days start."""
    sent = moderation.send(
        user.email,
        "We may suspend your account",
        f"We may suspend your liveaux account.\n\nWhy: {reason}\n\n"
        f"You have {NOTICE_DAYS} days to respond: reply to this email. Then we decide, and tell you why. "
        f"{moderation.BY_A_PERSON}\n\n{moderation.redress()}",
    )
    if sent:
        user.suspension_notice_at = timezone.now()
        user.suspension_reason = reason
        user.save(update_fields=["suspension_notice_at", "suspension_reason"])
    return sent


def suspend(user, reason, urgent=""):
    """Returns "early" (no warning, or the 14 days aren't over), "unsent", or "done".

    An urgent case goes through even when the email fails: then write to them by hand.
    """
    if not urgent and not notice_over(user):
        return "early"
    heard = (
        f"We suspended it right away because {URGENT[urgent]}. You can still respond: reply to this email."
        if urgent
        else "We warned you beforehand and have now decided."
    )
    sent = moderation.send(
        user.email,
        "Your account is suspended",
        f"We suspended your liveaux account: you can't log in.\n\nWhy: {reason}\n\n{heard} "
        f"{moderation.BY_A_PERSON}\n\nWant a copy of your data, or your account deleted? Email us.\n\n{moderation.redress()}",
    )
    if not sent and not urgent:
        return "unsent"
    user.is_active = False
    user.suspension_reason = reason
    user.save(update_fields=["is_active", "suspension_reason"])
    return "done" if sent else "unsent"


def lift(user):
    """Returns whether they were told."""
    was_suspended = not user.is_active
    user.is_active = True
    user.suspension_notice_at = None
    user.suspension_reason = ""
    user.save(update_fields=["is_active", "suspension_notice_at", "suspension_reason"])
    subject = "Your account works again" if was_suspended else "We won't suspend your account"
    return moderation.send(user.email, subject, f"{subject} on liveaux. {moderation.BY_A_PERSON}")
