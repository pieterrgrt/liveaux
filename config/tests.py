import smtplib
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from events.grounds import Ground


class HealthTests(TestCase):
    def test_health_ok(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    @override_settings(SECURE_SSL_REDIRECT=True, ALLOWED_HOSTS=["liveaux.eu"])
    def test_health_skips_https_redirect_and_host_check(self):
        response = self.client.get("/health", HTTP_HOST="127.0.0.1:8001")
        self.assertEqual(response.status_code, 200)

    def test_health_reports_unreachable_database(self):
        with mock.patch("config.health.connection.cursor", side_effect=Exception("down")):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)


class RouteTests(TestCase):
    def test_home(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_home_links_icons(self):
        response = self.client.get("/")
        self.assertContains(response, 'rel="apple-touch-icon"')
        self.assertContains(response, "events/icons/icon.svg")
        self.assertContains(response, 'href="/manifest.webmanifest"')
        # Every page has the logo in the header and the footer, and both sides in the header.
        for page in (response, self.client.get("/live/")):
            self.assertContains(page, 'class="logo-e"', count=2)
            self.assertContains(page, 'href="/live/"')
            self.assertContains(page, 'href="/aux/"')

    def test_icons_at_the_root(self):
        for path, kind in [
            ("/favicon.ico", "image/"),
            ("/icon-192.png", "image/png"),
            ("/icon-512.png", "image/png"),
            ("/manifest.webmanifest", "application/manifest+json"),
        ]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertTrue(response["Content-Type"].startswith(kind), path)
            response.close()

    def test_home_has_every_hour_without_a_script(self):
        response = self.client.get("/")
        self.assertContains(response, 'class="hour-number"', count=12)
        self.assertContains(response, 'class="is-now"', count=1)
        self.assertContains(response, 'type="range"', count=1)

    def test_privacy(self):
        self.assertContains(self.client.get("/privacy/"), "Contabo GmbH")

    def test_impressum(self):
        self.assertContains(self.client.get("/impressum/"), "§ 5 DDG")
        self.assertContains(self.client.get("/privacy/"), 'href="/impressum/"')


    def test_terms(self):
        response = self.client.get("/terms/")
        self.assertContains(response, "privacy@liveaux.eu")
        for ground in Ground:  # every ground in an email points to a rule that is really there
            number = ground.label.split("(terms ")[1].rstrip(")")
            self.assertContains(response, f"{number} " if "." in number else f"<h2>{number}. ")
        self.assertContains(self.client.get("/"), 'href="/terms/"')


class AccessibilityTests(TestCase):
    def test_pages_say_which_language_they_are_in(self):
        self.assertContains(self.client.get("/"), '<html lang="en"', html=False)
        self.assertContains(self.client.get(reverse("impressum")), '<section lang="de">', html=False)

    def test_evening_slider_reads_the_time_before_the_script_runs(self):
        response = self.client.get("/")
        self.assertContains(response, 'aria-label="Time of the evening"')
        self.assertContains(response, 'aria-valuetext="23:00, Live: A club night"')

    def test_account_link_keeps_its_initial_out_of_the_visible_text(self):
        from accounts.models import User

        user = User.objects.create_user("demo@example.com", "pw")
        self.client.force_login(user)
        response = self.client.get("/")
        self.assertContains(response, 'aria-label="demo@example.com, your account"')
        self.assertContains(response, '<span class="avatar" aria-hidden="true" data-initial="D"></span>', html=False)

    def test_skip_link_lands_on_the_content(self):
        response = self.client.get("/")
        self.assertContains(response, '<a class="skip" href="#content">Skip to the content</a>', html=False)
        self.assertContains(response, '<main id="content" tabindex="-1"', html=False)


class ErrorPageTests(TestCase):
    def test_missing_page(self):
        response = self.client.get("/nothing-here/")
        self.assertContains(response, "There is no page at this address", status_code=404)
        self.assertContains(response, 'class="site-header"', status_code=404)

    def test_server_error_renders_without_a_request(self):
        from django.test import RequestFactory
        from django.views.defaults import server_error

        response = server_error(RequestFactory().get("/"))
        self.assertContains(response, "Something broke", status_code=500)

    def test_expired_form(self):
        from django.test import Client

        response = Client(enforce_csrf_checks=True).post("/account/login/", {})
        self.assertContains(response, "The form was too old", status_code=403)


class LinkPreviewTests(TestCase):
    """Pages people share have a title, a description and the liveaux share image (issue #16)."""

    def test_overview_and_agenda_pages_have_link_previews(self):
        from events.models import City

        city = City.objects.create(name="Berlin", slug="berlin")
        for url, title in [
            ("/", "liveaux"),
            ("/live/", "Out this week in Berlin"),
            ("/aux/", "Aux: your library at home"),
            ("/whats-on/", "What's on in Berlin"),
            (city.get_absolute_url(), "This week in Berlin"),
        ]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, f'<meta property="og:title" content="{title}">', html=False)
                self.assertContains(response, 'name="description"')
                self.assertContains(response, 'property="og:image" content="http://testserver/static/events/share')
                self.assertContains(response, '<meta property="og:image:width" content="1200">')
                self.assertContains(response, 'content="summary_large_image"')

    def test_share_image_is_1200_by_630(self):
        from pathlib import Path

        data = (Path(__file__).resolve().parent.parent / "events/static/events/share.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")), (1200, 630))


class ContactFormTests(TestCase):
    DATA = {"name": "Ada\r\nBcc: x@example.com", "email": "ada@example.com", "message": "Hello <b>there</b>"}

    def setUp(self):
        cache.clear()
        self.url = reverse("contact")

    def test_goes_to_the_contact_address_only(self):
        self.assertContains(self.client.get(self.url), 'name="message"')
        self.assertRedirects(self.client.post(self.url, self.DATA), self.url)
        [message] = mail.outbox
        self.assertEqual((message.to, message.reply_to), ([settings.CONTACT_EMAIL], ["ada@example.com"]))
        self.assertIn("Hello <b>there</b>", message.body)
        self.assertNotIn("x@example.com", str(message.message().items()))

    def test_line_breaks_count_once(self):
        text = "\r\n".join(["x" * 49] * 100)  # 4999 characters in the browser
        self.assertEqual(self.client.post(self.url, self.DATA | {"message": text}).status_code, 302)

    def test_invalid_or_bot_sends_nothing(self):
        for wrong in ({"email": "no"}, {"email": "a,x@example.com"}, {"email": "a@example.com\nBcc: b@example.com"}, {"message": " "}, {"message": "x" * 5001}):
            self.assertEqual(self.client.post(self.url, self.DATA | wrong).status_code, 400, wrong)
        self.client.post(self.url, self.DATA | {"website": "x"})
        self.assertEqual(mail.outbox, [])

    def test_failure_is_said_and_keeps_the_text(self):
        with mock.patch("config.contact.EmailMessage.send", side_effect=smtplib.SMTPException("down")):
            response = self.client.post(self.url, self.DATA)
        self.assertContains(response, settings.CONTACT_EMAIL, status_code=503)
        self.assertContains(response, "Hello &lt;b&gt;there&lt;/b&gt;", status_code=503)

    def test_hourly_limit(self):
        with mock.patch("config.contact.PER_HOUR", 1):
            self.client.post(self.url, self.DATA)
            self.assertEqual(self.client.post(self.url, self.DATA).status_code, 503)
        self.assertEqual(len(mail.outbox), 1)
