from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from . import views
from .contact import contact

urlpatterns = [
    path("", views.home, name="home"),
    path("live/", views.live, name="live"),
    path("aux/", views.aux, name="aux"),
    path("admin/", admin.site.urls),
    path("account/", include("allauth.urls")),
    path("", include("logbook.urls")),
    path("", include("library.urls")),
    path("", include("social.urls")),
    path("me/", include("accounts.urls")),
    path(
        "privacy/",
        TemplateView.as_view(template_name="privacy.html", extra_context={"contact_email": settings.CONTACT_EMAIL}),
        name="privacy",
    ),
    path("contact/", contact, name="contact"),
    path(
        "terms/",
        TemplateView.as_view(
            template_name="terms.html",
            extra_context={"contact_email": settings.CONTACT_EMAIL, "version": settings.TERMS_VERSION},
        ),
        name="terms",
    ),
    path(
        "impressum/",
        TemplateView.as_view(template_name="impressum.html", extra_context={"contact_email": settings.CONTACT_EMAIL}),
        name="impressum",
    ),
    path("", include("events.urls")),
]
