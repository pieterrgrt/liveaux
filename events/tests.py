import re
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core import mail, signing
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from logbook.models import LogEntry

from .models import Artist, Category, City, Event, EventSubmission, Membership, Promoter, Venue


def music():
    return Category.objects.get(slug="music")  # created by a migration


def berlin():
    return City.objects.get_or_create(slug="berlin", defaults={"name": "Berlin"})[0]


class FrontendTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.so36 = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.kesselhaus = Venue.objects.create(city=berlin(), name="Kesselhaus", district="Prenzlauer Berg")
        cls.upcoming = Event.objects.create(category=music(), title="Punk Night", venue=cls.so36, starts_at=now + timedelta(days=3))
        cls.other = Event.objects.create(category=music(), title="Folk Evening", venue=cls.kesselhaus, starts_at=now + timedelta(days=5))
        cls.past = Event.objects.create(category=music(), title="Old Show", venue=cls.so36, starts_at=now - timedelta(days=3))

    def test_list_shows_only_upcoming_events(self):
        response = self.client.get(reverse("events:event_list"))
        self.assertContains(response, "Punk Night")
        self.assertContains(response, "Folk Evening")
        self.assertNotContains(response, "Old Show")

    def test_list_filters_by_district(self):
        response = self.client.get(reverse("events:event_list"), {"district": "Kreuzberg"})
        self.assertContains(response, "Punk Night")
        self.assertNotContains(response, "Folk Evening")

    def test_event_detail(self):
        response = self.client.get(self.upcoming.get_absolute_url())
        self.assertContains(response, "Punk Night")
        self.assertContains(response, "SO36")
        self.assertContains(response, "Log in to save")

    def test_venue_detail(self):
        response = self.client.get(self.so36.get_absolute_url())
        self.assertContains(response, "Punk Night")
        self.assertNotContains(response, "Old Show")

    def test_unknown_event_is_404(self):
        response = self.client.get(reverse("events:event_detail", args=[999]))
        self.assertEqual(response.status_code, 404)


class FanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("fan@example.com", "pw")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.artist = Artist.objects.create(name="Die Ärzte")
        cls.event = Event.objects.create(category=music(), 
            title="Punk Night", venue=cls.venue, starts_at=timezone.now() + timedelta(days=3)
        )
        cls.gig = Event.objects.create(category=music(), 
            title="Ärzte live", venue=Venue.objects.create(city=berlin(), name="Lido"), starts_at=timezone.now() + timedelta(days=4)
        )
        cls.gig.artists.add(cls.artist)

    def setUp(self):
        self.client.force_login(self.fan)

    def test_save_and_unsave_event(self):
        url = reverse("events:toggle_save", args=[self.event.pk])
        self.client.post(url)
        self.assertTrue(self.event.saved_by.filter(pk=self.fan.pk).exists())
        self.assertContains(self.client.get(reverse("accounts:dashboard")), "Punk Night")
        self.client.post(url)
        self.assertFalse(self.event.saved_by.filter(pk=self.fan.pk).exists())

    def test_follow_artist_shows_their_events_on_dashboard(self):
        self.client.post(reverse("events:toggle_follow", args=["artist", self.artist.pk]))
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "Ärzte live")
        self.assertNotContains(response, "Punk Night")

    def test_toggles_need_post_and_login(self):
        url = reverse("events:toggle_save", args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.client.post(url), f"{reverse('account_login')}?next={url}")

    def test_next_redirect_stays_on_site(self):
        url = reverse("events:toggle_save", args=[self.event.pk])
        response = self.client.post(url, {"next": "//evil.example.com/"})
        self.assertRedirects(response, self.event.get_absolute_url())


class RowMarksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("marks@example.com", "pw")
        cls.other = User.objects.create_user("othermarks@example.com", "pw")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36")
        now = timezone.now()
        cls.plain = Event.objects.create(category=music(), title="Plain", venue=cls.venue, starts_at=now + timedelta(days=2))
        cls.saved = Event.objects.create(category=music(), title="Saved one", venue=cls.venue, starts_at=now + timedelta(days=3))
        cls.logged = Event.objects.create(category=music(), title="Logged one", venue=cls.venue, starts_at=now + timedelta(days=4))
        cls.both = Event.objects.create(category=music(), title="Both", venue=cls.venue, starts_at=now + timedelta(days=5))
        cls.saved.saved_by.add(cls.fan)
        LogEntry.objects.create(user=cls.fan, event=cls.logged)
        cls.both.saved_by.add(cls.fan)
        LogEntry.objects.create(user=cls.fan, event=cls.both)
        # Someone else's marks don't show for this fan.
        cls.plain.saved_by.add(cls.other)
        LogEntry.objects.create(user=cls.other, event=cls.plain)

    def test_agenda_shows_saved_logged_and_both(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("events:event_list"))
        body = response.content.decode()
        # Plain is saved and logged by someone else, so it gets no label.
        self.assertContains(response, "Plain")
        self.assertEqual(body.count('<span class="row-meta">Saved</span>'), 1)
        self.assertEqual(body.count('<span class="row-meta">You were there</span>'), 2)

    def test_dashboard_saved_list_does_not_repeat_saved_label(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertNotContains(response, '<span class="row-meta">Saved</span>', html=False)
        # "You were there" still shows where it applies, also in the saved list.
        self.assertContains(response, '<span class="row-meta">You were there</span>', html=False)

    def test_anonymous_sees_no_labels_and_no_label_queries(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("events:event_list"))
        self.assertNotContains(response, '<span class="row-meta">Saved</span>', html=False)
        self.assertNotContains(response, '<span class="row-meta">You were there</span>', html=False)
        self.assertEqual([q for q in queries.captured_queries if self._is_label_query(q)], [])

    @staticmethod
    def _is_label_query(query):
        sql = query["sql"]
        return "events_event_saved_by" in sql or "logbook_logentry" in sql

    def test_label_queries_are_constant_with_many_rows(self):
        now = timezone.now()
        for n in range(12):
            Event.objects.create(
                category=music(), title=f"Extra {n}", venue=self.venue, starts_at=now + timedelta(days=10 + n)
            )
        self.client.force_login(self.fan)
        with CaptureQueriesContext(connection) as many:
            response = self.client.get(reverse("events:event_list"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertEqual(body.count('<span class="row-meta">Saved</span>'), 1)
        self.assertEqual(body.count('<span class="row-meta">You were there</span>'), 2)
        label_queries = [q for q in many.captured_queries if self._is_label_query(q)]
        self.assertEqual(len(label_queries), 2)
        with CaptureQueriesContext(connection) as few:
            self.client.get(reverse("events:event_list"), {"q": "Extra 0"})
        # The full agenda and a single-row result cost the same number of queries.
        with self.assertNumQueries(len(few)):
            self.client.get(reverse("events:event_list"))


class VisitsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fan = User.objects.create_user("visits@example.com", "pw")
        cls.other = User.objects.create_user("othervisits@example.com", "pw")
        cls.nobody = User.objects.create_user("novisits@example.com", "pw")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36")
        cls.other_venue = Venue.objects.create(city=berlin(), name="Lido")
        cls.artist = Artist.objects.create(name="Die Ärzte")
        first = Event.objects.create(
            category=music(), title="First", venue=cls.venue, starts_at=timezone.make_aware(datetime(2025, 5, 12, 20, 0))
        )
        second = Event.objects.create(
            category=music(), title="Second", venue=cls.venue, starts_at=timezone.make_aware(datetime(2025, 6, 3, 20, 0))
        )
        elsewhere = Event.objects.create(
            category=music(), title="Elsewhere", venue=cls.other_venue, starts_at=timezone.make_aware(datetime(2025, 6, 10, 20, 0))
        )
        first.artists.add(cls.artist)
        second.artists.add(cls.artist)
        cls.first, cls.second, cls.elsewhere = first, second, elsewhere
        LogEntry.objects.create(user=cls.fan, event=first)
        LogEntry.objects.create(user=cls.fan, event=second)
        LogEntry.objects.create(user=cls.fan, event=elsewhere)
        LogEntry.objects.create(user=cls.other, event=first)

    def setUp(self):
        self.client.force_login(self.fan)

    def test_venue_shows_count_and_last_date(self):
        response = self.client.get(self.venue.get_absolute_url())
        self.assertEqual(len(response.context["my_visits"]), 2)
        self.assertContains(response, "You were here 2 times, last on 3 June 2025")
        self.assertContains(response, f'href="{reverse("logbook:mine")}?zaal=SO36"')
        self.assertEqual(response.context["my_visits_url"], f"{reverse('logbook:mine')}?zaal=SO36")

    def test_free_entry_counts_for_venue_without_case(self):
        LogEntry.objects.create(
            user=self.fan, title="Kneipe", venue_name="so36", date=datetime(2025, 6, 15).date()
        )
        response = self.client.get(self.venue.get_absolute_url())
        self.assertEqual(len(response.context["my_visits"]), 3)
        self.assertContains(response, "You were here 3 times, last on 15 June 2025")

    def test_artist_shows_count_and_last_date(self):
        response = self.client.get(self.artist.get_absolute_url())
        self.assertEqual(len(response.context["my_visits"]), 2)
        self.assertContains(response, "You were here 2 times, last on 3 June 2025")
        self.assertEqual(response.context["my_visits_url"], f"{reverse('logbook:mine')}?q=Die+%C3%84rzte")
        self.assertContains(response, f'href="{reverse("logbook:mine")}?q=Die+%C3%84rzte"')

    def test_anonymous_sees_no_visits(self):
        self.client.logout()
        for page in (self.venue, self.artist):
            response = self.client.get(page.get_absolute_url())
            self.assertNotIn("my_visits", response.context)
            self.assertNotContains(response, "You were here")

    def test_no_visits_shows_nothing(self):
        self.client.force_login(self.nobody)
        response = self.client.get(self.venue.get_absolute_url())
        self.assertNotIn("my_visits", response.context)
        self.assertNotContains(response, "You were here")


class ManageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@so36.de", "pw")
        cls.editor = User.objects.create_user("editor@so36.de", "pw")
        cls.stranger = User.objects.create_user("stranger@example.com", "pw")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.other_venue = Venue.objects.create(city=berlin(), name="Lido")
        cls.venue.memberships.create(user=cls.owner, role=Membership.OWNER)
        cls.venue.memberships.create(user=cls.editor, role=Membership.EDITOR)

    def event_data(self, **extra):
        data = {
            "title": "Punk Night",
            "category": music().pk,
            "starts_at": "2030-10-02T20:00",
            "price": "18",
            "ticket_url": "",
            "description": "",
        }
        data.update(extra)
        return data

    def test_stranger_cannot_manage(self):
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("events:manage_page", args=["venue", self.venue.pk])).status_code, 403)
        response = self.client.post(reverse("events:create_event", args=["venue", self.venue.pk]), self.event_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Event.objects.exists())

    def test_venue_editor_creates_event_at_own_venue(self):
        self.client.force_login(self.editor)
        # A venue field in the POST is ignored: the event always belongs to the managed venue.
        self.client.post(
            reverse("events:create_event", args=["venue", self.venue.pk]),
            self.event_data(venue=self.other_venue.pk),
        )
        event = Event.objects.get()
        self.assertEqual(event.venue, self.venue)
        self.assertEqual(event.created_by, self.editor)

    def test_promoter_picks_venue(self):
        promoter = Promoter.objects.create(name="Kreuzberg Nights")
        promoter.memberships.create(user=self.stranger, role=Membership.OWNER)
        self.client.force_login(self.stranger)
        self.client.post(
            reverse("events:create_event", args=["promoter", promoter.pk]),
            self.event_data(venue=self.other_venue.pk),
        )
        event = Event.objects.get()
        self.assertEqual((event.venue, event.promoter), (self.other_venue, promoter))
        self.assertTrue(event.can_edit(self.stranger))
        self.assertFalse(event.can_edit(self.owner))

    def test_edit_and_delete_event(self):
        event = Event.objects.create(category=music(), title="Old title", venue=self.venue, starts_at=timezone.now() + timedelta(days=1))
        self.client.force_login(self.editor)
        self.client.post(reverse("events:edit_event", args=[event.pk]), self.event_data(title="New title"))
        event.refresh_from_db()
        self.assertEqual(event.title, "New title")
        self.client.post(reverse("events:delete_event", args=[event.pk]))
        self.assertFalse(Event.objects.exists())

    def test_users_create_artist_pages_but_not_venues(self):
        self.client.force_login(self.stranger)
        self.client.post(reverse("events:create_page", args=["artist"]), {"name": "Die Ärzte", "hometown": "Berlin"})
        artist = Artist.objects.get()
        self.assertTrue(artist.membership_for(self.stranger).is_owner)
        self.assertEqual(self.client.get(reverse("events:create_page", args=["venue"])).status_code, 404)

    def test_owner_adds_member_editor_cannot(self):
        url = reverse("events:add_member", args=["venue", self.venue.pk])
        self.client.force_login(self.editor)
        self.assertEqual(self.client.post(url, {"email": "stranger@example.com", "role": "editor"}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(url, {"email": "STRANGER@example.com", "role": "editor"})
        self.assertTrue(self.venue.is_member(self.stranger))

    def test_last_owner_cannot_be_removed(self):
        admin = User.objects.create_superuser("admin@example.com", "pw")
        self.client.force_login(admin)
        owner_membership = self.venue.memberships.get(user=self.owner)
        self.client.post(reverse("events:remove_member", args=["venue", self.venue.pk, owner_membership.pk]))
        self.assertTrue(self.venue.is_member(self.owner))

    def test_unknown_kind_is_404(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("events:manage_page", args=["band", 1])).status_code, 404)


class CityWeekTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.hamburg = City.objects.create(name="Hamburg", slug="hamburg")
        so36 = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        molotow = Venue.objects.create(city=cls.hamburg, name="Molotow", district="St. Pauli")
        Event.objects.create(category=music(), title="Punk Night", venue=so36, starts_at=now + timedelta(days=2))
        Event.objects.create(category=music(), title="Next Month", venue=so36, starts_at=now + timedelta(days=30))
        Event.objects.create(category=music(), title="Yesterday", venue=so36, starts_at=now - timedelta(days=1))
        Event.objects.create(category=music(), title="Garage Night", venue=molotow, starts_at=now + timedelta(days=2))

    def test_week_shows_only_this_city_and_week(self):
        response = self.client.get(reverse("events:city_week", args=["berlin"]))
        self.assertContains(response, "<h1>This week in Berlin</h1>", html=False)
        self.assertContains(response, "Punk Night")
        self.assertNotContains(response, "Next Month")
        self.assertNotContains(response, "Yesterday")
        self.assertNotContains(response, "Garage Night")
        self.assertContains(response, 'href="/week/hamburg/"')

    def test_week_redirects_to_first_city(self):
        self.assertRedirects(self.client.get(reverse("events:this_week")), reverse("events:city_week", args=["berlin"]))

    def test_unknown_city_is_404(self):
        self.assertEqual(self.client.get(reverse("events:city_week", args=["paris"])).status_code, 404)

    def test_list_filters_by_city(self):
        response = self.client.get(reverse("events:event_list"), {"city": "hamburg"})
        self.assertContains(response, "Garage Night")
        self.assertNotContains(response, "Punk Night")
        self.assertContains(response, "St. Pauli")
        self.assertNotContains(response, "Kreuzberg")


class HomeCityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.fan = User.objects.create_user("home@example.com", "pw")
        cls.berlin = berlin()
        cls.hamburg = City.objects.create(name="Hamburg", slug="hamburg")
        so36 = Venue.objects.create(city=cls.berlin, name="SO36", district="Kreuzberg")
        molotow = Venue.objects.create(city=cls.hamburg, name="Molotow", district="St. Pauli")
        Event.objects.create(category=music(), title="Punk Night", venue=so36, starts_at=now + timedelta(days=2))
        Event.objects.create(category=music(), title="Garage Night", venue=molotow, starts_at=now + timedelta(days=2))

    def setUp(self):
        self.client.force_login(self.fan)

    def titles(self, response):
        return [e.title for e in response.context["events"]] + [e.title for e in response.context["on_now"]]

    def set_home_city(self, city):
        self.fan.home_city = city
        self.fan.save(update_fields=["home_city"])

    def test_agenda_opens_on_home_city(self):
        self.set_home_city(self.hamburg)
        response = self.client.get(reverse("events:event_list"))
        self.assertEqual(self.titles(response), ["Garage Night"])
        self.assertEqual(response.context["current_city"], self.hamburg)
        all_chip = next(c for c in response.context["city_chips"] if c["label"] == "All cities")
        self.assertEqual(all_chip["href"], "?city=")
        self.assertFalse(all_chip["active"])
        hamburg_chip = next(c for c in response.context["city_chips"] if c["label"] == "Hamburg")
        self.assertTrue(hamburg_chip["active"])

    def test_agenda_without_home_city_shows_all_cities(self):
        response = self.client.get(reverse("events:event_list"))
        self.assertEqual(self.titles(response), ["Punk Night", "Garage Night"])
        self.assertIsNone(response.context["current_city"])

    def test_empty_city_in_url_shows_all_cities(self):
        self.set_home_city(self.hamburg)
        response = self.client.get(reverse("events:event_list"), {"city": ""})
        self.assertEqual(self.titles(response), ["Punk Night", "Garage Night"])
        self.assertIsNone(response.context["current_city"])

    def test_other_city_in_url_wins_over_home_city(self):
        self.set_home_city(self.hamburg)
        response = self.client.get(reverse("events:event_list"), {"city": "berlin"})
        self.assertEqual(self.titles(response), ["Punk Night"])
        self.assertEqual(response.context["current_city"], self.berlin)

    def test_logged_out_ignores_home_city(self):
        self.set_home_city(self.hamburg)
        self.client.logout()
        response = self.client.get(reverse("events:event_list"))
        self.assertEqual(self.titles(response), ["Punk Night", "Garage Night"])
        self.assertIsNone(response.context["current_city"])

    def test_week_goes_to_home_city(self):
        self.set_home_city(self.hamburg)
        self.assertRedirects(self.client.get(reverse("events:this_week")), reverse("events:city_week", args=["hamburg"]))

    def test_week_without_home_city_goes_to_first_city(self):
        response = self.client.get(reverse("events:this_week"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(response["Location"], (reverse("events:city_week", args=["berlin"]), reverse("events:city_week", args=["hamburg"])))
        # Berlin comes first alphabetically.
        self.assertRedirects(response, reverse("events:city_week", args=["berlin"]))

    def test_week_logged_out_goes_to_first_city(self):
        self.set_home_city(self.hamburg)
        self.client.logout()
        self.assertRedirects(self.client.get(reverse("events:this_week")), reverse("events:city_week", args=["berlin"]))

    def test_deleting_home_city_clears_setting_without_error(self):
        amsterdam = City.objects.create(name="Amsterdam", slug="amsterdam")
        self.set_home_city(amsterdam)
        amsterdam.delete()
        self.fan.refresh_from_db()
        self.assertIsNone(self.fan.home_city)
        self.assertEqual(self.client.get(reverse("events:event_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("events:this_week")).status_code, 302)


class SearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        exhibition = Category.objects.get(slug="exhibition")
        cls.so36 = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.museum = Venue.objects.create(city=berlin(), name="Neue Nationalgalerie", district="Tiergarten")
        cls.promoter = Promoter.objects.create(name="Kreuzberg Nights")
        cls.punk = Event.objects.create(
            category=music(),
            title="Punk Night",
            venue=cls.so36,
            promoter=cls.promoter,
            starts_at=now + timedelta(days=2),
        )
        cls.punk.artists.add(Artist.objects.create(name="Die Ärzte"))
        cls.folk = Event.objects.create(
            category=music(), title="Folk Evening", venue=cls.museum, starts_at=now + timedelta(days=3)
        )
        cls.folk.artists.add(Artist.objects.create(name="Andra"), Artist.objects.create(name="Andra Band"))
        cls.farbe = Event.objects.create(
            category=exhibition, title="Farbe als Raum", venue=cls.museum, starts_at=now + timedelta(days=4)
        )
        cls.hidden = Event.objects.create(
            category=music(), title="Punk Hidden", venue=cls.so36, starts_at=now + timedelta(days=5), is_hidden=True
        )

    def titles(self, response):
        return [e.title for e in response.context["events"]] + [e.title for e in response.context["on_now"]]

    def test_search_by_title(self):
        response = self.client.get(reverse("events:event_list"), {"q": "punk"})
        self.assertEqual(self.titles(response), ["Punk Night"])  # hidden "Punk Hidden" stays out

    def test_search_by_artist_gives_one_row_with_two_matching_artists(self):
        response = self.client.get(reverse("events:event_list"), {"q": "andra"})
        self.assertEqual(self.titles(response), ["Folk Evening"])
        self.assertContains(response, "Folk Evening", count=1)
        self.assertNotContains(response, "Punk Night")

    def test_search_by_venue(self):
        response = self.client.get(reverse("events:event_list"), {"q": "nationalgalerie"})
        self.assertEqual(self.titles(response), ["Folk Evening", "Farbe als Raum"])

    def test_search_by_promoter(self):
        response = self.client.get(reverse("events:event_list"), {"q": "kreuzberg nights"})
        self.assertEqual(self.titles(response), ["Punk Night"])

    def test_search_combines_with_category(self):
        response = self.client.get(reverse("events:event_list"), {"q": "farbe", "category": "music"})
        self.assertEqual(self.titles(response), [])
        response = self.client.get(reverse("events:event_list"), {"q": "farbe", "category": "exhibition"})
        self.assertEqual(self.titles(response), ["Farbe als Raum"])

    def test_empty_state_and_clear_link(self):
        response = self.client.get(reverse("events:event_list"), {"q": "nothing here", "category": "music"})
        self.assertContains(response, "Nothing found for “nothing here”.")
        self.assertContains(response, 'href="/whats-on/?category=music"')

    def test_query_is_escaped(self):
        response = self.client.get(reverse("events:event_list"), {"q": "<script>alert(1)</script>"})
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_chips_keep_q(self):
        response = self.client.get(reverse("events:event_list"), {"q": "punk"})
        chip = next(c for c in response.context["category_chips"] if c["label"] == "Exhibition")
        self.assertEqual(chip["href"], "?q=punk&category=exhibition")

    def test_form_keeps_filter_in_hidden_field(self):
        response = self.client.get(reverse("events:event_list"), {"q": "punk", "category": "music"})
        self.assertContains(response, '<input type="hidden" name="category" value="music">', html=True)
        self.assertContains(response, 'type="search"')


class DateFilterTests(TestCase):
    """Picking a period on the agenda: today, this weekend, the next 7 days or a date."""

    @classmethod
    def setUpTestData(cls):
        cls.berlin = ZoneInfo("Europe/Berlin")
        cls.wednesday = datetime(2027, 5, 12, 10, 0, tzinfo=cls.berlin)
        exhibition = Category.objects.get(slug="exhibition")
        cls.so36 = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.museum = Venue.objects.create(city=berlin(), name="Neue Nationalgalerie", district="Tiergarten")

        def at(year, month, day, hour=20, minute=0, tz=None):
            return datetime(year, month, day, hour, minute, tzinfo=tz or cls.berlin)

        cls.exhibition = Event.objects.create(
            category=exhibition,
            title="Farbe als Raum",
            venue=cls.museum,
            starts_at=at(2027, 5, 1, 10),
            ends_at=at(2027, 5, 31, 18),
        )
        Event.objects.create(category=music(), title="Punk Night", venue=cls.so36, starts_at=at(2027, 5, 12))
        Event.objects.create(category=music(), title="Folk Evening", venue=cls.museum, starts_at=at(2027, 5, 13))
        Event.objects.create(category=music(), title="Friday Afternoon", venue=cls.so36, starts_at=at(2027, 5, 14, 16))
        Event.objects.create(category=music(), title="Friday Gig", venue=cls.so36, starts_at=at(2027, 5, 14, 18))
        Event.objects.create(category=music(), title="Saturday Morning", venue=cls.so36, starts_at=at(2027, 5, 15, 10))
        Event.objects.create(category=music(), title="Saturday Night", venue=cls.so36, starts_at=at(2027, 5, 15, 22))
        Event.objects.create(category=music(), title="Sunday Gig", venue=cls.so36, starts_at=at(2027, 5, 16, 22))
        Event.objects.create(category=music(), title="Monday Midnight", venue=cls.so36, starts_at=at(2027, 5, 17, 0))
        Event.objects.create(category=music(), title="Date Start", venue=cls.so36, starts_at=at(2027, 5, 20, 0))
        Event.objects.create(category=music(), title="Date End", venue=cls.so36, starts_at=at(2027, 5, 21, 0))
        Event.objects.create(category=music(), title="Next Month", venue=cls.so36, starts_at=at(2027, 5, 27))

    def setUp(self):
        self.now = self.wednesday

    def get(self, params=None):
        with patch("django.utils.timezone.now", return_value=self.now):
            return self.client.get(reverse("events:event_list"), params or {})

    def titles(self, response):
        return [e.title for e in response.context["events"]] + [e.title for e in response.context["on_now"]]

    def test_today(self):
        response = self.get({"when": "today"})
        self.assertEqual(self.titles(response), ["Punk Night", "Farbe als Raum"])

    def test_weekend_from_a_weekday(self):
        response = self.get({"when": "weekend"})
        self.assertEqual(
            self.titles(response),
            ["Friday Gig", "Saturday Morning", "Saturday Night", "Sunday Gig", "Farbe als Raum"],
        )

    def test_weekend_when_already_running_starts_now(self):
        self.now = datetime(2027, 5, 15, 12, 0, tzinfo=self.berlin)  # Saturday noon
        response = self.get({"when": "weekend"})
        self.assertEqual(
            self.titles(response),
            ["Saturday Night", "Sunday Gig", "Farbe als Raum"],
        )

    def test_week_is_now_until_seven_days_later(self):
        response = self.get({"when": "week"})
        self.assertIn("Punk Night", self.titles(response))
        self.assertIn("Monday Midnight", self.titles(response))
        self.assertNotIn("Next Month", self.titles(response))

    def test_custom_date(self):
        response = self.get({"date": "2027-05-15"})
        self.assertEqual(
            self.titles(response),
            ["Saturday Morning", "Saturday Night", "Farbe als Raum"],
        )

    def test_custom_date_includes_both_ends_of_the_day_only(self):
        response = self.get({"date": "2027-05-20"})
        self.assertEqual(self.titles(response), ["Date Start", "Farbe als Raum"])

    def test_running_exhibition_is_in_a_later_date(self):
        response = self.get({"date": "2027-05-25"})
        self.assertEqual(self.titles(response), ["Farbe als Raum"])

    def test_invalid_date_shows_the_full_list(self):
        response = self.get({"date": "2027-02-30"})
        self.assertEqual(self.titles(response), self.titles(self.get()))

    def test_unknown_when_is_ignored(self):
        response = self.get({"when": "year"})
        self.assertEqual(self.titles(response), self.titles(self.get()))

    def test_when_and_category_both_apply(self):
        response = self.get({"when": "today", "category": "music"})
        self.assertEqual(self.titles(response), ["Punk Night"])

    def test_date_and_search_both_apply(self):
        response = self.get({"date": "2027-05-15", "q": "saturday night"})
        self.assertEqual(self.titles(response), ["Saturday Night"])

    def test_date_wins_when_both_are_given(self):
        response = self.get({"date": "2027-05-15", "when": "today"})
        self.assertIn("Saturday Night", self.titles(response))
        self.assertNotIn("Punk Night", self.titles(response))

    def test_chips_keep_the_other_parameters(self):
        response = self.get({"q": "night", "category": "music", "when": "today"})
        chips = {c["label"]: c for c in response.context["when_chips"]}
        self.assertEqual(chips["This weekend"]["href"], "?q=night&category=music&when=weekend")
        category_chips = {c["label"]: c for c in response.context["category_chips"]}
        self.assertEqual(category_chips["Exhibition"]["href"], "?q=night&when=today&category=exhibition")

    def test_choosing_a_date_chip_removes_the_date_parameter(self):
        response = self.get({"date": "2027-05-15", "category": "music"})
        chips = {c["label"]: c for c in response.context["when_chips"]}
        self.assertEqual(chips["Today"]["href"], "?category=music&when=today")
        self.assertFalse(any(c["active"] for c in response.context["when_chips"]))

    def test_empty_period_message_and_clear_link(self):
        response = self.get({"date": "2027-06-01", "category": "music"})
        self.assertContains(response, "Nothing on in this period.")
        self.assertContains(response, 'href="/whats-on/?category=music"')
        self.assertContains(response, "Clear the date")

    def test_date_form_keeps_other_parameters(self):
        response = self.get({"q": "night", "city": "berlin", "category": "music", "district": "Kreuzberg"})
        self.assertContains(response, 'name="date"')
        self.assertContains(response, '<input type="hidden" name="q" value="night">', html=True)
        self.assertContains(response, '<input type="hidden" name="city" value="berlin">', html=True)
        self.assertContains(response, '<input type="hidden" name="category" value="music">', html=True)
        self.assertContains(response, '<input type="hidden" name="district" value="Kreuzberg">', html=True)
        self.assertContains(response, '<button type="submit" class="button">Go</button>', html=True)
        self.assertContains(response, 'aria-label="Filter by date"')


class PriceFilterTests(TestCase):
    """Filtering the agenda by price: free, up to €10, up to €25."""

    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.city = berlin()
        cls.hamburg = City.objects.create(name="Hamburg", slug="hamburg")
        so36 = Venue.objects.create(city=cls.city, name="SO36", district="Kreuzberg")
        molotow = Venue.objects.create(city=cls.hamburg, name="Molotow", district="St. Pauli")
        exhibition = Category.objects.get(slug="exhibition")

        def event(title, price, venue=so36, category=None):
            return Event.objects.create(
                category=category or music(),
                title=title,
                venue=venue,
                starts_at=now + timedelta(days=2),
                price=price,
            )

        event("Free Show", 0)
        event("Cheap Show", 5)
        event("Ten Euro Show", 10)
        event("Ten Fifty Show", "10.50")
        event("Twenty Five Show", 25)
        event("Twenty Six Show", "25.50")
        event("Unknown Price Show", None)
        event("Hamburg Free Show", 0, venue=molotow)
        event("Free Exhibition", 0, category=exhibition)

    def get(self, params=None):
        return self.client.get(reverse("events:event_list"), params or {})

    def titles(self, response):
        return [e.title for e in response.context["events"]] + [e.title for e in response.context["on_now"]]

    def test_free_only_shows_price_zero(self):
        response = self.get({"price": "free"})
        self.assertEqual(
            sorted(self.titles(response)),
            sorted(["Free Show", "Hamburg Free Show", "Free Exhibition"]),
        )
        self.assertNotContains(response, "Cheap Show")
        self.assertNotContains(response, "Unknown Price Show")

    def test_up_to_ten(self):
        response = self.get({"price": "10"})
        self.assertEqual(
            sorted(self.titles(response)),
            sorted(["Free Show", "Cheap Show", "Ten Euro Show", "Hamburg Free Show", "Free Exhibition"]),
        )
        self.assertNotContains(response, "Ten Fifty Show")

    def test_up_to_twenty_five(self):
        response = self.get({"price": "25"})
        self.assertIn("Twenty Five Show", self.titles(response))
        self.assertNotIn("Twenty Six Show", self.titles(response))
        self.assertNotIn("Unknown Price Show", self.titles(response))

    def test_unknown_price_is_ignored(self):
        response = self.get({"price": "50"})
        self.assertEqual(sorted(self.titles(response)), sorted(self.titles(self.get())))

    def test_combines_with_city_and_category(self):
        response = self.get({"price": "free", "city": "berlin", "category": "music"})
        self.assertEqual(sorted(self.titles(response)), sorted(["Free Show"]))

    def test_no_price_filter_shows_null_prices(self):
        self.assertIn("Unknown Price Show", self.titles(self.get()))

    def test_price_chips_keep_other_filters(self):
        response = self.get({"price": "free", "category": "music"})
        chips = {c["label"]: c for c in response.context["price_chips"]}
        self.assertEqual(chips["Any price"]["href"], "?category=music")
        self.assertEqual(chips["Up to €10"]["href"], "?category=music&price=10")
        self.assertTrue(chips["Free"]["active"])

    def test_help_text_and_empty_message(self):
        response = self.get({"price": "free"})
        self.assertContains(response, "Events without a listed price are hidden while a price filter is on.")
        self.assertNotContains(self.get(), "Events without a listed price are hidden while a price filter is on.")
        response = self.get({"price": "free", "city": "hamburg", "category": "exhibition"})
        self.assertContains(response, "Nothing coming up for this price.")
        self.assertContains(response, "Clear the price")
        self.assertContains(response, 'href="/whats-on/?city=hamburg&amp;category=exhibition"')


class SubmissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.booker = User.objects.create_user("booker@example.com", "pw")
        cls.admin = User.objects.create_superuser("admin@example.com", "pw")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36")

    def data(self, **extra):
        data = {
            "title": "Punk Night",
            "category": music().pk,
            "starts_at": "2030-10-02T20:00",
            "relation": "Booker",
            "price": "12",
        }
        data.update(extra)
        return data

    def test_needs_login(self):
        response = self.client.get(reverse("events:submit_event"))
        self.assertRedirects(response, f"{reverse('account_login')}?next={reverse('events:submit_event')}")

    def test_submission_waits_for_approval(self):
        self.client.force_login(self.booker)
        response = self.client.post(reverse("events:submit_event"), self.data(venue=self.venue.pk))
        self.assertRedirects(response, reverse("accounts:dashboard"))
        submission = EventSubmission.objects.get()
        self.assertEqual((submission.submitted_by, submission.status), (self.booker, EventSubmission.PENDING))
        self.assertFalse(Event.objects.exists())
        self.assertContains(self.client.get(reverse("accounts:dashboard")), "Waiting for review")

    def test_venue_or_new_venue_required(self):
        self.client.force_login(self.booker)
        response = self.client.post(reverse("events:submit_event"), self.data())
        self.assertContains(response, "Pick a venue above")
        response = self.client.post(reverse("events:submit_event"), self.data(venue=self.venue.pk, starts_at="2020-01-01T20:00"))
        self.assertContains(response, "in the past")
        self.assertFalse(EventSubmission.objects.exists())

    def test_admin_approves_new_venue(self):
        self.client.force_login(self.booker)
        self.client.post(
            reverse("events:submit_event"),
            self.data(new_venue_name="Cassiopeia", new_venue_district="Friedrichshain", new_venue_city=berlin().pk),
        )
        submission = EventSubmission.objects.get()
        self.client.force_login(self.admin)
        self.client.post(
            reverse("admin:events_eventsubmission_changelist"),
            {"action": "approve", "_selected_action": [submission.pk]},
        )
        submission.refresh_from_db()
        event = Event.objects.get()
        self.assertEqual(submission.status, EventSubmission.APPROVED)
        self.assertEqual(submission.event, event)
        self.assertEqual((event.venue.name, event.venue.city, event.created_by), ("Cassiopeia", berlin(), self.booker))
        self.assertFalse(event.can_edit(self.booker))  # venue access is still granted by hand

    def test_admin_rejects(self):
        submission = EventSubmission.objects.create(category=music(), 
            submitted_by=self.booker, venue=self.venue, title="Spam", starts_at=timezone.now(), relation="x"
        )
        self.client.force_login(self.admin)
        url = reverse("admin:events_eventsubmission_changelist")
        action = {"action": "reject", "_selected_action": [submission.pk]}
        # Without a ground and a note there is nothing to tell the submitter (DSA art. 17).
        self.client.post(url, action)
        self.client.post(url, action | {"ground": "editorial"})
        submission.refresh_from_db()
        self.assertEqual((submission.status, mail.outbox), (EventSubmission.PENDING, []))
        EventSubmission.objects.filter(pk=submission.pk).update(review_note="This is an advert.")
        self.client.post(url, action | {"ground": "illegal"})  # which law? (DSA art. 17(3)(d))
        self.assertEqual(mail.outbox, [])
        self.client.post(url, action | {"ground": "editorial"})
        submission.refresh_from_db()
        self.assertEqual(submission.rejection_ground, "editorial")
        self.assertEqual(mail.outbox[0].to, [self.booker.email])
        for text in ("This is an advert.", "Not something we list", "A person made this decision", "court"):
            self.assertIn(text, mail.outbox[0].body)
        self.assertEqual(submission.status, EventSubmission.REJECTED)
        self.assertFalse(Event.objects.exists())
        with self.assertRaises(ValueError):
            submission.approve()


class CategoryAndRunTests(TestCase):
    """Events of every kind, and ones that run for days (exhibitions, festivals)."""

    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.exhibition = Category.objects.get(slug="exhibition")
        museum = Venue.objects.create(city=berlin(), name="Neue Nationalgalerie", district="Tiergarten")
        club = Venue.objects.create(city=berlin(), name="SO36", district="Kreuzberg")
        cls.running = Event.objects.create(
            category=cls.exhibition,
            title="Farbe als Raum",
            venue=museum,
            starts_at=now - timedelta(days=30),
            ends_at=now + timedelta(days=60),
        )
        Event.objects.create(
            category=cls.exhibition,
            title="Closed Show",
            venue=museum,
            starts_at=now - timedelta(days=90),
            ends_at=now - timedelta(days=1),
        )
        Event.objects.create(category=music(), title="Punk Night", venue=club, starts_at=now + timedelta(days=2))

    def test_running_exhibition_is_on_now(self):
        response = self.client.get(reverse("events:event_list"))
        self.assertContains(response, "On now")
        self.assertEqual([e.title for e in response.context["on_now"]], ["Farbe als Raum"])
        self.assertEqual([e.title for e in response.context["events"]], ["Punk Night"])
        self.assertNotContains(response, "Closed Show")

    def test_filter_by_category_keeps_city(self):
        response = self.client.get(reverse("events:event_list"), {"category": "exhibition", "city": "berlin"})
        self.assertContains(response, "Farbe als Raum")
        self.assertNotContains(response, "Punk Night")
        chip = next(c for c in response.context["category_chips"] if c["label"] == "Music")
        self.assertEqual(chip["href"], "?city=berlin&category=music")

    def test_week_lists_running_things_once(self):
        response = self.client.get(reverse("events:city_week", args=["berlin"]))
        self.assertEqual([e.title for e in response.context["running"]], ["Farbe als Raum"])
        self.assertContains(response, "All week")
        self.assertContains(response, "Farbe als Raum", count=1)
        self.assertContains(response, "Punk Night")
        self.assertNotContains(response, "Closed Show")
        response = self.client.get(reverse("events:city_week", args=["berlin"]), {"category": "music"})
        self.assertNotContains(response, "Farbe als Raum")

    def test_running_exhibition_can_be_saved_and_logged(self):
        self.client.force_login(User.objects.create_user("fan@example.com", "pw"))
        response = self.client.get(self.running.get_absolute_url())
        self.assertContains(response, "I was there")
        self.assertContains(response, ">Save<")
        self.assertContains(response, "Exhibition")

    def test_end_before_start_is_refused(self):
        owner = User.objects.create_user("owner@example.com", "pw")
        venue = self.running.venue
        venue.memberships.create(user=owner, role=Membership.OWNER)
        self.client.force_login(owner)
        response = self.client.post(
            reverse("events:create_event", args=["venue", venue.pk]),
            {
                "title": "Backwards",
                "category": self.exhibition.pk,
                "starts_at": "2030-10-02T10:00",
                "ends_at": "2030-09-01T18:00",
            },
        )
        self.assertContains(response, "can&#x27;t be before the start")
        self.assertFalse(Event.objects.filter(title="Backwards").exists())

    def test_submit_running_exhibition(self):
        """An exhibition that already opened can be submitted, as long as it hasn't closed."""
        self.client.force_login(User.objects.create_user("curator@example.com", "pw"))
        data = {
            "title": "Late Addition",
            "category": self.exhibition.pk,
            "venue": self.running.venue.pk,
            "starts_at": "2020-01-01T10:00",
            "ends_at": "2030-01-01T18:00",
            "relation": "Curator",
        }
        self.assertRedirects(self.client.post(reverse("events:submit_event"), data), reverse("accounts:dashboard"))
        submission = EventSubmission.objects.get()
        self.assertEqual(submission.approve().category, self.exhibition)


class EventIcsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.city = City.objects.create(name="Berlin", slug="berlin-ics")
        cls.venue = Venue.objects.create(city=cls.city, name="SO36", address="Oranienstraße 190", district="Kreuzberg")
        cls.event = Event.objects.create(
            category=music(),
            title="Punk, Folk; Night\nLive",
            venue=cls.venue,
            starts_at=now + timedelta(days=3),
            description="A noisy evening.\nBring earplugs. " + "x" * 600,
        )
        cls.multi_day = Event.objects.create(
            category=music(),
            title="Long Exhibition",
            venue=cls.venue,
            starts_at=now + timedelta(days=4),
            ends_at=now + timedelta(days=9),
        )
        cls.hidden = Event.objects.create(
            category=music(), title="Secret", venue=cls.venue, starts_at=now + timedelta(days=5), is_hidden=True
        )

    def test_downloads_one_event_without_login(self):
        response = self.client.get(reverse("events:event_ics", args=[self.event.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertEqual(response["Content-Disposition"], f'attachment; filename="liveaux-{self.event.pk}.ics"')
        body = response.content.decode()
        self.assertTrue(body.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertEqual(body.count("BEGIN:VEVENT"), 1)
        self.assertEqual(body.count("END:VCALENDAR"), 1)
        self.assertIn(f"UID:event-{self.event.pk}@testserver", body)
        expected_start = timezone.localtime(self.event.starts_at).astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        expected_end = (self.event.starts_at + timedelta(hours=2)).astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.assertIn(f"DTSTART:{expected_start}", body)
        self.assertIn(f"DTEND:{expected_end}", body)
        self.assertIn("LOCATION:SO36\\, Oranienstraße 190\\, Berlin", body)
        self.assertIn("URL:https://testserver" + self.event.get_absolute_url(), body)
        # Description is cut to 500 characters and escaped.
        description = body.split("DESCRIPTION:", 1)[1].split("\r\n", 1)[0]
        self.assertTrue(description.startswith("A noisy evening.\\nBring earplugs. "))
        self.assertNotIn("x" * 500, body)

    def test_title_is_escaped_and_lines_folded(self):
        response = self.client.get(reverse("events:event_ics", args=[self.event.pk]))
        raw = response.content
        unfolded = raw.decode().replace("\r\n ", "")
        self.assertIn("SUMMARY:Punk\\, Folk\\; Night\\nLive", unfolded)
        self.assertIn("LOCATION:SO36\\, Oranienstraße 190\\, Berlin", unfolded)
        for line in raw.split(b"\r\n"):
            self.assertLessEqual(len(line), 75)

    def test_multi_day_event_is_all_day(self):
        response = self.client.get(reverse("events:event_ics", args=[self.multi_day.pk]))
        body = response.content.decode()
        start = timezone.localdate(self.multi_day.starts_at).strftime("%Y%m%d")
        end = (timezone.localdate(self.multi_day.ends_at) + timedelta(days=1)).strftime("%Y%m%d")
        self.assertIn(f"DTSTART;VALUE=DATE:{start}", body)
        self.assertIn(f"DTEND;VALUE=DATE:{end}", body)
        self.assertIn("SUMMARY:Long Exhibition", body)

    def test_hidden_or_unknown_event_is_404(self):
        self.assertEqual(self.client.get(reverse("events:event_ics", args=[self.hidden.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("events:event_ics", args=[999])).status_code, 404)

    def test_event_page_has_calendar_button(self):
        response = self.client.get(self.event.get_absolute_url())
        self.assertContains(response, "Add to calendar")
        self.assertContains(response, reverse("events:event_ics", args=[self.event.pk]))


class SavedEventsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.fan = User.objects.create_user("saved@example.com", "a-long-password")
        cls.other = User.objects.create_user("other-saved@example.com", "a-long-password")
        cls.venue = Venue.objects.create(city=berlin(), name="SO36", address="Oranienstraße 190")
        cls.soon = Event.objects.create(
            category=music(), title="Soon Show", venue=cls.venue, starts_at=now + timedelta(days=2)
        )
        cls.later = Event.objects.create(
            category=music(), title="Later Show", venue=cls.venue, starts_at=now + timedelta(days=4)
        )
        cls.past = Event.objects.create(
            category=music(), title="Old Saved", venue=cls.venue, starts_at=now - timedelta(days=3)
        )
        cls.past_logged = Event.objects.create(
            category=music(), title="Logged Before", venue=cls.venue, starts_at=now - timedelta(days=5)
        )
        cls.hidden = Event.objects.create(
            category=music(),
            title="Hidden Saved",
            venue=cls.venue,
            starts_at=now + timedelta(days=3),
            is_hidden=True,
        )
        cls.other_event = Event.objects.create(
            category=music(), title="Other Saved", venue=cls.venue, starts_at=now + timedelta(days=1)
        )
        cls.unsaved = Event.objects.create(
            category=music(), title="Not Saved", venue=cls.venue, starts_at=now + timedelta(days=1)
        )
        for event in (cls.soon, cls.later, cls.past, cls.past_logged, cls.hidden):
            event.saved_by.add(cls.fan)
        cls.other_event.saved_by.add(cls.other)
        LogEntry.objects.create(user=cls.fan, event=cls.past_logged)

    def _token(self, user):
        return signing.dumps(user.pk, salt=f"saved-feed:{user.password[-12:]}")

    def _feed_url(self, user):
        return reverse("events:saved_feed", args=[self._token(user)])

    def test_page_needs_login(self):
        page = reverse("events:saved_events")
        response = self.client.get(page)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response["Location"])

    def test_page_shows_coming_up_and_past(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("events:saved_events"))
        body = response.content.decode()
        self.assertContains(response, "Coming up")
        self.assertContains(response, "Past")
        self.assertContains(response, "Calendar feed")
        self.assertContains(response, "Soon Show")
        self.assertContains(response, "Later Show")
        self.assertContains(response, "Old Saved")
        self.assertContains(response, "Logged Before")
        self.assertNotContains(response, "Hidden Saved")
        self.assertNotContains(response, "Other Saved")
        self.assertNotContains(response, "Not Saved")
        # Coming up is ascending on date, past descending.
        self.assertLess(body.index("Soon Show"), body.index("Later Show"))
        self.assertLess(body.index("Old Saved"), body.index("Logged Before"))
        # The button to log a past event shows only when it isn't in the log yet.
        self.assertEqual(body.count(">I was there</button>"), 1)
        self.assertContains(response, "You were there")

    def test_past_shows_at_most_fifty_newest(self):
        now = timezone.now()
        for n in range(50):
            event = Event.objects.create(
                category=music(),
                title=f"Older {n:02d}",
                venue=self.venue,
                starts_at=now - timedelta(days=10 + n),
            )
            event.saved_by.add(self.fan)
        self.client.force_login(self.fan)
        response = self.client.get(reverse("events:saved_events"))
        self.assertContains(response, "Older 47")
        self.assertNotContains(response, "Older 48")
        self.assertNotContains(response, "Older 49")

    def test_empty_page_has_one_plain_sentence(self):
        user = User.objects.create_user("empty-saved@example.com", "a-long-password")
        self.client.force_login(user)
        response = self.client.get(reverse("events:saved_events"))
        self.assertContains(response, "Nothing saved yet.")
        self.assertContains(response, "Calendar feed")

    def test_page_shows_feed_url(self):
        self.client.force_login(self.fan)
        response = self.client.get(reverse("events:saved_events"))
        match = re.search(r'value="http://testserver(/me/saved/calendar/[^"]+\.ics)"', response.content.decode())
        self.assertIsNotNone(match)
        self.assertEqual(self.client.get(match.group(1)).status_code, 200)
        self.assertContains(response, "Anyone who has the link can see the events you saved.")

    def test_dashboard_and_menu_link_to_saved(self):
        self.client.force_login(self.fan)
        saved_url = reverse("events:saved_events")
        dashboard = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(dashboard, f'href="{saved_url}"')
        self.assertContains(dashboard, "All saved")
        agenda = self.client.get(reverse("events:event_list"))
        self.assertContains(agenda, f'href="{saved_url}"')

    def test_feed_with_valid_token_lists_coming_saved_events(self):
        self.client.logout()
        response = self.client.get(self._feed_url(self.fan))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "private, max-age=900")
        body = response.content.decode()
        self.assertTrue(body.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(body.endswith("END:VCALENDAR\r\n"))
        self.assertIn("SUMMARY:Soon Show", body)
        self.assertIn("SUMMARY:Later Show", body)
        self.assertIn(f"UID:event-{self.soon.pk}@testserver", body)
        self.assertNotIn("SUMMARY:Old Saved", body)
        self.assertNotIn("SUMMARY:Logged Before", body)
        self.assertNotIn("SUMMARY:Hidden Saved", body)
        self.assertNotIn("SUMMARY:Other Saved", body)
        self.assertNotIn("SUMMARY:Not Saved", body)

    def test_bad_tokens_are_404(self):
        valid = self._token(self.fan)
        for token in ("nonsense", valid + "x", signing.dumps(self.fan.pk, salt="saved-feed"), signing.dumps(999, salt="saved-feed:x")):
            self.assertEqual(self.client.get(reverse("events:saved_feed", args=[token])).status_code, 404)

    def test_password_change_invalidates_old_token(self):
        old_url = self._feed_url(self.fan)
        self.assertEqual(self.client.get(old_url).status_code, 200)
        self.fan.set_password("a-new-password")
        self.fan.save()
        self.assertEqual(self.client.get(old_url).status_code, 404)
        self.assertEqual(self.client.get(self._feed_url(self.fan)).status_code, 200)
