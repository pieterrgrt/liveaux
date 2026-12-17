from unittest import mock

from django.test import TestCase, override_settings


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
        # The front page is the logo, big, with the two ways in.
        self.assertContains(response, 'class="logo-e"', count=1)
        self.assertContains(response, 'href="/live/"')
        self.assertContains(response, 'href="/aux/"')
        # Every other page has the logo in the header and the footer.
        self.assertContains(self.client.get("/live/"), 'class="logo-e"', count=2)

    def test_privacy(self):
        self.assertEqual(self.client.get("/privacy/").status_code, 200)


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
