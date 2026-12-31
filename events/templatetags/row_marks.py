from django import template

register = template.Library()

SAVED = "Saved"
WERE_THERE = "You were there"


@register.simple_tag(takes_context=True)
def row_marks(context, event, skip_saved=False):
    """`{% row_marks event as mark %}`: whether the user saved or logged this event.

    The two sets are fetched once per request and kept on the request, so a list of rows costs two
    queries no matter how many rows it has. Logged out there is nothing to show and nothing is fetched.
    """
    request = context.get("request")
    user = getattr(request, "user", None)
    if request is None or user is None or not user.is_authenticated:
        return ""
    marks = getattr(request, "_row_marks", None)
    if marks is None:
        from logbook.models import LogEntry

        marks = (
            set(user.saved_events.values_list("pk", flat=True)),
            set(LogEntry.objects.filter(user=user, event__isnull=False).values_list("event_id", flat=True)),
        )
        request._row_marks = marks
    saved, logged = marks
    if event.pk in logged:
        return WERE_THERE
    if not skip_saved and event.pk in saved:
        return SAVED
    return ""
