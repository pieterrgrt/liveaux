import csv
import io
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from events.models import Artist, Category, City, Event, Venue
from library.models import Item, MediaType, Play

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
        url = reverse("logbook:delete", args=[entry.pk])
        self.assertContains(self.client.get(entry.get_edit_url()), f'href="{url}"')
        page = self.client.get(url)
        self.assertContains(page, "Punk Night")
        self.assertContains(page, "SO36")
        self.assertTrue(LogEntry.objects.exists())  # looking removes nothing
        self.assertRedirects(self.client.post(url), reverse("logbook:mine"))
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
        self.assertContains(page, '<a href="?zaal=Kneipe%20Eck">Kneipe Eck</a> · Berlin')
        # Editing uses the same free form; deleting works too.
        self.client.post(entry.get_edit_url(), {"title": "Friend's band", "date": yesterday.isoformat(), "rating": "9"})
        entry.refresh_from_db()
        self.assertEqual((entry.rating, entry.venue_name), (9, ""))
        self.client.post(reverse("logbook:delete", args=[entry.pk]))
        self.assertFalse(LogEntry.objects.exists())

    def test_log_without_event_and_category(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        film = Category.objects.get(slug="film")
        response = self.client.post(
            reverse("logbook:add"),
            {"title": "Kinoabend", "category": film.pk, "date": yesterday.isoformat()},
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        entry = LogEntry.objects.get()
        self.assertEqual(entry.category, film)
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(page, '<span class="tag">Film</span>')
        # De formulieronde zonder soort werkt nog.
        self.client.post(reverse("logbook:add"), {"title": "Zonder soort", "category": "", "date": yesterday.isoformat()})
        self.assertIsNone(LogEntry.objects.get(title="Zonder soort").category)

    def test_export_csv(self):
        LogEntry.objects.create(user=self.fan, event=self.past, rating=8, note="Loud")
        LogEntry.objects.create(
            user=self.fan,
            title="Friend's band",
            venue_name="Kneipe Eck",
            city_name="Leipzig",
            date=timezone.localdate() - timedelta(days=5),
            rating=7,
            note="Free",
        )
        response = self.client.get(reverse("logbook:export_csv"))
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="liveaux-log.csv"')
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(
            list(rows[0].keys()),
            ["date", "date_end", "title", "category", "venue", "city", "rating", "note", "link", "with"],
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "Friend's band")
        self.assertEqual(rows[0]["category"], "")
        self.assertEqual((rows[0]["venue"], rows[0]["city"], rows[0]["rating"]), ("Kneipe Eck", "Leipzig", "7"))
        self.assertEqual(rows[1]["title"], "Punk Night")
        self.assertEqual(rows[1]["category"], "Music")
        self.assertEqual((rows[1]["venue"], rows[1]["city"]), ("SO36", "Berlin"))
        self.assertEqual((rows[1]["date"], rows[1]["rating"], rows[1]["note"]), (timezone.localtime(self.past.starts_at).date().isoformat(), "8", "Loud"))

    def test_export_csv_includes_link(self):
        LogEntry.objects.create(user=self.fan, event=self.past, link="https://www.ra.co/events/12")
        LogEntry.objects.create(user=self.fan, title="No link", date=timezone.localdate() - timedelta(days=3))
        response = self.client.get(reverse("logbook:export_csv"))
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual([row["link"] for row in rows], ["", "https://www.ra.co/events/12"])

    def test_link_on_entry(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        response = self.client.post(
            entry.get_edit_url(),
            {"rating": "9", "note": "Great", "link": "https://www.ra.co/events/12345?ticket=abc"},
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        entry.refresh_from_db()
        self.assertEqual(entry.link, "https://www.ra.co/events/12345?ticket=abc")
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(
            page,
            '<a href="https://www.ra.co/events/12345?ticket=abc" rel="noopener noreferrer nofollow ugc" target="_blank">ra.co</a>',
        )
        self.assertNotContains(page, ">https://www.ra.co/events/12345?ticket=abc</a>")

    def test_link_on_free_entry(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.client.post(
            reverse("logbook:add"),
            {"title": "Recital", "date": yesterday.isoformat(), "link": "https://example.org/review/very/long/address"},
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        self.assertEqual(LogEntry.objects.get().link, "https://example.org/review/very/long/address")
        self.assertContains(self.client.get(reverse("logbook:mine")), ">example.org</a>")

    def test_link_must_be_https(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past, link="https://ra.co/events/1")
        for bad in ("http://ra.co/events/2", "javascript:alert(1)", "data:text/html,hi"):
            with self.subTest(link=bad):
                response = self.client.post(entry.get_edit_url(), {"rating": "8", "link": bad})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Only https:// links are allowed.")
                entry.refresh_from_db()
                self.assertEqual(entry.link, "https://ra.co/events/1")
        # A free entry is checked the same way, and a bare address gets https://.
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.client.post(
            reverse("logbook:add"), {"title": "Bad link", "date": yesterday.isoformat(), "link": "javascript:alert(1)"}
        )
        self.assertContains(response, "Only https:// links are allowed.")
        self.assertFalse(LogEntry.objects.filter(title="Bad link").exists())
        self.client.post(reverse("logbook:add"), {"title": "Bare", "date": yesterday.isoformat(), "link": "ra.co/tickets"})
        self.assertEqual(LogEntry.objects.get(title="Bare").link, "https://ra.co/tickets")

    def test_companions_saved_shown_and_searched(self):
        entry = LogEntry.objects.create(user=self.fan, event=self.past)
        response = self.client.post(entry.get_edit_url(), {"rating": "9", "note": "Loud.", "companions": "Anna, Ben"})
        self.assertRedirects(response, reverse("logbook:mine"))
        entry.refresh_from_db()
        self.assertEqual(entry.companions, "Anna, Ben")
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(page, '<p class="row-sub">With Anna, Ben</p>')
        # The label on both forms is "With", without extra help text.
        edit_page = self.client.get(entry.get_edit_url())
        self.assertContains(edit_page, '>With <span class="optional">optional</span></label>')
        self.assertContains(self.client.get(reverse("logbook:add")), '>With <span class="optional">optional</span></label>')
        # A free entry saves it too.
        yesterday = timezone.localdate() - timedelta(days=1)
        self.client.post(
            reverse("logbook:add"),
            {"title": "Kinoabend", "date": yesterday.isoformat(), "companions": "Clara"},
        )
        self.assertEqual(LogEntry.objects.get(title="Kinoabend").companions, "Clara")
        # Search finds an entry by companions, case doesn't matter.
        found = self.client.get(reverse("logbook:mine"), {"q": "anna"})
        self.assertEqual([e.display_title for e in found.context["entries"]], ["Punk Night"])
        found = self.client.get(reverse("logbook:mine"), {"q": "ANNA"})
        self.assertEqual([e.display_title for e in found.context["entries"]], ["Punk Night"])
        found = self.client.get(reverse("logbook:mine"), {"q": "clara"})
        self.assertEqual([e.display_title for e in found.context["entries"]], ["Kinoabend"])

    def test_companions_stay_private(self):
        LogEntry.objects.create(
            user=self.fan,
            title="Play",
            date=timezone.localdate() - timedelta(days=1),
            companions="Anna, Ben",
        )
        self.fan.log_is_public = True
        self.fan.save()
        year = (timezone.localdate() - timedelta(days=1)).year
        # Own log shows it; public log, public year and all-years page don't.
        self.assertContains(self.client.get(reverse("logbook:mine")), "With Anna, Ben")
        self.client.logout()
        public = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertContains(public, "Play")
        self.assertNotContains(public, "Anna, Ben")
        public_year = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, year]))
        self.assertContains(public_year, "Play")
        self.assertNotContains(public_year, "Anna, Ben")
        public_all = self.client.get(reverse("logbook:public_all", args=[self.fan.pk]))
        self.assertNotContains(public_all, "Anna, Ben")

    def test_public_log_shows_link_domain(self):
        LogEntry.objects.create(user=self.fan, event=self.past, link="https://www.ra.co/events/123456789")
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertContains(
            response,
            '<a href="https://www.ra.co/events/123456789" rel="noopener noreferrer nofollow ugc" target="_blank">ra.co</a>',
        )
        self.assertNotContains(response, ">https://www.ra.co/events/123456789</a>")

    def test_hidden_event_takes_its_link_out_of_the_public_log(self):
        from social import moderation

        LogEntry.objects.create(user=self.fan, event=self.past, link="https://ra.co/events/secret-ticket")
        LogEntry.objects.create(
            user=self.fan,
            title="Still public",
            date=timezone.localtime(self.past.starts_at).date(),
        )
        self.fan.log_is_public = True
        self.fan.save()
        staff = User.objects.create_superuser("staff@example.com", "pw")
        moderation.hide(self.past, staff, "It never happened.")
        self.client.logout()
        public = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertEqual(public.status_code, 200)
        self.assertNotContains(public, "ra.co")
        self.assertNotContains(public, "secret-ticket")
        public_year = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, timezone.localtime(self.past.starts_at).year]))
        self.assertContains(public_year, "Still public")
        self.assertNotContains(public_year, "ra.co")
        self.assertNotContains(public_year, "secret-ticket")
        self.client.force_login(self.fan)
        self.assertContains(self.client.get(reverse("logbook:mine")), "ra.co")

    def test_export_csv_category_of_free_entry(self):
        LogEntry.objects.create(user=self.fan, title="Kinoabend", category=Category.objects.get(slug="film"), date=timezone.localdate())
        text = self.client.get(reverse("logbook:export_csv")).content.decode()
        self.assertEqual(next(csv.DictReader(io.StringIO(text)))["category"], "Film")

    def test_export_csv_needs_login(self):
        self.client.logout()
        url = reverse("logbook:export_csv")
        self.assertRedirects(self.client.get(url), f"{reverse('account_login')}?next={url}")

    def test_export_csv_only_own_entries(self):
        LogEntry.objects.create(user=self.fan, event=self.past, note="mine")
        LogEntry.objects.create(user=self.other, title="Someone else's", date=timezone.localdate(), note="theirs")
        text = self.client.get(reverse("logbook:export_csv")).content.decode()
        self.assertIn("mine", text)
        self.assertNotIn("theirs", text)
        self.assertNotIn("Someone else", text)

    def test_free_form_prefills_venue_and_city(self):
        url = reverse("logbook:add")
        response = self.client.get(f"{url}?venue=SO36&city=Berlin&title=Tomorrow&note=Secret")
        self.assertContains(response, 'value="SO36"')
        self.assertContains(response, 'value="Berlin"')
        # Other keys are ignored.
        self.assertNotContains(response, 'value="Tomorrow"')
        self.assertNotContains(response, "Secret")

    def test_free_form_truncates_prefill(self):
        response = self.client.get(f"{reverse('logbook:add')}?venue={'a' * 250}&city={'b' * 150}")
        self.assertContains(response, f'value="{"a" * 200}"')
        self.assertNotContains(response, "a" * 201)
        self.assertContains(response, f'value="{"b" * 100}"')
        self.assertNotContains(response, "b" * 101)

    def test_log_another_evening_link_on_free_entry(self):
        entry = LogEntry.objects.create(user=self.fan, title="Jam", venue_name="SO36", city_name="Berlin", date=timezone.localdate())
        page = self.client.get(entry.get_edit_url())
        self.assertContains(page, f'href="{reverse("logbook:add")}?venue=SO36&amp;city=Berlin"')
        self.assertContains(page, "Log another evening here")
        # No link for an entry without a venue or for an event in the agenda.
        no_venue = LogEntry.objects.create(user=self.fan, title="Walk", date=timezone.localdate())
        self.assertNotContains(self.client.get(no_venue.get_edit_url()), "Log another evening here")
        event_entry = LogEntry.objects.create(user=self.fan, event=self.past)
        self.assertNotContains(self.client.get(event_entry.get_edit_url()), "Log another evening here")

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

    def test_search_own_log(self):
        LogEntry.objects.create(user=self.fan, event=self.past)
        LogEntry.objects.create(
            user=self.fan, title="House party", venue_name="SO36", city_name="Berlin", date=timezone.localdate()
        )
        LogEntry.objects.create(
            user=self.fan, title="Lisbon gig", venue_name="Musicbox", city_name="Lisboa", date=datetime(2020, 8, 9).date()
        )
        url = reverse("logbook:mine")
        response = self.client.get(url, {"q": "o36"})
        self.assertEqual([e.display_title for e in response.context["entries"]], ["House party", "Punk Night"])
        self.assertEqual(response.context["q"], "o36")
        # Years come from all entries, so the year chips stay.
        self.assertContains(response, 'href="/me/log/2020/"')
        self.assertContains(response, 'name="q" value="o36"')
        self.assertContains(response, "Clear")
        # Case doesn't matter; the note is searched too.
        self.assertContains(self.client.get(url, {"q": "MUSICBOX"}), "Lisbon gig")
        LogEntry.objects.filter(title="Lisbon gig").update(note="Great sound")
        response = self.client.get(url, {"q": "GREAT SOUND"})
        self.assertEqual([e.display_title for e in response.context["entries"]], ["Lisbon gig"])
        # No result shows the empty text and no entries.
        response = self.client.get(url, {"q": "zzzznothing"})
        self.assertContains(response, "Nothing in your log matches “zzzznothing”.")
        self.assertFalse(response.context["entries"])

    def test_search_ignored_on_public_log(self):
        LogEntry.objects.create(user=self.fan, event=self.past)
        LogEntry.objects.create(
            user=self.fan, title="Lisbon gig", venue_name="Musicbox", date=timezone.localdate()
        )
        self.fan.log_is_public = True
        self.fan.save()
        self.client.force_login(self.other)
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]), {"q": "musicbox"})
        self.assertEqual(len(response.context["entries"]), 2)
        self.assertContains(response, "Punk Night")
        self.assertContains(response, "Lisbon gig")
        self.assertNotContains(response, 'name="q"')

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


class DuplicateEntryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("dup@example.com", "pw")
        cls.other = User.objects.create_user("other-dup@example.com", "pw")

    def setUp(self):
        self.client.force_login(self.fan)
        self.day = timezone.localdate() - timedelta(days=1)

    def add(self, title="Kneipe night", venue="Kneipe Eck", day=None, **extra):
        data = {"title": title, "venue_name": venue, "city_name": "Berlin", "date": (day or self.day).isoformat()}
        data.update(extra)
        return self.client.post(reverse("logbook:add"), data)

    def test_duplicate_warns_and_is_not_saved(self):
        self.assertRedirects(self.add(), reverse("logbook:mine"))
        entry = LogEntry.objects.get()
        response = self.add(rating="8")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You already logged this on")
        self.assertContains(response, f'href="{entry.get_edit_url()}"')
        self.assertContains(response, "Save anyway")
        self.assertContains(response, 'name="confirm_duplicate" value="1"')
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_confirm_duplicate_saves(self):
        self.add()
        response = self.add(confirm_duplicate="1")
        self.assertRedirects(response, reverse("logbook:mine"))
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_confirm_duplicate_with_another_opens_the_next_form(self):
        self.add()
        response = self.add(another="1")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You already logged this on")
        self.assertEqual(LogEntry.objects.count(), 1)
        response = self.add(another="1", confirm_duplicate="1")
        expected = f"{reverse('logbook:add')}?{urlencode({'date': self.day.isoformat(), 'venue': 'Kneipe Eck', 'city': 'Berlin'})}"
        self.assertRedirects(response, expected)
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_case_insensitive_duplicate(self):
        self.add(title="Kneipe Night", venue="Kneipe Eck")
        self.assertContains(self.add(title="kneipe night", venue="kneipe eck"), "You already logged this on")
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_other_day_venue_or_user_does_not_warn(self):
        self.add()
        self.assertRedirects(self.add(day=self.day - timedelta(days=1)), reverse("logbook:mine"))
        self.assertRedirects(self.add(venue="Lido"), reverse("logbook:mine"))
        self.assertEqual(self.fan.log_entries.count(), 3)
        self.client.force_login(self.other)
        self.assertRedirects(self.add(), reverse("logbook:mine"))
        self.assertEqual(self.other.log_entries.count(), 1)
        self.assertEqual(self.fan.log_entries.count(), 3)

    def test_multiday_and_another_day_at_the_same_place(self):
        self.assertRedirects(
            self.add(title="Festival", day=date(2025, 8, 12), date_end="2025-08-14"),
            reverse("logbook:mine"),
        )
        self.assertRedirects(self.add(title="Festival", day=date(2025, 8, 13)), reverse("logbook:mine"))
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_edit_without_change_does_not_warn(self):
        entry = LogEntry.objects.create(user=self.fan, title="Band", venue_name="SO36", date=self.day)
        # Another entry with the same title, venue and date doesn't matter when none of those change.
        LogEntry.objects.create(user=self.fan, title="band", venue_name="so36", date=self.day)
        response = self.client.post(
            entry.get_edit_url(), {"title": "Band", "venue_name": "SO36", "date": self.day.isoformat(), "rating": "9"}
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        entry.refresh_from_db()
        self.assertEqual(entry.rating, 9)

    def test_edit_to_duplicate_warns_until_confirmed(self):
        first = LogEntry.objects.create(user=self.fan, title="Band", venue_name="SO36", date=self.day)
        second = LogEntry.objects.create(
            user=self.fan, title="Play", venue_name="Lido", date=self.day - timedelta(days=1)
        )
        data = {"title": "Play", "venue_name": "Lido", "date": (self.day - timedelta(days=1)).isoformat()}
        response = self.client.post(first.get_edit_url(), {**data, "rating": "7"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You already logged this on")
        self.assertContains(response, f'href="{second.get_edit_url()}"')
        first.refresh_from_db()
        self.assertEqual((first.title, first.venue_name, first.date), ("Band", "SO36", self.day))
        response = self.client.post(first.get_edit_url(), {**data, "confirm_duplicate": "1"})
        self.assertRedirects(response, reverse("logbook:mine"))
        first.refresh_from_db()
        self.assertEqual((first.title, first.venue_name, first.date), ("Play", "Lido", self.day - timedelta(days=1)))


class ImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw")
        cls.other = User.objects.create_user("other@example.com", "pw")

    def setUp(self):
        self.client.force_login(self.fan)

    def check(self, text, name="log.csv"):
        """The first step: upload a file and see what will happen."""
        return self.client.post(
            reverse("logbook:import"),
            {"file": SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/csv")},
        )

    def confirm(self, checked):
        return self.client.post(reverse("logbook:import"), {"confirm": checked.context["plan_id"]})

    def upload(self, text):
        """Both steps, or only the first when there is nothing to confirm."""
        response = self.check(text)
        return self.confirm(response) if response.context and response.context.get("plan_id") else response

    def test_valid_rows_become_free_entries(self):
        response = self.upload(
            "\ufeff Date , TITLE ,category,Venue,City,Rating,Note,other\n"
            "2025-03-01,Punk Night,music,SO36,Berlin,8,Loud,fine\n"
            "2025-04-02,Play,,,Leipzig,11,,skip rating\n"
        )
        self.assertRedirects(response, reverse("logbook:mine"))
        entries = list(self.fan.log_entries.order_by("date"))
        self.assertEqual(len(entries), 2)
        first, second = entries
        self.assertIsNone(first.event)
        self.assertEqual(
            (first.title, first.venue_name, first.city_name, first.date.isoformat(), first.rating, first.note),
            ("Punk Night", "SO36", "Berlin", "2025-03-01", 8, "Loud"),
        )
        self.assertEqual((second.title, second.rating, second.note), ("Play", None, ""))
        self.assertFalse(self.other.log_entries.exists())

    def test_truncates_long_fields(self):
        self.upload(
            "date,title,venue,city,note\n"
            f"2025-03-01,{'t' * 250},{'v' * 250},{'c' * 150},{'n' * 300}\n"
        )
        entry = LogEntry.objects.get()
        self.assertEqual(
            (len(entry.title), len(entry.venue_name), len(entry.city_name), len(entry.note)),
            (200, 200, 100, 280),
        )

    def test_skips_bad_rows(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        response = self.upload(
            "date,title\n"
            f"{tomorrow},Tomorrow\n"
            "2025-13-40,Bad date\n"
            ",No date\n"
            "2025-03-01,\n"
            "2025-03-02,Fine\n"
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("logbook:mine"))
        self.assertEqual([e.title for e in self.fan.log_entries.all()], ["Fine"])
        self.assertContains(self.client.get(reverse("logbook:mine")), "Import done: 1 added, 4 skipped.")

    def test_importing_twice_adds_nothing(self):
        text = "date,title\n2025-03-01,Punk Night\n2025-04-02,Friend's Band\n"
        self.upload(text)
        self.upload(text)
        self.assertEqual(self.fan.log_entries.count(), 2)
        # An entry already in the log, with different capitals, is skipped too.
        LogEntry.objects.create(user=self.fan, title="PUNK NIGHT", date=datetime(2025, 5, 5).date())
        self.upload("date,title\n2025-05-05,punk night\n")
        self.assertEqual(self.fan.log_entries.count(), 3)

    def test_reimport_does_not_double_agenda_entries(self):
        category = Category.objects.get(slug="music")
        venue = Venue.objects.create(name="SO36", city=City.objects.get_or_create(name="Berlin")[0])
        event = Event.objects.create(category=category, venue=venue, title="Punk Night", starts_at=local(2025, 3, 1, 20))
        LogEntry.objects.create(user=self.fan, event=event)
        self.upload("date,title\n2025-03-01,punk night\n")
        self.assertEqual(self.fan.log_entries.count(), 1)

    def test_oversized_cell_shows_error(self):
        response = self.upload(f"date,title\n2025-03-01,{'x' * 200_000}\n")
        self.assertContains(response, "recognise this file")
        self.assertFalse(self.fan.log_entries.exists())

    def test_unrecognised_file_shows_error(self):
        response = self.upload("name,year\nFilm,2001\n")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "liveaux doesn&#x27;t recognise this file. It needs at least the columns date and title.")
        self.assertFalse(self.fan.log_entries.exists())

    def test_import_needs_login(self):
        self.client.logout()
        url = reverse("logbook:import")
        self.assertRedirects(self.client.get(url), f"{reverse('account_login')}?next={url}")
        self.assertRedirects(self.upload("date,title\n2025-03-01,Punk Night\n"), f"{reverse('account_login')}?next={url}")
        self.assertFalse(LogEntry.objects.exists())

    def test_import_goes_to_logged_in_user_only(self):
        LogEntry.objects.create(user=self.other, title="Theirs", date=datetime(2025, 1, 1).date())
        self.upload("date,title\n2025-03-01,Mine\n")
        self.assertEqual([e.title for e in self.fan.log_entries.all()], ["Mine"])
        self.assertEqual([e.title for e in self.other.log_entries.all()], ["Theirs"])

    def test_import_page_has_link_on_own_log_only(self):
        self.fan.log_is_public = True
        self.fan.save()
        self.assertContains(self.client.get(reverse("logbook:mine")), reverse("logbook:import"))
        page = self.client.get(reverse("logbook:import"))
        self.assertContains(page, "Your log")
        self.assertContains(page, 'enctype="multipart/form-data"')
        self.assertContains(page, "<code>YYYY-MM-DD</code>")
        self.assertContains(page, "<code>category</code>")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse("logbook:public", args=[self.fan.pk])), reverse("logbook:import"))

    def test_check_saves_nothing_until_confirmed(self):
        checked = self.check("date,title\n2025-03-01,One\n2025-03-02,Two\nsoon,Three\n")
        self.assertContains(checked, "2 new · 0 already in your log · 1 can't be read")
        self.assertContains(checked, "Import 2 entries")
        self.assertEqual(LogEntry.objects.count(), 0)
        self.assertRedirects(self.confirm(checked), reverse("logbook:mine"))
        self.assertEqual(self.fan.log_entries.count(), 2)
        self.assertNotIn("log_import", self.client.session)

    def test_confirm_twice_adds_nothing_double(self):
        checked = self.check("date,title\n2025-03-01,One\n")
        plan = self.client.session["log_import"]
        self.confirm(checked)
        response = self.confirm(checked)
        self.assertRedirects(response, reverse("logbook:import"))
        # Two requests at the same moment both still see the plan.
        session = self.client.session
        session["log_import"] = plan
        session.save()
        self.confirm(checked)
        self.assertContains(self.client.get(reverse("logbook:mine")), "Import done: 0 added, 1 skipped.")
        self.assertEqual(self.fan.log_entries.count(), 1)

    def test_confirm_without_a_plan(self):
        response = self.client.post(reverse("logbook:import"), {"confirm": "x"}, follow=True)
        self.assertRedirects(response, reverse("logbook:import"))
        self.assertContains(response, "There is no import to confirm.")
        self.assertFalse(LogEntry.objects.exists())

    def test_confirm_only_the_file_that_was_shown(self):
        first = self.check("date,title\n2025-03-01,First\n")
        self.check("date,title\n2025-03-01,Second\n")
        self.assertRedirects(self.confirm(first), reverse("logbook:import"))
        self.assertFalse(LogEntry.objects.exists())

    def test_opening_the_form_drops_the_plan(self):
        self.check("date,title\n2025-03-01,One\n")
        self.client.get(reverse("logbook:import"))
        self.assertNotIn("log_import", self.client.session)

    def test_confirm_checks_the_log_again(self):
        checked = self.check("date,title\n2025-03-01,One\n2025-03-02,Two\n")
        LogEntry.objects.create(user=self.fan, title="one", date=datetime(2025, 3, 1).date())
        self.confirm(checked)
        self.assertEqual(sorted(e.title for e in self.fan.log_entries.all()), ["Two", "one"])

    def test_reason_for_every_skipped_row(self):
        LogEntry.objects.create(user=self.fan, title="Known", date=datetime(2025, 3, 1).date())
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        checked = self.check(
            "date,title\n"
            "2025-03-01,known\n"
            "03/14/2025,Month first\n"
            "\n"
            f"{tomorrow},Tomorrow\n"
            "2025-03-02,\n"
            ",Undated\n"
            "2025-03-03,Twice\n"
            "2025-03-03,twice\n"
        )
        self.assertEqual(
            [(row["number"], row["status"], row["reason"]) for row in checked.context["problems"]],
            [
                (2, "duplicate", "already in your log"),
                (3, "invalid", "date not recognised"),
                (5, "invalid", "date is in the future"),
                (6, "invalid", "no title"),
                (7, "invalid", "no date"),
                (9, "duplicate", "same day and title as an earlier row"),
            ],
        )
        self.assertContains(checked, "03/14/2025 · date not recognised")
        self.assertContains(checked, "Import 1 entry<")

    def test_nothing_new_has_no_confirm_button(self):
        checked = self.check("date,title\nsoon,Show\n")
        self.assertContains(checked, "There is nothing new in this file.")
        self.assertNotContains(checked, 'name="confirm"')
        self.assertNotIn("log_import", self.client.session)

    def test_separators(self):
        for separator in ",;\t":
            with self.subTest(separator=separator):
                LogEntry.objects.all().delete()
                rows = [["date", "title", "city", "note"], ["2025-03-01", "Night, day; dawn", "Berlin", 'Said "hi"']]
                out = io.StringIO()
                csv.writer(out, delimiter=separator).writerows(rows)
                self.upload(out.getvalue())
                entry = LogEntry.objects.get()
                self.assertEqual((entry.title, entry.city_name, entry.note), ("Night, day; dawn", "Berlin", 'Said "hi"'))

    def test_date_notations(self):
        self.upload("date;title\n2025-03-04;A\n04-03-2025;B\n04.03.2025;C\n4/3/2025;D\n")
        self.assertEqual(
            [(e.title, e.date.isoformat()) for e in self.fan.log_entries.order_by("title")],
            [(title, "2025-03-04") for title in "ABCD"],
        )

    def test_category_by_name(self):
        count = Category.objects.count()
        self.upload(f"date,title,category\n2025-03-01,Known,{music().name.upper()}\n2025-03-02,Unknown,Circus maximus\n")
        self.assertEqual(
            {e.title: e.category for e in self.fan.log_entries.all()}, {"Known": music(), "Unknown": None}
        )
        self.assertEqual(Category.objects.count(), count)

    def test_export_and_import_again(self):
        venue = Venue.objects.create(name="SO36", city=City.objects.get_or_create(name="Berlin")[0])
        event = Event.objects.create(category=music(), venue=venue, title="Punk Night", starts_at=local(2025, 3, 1, 20))
        LogEntry.objects.create(user=self.fan, event=event, rating=9)
        LogEntry.objects.create(
            user=self.fan, title="Friend's Band; live", category=music(), venue_name="Kitchen", city_name="Köln",
            date=datetime(2025, 4, 2).date(), rating=7, note='Loud, "very"\nlate',
            link="https://www.ra.co/events/42",
        )
        url = reverse("logbook:export_csv")
        exported = self.client.get(url).content
        self.fan.log_entries.all().delete()
        self.upload(exported.decode("utf-8"))
        self.assertEqual(self.fan.log_entries.count(), 2)
        self.assertEqual(self.client.get(url).content, exported)

    def test_import_with_column_and_without(self):
        self.upload("date,title,with\n2025-03-01,With them,\"Anna, Ben\"\n2025-03-02,Without\n")
        self.assertEqual(
            {e.title: e.companions for e in self.fan.log_entries.all()},
            {"With them": "Anna, Ben", "Without": ""},
        )
        # An old export without the column still imports.
        self.upload("date,title,category,venue,city,rating,note,link\n2025-03-03,Old file,music,SO36,Berlin,8,Loud,\n")
        entry = LogEntry.objects.get(title="Old file")
        self.assertEqual((entry.companions, entry.note), ("", "Loud"))

    def test_export_contains_with(self):
        LogEntry.objects.create(user=self.fan, title="Play", date=datetime(2025, 3, 1).date(), companions="Anna, Ben")
        text = self.client.get(reverse("logbook:export_csv")).content.decode()
        row = next(csv.DictReader(io.StringIO(text)))
        self.assertEqual(row["with"], "Anna, Ben")

    def test_import_link_only_when_https(self):
        self.upload(
            "date,title,link\n"
            "2025-03-01,Good,https://www.ra.co/events/1\n"
            "2025-03-02,Http,http://ra.co/events/2\n"
            "2025-03-03,Script,javascript:alert(1)\n"
        )
        self.assertEqual(
            {e.title: e.link for e in self.fan.log_entries.all()},
            {"Good": "https://www.ra.co/events/1", "Http": "", "Script": ""},
        )

    def test_nul_characters_are_dropped(self):
        self.upload("date,title,note\n2025-03-01,Punk\x00 Night,a\x00b\n")
        entry = LogEntry.objects.get()
        self.assertEqual((entry.title, entry.note), ("Punk Night", "ab"))

    def test_broken_files_show_the_form_again(self):
        for content in (b"", b"\n\n", b"\xff\xfe\x00d", b"\x00\x01\x02", b'"date;title', b"date,title\r2025-03-01,A\r"):
            with self.subTest(content=content):
                response = self.client.post(
                    reverse("logbook:import"), {"file": SimpleUploadedFile("log.csv", content, content_type="text/csv")}
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)

    def test_large_file(self):
        lines = [f"no date,Bad {n}" for n in range(30)] + [f"2025-03-01,Good {n}" for n in range(4971)]
        checked = self.check("date,title\n" + "\n".join(lines) + "\n")
        self.assertContains(checked, "Import 4970 entries")
        self.assertContains(checked, "Only the first 5000 rows of the file were read.")
        self.assertContains(checked, "date not recognised", count=20)
        self.assertContains(checked, "first 20 of 30")
        self.confirm(checked)
        self.assertEqual(self.fan.log_entries.count(), 4970)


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

    def test_top_cities(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertEqual(response.context["stats"]["top_cities"], [("Berlin", 3), ("Hamburg", 1)])
        self.assertContains(response, '<h2 class="month-heading">Cities</h2>')

    def test_top_cities_merges_case_and_hides_single_city(self):
        user = User.objects.create_user("cities@example.com", "pw")
        LogEntry.objects.create(user=user, title="A", city_name="Berlin", date=datetime(2026, 6, 2).date())
        LogEntry.objects.create(user=user, title="B", city_name="berlin", date=datetime(2026, 6, 1).date())
        self.client.force_login(user)
        stats = self.client.get(reverse("logbook:my_year", args=[2026])).context["stats"]
        self.assertEqual(stats["city_count"], 1)
        self.assertEqual(stats["top_cities"], [("Berlin", 2)])

        LogEntry.objects.create(user=user, title="C", city_name="Berlin", date=datetime(2026, 6, 3).date())
        response = self.client.get(reverse("logbook:my_year", args=[2026]))
        self.assertNotContains(response, '<h2 class="month-heading">Cities</h2>')

    def test_year_overview_counts_free_entry_category(self):
        film = Category.objects.get(slug="film")
        event = Event.objects.create(
            category=film, title="Filmfest", venue=Venue.objects.first(), starts_at=local(2025, 6, 2, 20)
        )
        LogEntry.objects.create(user=self.fan, event=event)
        LogEntry.objects.create(user=self.fan, title="Openluchtfilm", category=film, date=datetime(2025, 6, 1).date())
        self.client.force_login(self.fan)
        stats = self.client.get(reverse("logbook:my_year", args=[2025])).context["stats"]
        self.assertEqual([(c.slug, n) for c, n in stats["categories"]], [("music", 4), ("film", 2)])

    def test_empty_year(self):
        self.client.force_login(self.fan)
        self.assertContains(self.client.get(reverse("logbook:my_year", args=[2010])), "Nothing logged in 2010")

    def test_year_calendar_marks_logged_days(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        stats = response.context["stats"]
        self.assertEqual(len(stats["calendar_months"]), 12)
        self.assertEqual([m["name"] for m in stats["calendar_months"][:3]], ["January", "February", "March"])
        months = stats["calendar_months"]
        marked = {
            (month["number"], cell["day"]): cell["count"]
            for month in months
            for week in month["weeks"]
            for cell in week
            if cell and cell["has_log"]
        }
        self.assertEqual(marked, {(3, 1): 1, (3, 20): 1, (7, 4): 1, (12, 31): 1})
        # A Monday-first calendar: March 2025 starts on Saturday, so the first row has five empty days.
        self.assertEqual(months[2]["weeks"][0][:5], [None] * 5)
        self.assertEqual(months[2]["weeks"][0][5]["day"], 1)
        self.assertContains(response, '<h2 class="month-heading">Calendar</h2>')
        self.assertEqual(response.content.count(b'<table class="calendar-month">'), 12)
        self.assertContains(response, "<caption>March</caption>")
        self.assertContains(response, 'title="1 March: 1 entry"')
        self.assertContains(response, 'class="has-log" title="20 March: 1 entry"')
        self.assertContains(response, 'title="31 December: 1 entry"')

    def test_year_calendar_marks_every_day_of_a_multiday_entry(self):
        LogEntry.objects.create(user=self.fan, title="Festival", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        LogEntry.objects.create(user=self.fan, title="Between", date=date(2025, 8, 13))
        LogEntry.objects.create(user=self.fan, title="Countdown", date=date(2025, 12, 31), date_end=date(2026, 1, 2))
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        august = response.context["stats"]["calendar_months"][7]
        marked = {
            cell["day"]: cell["count"]
            for week in august["weeks"]
            for cell in week
            if cell and cell["has_log"]
        }
        self.assertEqual(marked, {12: 1, 13: 2, 14: 1})
        self.assertContains(response, 'title="12 August: 1 entry"')
        self.assertContains(response, 'title="13 August: 2 entries"')
        self.assertContains(response, 'title="14 August: 1 entry"')
        # The part after New Year is not in the 2025 calendar.
        self.assertNotContains(response, "1 January: 1 entry")
        self.assertNotContains(response, "2 January: 1 entry")

    def test_year_calendar_absent_without_entries(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2010]))
        self.assertEqual(response.context["stats"]["calendar_months"], [])
        self.assertNotContains(response, "Calendar")

    def test_public_year_calendar_leaves_hidden_events_out(self):
        hidden = Event.objects.create(
            category=music(), title="Hidden", venue=Venue.objects.get(name="SO36"), starts_at=local(2025, 6, 1, 20), is_hidden=True
        )
        LogEntry.objects.create(user=self.fan, event=hidden)
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        june = response.context["stats"]["calendar_months"][5]
        marked = {
            cell["day"]
            for week in june["weeks"]
            for cell in week
            if cell and cell["has_log"]
        }
        self.assertEqual(marked, set())
        self.assertNotContains(response, "1 June:")
        self.assertContains(response, 'title="1 March: 1 entry"')

    def test_public_year(self):
        self.fan.log_is_public = True
        self.fan.save()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        self.assertContains(response, "A liveaux fan")
        self.assertEqual(self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2010])).status_code, 404)

    def test_home_check_ins_on_own_year(self):
        item = Item.objects.create(media_type=MediaType.GAME, title="Hades", created_by=self.fan)
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 2, 1, 20))
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 9, 1, 20))
        Play.objects.create(user=self.fan, item=item, played_at=local(2023, 6, 1, 20))
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertEqual(response.context["home_count"], 2)
        self.assertContains(response, 'href="/me/diary/"')
        self.assertContains(response, "2 check-ins at home")
        # A year without log entries still shows the line above the empty note.
        response = self.client.get(reverse("logbook:my_year", args=[2023]))
        self.assertContains(response, "1 check-in at home")
        self.assertContains(response, "Nothing logged in 2023")

    def test_no_home_line_without_check_ins(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertEqual(response.context["home_count"], 0)
        self.assertNotContains(response, "at home")

    def test_public_year_never_shows_home_check_ins(self):
        item = Item.objects.create(media_type=MediaType.GAME, title="Hades", created_by=self.fan)
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 2, 1, 20))
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        self.assertContains(response, "A liveaux fan")
        self.assertIsNone(response.context["home_count"])
        self.assertNotContains(response, "at home")

    def test_public_year_shows_home_check_ins_with_public_library(self):
        item = Item.objects.create(media_type=MediaType.GAME, title="Hades", created_by=self.fan)
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 2, 1, 20))
        self.fan.log_is_public = True
        self.fan.library_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        self.assertEqual(response.context["home_count"], 1)
        self.assertContains(response, "1 check-in at home")
        self.assertContains(response, f'href="{reverse("library:public", args=[self.fan.pk])}"')


class AllYearsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("all@example.com", "pw", display_name="All Fan", log_is_public=True)
        cls.other = User.objects.create_user("other-all@example.com", "pw", display_name="Other Fan")
        berlin = City.objects.create(name="Berlin", slug="berlin")
        hamburg = City.objects.create(name="Hamburg", slug="hamburg")
        so36 = Venue.objects.create(name="SO36", city=berlin)
        lido = Venue.objects.create(name="Lido", city=berlin)
        molotow = Venue.objects.create(name="Molotow", city=hamburg)
        band = Artist.objects.create(name="Die Ärzte")
        shows = [
            ("Old one", so36, local(2023, 3, 1, 20), 6),
            ("Old two", lido, local(2023, 7, 1, 20), 8),
            ("New one", so36, local(2025, 3, 1, 20), 10),
            ("New two", so36, local(2025, 4, 1, 20), None),
            ("New three", molotow, local(2025, 5, 1, 20), 7),
        ]
        for title, venue, starts_at, rating in shows:
            event = Event.objects.create(category=music(), title=title, venue=venue, starts_at=starts_at)
            event.artists.add(band)
            LogEntry.objects.create(user=cls.fan, event=event, rating=rating)
        # Someone else's log does not count in the owner's overview.
        LogEntry.objects.create(
            user=cls.other, title="Not mine", venue_name="Paris hall", city_name="Paris", date=date(2025, 6, 1), rating=1
        )

    def test_totals_over_all_years(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_all"))
        stats = response.context["stats"]
        self.assertEqual(stats["count"], 5)
        self.assertEqual(stats["venue_count"], 3)
        self.assertEqual(stats["city_count"], 2)
        self.assertEqual(stats["average_rating"], 7.8)
        self.assertEqual([(c.slug, n) for c, n in stats["categories"]], [("music", 5)])
        self.assertEqual(stats["top_venues"][0][:1] + stats["top_venues"][0][2:], ("SO36", 3))
        self.assertEqual(stats["top_cities"], [("Berlin", 4), ("Hamburg", 1)])
        self.assertEqual(stats["top_artists"][0][1], 5)
        self.assertNotContains(response, "Paris hall")
        self.assertNotContains(response, "Not mine")

    def test_all_years_leaves_out_month_bar_and_previous_year(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_all"))
        stats = response.context["stats"]
        # Pinned choice: the month bar and the comparison with last year belong to one year.
        self.assertEqual(stats["months"], [])
        self.assertIsNone(stats["previous"])
        self.assertIsNone(stats["busiest_month"])
        # The busiest weekday does count over all years together (two Saturdays).
        self.assertEqual(stats["busiest_weekday"], "Saturday")
        self.assertNotContains(response, "Month by month")
        self.assertNotContains(response, "Busiest month")
        self.assertContains(response, "Most often on a Saturday")
        self.assertContains(response, "Best of all time")

    def test_year_rows_newest_first(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_all"))
        rows = response.context["year_rows"]
        self.assertEqual(
            rows,
            [
                {"year": 2025, "count": 3, "average_rating": 8.5},
                {"year": 2023, "count": 2, "average_rating": 7.0},
            ],
        )
        content = response.content.decode()
        self.assertLess(content.index('href="/me/log/2025/"'), content.index('href="/me/log/2023/"'))
        self.assertNotContains(response, 'href="/me/log/2024/"')

    def test_own_overview_counts_only_own_entries(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse("logbook:my_all"))
        self.assertEqual(response.context["stats"]["count"], 1)
        self.assertEqual(response.context["year_rows"], [{"year": 2025, "count": 1, "average_rating": 1.0}])
        self.assertNotContains(response, "SO36")

    def test_empty_log(self):
        empty = User.objects.create_user("empty-all@example.com", "pw", log_is_public=True)
        self.client.force_login(empty)
        response = self.client.get(reverse("logbook:my_all"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nothing here yet")
        self.assertNotContains(response, "Month by month")
        self.client.logout()
        response = self.client.get(reverse("logbook:public_all", args=[empty.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nothing logged yet")

    def test_private_log_of_another_is_404(self):
        shy = User.objects.create_user("shy-all@example.com", "pw", display_name="Shy Fan")
        LogEntry.objects.create(user=shy, title="Secret night", venue_name="Secret venue", date=date(2025, 1, 1))
        url = reverse("logbook:public_all", args=[shy.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "Secret night", status_code=404)
        self.assertNotContains(response, "Shy Fan", status_code=404)
        self.client.force_login(self.fan)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_hidden_log_of_suspended_account_is_404(self):
        hidden = User.objects.create_user("hidden-all@example.com", "pw", display_name="Hidden Fan", log_is_public=True)
        LogEntry.objects.create(user=hidden, title="Gone night", date=date(2025, 2, 1))
        hidden.is_active = False
        hidden.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("logbook:public_all", args=[hidden.pk])).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("logbook:public_year", args=[hidden.pk, 2025])).status_code,
            404,
        )

    def test_public_all_leaves_hidden_events_out(self):
        secret = Venue.objects.create(name="Secret cellar", city=City.objects.get(slug="berlin"))
        hidden = Event.objects.create(
            category=music(), title="Hidden show", venue=secret, starts_at=local(2024, 6, 1, 20), is_hidden=True
        )
        LogEntry.objects.create(user=self.fan, event=hidden, rating=1)
        self.client.logout()
        response = self.client.get(reverse("logbook:public_all", args=[self.fan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["stats"]["count"], 5)
        self.assertEqual([row["year"] for row in response.context["year_rows"]], [2025, 2023])
        self.assertNotContains(response, "Hidden show")
        self.assertNotContains(response, "Secret cellar")
        # The owner still sees it in their own overview.
        self.client.force_login(self.fan)
        own = self.client.get(reverse("logbook:my_all"))
        self.assertEqual(own.context["stats"]["count"], 6)
        self.assertEqual([row["year"] for row in own.context["year_rows"]], [2025, 2024, 2023])

    def test_public_all_shows_owner_and_year_links(self):
        self.client.logout()
        response = self.client.get(reverse("logbook:public_all", args=[self.fan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "All Fan's years in review")
        self.assertContains(response, f'href="{reverse("logbook:public_year", args=[self.fan.pk, 2025])}"')
        self.assertNotContains(response, "export.csv")
        self.assertNotContains(response, "Edit")

    def test_all_years_link_on_log_pages(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:mine"))
        self.assertContains(response, f'href="{reverse("logbook:my_all")}"')
        self.assertContains(response, "All years")
        self.client.logout()
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertContains(response, f'href="{reverse("logbook:public_all", args=[self.fan.pk])}"')
        self.assertContains(response, "All years")

    def test_my_all_requires_login(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(reverse("logbook:my_all")),
            f"{reverse('account_login')}?next={reverse('logbook:my_all')}",
        )


class LogFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("filter@example.com", "pw", display_name="Filter")
        cls.cat_music = music()
        cls.cat_other = Category.objects.exclude(pk=cls.cat_music.pk).first()

    def setUp(self):
        self.client.force_login(self.fan)
        self.url = reverse("logbook:mine")

    def free(self, title, day, city="Berlin", category=None, rating=None, note=""):
        return LogEntry.objects.create(
            user=self.fan, title=title, date=day, city_name=city, category=category, rating=rating, note=note
        )

    def titles(self, response):
        return [e.display_title for e in response.context["entries"]]

    def seed(self):
        self.free("A", datetime(2020, 1, 5).date(), "Berlin", self.cat_music, 8)
        self.free("B", datetime(2021, 2, 6).date(), "Paris", self.cat_other, 5)
        self.free("C", datetime(2021, 3, 7).date(), "Berlin", self.cat_music, 3, note="loud")

    def test_filters(self):
        self.seed()
        self.assertEqual(self.titles(self.client.get(self.url, {"soort": self.cat_music.slug})), ["C", "A"])
        self.assertEqual(self.titles(self.client.get(self.url, {"stad": "PARIS"})), ["B"])
        self.assertEqual(self.titles(self.client.get(self.url, {"jaar": "2021"})), ["C", "B"])
        self.assertEqual(self.titles(self.client.get(self.url, {"vanaf": "5"})), ["B", "A"])
        self.assertEqual(self.titles(self.client.get(self.url, {"stad": "berlin", "jaar": "2021", "q": "loud"})), ["C"])

    def test_chips_keep_search(self):
        self.seed()
        response = self.client.get(self.url, {"q": "o"})
        self.assertTrue(response.context["category_chips"])
        self.assertTrue(response.context["city_chips"])
        self.assertTrue(all("q=o" in c["url"] for c in response.context["category_chips"]))
        self.assertContains(self.client.get(self.url, {"stad": "Paris"}), "Clear filters")

    def test_no_chips_with_one_value(self):
        self.free("A", datetime(2020, 1, 5).date(), "Berlin", self.cat_music)
        response = self.client.get(self.url)
        self.assertFalse(response.context["category_chips"])
        self.assertFalse(response.context["city_chips"])

    def test_sort(self):
        self.seed()
        self.assertEqual(self.titles(self.client.get(self.url)), ["C", "B", "A"])
        self.assertEqual(self.titles(self.client.get(self.url, {"volgorde": "oud"})), ["A", "B", "C"])

    def test_paging(self):
        for i in range(101):
            self.free(f"E{i}", datetime(2020, 1, 1).date() + timedelta(days=i))
        response = self.client.get(self.url)
        self.assertEqual(len(response.context["entries"]), 100)
        self.assertEqual(response.context["total"], 101)
        self.assertContains(response, "Next")
        response = self.client.get(self.url, {"pagina": "2"})
        self.assertEqual(len(response.context["entries"]), 1)
        self.assertEqual(len(self.client.get(self.url, {"pagina": "99"}).context["entries"]), 1)
        self.assertEqual(len(self.client.get(self.url, {"pagina": "abc"}).context["entries"]), 100)

    def test_on_this_day(self):
        today = timezone.localdate()
        self.free("Last year", today.replace(year=today.year - 1) if (today.month, today.day) != (2, 29) else datetime(2023, 2, 28).date())
        if (today.month, today.day) != (2, 29):
            response = self.client.get(self.url)
            self.assertEqual([e.display_title for e in response.context["on_this_day"]], ["Last year"])
            self.assertContains(response, "On this day")
            self.assertNotIn("on_this_day", self.client.get(self.url, {"q": "last"}).context)
        LogEntry.objects.all().delete()
        self.free("Other day", today - timedelta(days=3) - timedelta(days=366))
        self.assertFalse(self.client.get(self.url).context["on_this_day"])
        self.assertNotContains(self.client.get(self.url), "On this day")

    def test_public_log_ignores_filters(self):
        self.seed()
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]), {"stad": "Paris", "volgorde": "oud", "q": "zzz"})
        self.assertEqual(self.titles(response), ["C", "B", "A"])
        self.assertNotIn("on_this_day", response.context)

    def test_invalid_values(self):
        self.seed()
        response = self.client.get(self.url, {"jaar": "abc", "vanaf": "99", "soort": "nope", "stad": "Atlantis"})
        self.assertEqual(self.titles(response), ["C", "B", "A"])
        self.assertEqual(self.titles(self.client.get(self.url, {"zaal": "Atlantis"})), ["C", "B", "A"])

    def test_venue_filter(self):
        LogEntry.objects.create(user=self.fan, title="A", venue_name="SO36", city_name="Berlin", date=datetime(2020, 1, 5).date())
        LogEntry.objects.create(user=self.fan, title="B", venue_name="so36", city_name="Berlin", date=datetime(2021, 2, 6).date())
        LogEntry.objects.create(user=self.fan, title="C", venue_name="Lido", city_name="Berlin", date=datetime(2021, 3, 7).date())
        response = self.client.get(self.url, {"zaal": "SO36"})
        self.assertEqual(self.titles(response), ["B", "A"])
        self.assertEqual(response.context["zaal"], "SO36")
        self.assertEqual(self.titles(self.client.get(self.url, {"zaal": "so36"})), ["B", "A"])
        self.assertEqual(self.titles(self.client.get(self.url, {"zaal": "SO36", "q": "C"})), [])
        self.assertContains(response, "Clear filters")
        # No chips for venues; an active line with the venue and a link to remove it.
        self.assertFalse(response.context.get("venue_chips"))
        self.assertContains(response, "Venue: SO36 ×")
        self.assertContains(response, 'aria-label="Remove venue filter"')
        self.assertEqual(response.context["clear_zaal_url"], "?")
        self.assertContains(response, 'href="?"')

    def test_venue_link_in_row_only_in_own_log(self):
        LogEntry.objects.create(user=self.fan, title="A", venue_name="SO36", city_name="Berlin", date=datetime(2020, 1, 5).date())
        response = self.client.get(self.url)
        self.assertContains(response, '<a href="?zaal=SO36">SO36</a>')
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertNotContains(response, '<a href="?zaal=SO36">')
        self.assertContains(response, "SO36")
        self.assertNotContains(response, "Remove venue filter")
        # A filter in the URL is ignored on a public log.
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]), {"zaal": "SO36"})
        self.assertEqual(self.titles(response), ["A"])
        self.assertNotContains(response, "Venue: ")

    def test_venue_filter_keeps_paging_and_other_filters(self):
        for i in range(101):
            LogEntry.objects.create(
                user=self.fan,
                title=f"E{i}",
                venue_name="SO36",
                city_name="Berlin",
                date=datetime(2020, 1, 1).date() + timedelta(days=i),
            )
        LogEntry.objects.create(user=self.fan, title="Other", venue_name="Lido", city_name="Berlin", date=datetime(2023, 1, 1).date())
        response = self.client.get(self.url, {"zaal": "SO36"})
        self.assertEqual(response.context["total"], 101)
        self.assertContains(response, "Next")
        self.assertIn("zaal=SO36", response.context["next_url"])
        next_page = self.client.get(self.url, {"zaal": "SO36", "pagina": "2"})
        self.assertEqual([e.display_title for e in next_page.context["entries"]], ["E0"])
        self.assertIn("zaal=SO36", next_page.context["prev_url"])
        combined = self.client.get(self.url, {"zaal": "SO36", "stad": "Berlin", "jaar": "2020"})
        self.assertEqual(combined.context["total"], 101)
        self.assertIn("zaal=SO36", combined.context["next_url"])
        self.assertEqual(combined.context["clear_zaal_url"], "?stad=Berlin&jaar=2020")
        self.assertEqual(combined.context["clear_url"], "?")


class DeleteAndExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw")
        cls.other = User.objects.create_user("other@example.com", "pw")
        for user in (cls.fan, cls.other):
            for title, year in (("Old show", 2024), ("New show", 2025)):
                LogEntry.objects.create(user=user, title=title, date=date(year, 5, 1))

    def setUp(self):
        self.client.force_login(self.fan)

    def test_someone_elses_entry_is_404(self):
        url = reverse("logbook:delete", args=[self.other.log_entries.first().pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.other.log_entries.count(), 2)

    def test_delete_all(self):
        item = Item.objects.create(media_type=MediaType.MOVIE, title="At home")
        Play.objects.create(user=self.fan, item=item, played_at=timezone.now())
        url = reverse("logbook:delete_all")
        self.assertContains(self.client.get(reverse("logbook:mine")), url)
        self.assertContains(self.client.get(url), "2 events")
        for word in ("", "Delete", "delete it"):
            self.assertContains(self.client.post(url, {"confirm": word}), 'class="error"')
            self.assertEqual(self.fan.log_entries.count(), 2)
        response = self.client.post(url, {"confirm": "delete"}, follow=True)
        self.assertRedirects(response, reverse("logbook:mine"))
        self.assertContains(response, "Your log is empty.")
        self.assertNotContains(response, url)
        self.assertFalse(self.fan.log_entries.exists())
        self.assertEqual(self.other.log_entries.count(), 2)
        self.assertEqual(Play.objects.filter(user=self.fan).count(), 1)

    def test_export_one_year(self):
        url = reverse("logbook:export_csv")
        self.assertContains(self.client.get(reverse("logbook:my_year", args=[2025])), f"{url}?jaar=2025")
        response = self.client.get(url, {"jaar": "2025"})
        self.assertIn('"liveaux-log-2025.csv"', response["Content-Disposition"])
        self.assertContains(response, "New show")
        self.assertNotContains(response, "Old show")
        response = self.client.get(url, {"jaar": "abc"})
        self.assertIn('"liveaux-log.csv"', response["Content-Disposition"])
        self.assertContains(response, "New show")
        self.assertContains(response, "Old show")

    def test_needs_login(self):
        self.client.logout()
        for url in (
            reverse("logbook:delete", args=[self.fan.log_entries.first().pk]),
            reverse("logbook:delete_all"),
            reverse("logbook:export_csv") + "?jaar=2025",
        ):
            self.assertRedirects(self.client.get(url), f"{reverse('account_login')}?next={quote(url)}")
            self.client.post(url, {"confirm": "delete"})
        self.assertEqual(self.fan.log_entries.count(), 2)


class YearComparedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw", log_is_public=True)

    def log(self, title, day, venue="", rating=None):
        return LogEntry.objects.create(user=self.fan, title=title, date=day, venue_name=venue, rating=rating)

    def year(self, year=2025):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[year]))
        return response, response.context["stats"]

    def test_compared_with_the_year_before(self):
        self.log("A", date(2023, 1, 1))
        self.log("B", date(2025, 1, 1))
        response, stats = self.year()
        self.assertIsNone(stats["previous"])  # nothing in 2024 itself
        self.assertNotContains(response, "than 20")
        for day, text in ((1, "Same as 2024"), (2, "1 fewer than 2024")):
            self.log("C", date(2024, 1, day), "SO36")
            response, stats = self.year()
            self.assertContains(response, text)
        self.assertEqual({k: stats["previous"][k] for k in ("year", "count", "venue_count", "city_count")}, {"year": 2024, "count": 2, "venue_count": 1, "city_count": 0})
        for day in (2, 3, 4):
            self.log("D", date(2025, 1, day))
        self.assertContains(self.year()[0], "2 more than 2024")

    def test_new_venues(self):
        self.log("A", date(2025, 4, 1), "Lido")
        self.assertEqual(self.year()[1]["new_venues"], [])  # no year before: everything would be new
        self.log("B", date(2023, 4, 1), "so36")
        self.log("C", date(2025, 3, 1), "SO36")
        self.log("D", date(2025, 2, 1), "Lido")
        self.log("E", date(2025, 2, 2))
        self.log("F", date(2026, 2, 2), "Later")
        response, stats = self.year()
        self.assertEqual(stats["new_venues"], [("Lido", date(2025, 2, 1))])
        self.assertContains(response, "New venues")

    def test_ratings(self):
        self.log("A", date(2025, 4, 1), rating=8)
        self.log("B", date(2025, 4, 2), rating=10)
        self.assertEqual(self.year()[1]["ratings"], [])
        self.log("C", date(2025, 4, 3), rating=8)
        response, stats = self.year()
        self.assertEqual(stats["ratings"], [(10, 1), (8, 2)])
        self.assertContains(response, '<h2 class="month-heading">Ratings</h2>')

    def test_seen_more_than_once(self):
        self.log("Hamlet", date(2024, 4, 1))
        self.log("Hamlet", date(2025, 4, 1))
        self.assertNotContains(self.year()[0], "Seen more than once")
        self.log("HAMLET", date(2025, 4, 2))
        response, stats = self.year()
        self.assertEqual([(t.casefold(), n) for t, n in stats["repeated"]], [("hamlet", 2)])
        self.assertContains(response, "Seen more than once")

    def test_busiest_month_and_weekday(self):
        # Two in March and two in May; two on a Monday and two on a Saturday.
        for day in (date(2025, 5, 5), date(2025, 5, 12), date(2025, 3, 1), date(2025, 3, 8)):
            self.log("A", day)
        self.assertNotContains(self.year()[0], "Busiest month")
        self.log("B", date(2025, 7, 2))
        response, stats = self.year()
        self.assertEqual((stats["busiest_month"], stats["busiest_weekday"]), (("March", 2), "Monday"))
        self.assertContains(response, "Busiest month: March (2)")
        self.assertContains(response, "Most often on a Monday")

    def test_public_year_leaves_hidden_events_out(self):
        city = City.objects.create(name="Berlin", slug="berlin")
        venue = Venue.objects.create(name="Secret cellar", city=city)
        for year in (2024, 2025):
            hidden = Event.objects.create(category=music(), title="Hidden", venue=venue, starts_at=local(year, 6, 1, 20), is_hidden=True)
            LogEntry.objects.create(user=self.fan, event=hidden, rating=9)
        for n in range(1, 4):
            self.log("Hamlet", date(2025, 4, n), "Lido", rating=8)
        self.log("Before", date(2024, 4, 1), "SO36")
        self.client.logout()
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        for text in ("2 more than 2024", "New venues", "Seen more than once", "Ratings"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Secret cellar")
        self.assertNotContains(response, "export.csv")
        self.assertEqual(response.context["stats"]["ratings"], [(8, 3)])


class YearImageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw", display_name="Fan", log_is_public=True)
        cls.shy = User.objects.create_user("shy@example.com", "pw", display_name="Shy")
        venue = Venue.objects.create(name="SO36", city=City.objects.create(name="Berlin", slug="berlin"))
        for owner in (cls.fan, cls.shy):
            event = Event.objects.create(category=music(), title="Secret show", venue=venue, starts_at=local(2025, 3, 1, 20))
            LogEntry.objects.create(user=owner, event=event, rating=9)
        hidden = Event.objects.create(
            category=music(), title="Hidden show", venue=venue, starts_at=local(2025, 4, 1, 20), is_hidden=True
        )
        LogEntry.objects.create(user=cls.fan, event=hidden)

    def url(self, owner, size="link", year=2025):
        return reverse(f"logbook:year_image_{size}", args=[owner.pk, year])

    def test_public_year_gives_png_in_both_sizes(self):
        for size, expected in (("link", (1200, 630)), ("story", (1080, 1920))):
            response = self.client.get(self.url(self.fan, size))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            image = Image.open(io.BytesIO(response.content))
            self.assertEqual(image.size, expected)

    def test_private_log_gives_nothing_even_to_its_owner(self):
        self.assertEqual(self.client.get(self.url(self.shy)).status_code, 404)
        self.client.force_login(self.shy)
        self.assertEqual(self.client.get(self.url(self.shy, "story")).status_code, 404)

    def test_year_without_entries_is_404(self):
        self.assertEqual(self.client.get(self.url(self.fan, year=2019)).status_code, 404)

    def test_download_asks_for_a_file(self):
        response = self.client.get(self.url(self.fan) + "?download=1")
        self.assertIn("attachment", response["Content-Disposition"])

    def test_titles_leave_out_hidden_events_and_unknown_characters(self):
        from . import shareimage

        entries = list(self.fan.log_entries.exclude(event__is_hidden=True))
        self.assertEqual(shareimage.titles_for(entries), ["Secret show"])
        entry = LogEntry(user=self.fan, title="Boiler 日本", date=date(2025, 5, 1))
        self.assertEqual(shareimage.titles_for([entry]), ["Boiler"])

    def test_aux_only_with_public_library(self):
        from unittest import mock

        item = Item.objects.create(media_type=MediaType.MOVIE, title="Film")
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 6, 1, 20))
        with mock.patch("logbook.views.shareimage.render_year", return_value=b"x") as render:
            self.client.get(self.url(self.fan))
            self.assertIsNone(render.call_args.args[4])
            self.fan.library_is_public = True
            self.fan.save()
            self.client.get(self.url(self.fan))
            self.assertEqual(render.call_args.args[4], 1)

    def test_year_page_points_the_preview_at_the_image(self):
        response = self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025]))
        self.assertContains(response, f'og:image" content="http://testserver{self.url(self.fan)}"')
        self.assertContains(response, 'og:title" content="Fan in 2025"')
        self.assertContains(response, 'og:description" content="1 event logged on liveaux"')
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertContains(response, self.url(self.fan, "story") + "?download=1")

    def test_own_private_year_has_no_image_links(self):
        self.client.force_login(self.shy)
        response = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertNotContains(response, "story.png")
        self.assertNotContains(response, "og:image")
        self.assertContains(response, "make your log public")


class LogImageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw", display_name="Fan", log_is_public=True)
        cls.shy = User.objects.create_user("shy@example.com", "pw", display_name="Shy")
        cls.empty = User.objects.create_user("empty@example.com", "pw", display_name="Empty", log_is_public=True)
        venue = Venue.objects.create(name="SO36", city=City.objects.create(name="Berlin", slug="berlin"))
        first = Event.objects.create(category=music(), title="Secret show", venue=venue, starts_at=local(2024, 3, 1, 20))
        LogEntry.objects.create(user=cls.fan, event=first, rating=9)
        LogEntry.objects.create(user=cls.shy, event=first)
        later = Event.objects.create(category=music(), title="Later show", venue=venue, starts_at=local(2025, 4, 1, 20))
        LogEntry.objects.create(user=cls.fan, event=later, rating=7)
        hidden = Event.objects.create(
            category=music(), title="Hidden show", venue=venue, starts_at=local(2025, 5, 1, 20), is_hidden=True
        )
        LogEntry.objects.create(user=cls.fan, event=hidden)

    def setUp(self):
        self.fan.refresh_from_db()

    def url(self, owner, size="link"):
        return reverse(f"logbook:log_image_{size}", args=[owner.pk])

    def test_public_log_gives_png_in_both_sizes(self):
        for size, expected in (("link", (1200, 630)), ("story", (1080, 1920))):
            response = self.client.get(self.url(self.fan, size))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            self.assertIn("public", response["Cache-Control"])
            image = Image.open(io.BytesIO(response.content))
            self.assertEqual(image.size, expected)

    def test_private_log_gives_nothing_even_to_its_owner(self):
        self.assertEqual(self.client.get(self.url(self.shy)).status_code, 404)
        self.client.force_login(self.shy)
        self.assertEqual(self.client.get(self.url(self.shy, "story")).status_code, 404)

    def test_log_without_entries_is_404(self):
        self.assertEqual(self.client.get(self.url(self.empty)).status_code, 404)

    def test_download_asks_for_a_file(self):
        response = self.client.get(self.url(self.fan) + "?download=1")
        self.assertIn("attachment", response["Content-Disposition"])

    def test_hidden_events_stay_out_of_numbers_and_titles(self):
        from unittest import mock

        with mock.patch("logbook.views.shareimage.render_log", return_value=b"x") as render:
            self.client.get(self.url(self.fan))
        size, name, live, aux, years, titles = render.call_args.args
        self.assertEqual((size, name, live, aux), ("link", "Fan", 2, None))
        self.assertEqual(years, [2025, 2024])
        self.assertEqual(titles, ["Secret show", "Later show"])
        self.assertNotIn("Hidden show", titles)

    def test_aux_only_with_public_library(self):
        from unittest import mock

        item = Item.objects.create(media_type=MediaType.MOVIE, title="Film")
        Play.objects.create(user=self.fan, item=item, played_at=local(2025, 6, 1, 20))
        with mock.patch("logbook.views.shareimage.render_log", return_value=b"x") as render:
            self.client.get(self.url(self.fan))
            self.assertIsNone(render.call_args.args[3])
            self.fan.library_is_public = True
            self.fan.save()
            self.client.get(self.url(self.fan))
            self.assertEqual(render.call_args.args[3], 1)

    def test_log_page_points_preview_and_actions_at_the_image(self):
        response = self.client.get(reverse("logbook:public", args=[self.fan.pk]))
        self.assertContains(response, f'og:image" content="http://testserver{self.url(self.fan)}"')
        self.assertContains(response, 'og:description" content="2 events logged on liveaux"')
        self.client.force_login(self.fan)
        response = self.client.get(reverse("logbook:mine"))
        self.assertContains(response, f'og:image" content="http://testserver{self.url(self.fan)}"')
        self.assertContains(response, self.url(self.fan, "story") + "?download=1")
        self.assertContains(response, self.url(self.fan, "link") + "?download=1")
        self.assertContains(response, "Save as story image")
        self.assertContains(response, "Save as link image")
        self.assertContains(response, "data-share-url")

    def test_own_private_log_has_no_image_links(self):
        self.client.force_login(self.shy)
        response = self.client.get(reverse("logbook:mine"))
        self.assertNotContains(response, "log-story.png")
        self.assertNotContains(response, "log-link.png")
        self.assertNotContains(response, "og:image")
        self.assertContains(response, "make your log public")


class BulkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw")
        cls.other = User.objects.create_user("other@example.com", "pw")
        cls.theatre = Category.objects.get(slug="theatre")  # created by a migration
        city = City.objects.create(name="Berlin", slug="berlin")
        venue = Venue.objects.create(name="SO36", city=city)
        cls.event = Event.objects.create(
            category=music(), title="Punk Night", venue=venue, starts_at=local(2025, 3, 1, 20)
        )
        cls.other_entry = LogEntry.objects.create(
            user=cls.other,
            title="Their show",
            date=date(2025, 5, 1),
            category=music(),
            venue_name="Their venue",
            city_name="Paris",
        )

    def setUp(self):
        self.a = LogEntry.objects.create(
            user=self.fan,
            title="Show A",
            date=date(2025, 1, 1),
            category=music(),
            venue_name="SO36",
            city_name="Berlin",
        )
        self.b = LogEntry.objects.create(user=self.fan, title="Show B", date=date(2025, 2, 1))
        self.agenda = LogEntry.objects.create(user=self.fan, event=self.event)
        self.client.force_login(self.fan)

    def bulk(self, data, query="", follow=False):
        return self.client.post(reverse("logbook:bulk") + query, data, follow=follow)

    def test_select_mode_shows_checkboxes_and_bulk_form(self):
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(page, "?select=1")
        self.assertNotContains(page, 'name="ids"')
        page = self.client.get(reverse("logbook:mine") + "?select=1")
        self.assertContains(page, reverse("logbook:bulk"))
        self.assertContains(page, f'name="ids" value="{self.a.pk}"')
        self.assertContains(page, "Set kind")
        self.assertContains(page, "Set venue and city")
        self.assertContains(page, "Delete selected")
        self.assertContains(page, self.theatre.name)

    def test_set_kind_on_selected_free_entries(self):
        response = self.bulk(
            {"ids": [self.a.pk, self.b.pk, self.agenda.pk], "action": "category", "category": self.theatre.pk},
            follow=True,
        )
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.agenda.refresh_from_db()
        self.assertEqual((self.a.category, self.b.category), (self.theatre, self.theatre))
        self.assertIsNone(self.agenda.category)  # an agenda entry takes its kind from the event
        self.assertContains(response, "2 entries changed.")
        self.other_entry.refresh_from_db()
        self.assertEqual(self.other_entry.category, music())

    def test_set_venue_and_city_leaves_empty_fields(self):
        response = self.bulk(
            {"ids": [self.a.pk, self.b.pk], "action": "place", "venue_name": "New Venue", "city_name": ""},
            follow=True,
        )
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertEqual((self.a.venue_name, self.b.venue_name), ("New Venue", "New Venue"))
        self.assertEqual((self.a.city_name, self.b.city_name), ("Berlin", ""))
        self.assertContains(response, "2 entries changed.")

    def test_other_users_entries_are_ignored(self):
        self.bulk(
            {"ids": [self.a.pk, self.other_entry.pk], "action": "category", "category": self.theatre.pk}
        )
        self.a.refresh_from_db()
        self.other_entry.refresh_from_db()
        self.assertEqual(self.a.category, self.theatre)
        self.assertEqual(self.other_entry.category, music())

    def test_delete_needs_confirmation(self):
        response = self.bulk({"ids": [self.a.pk, self.b.pk], "action": "delete"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2 events selected")
        self.assertEqual(self.fan.log_entries.count(), 3)
        response = self.bulk(
            {"ids": [self.a.pk, self.b.pk], "action": "delete", "confirm": "1"}, follow=True
        )
        self.assertContains(response, "2 entries removed from your log.")
        self.assertEqual(list(self.fan.log_entries.values_list("pk", flat=True)), [self.agenda.pk])

    def test_delete_ignores_another_users_entry(self):
        self.bulk({"ids": [self.a.pk, self.other_entry.pk], "action": "delete", "confirm": "1"})
        self.assertFalse(self.fan.log_entries.filter(pk=self.a.pk).exists())
        self.assertTrue(LogEntry.objects.filter(pk=self.other_entry.pk).exists())

    def test_filters_and_page_stay_after_action(self):
        response = self.bulk(
            {"ids": [self.a.pk], "action": "category", "category": self.theatre.pk},
            "?q=Show&soort=music&stad=Berlin&pagina=2",
        )
        self.assertEqual(response.url, reverse("logbook:mine") + "?q=Show&soort=music&stad=Berlin&pagina=2")

    def test_bulk_needs_login_and_post(self):
        self.client.logout()
        url = reverse("logbook:bulk")
        response = self.client.post(url, {"ids": [self.a.pk], "action": "delete", "confirm": "1"})
        self.assertRedirects(response, f"{reverse('account_login')}?next={url}")
        self.assertTrue(self.fan.log_entries.filter(pk=self.a.pk).exists())
        self.client.force_login(self.fan)
        self.assertEqual(self.client.get(url).status_code, 405)


class DateEndTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("dateend@example.com", "pw")
        city = City.objects.create(name="Berlin", slug="berlin")
        cls.venue = Venue.objects.create(name="SO36", city=city)
        cls.past = Event.objects.create(category=music(), title="Punk Night", venue=cls.venue, starts_at=local(2025, 8, 1, 20))

    def setUp(self):
        self.client.force_login(self.fan)

    def add(self, **data):
        defaults = {"title": "Festival", "date": "2025-08-12"}
        defaults.update(data)
        return self.client.post(reverse("logbook:add"), defaults)

    def test_form_has_end_date_under_date(self):
        page = self.client.get(reverse("logbook:add"))
        self.assertContains(page, 'name="date_end"')
        self.assertContains(page, "End date")
        self.assertLess(page.content.index(b'name="date"'), page.content.index(b'name="date_end"'))

    def test_add_free_entry_with_end_date_and_edit_it(self):
        response = self.add(date_end="2025-08-14")
        self.assertRedirects(response, reverse("logbook:mine"))
        entry = LogEntry.objects.get()
        self.assertEqual((entry.date, entry.date_end), (date(2025, 8, 12), date(2025, 8, 14)))
        page = self.client.get(entry.get_edit_url())
        self.assertContains(page, "12–14 Aug 2025")
        self.client.post(entry.get_edit_url(), {"title": "Festival", "date": "2025-08-12", "date_end": "2025-08-15"})
        entry.refresh_from_db()
        self.assertEqual(entry.date_end, date(2025, 8, 15))
        # Emptying the end date makes it a single-day entry again.
        self.client.post(entry.get_edit_url(), {"title": "Festival", "date": "2025-08-12", "date_end": ""})
        entry.refresh_from_db()
        self.assertIsNone(entry.date_end)

    def test_end_date_validation(self):
        cases = [
            ("2025-08-11", "The end date can&#x27;t be before the date."),
            ("2025-08-27", "An evening can last at most 14 days."),
            ((timezone.localdate() + timedelta(days=1)).isoformat(), "You can log it once it has happened."),
        ]
        for value, error in cases:
            with self.subTest(value=value):
                response = self.add(date_end=value)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, error)
                self.assertFalse(LogEntry.objects.exists())
        # Exactly 14 days after the date is allowed.
        self.assertRedirects(self.add(date_end="2025-08-26"), reverse("logbook:mine"))
        self.assertEqual(LogEntry.objects.get().date_end, date(2025, 8, 26))

    def test_end_date_needs_a_date(self):
        response = self.add(date="", date_end="2025-08-14")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An end date needs a date.")
        self.assertFalse(LogEntry.objects.exists())
        entry = LogEntry(user=self.fan, event=self.past, date_end=date(2025, 8, 14))
        with self.assertRaises(ValidationError):
            entry.full_clean()

    def test_log_and_year_show_date_range(self):
        LogEntry.objects.create(user=self.fan, title="Festival", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        LogEntry.objects.create(user=self.fan, title="Single", date=date(2025, 9, 1))
        page = self.client.get(reverse("logbook:mine"))
        self.assertContains(page, "12–14 Aug 2025")
        # A single day looks as before.
        self.assertContains(page, '<span class="day">01</span>')
        self.assertContains(page, '<span class="weekday">Sep</span>')
        year = self.client.get(reverse("logbook:my_year", args=[2025]))
        self.assertContains(year, "12–14 Aug 2025")
        # The public log and public year show it too.
        self.fan.log_is_public = True
        self.fan.save()
        self.client.logout()
        self.assertContains(self.client.get(reverse("logbook:public", args=[self.fan.pk])), "12–14 Aug 2025")
        self.assertContains(self.client.get(reverse("logbook:public_year", args=[self.fan.pk, 2025])), "12–14 Aug 2025")

    def test_date_range_across_months_and_years(self):
        entry = LogEntry(user=self.fan, title="A", date=date(2025, 8, 30), date_end=date(2025, 9, 2))
        self.assertEqual(entry.date_range, "30 Aug – 2 Sep 2025")
        entry = LogEntry(user=self.fan, title="B", date=date(2025, 12, 31), date_end=date(2026, 1, 2))
        self.assertEqual(entry.date_range, "31 Dec 2025 – 2 Jan 2026")

    def test_sort_and_filter_use_start_date(self):
        LogEntry.objects.create(user=self.fan, title="Last", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        LogEntry.objects.create(user=self.fan, title="Between", date=date(2025, 8, 13))
        page = self.client.get(reverse("logbook:mine"))
        self.assertEqual([e.display_title for e in page.context["entries"]], ["Between", "Last"])
        LogEntry.objects.filter(title="Between").delete()
        LogEntry.objects.create(user=self.fan, title="Next year", date=date(2026, 1, 1), date_end=date(2026, 1, 3))
        LogEntry.objects.filter(title="Last").update(date_end=date(2026, 1, 2))
        # A visit belongs to the year of its start date.
        titles = [e.display_title for e in self.client.get(reverse("logbook:mine"), {"jaar": "2025"}).context["entries"]]
        self.assertEqual(titles, ["Last"])

    def test_export_csv_includes_date_end(self):
        LogEntry.objects.create(user=self.fan, title="Festival", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        LogEntry.objects.create(user=self.fan, event=self.past)
        text = self.client.get(reverse("logbook:export_csv")).content.decode()
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(
            list(rows[0].keys()),
            ["date", "date_end", "title", "category", "venue", "city", "rating", "note", "link", "with"],
        )
        self.assertEqual((rows[0]["title"], rows[0]["date_end"]), ("Punk Night", ""))
        self.assertEqual((rows[1]["title"], rows[1]["date_end"]), ("Festival", "2025-08-14"))

    def test_import_date_end_column(self):
        checked = self.client.post(
            reverse("logbook:import"),
            {
                "file": SimpleUploadedFile(
                    "log.csv",
                    b"date,date_end,title\n2025-08-12,2025-08-14,Festival\n2025-08-20,,One night\n",
                    content_type="text/csv",
                )
            },
        )
        self.client.post(reverse("logbook:import"), {"confirm": checked.context["plan_id"]})
        entries = {e.title: e for e in self.fan.log_entries.all()}
        self.assertEqual(entries["Festival"].date_end, date(2025, 8, 14))
        self.assertIsNone(entries["One night"].date_end)

    def test_old_csv_without_date_end_still_imports(self):
        checked = self.client.post(
            reverse("logbook:import"),
            {"file": SimpleUploadedFile("log.csv", b"date,title\n2025-08-12,Old file\n", content_type="text/csv")},
        )
        self.client.post(reverse("logbook:import"), {"confirm": checked.context["plan_id"]})
        entry = LogEntry.objects.get()
        self.assertEqual((entry.title, entry.date, entry.date_end), ("Old file", date(2025, 8, 12), None))

    def test_import_skips_bad_date_end(self):
        today = timezone.localdate()
        text = (
            "date,date_end,title\n"
            "2025-08-12,2025-08-11,Before\n"
            "2025-08-12,2025-08-27,Too long\n"
            "2025-08-12,nonsense,Unreadable\n"
            f"{today - timedelta(days=1)},{today + timedelta(days=1)},Future end\n"
            "2025-08-12,2025-08-26,Exactly 14\n"
        )
        checked = self.client.post(
            reverse("logbook:import"),
            {"file": SimpleUploadedFile("log.csv", text.encode(), content_type="text/csv")},
        )
        self.assertEqual(
            [(row["title"], row["reason"]) for row in checked.context["problems"]],
            [
                ("Before", "end date is before the date"),
                ("Too long", "end date is more than 14 days after the date"),
                ("Unreadable", "end date not recognised"),
                ("Future end", "end date is in the future"),
            ],
        )
        self.client.post(reverse("logbook:import"), {"confirm": checked.context["plan_id"]})
        entry = LogEntry.objects.get()
        self.assertEqual((entry.title, entry.date_end), ("Exactly 14", date(2025, 8, 26)))

    def test_export_and_import_again_with_date_end(self):
        LogEntry.objects.create(user=self.fan, title="Festival", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        url = reverse("logbook:export_csv")
        exported = self.client.get(url).content
        self.fan.log_entries.all().delete()
        checked = self.client.post(
            reverse("logbook:import"),
            {"file": SimpleUploadedFile("log.csv", exported, content_type="text/csv")},
        )
        self.client.post(reverse("logbook:import"), {"confirm": checked.context["plan_id"]})
        entry = LogEntry.objects.get()
        self.assertEqual((entry.date, entry.date_end), (date(2025, 8, 12), date(2025, 8, 14)))
        self.assertEqual(self.client.get(url).content, exported)

    def test_multiday_visit_counts_as_one_event_and_by_its_start_day(self):
        # year_stats counts visits (log entries), not days: a multi-day festival is one event,
        # in the month and weekday of its start day. Days do not add to any of those numbers.
        LogEntry.objects.create(user=self.fan, title="Festival", date=date(2025, 8, 12), date_end=date(2025, 8, 14))
        LogEntry.objects.create(user=self.fan, title="Next", date=date(2025, 8, 20))
        page = self.client.get(reverse("logbook:my_year", args=[2025]))
        stats = page.context["stats"]
        self.assertEqual(stats["count"], 2)
        self.assertEqual(stats["months"][7]["count"], 2)
        self.assertEqual(sum(month["count"] for month in stats["months"]), 2)
        self.assertContains(page, "2 events")
        # A visit across the new year stays in the year of its start date.
        LogEntry.objects.create(user=self.fan, title="Countdown", date=date(2025, 12, 31), date_end=date(2026, 1, 2))
        stats = self.client.get(reverse("logbook:my_year", args=[2025])).context["stats"]
        self.assertEqual(stats["count"], 3)
        self.assertNotContains(self.client.get(reverse("logbook:my_year", args=[2026])), "Countdown")
