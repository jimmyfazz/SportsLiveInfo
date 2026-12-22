"""Provider channels against guides and events (0.3.46). Fictional teams; channel names are public brand names."""
import unittest
from datetime import datetime, timezone

from sportsliveinfo import coverage, dictionary, event_slots, guide, teams

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)      # Tuesday
GUIDE_MAP = {"guides": [
    {"source_id": "epgshare_hk", "market": "HK", "channels": [
        {"id": "Now.Sports.1.hk", "name": "Now Sports 1", "service": "hk.now.sports.1", "programmes_7d": 46},
        {"id": "Now.Sports.2.hk", "name": "Now Sports 2", "service": "hk.now.sports.2", "programmes_7d": 38},
        {"id": "beIN.SPORTS.1.hk", "name": "beIN SPORTS 1", "service": "hk.bein.sports.1", "programmes_7d": 57}]},
    {"source_id": "epgshare_my", "market": "MY", "channels": [
        {"id": "beIN.SPORTS.1.my", "name": "beIN SPORTS 1", "service": "my.bein.sports.1", "programmes_7d": 55}]}]}


def row(category, name, tvg_id="", events=()):
    return coverage.reconcile_channel({"category": category, "name": name, "tvg_id": tvg_id}, guide_map=GUIDE_MAP,
                                      now=NOW, events=events)


class GuideIdTests(unittest.TestCase):
    def test_dots_capitals_and_hd_do_not_matter_but_country_plus_and_number_do(self):
        fold = guide.fold_id
        self.assertEqual(fold("NowSportsPremierLeague1.hk"), fold("Now.Sports.Premier.League.1.hk"))
        self.assertEqual(fold("HubSports1.sg"), fold("Hub.Sports.1.HD.sg"))
        self.assertEqual(fold("beINSPORTS2.sg"), fold("beIN.SPORTS.2.(HD).sg"))
        self.assertNotEqual(fold("beINSPORTS1.hk"), fold("beIN.SPORTS.1.my"))
        self.assertNotEqual(fold("SkySports.uk"), fold("SkySports+.uk"))
        self.assertNotEqual(fold("SkySport1.nz"), fold("SkySport11.nz"))
        for other in ("", None, "42680C3C-580F-43DA-BDD8-02651BD10F32", "BBCOne.uk@Wales", "HillTown.efl", "123"):
            self.assertIsNone(fold(other))

    def test_folded_id_reaches_the_guide(self):
        found = row("SPORTS | Now HK", "HK | Now Sports 1", "NowSports1.hk")
        self.assertEqual((found["identity"], found["identity_method"], found["guide_channel"]),
                         ("hk.now.sports.1", "provider_id_folded", "Now.Sports.1.hk"))

    def test_folded_id_with_another_number_is_refused(self):
        found = row("SPORTS | Now HK", "HK | Now HK PL 8 FHD", "NowSports1.hk")
        self.assertEqual((found["identity"], found["guide_channel"]), ("", ""))

    def test_the_name_wins_over_an_id_of_another_channel(self):
        found = row("SPORTS | Now HK", "HK | Now Sports 2", "beINSPORTS1.hk")
        self.assertEqual((found["identity"], found["guide_channel"]), ("hk.now.sports.2", "Now.Sports.2.hk"))

    def test_an_id_that_reads_like_the_name_is_kept(self):
        self.assertTrue(coverage.id_agrees_with_name("KinoTV.pl", "PL | Kino TV", "PL"))
        self.assertFalse(coverage.id_agrees_with_name("SuperSport1.al", "IT | Sky Sport Max FHD", "IT"))

    def test_placeholders_and_other_clubs_ids_are_not_used(self):
        usable = coverage.usable_guide_id
        self.assertEqual(usable("EPL 05", "CheckFixtures.exampledummy"), "")
        self.assertEqual(usable("EFL | Lake City (Stream 1)", "HillTown.efl"), "")
        self.assertEqual(usable("EFL | Stoneham City", "HillCity.efl"), "")           # a shared "City" proves nothing
        for name, tvg in (("EFL | Hill Town (Stream 1)", "HillTown.efl"), ("EFL | Manford City", "ManCity.epl"),
                          ("SPFL | Hearths FC TV", "HearthofLakeland.spfl"), ("EFL | Queens Lane Rovers", "QLR.efl"),
                          ("UK | Anything", "Another.uk")):
            self.assertEqual(usable(name, tvg), tvg)


