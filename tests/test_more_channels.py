"""More channels for a match, and later days' files that stay the same (0.3.72). Clubs, stations and programmes are invented."""
import unittest
from datetime import datetime, timezone

from sportsliveinfo import coverage, dictionary, feed, guide, guide_supplement, linking, teams

NOW = datetime(2027, 1, 2, 10, tzinfo=timezone.utc)
DOCUMENT = {"channels": [
    {"id": "LakeSport2.ca", "name": "Lake Sport 2", "country": "CA", "categories": ["sports"],
     "feeds": [{"id": "SD", "main": True}, {"id": "West"}, {"id": "Plus1"}]},
    {"id": "HillSport.de", "name": "Hill Sport", "country": "DE", "categories": ["sports"], "feeds": [{"id": "HD"}, {"id": "UHD"}]},
    {"id": "OldSport.de", "name": "Old Sport", "country": "DE", "closed": "2020-01-01"}]}


def programme(channel, title, start="2027-01-02T15:00:00+00:00", end="2027-01-02T17:00:00+00:00", **more):
    return dict({"channel_id": channel, "title": title, "start_utc": start, "end_utc": end}, **more)


def event(home="Oakford", away="Millbury", **more):
    return dict({"id": "a:1", "source_id": "a", "sport": "football", "competition": "National League", "title": "%s v %s" % (home, away),
                 "participants": [home, away], "start_utc": "2027-01-02T15:00:00+00:00", "start_precision": "exact"}, **more)


class OwnIdTests(unittest.TestCase):
    def setUp(self):
        self.resolver = dictionary.Resolver(DOCUMENT)

    def named(self, channel_id, name, source="farleyflex"):
        found = linking._named_by_own_id(self.resolver, source, channel_id, name)
        return found and found[0]

    def test_id_and_name_agree(self):
        self.assertEqual(self.named("LakeSport2.ca", "Lake Sport 2 HD"), "LakeSport2.ca")
        self.assertEqual(self.named("LakeSport2.ca@SD", "Lake Sport 2"), "LakeSport2.ca")
        self.assertEqual(self.named("LakeSport2.ca@West", "Lake Sport 2"), "LakeSport2.ca@West")

    def test_anything_else_says_nothing(self):
        for channel_id, name in (("LakeSport2.ca", "Lake Sport 3"), ("LakeSport2.ca", "Lake Sport"), ("LakeSport2.ca@Plus1", "Lake Sport 2"),
                                 ("LakeSport2.ca", "Lake Sport 2 +1"), ("LakeSport2.ca@East", "Lake Sport 2"), ("OldSport.de", "Old Sport"),
                                 ("HillSport.de@UHD", "Hill Sport"), ("HillSport.de", "Hill Sport UHD"), ("lake 2", "Lake Sport 2"), ("", "")):
            self.assertIsNone(self.named(channel_id, name), (channel_id, name))

    def links(self, title, events):
        found = {"channels": {"LakeSport2.ca": "Lake Sport 2"}, "programmes": [programme("LakeSport2.ca", title, is_live=True)]}
        return linking.broadcast_candidates(events, [("farleyflex", found)], NOW, dictionary_document=DOCUMENT)

    def test_it_adds_to_a_match_without_confirming_it(self):
        fixture = event()
        link = self.links("Football: Oakford v Millbury", [fixture])["a:1"][1][0]
        self.assertEqual((link["canonical_channel_id"], link["channel_identity_method"]), ("LakeSport2.ca", "guide_id"))
        self.assertIsNone(linking.confirmed_in(fixture, link))
        self.assertFalse(linking.is_curated_candidate(link))

    def test_it_never_makes_an_event(self):
        row = [datetime(2027, 1, 2, 15, tzinfo=timezone.utc), datetime(2027, 1, 2, 17, tzinfo=timezone.utc), ["oakford v millbury"],
               "football oakford v millbury", True, "LakeSport2.ca", "Lake Sport 2", "farleyflex", "guide_id", "high", ("sports",),
               ("Football: Oakford v Millbury", "")]
        self.assertEqual(linking._guide_live_events([(0, tuple(row))], {}, {}, NOW), [])


class GuideNameTests(unittest.TestCase):
    def test_country_marks(self):
        for name in ("FR | Lake Sport", "FR \u00b7 Lake Sport", "FR\u00b7Lake Sport"):
            self.assertEqual(guide.named_country("es_doblem", name, "ES"), ("Lake Sport", "FR"), name)
        self.assertEqual(guide.named_country("es_doblem", "Lake \u00b7 Sport", "ES"), ("Lake \u00b7 Sport", "ES"))

    def test_national_league_channels(self):
        names = {name: linking.canonical_channel("es_doblem", name, name) for name in ("DAZN National League", "DAZN National League 7 HD")}
        self.assertEqual(names, {"DAZN National League": "es.dazn.national_league.1", "DAZN National League 7 HD": "es.dazn.national_league.7"})
        self.assertIsNone(linking.canonical_channel("epgshare_uk", "x", "DAZN National League 7"))

    def test_clubs_and_sponsors(self):
        self.assertTrue(linking._matches(event("Oakford Foot", "Millbury", competition="Ligue 2"), linking._programme_index(
            [("es_doblem", {"channels": {"x": "x"}, "programmes": [programme("x", "Football : Ligue 2 BKT - Oakford Foot / Millbury")]})],
            NOW, datetime(2027, 1, 3, tzinfo=timezone.utc), coverage={}, channel_identities={("es_doblem", "x"): ("fr.x", "registry", "high", ("sports",))})[0]))
        self.assertTrue(any({"red star 93", "red star"} <= set(row) for row in teams.CLUB_FORMS))


class CanadaTests(unittest.TestCase):
    def test_province(self):
        self.assertEqual(guide_supplement.with_province("CTV Calgary"), ("CTV Calgary Alberta", "CTV Calgary AB"))
        self.assertEqual(guide_supplement.with_province("CBC Prince Albert"), ("CBC Prince Albert Saskatchewan", "CBC Prince Albert SK"))
        for name in ("CTV News", "CTV Calgary News", "Lake TV Calgary", "CTV Oakford"):
            self.assertEqual(guide_supplement.with_province(name), (), name)


class EventChannelTests(unittest.TestCase):
    def test_kind(self):
        for name in ("Lake Event 12", "Lake TV 3 (Live Event Only)", "LAKE SPORT 4 [EVENTS]", "Lake | Event #2", "LAKE EVENTS 2 HD"):
            self.assertEqual(coverage.classify_kind("INT | Lake", name), "event_slot", name)
        for name in ("Lake Main Event", "Lake Main Event 1", "Lake Event 4K", "Lake Event 2027", "Lake Eventful TV"):
            self.assertEqual(coverage.classify_kind("INT | Lake", name), "linear", name)


class SteadyFileTests(unittest.TestCase):
    def seen(self, **more):
        return feed._event_public(event(status="NS", **more), observed_fallback="2027-01-02T04:11:09+00:00")["status_observed_at"]

    def test_only_a_later_day_still_to_come_is_rounded(self):
        self.assertEqual(self.seen(start_utc="2027-01-03T15:00:00+00:00"), "2027-01-02T00:00:00Z")
        self.assertEqual(self.seen(), "2027-01-02T04:11:09Z")
        self.assertEqual(self.seen(start_utc="2027-01-03T15:00:00+00:00", status_normalized="postponed"), "2027-01-02T00:00:00Z")
        self.assertEqual(self.seen(start_utc="2027-01-03T15:00:00+00:00", status_normalized="live"), "2027-01-02T04:11:09Z")


if __name__ == "__main__":
    unittest.main()
