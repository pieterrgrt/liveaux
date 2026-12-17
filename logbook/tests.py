from datetime import datetime, timedelta
from urllib.parse import urlencode

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from events.models import Artist, Category, City, Event, Venue

from .models import LogEntry


def music():
    return Category.objects.get(slug="music")  # created by a migration


def local(*args):
    return timezone.make_aware(datetime(*args))


class LogbookTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw", display_name="Pieter")
        cls.other = User.objects.create_user("other@example.com", "pw")
        city = City.objects.create(name="Berlin", slug="berlin")
        cls.venue = Venue.objects.create(name="SO36", city=city)
        cls.past = Event.objects.create(category=music(), title="Punk Night", venue=cls.venue, starts_at=timezone.now() - timedelta(days=2))
        cls.future = Event.objects.create(category=music(), title="Next Week", venue=cls.venue, starts_at=timezone.now() + timedelta(days=7))

    def setUp(self):
        self.client.force_login(self.fan)

    def test_i_was_there(self):
        response = self.client.get(self.past.get_absolute_url())
        self.assertContains(response, "I was there")
        response = self.client.post(reverse("logbook:attended", args=[self.past.pk]))
        entry = LogEntry.objects.get()
        self.assertRedirects(response, entry.get_edit_url())
        # Pressing it twice doesn't make a second entry.
        self.client.post(reverse("logbook:attended", args=[self.past.pk]))
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertContains(self.client.get(self.past.get_absolute_url()), "You were there ✓")

    def test_cannot_log_future_event(self):
        self.assertNotContains(self.client.get(self.future.get_absolute_url()), "I was there")
        self.client.post(reverse("logbook:attended", args=[self.future.pk]))
        self.assertFalse(LogEntry.objects.exists())

    def test_rate_note_and_delete(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        self.client.post(entry.get_edit_url(), {"rating": "9", "note": "Loud and sweaty."})
        entry.refresh_from_db()
        self.assertEqual((entry.rating, entry.note), (9, "Loud and sweaty."))
        self.assertContains(self.client.get(reverse("logbook:mine")), "Loud and sweaty.")
        self.client.post(reverse("logbook:delete", args=[entry.pk]))
        self.assertFalse(LogEntry.objects.exists())

    def test_log_without_event(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.client.post(
            reverse("logbook:add"),
            {"title": "Friend's band", "venue_name": "Kneipe Eck", "city_name": "Berlin", "date": yesterday.isoformat(), "rating": "8", "note": ""},
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        entry = LogEntry.objects.get()
        self.assertIsNone(entry.event)
        self.assertEqual((entry.title, entry.day, entry.rating), ("Friend's band", yesterday, 8))
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(page, "Friend&#x27;s band")
        self.assertContains(page, "Kneipe Eck · Berlin")
        # Editing uses the same free form; deleting works too.
        self.client.post(entry.get_edit_url(), {"title": "Friend's band", "date": yesterday.isoformat(), "rating": "9"})
        entry.refresh_from_db()
        self.assertEqual((entry.rating, entry.venue_name), (9, ""))
        self.client.post(reverse("logbook:delete", args=[entry.pk]))
        self.assertFalse(LogEntry.objects.exists())

    def test_log_another_with_same_place_and_date(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.client.post(
            reverse("logbook:add"),
            {
                "title": "Friend's band",
                "venue_name": "Kneipe Eck",
                "city_name": "Berlin",
                "date": yesterday.isoformat(),
                "rating": "8",
                "note": "",
                "another": "1",
            },
        )
        expected = f"{reverse('logbook:add')}?{urlencode({'date': yesterday.isoformat(), 'venue': 'Kneipe Eck', 'city': 'Berlin'})}"
        self.assertRedirects(response, expected)
        entry = LogEntry.objects.get()
        self.assertEqual((entry.title, entry.day), ("Friend's band", yesterday))
        page = self.client.get(response.url)
        form = page.context["form"]
        self.assertEqual(form["venue_name"].value(), "Kneipe Eck")
        self.assertEqual(form["city_name"].value(), "Berlin")
        self.assertEqual(form["date"].value(), yesterday)
        # Title, rating and note are not carried over.
        self.assertFalse(form["title"].value())
        self.assertIsNone(form["rating"].value())
        self.assertFalse(form["note"].value())
        self.assertContains(page, 'name="another" value="1"')
        self.assertContains(page, "Add and log another")

    def test_log_another_leaves_empty_venue_and_city_out(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.client.post(
            reverse("logbook:add"),
            {"title": "Walk", "date": yesterday.isoformat(), "venue_name": "", "city_name": "", "another": "1"},
        )
        self.assertRedirects(response, f"{reverse('logbook:add')}?{urlencode({'date': yesterday.isoformat()})}")

    def test_add_ignores_invalid_or_future_prefill_date(self):
        for value in ("not-a-date", "20250101", (timezone.localdate() + timedelta(days=1)).isoformat()):
            page = self.client.get(reverse("logbook:add"), {"date": value, "venue": "SO36", "city": "Berlin"})
            form = page.context["form"]
            self.assertIsNone(form["date"].value(), value)
            self.assertEqual(form["venue_name"].value(), "SO36")
            self.assertEqual(form["city_name"].value(), "Berlin")
        # Without another, a valid post still goes to the log as before.
        response = self.client.post(
            reverse("logbook:add"),
            {"title": "Solo", "date": timezone.localdate().isoformat()},
        )
        self.assertRedirects(response, reverse("logbook:mine"))

    def test_add_has_no_log_another_button_when_editing(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        self.assertNotContains(self.client.get(entry.get_edit_url()), "Add and log another")

    def test_free_form_suggests_venues_and_cities(self):
        LogEntry.objects.create(user=self.fan, title="Jam", venue_name="Kneipe Eck", city_name="Leipzig", date=timezone.localdate())
        LogEntry.objects.create(user=self.other, title="Secret", venue_name="Someone Else's Flat", city_name="Utrecht", date=timezone.localdate())
        page = self.client.get(reverse("logbook:add"))
        self.assertContains(page, 'list="venue-suggestions"')
        self.assertContains(page, 'list="city-suggestions"')
        self.assertContains(page, '<option value="SO36">')
        self.assertContains(page, '<option value="Kneipe Eck">')
        self.assertContains(page, '<option value="Berlin">')
        self.assertContains(page, '<option value="Leipzig">')
        # Other people's free entries stay private.
        self.assertNotContains(page, "Someone Else")
        self.assertNotContains(page, "Utrecht")
        # The form for an event in the agenda has no venue field, so no suggestions.
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        self.assertNotContains(self.client.get(entry.get_edit_url()), "venue-suggestions")

    def test_free_entry_needs_title_and_past_date(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.client.post(reverse("logbook:add"), {"title": "", "date": "2025-01-01"})
        self.client.post(reverse("logbook:add"), {"title": "Soon", "date": tomorrow.isoformat()})
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(self.client.get(reverse("logbook:add")).status_code, 200)

    def test_free_and_event_entries_sorted_together(self):
        LogEntry.objects.create(user=self.fan, event=self.past)
        LogEntry.objects.create(user=self.fan, title="Older", date=timezone.localdate() - timedelta(days=30))
        LogEntry.objects.create(user=self.fan, title="Newest", date=timezone.localdate())
        titles = [e.display_title for e in self.client.get(reverse("logbook:mine")).context["entries"]]
        self.assertEqual(titles, ["Newest", "Punk Night", "Older"])
        self.assertEqual([e.display_title for e in self.fan.log_entries.all()[:2]], ["Newest", "Punk Night"])

    def test_rating_must_be_1_to_10(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        self.client.post(entry.get_edit_url(), {"rating": "11", "note": ""})
        entry.refresh_from_db()
        self.assertIsNone(entry.rating)

    def test_cannot_touch_someone_elses_entry(self):
        entry = LogEntry.objects.create(user=self.other, event=self.past, note="secret")
        self.assertEqual(self.client.get(entry.get_edit_url()).status_code, 404)
        self.assertEqual(self.client.post(reverse("logbook:delete", args=[entry.pk])).status_code, 404)
        self.assertTrue(LogEntry.objects.exists())

    def test_log_is_private_by_default(self):
        LogEntry.objects.create(user=self.fan, event=self.past, note="secret")
        self.assertFalse(self.fan.log_is_public)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("logbook:public", args=[self.fan.pk])).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("logbook:public_year", args=[self.fan.pk, self.past.starts_at.year])).status_code,
            404,
        )
        self.client.logout()
        self.assertEqual(self.client.get(reverse("logbook:public", args=[self.fan.pk])).status_code, 404)
        self.assertRedirects(
            self.client.get(reverse("logbook:mine")), f"{reverse('account_login')}?next={reverse('logbook:mine')}"
        )

    def test_public_log_hides_email(self):
        LogEntry.objects.create(user=self.fan, event=self.past, note="Great night")
        self.client.post(reverse("accounts:settings"), {"display_name": "Pieter", "log_is_public": "on"})
        self.client.logout()
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertContains(response, "Pieter")
        self.assertContains(response, "Great night")
        self.assertNotContains(response, "fan@example.com")
        self.assertNotContains(response, "Edit")

    def test_attended_needs_post_and_login(self):
        url = reverse("logbook:attended", args=[self.past.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.client.post(url), f"{reverse('account_login')}?next={url}")

    def test_dashboard_asks_about_saved_past_shows(self):
        self.past.saved_by.add(self.fan)
        self.assertContains(self.client.get(reverse("accounts:dashboard")), "Were you there?")
        LogEntry.objects.create(user=self.fan, event=self.past)
        self.assertNotContains(self.client.get(reverse("accounts:dashboard")), "Were you there?")


class YearTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw")
        city = City.objects.create(name="Berlin", slug="berlin")
        so36 = Venue.objects.create(name="SO36", city=city)
        lido = Venue.objects.create(name="Lido", city=city)
        molotow = Venue.objects.create(name="Molotow", city=City.objects.create(name="Hamburg", slug="hamburg"))
        band = Artist.objects.create(name="Die Ärzte")
        shows = [
            ("One", so36, local(2025, 3, 1, 20), 8),
            ("Two", so36, local(2025, 3, 20, 20), 6),
            ("Three", lido, local(2025, 7, 4, 20), None),
            ("Four", molotow, local(2025, 12, 31, 23, 30), 10),  # 22:30 UTC: still 2025 in Berlin
            ("Other year", so36, local(2024, 5, 1, 20), 7),
        ]
        for title, venue, starts_at, rating in shows:
            event = Event.objects.create(category=music(), title=title, venue=venue, starts_at=starts_at)
            event.artists.add(band)
            LogEntry.objects.create(user=cls.fan, event=event, rating=rating)

    def test_year_overview(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        stats = response.context["stats"]
        self.assertEqual(stats["count"], 4)
        self.assertEqual(stats["venue_count"], 3)
        self.assertEqual(stats["city_count"], 2)
        self.assertEqual(stats["average_rating"], 8.0)
        self.assertEqual([(c.slug, n) for c, n in stats["categories"]], [("music", 4)])
        self.assertEqual(stats["top_venues"][0][0], "SO36")
        self.assertEqual(stats["top_artists"][0][1], 4)
        self.assertEqual([e.event.title for e in stats["best"]], ["Four", "One", "Two"])
        self.assertEqual(stats["months"][2]["count"], 2)
        self.assertEqual(stats["months"][2]["percent"], 100)
        self.assertNotContains(response, "Other year")
        self.assertContains(response, 'href="/me/log/2024/"')

    def test_year_overview_with_free_entries(self):
        LogEntry.objects.create(user=self.fan, title="House party", venue_name="SO36", city_name="Berlin", date=datetime(2025, 3, 2).date(), rating=4)
        LogEntry.objects.create(user=self.fan, title="Lisbon gig", venue_name="Musicbox", city_name="Lisboa", date=datetime(2025, 8, 9).date())
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        stats = response.context["stats"]
        self.assertEqual(stats["count"], 6)
        self.assertEqual(stats["venue_count"], 4)
        self.assertEqual(stats["city_count"], 3)
        name, url, count = stats["top_venues"][0]
        self.assertEqual((name, count), ("SO36", 3))
        self.assertTrue(url)  # links to the venue page, also when a free entry counts with it
        self.assertEqual(stats["months"][2]["count"], 3)
        self.assertContains(response, "Lisbon gig")

    def test_empty_year(self):
        self.client.force_login(self.fan)
        self.assertContains(self.client.get(reverse("logbook:my_year", args=[2010])), "Nothing logged in 2010")

    def test_public_year(self):
        self.fan.log_is_public = True
        self.fan.save()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        self.assertContains(response, "A liveaux fan")
        self.assertEqual(self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2010])).status_code, 404)