class MarketTests(unittest.TestCase):
    def test_hong_kong_malaysia_singapore(self):
        for category, name, market in (("SPORTS | Now HK", "x", "HK"), ("", "HK | Now Sports 1", "HK"),
                                       ("SPORTS | Astro Sports", "x", "MY"), ("", "MY | Astro Arena", "MY"),
                                       ("LIVE | Hub Premier", "Hub Premier 1", "SG"), ("", "SG | beIN Sports 1", "SG"),
                                       ("DE | Doku", "DE | Astro TV", "DE"), ("INR | Malayalam", "IN-MY | Some TV", "IN")):
            self.assertEqual(coverage.market_of(category, name), market, (category, name))

    def test_service_names(self):
        service = dictionary.registry_service
        for name, market, wanted in (
                ("HK | Now HK PL 1 FHD", "HK", "hk.now.sports.premier_league.1"), ("HK | NowHK beIN 2 FHD", "HK", "hk.bein.sports.2"),
                ("HK | Now HK Sports 4K 1 UHD", "HK", "hk.now.sports.4k1"), ("HK | NowHK Sports 688", "HK", "hk.now.sports.688"),
                ("MY | Astro Premier League 1 HD", "MY", "my.astro.premier_league"),
                ("MY | Astro Premier League 4 HD", "MY", "my.astro.premier_league.4"), ("Hub Premier 6 HD", "SG", "sg.hub.premier.6"),
                ("beIN SPORTS (HD)", "SG", "sg.bein.sports.1"), ("UK-Sky Sports Action/NFL FHD", "GB", "gb.sky.sports.action"),
                ("HK | Now HK PL 9", "HK", None), ("beIN SPORTS 1 (G) - HEVC", "HK", None)):
            self.assertEqual(service(name, market), wanted, name)

    def test_same_brand_in_another_country_never_lends_its_guide(self):
        self.assertEqual(row("SG | Sports", "SG | beIN Sports 1")["guide_channel"], "")
        self.assertEqual(row("SG | Sports", "SG | beIN Sports 1")["identity"], "sg.bein.sports.1")


class EventNameTests(unittest.TestCase):
    def setUp(self):
        self.events = [{"id": "x", "sport": "Football", "participants": ["Aston Villa FC", "Leeds United FC"],
                        "start_utc": "2026-12-26T12:30:00Z"}]
        names = teams.match_names(self.events)
        self.events[0]["match_names"] = names["x"]

    def link(self, name, category=""):
        return row(category or "LIVE | Football Events", name, events=self.events)["event_id"]

    def test_names_that_are_this_match(self):
        for name in ("EPL 05 | Aston Villa vs Leeds (Sat 12:30 UK)", "EPL 05 | Villa v Leeds (Sat 12:30 UK)",
                     "EPL 05 | Leeds Utd vs Aston Villa 26 Dec 12:30 UK", "EPL 05: Aston Villa v Leeds United 26th Dec 12:30pm"):
            self.assertEqual(self.link(name), "x", name)
        self.assertEqual(self.link("EPL: Aston Villa vs Leeds United @ Dec 26 7:20 AM :Paramount+  05", "SPORTS | Paramount+"), "x")

    def test_names_that_are_not(self):
        for name in ("EPL 05 | Villa v Leeds (Sun 12:30 UK)", "EPL 05 | Villa v Leeds (Sat 17:30 UK)",
                     "WSL Women | Villa v Leeds (Sat 12:30 UK)", "EPL 05 | Villa U21 v Leeds U21 (Sat 12:30 UK)",
                     "EPL 05 | Villa Nova v Leeds (Sat 12:30 UK)", "EPL 05 | Villa v Leeds 19 Dec 12:30 UK", "EPL 05 | Villa v Leeds"):
            self.assertEqual(self.link(name), "", name)

    def test_day_before_month_does_not_swallow_a_channel_number(self):
        slot = event_slots.parse_slot("NBA 07 Dec 9 8:00 PM Lake City vs River Wanderers", now=NOW)
        self.assertEqual((slot["slot"], slot["participants"], slot["start_utc"]),
                         ("NBA 07", ["Lake City", "River Wanderers"], "2026-12-09T20:00:00Z"))


if __name__ == "__main__":
    unittest.main()
