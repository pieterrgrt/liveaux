"""The contact form: the second quick way to reach us next to email (§ 5 DDG; CJEU C-298/07).

Open without an account. The message goes to CONTACT_EMAIL and isn't stored. The visitor gets no copy, so the
form can't be used to bother strangers. When sending fails, the page says so and keeps the text.
"""

import logging
import time

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.shortcuts import redirect, render

log = logging.getLogger(__name__)

PER_HOUR = 20  # everyone together, per web process
MESSAGE_MAX = 5000


class MessageField(forms.CharField):
    """A browser counts a line break as one character but sends two."""

    def to_python(self, value):
        return super().to_python(value.replace("\r\n", "\n") if isinstance(value, str) else value)


class ContactForm(forms.Form):
    name = forms.CharField(max_length=100, required=False, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    email = forms.EmailField(label="Email", max_length=254)
    message = MessageField(max_length=MESSAGE_MAX, widget=forms.Textarea(attrs={"rows": 8}))
    website = forms.CharField(required=False)  # hidden: only bots fill it in

    def shown_fields(self):
        return [field for field in self if field.name != "website"]


def _too_many():
    key = f"contact:{int(time.time() // 3600)}"
    cache.add(key, 0, 3600)
    return cache.incr(key) > PER_HOUR


def _send(data):
    """True when the message went out."""
    if not settings.EMAIL_CAN_SEND or _too_many():
        return False
    try:
        EmailMessage(
            "Contact form liveaux",
            f"From: {data['name'] or '(no name)'} <{data['email']}>\n\n{data['message']}\n",
            to=[settings.CONTACT_EMAIL],
            reply_to=[data["email"]],
        ).send()
    except (OSError, ValueError) as error:  # SMTPException is an OSError
        log.warning("Contact form: not sent: %s", error)
        return False
    return True


def contact(request):
    form = ContactForm(request.POST or None)
    status = 200
    if request.method == "POST":
        if form.is_valid():
            if form.cleaned_data["website"] or _send(form.cleaned_data):
                messages.success(request, "We got your message. We'll answer by email.")
                return redirect("contact")
            form.add_error(None, f"Your message wasn't sent. Try again later, or email {settings.CONTACT_EMAIL}.")
            status = 503
        else:
            status = 400
    return render(request, "contact.html", {"form": form, "contact_email": settings.CONTACT_EMAIL}, status=status)
