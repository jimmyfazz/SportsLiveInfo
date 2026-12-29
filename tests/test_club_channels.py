"""Club channels, the South African guide, event channels and request saving (0.3.51). Fictional teams, public brand names."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import club_channels, coverage, dictionary, guide, linking, providers, rounds, season_rounds, storage, teams
from sportsliveinfo.engine import Engine

NOW = datetime(2026, 12, 26, 14, 50, tzinfo=timezone.utc)


def match(number, home, away, start="2026-12-26T15:00:00Z", competition="football.championship", **more):
    event = {"id": "evt_%d" % number, "sport": "football", "competition_id": competition, "start_utc": start,
             "status_normalized": "scheduled", "participants": [home, away], "start_precision": "exact", **more}
    return dict(event, match_names=teams.match_names([event])[event["id"]])


class ClubChannelTests(unittest.TestCase):
    def names(self, text):
        club = club_channels.club_of(text)
        return club and club["names"]

    def test_the_club_is_read_from_the_name(self):
        for text, expected in (("EFL CH | Lake City (Stream 2)", "lake city"), ("SPFL | Lake City Player TV", "lake city"),
                               ("SPFL | Lake City (Reds TV)", "lake city"), ("LAKE CITY F.C (MATCH-TIME ONLY)", "lake city"),
                               ("EFL L2 | A.F.C. Northtown (Stream 1) HD", "northtown"), ("PUERTO AZUL CF (Sun 17:30 UK)", "puerto azul")):
            self.assertIn(expected, self.names(text), text)

    def test_other_channels_are_not_clubs(self):
        for text in ("UK | Lake City TV", "League Pass 01 (MATCH-TIME ONLY)", "SPFL | Lake City vs Hill Town", "SPFL 4 (Live Events Only)",
                     "EPL | TNT Sports 1 4K", "Sky Sports Main Event", "", None):
            self.assertIsNone(self.names(text), text)

    def test_a_name_tidied_by_the_tv_is_still_the_club(self):
        """The TV app drops a "|" standing alone and the quality before it reads the name."""
        for text in ("EFL CH Lake City (Stream 2)", "EFL L1 Lake City", "SPFL Lake City Player TV"):
            self.assertIn("lake city", self.names(text) or [], text)
        for text in ("SPFL 01 (Live Event Only)", "EFL Hub", "EFL Championship"):
            self.assertIsNone(self.names(text), text)

    def test_american_team_channels(self):
        for text, team, competition in (
                ("NFL | Chicago Bears FHD", "chicago bears", "american_football.nfl"), ("NFL Buffalo Bills", "buffalo bills", "american_football.nfl"),
                ("US NFL New York Giants (HD)", "new york giants", "american_football.nfl"), ("NHL | St. Louis Blues SD", "st louis blues", "ice_hockey.nhl"),
                ("NHL Utah Hockey Club", "utah", "ice_hockey.nhl"), ("US (MLB) New York Yankees", "new york yankees", "baseball.mlb"),
                ("MLB Toronto Blue Jays (TOR) (F)", "toronto blue jays", "baseball.mlb"), ("MLB Oakland Athletics (OAK)", "athletics", "baseball.mlb"),
                ("NBA | Miami Heat FHD", "miami heat", "basketball.nba"), ("NBA (MIA) Miami Heat", "miami heat", "basketball.nba")):
            club = club_channels.club_of(text)
            self.assertEqual((club["names"][0], club["competitions"]), (team, [competition]), text)

    def test_a_leagues_other_channels_are_not_teams(self):
        for text in ("NFL | NFL Network HD", "NFL RedZone", "NBA | ESPN", "NBA | NBA TV FHD", "NHL Network", "MLB Strike Zone", "MLB Big Inning",
                     "NFL 01: 8:15PM Chicago Bears vs Miami Dolphins", "NFL Chicago Bears 2", "Sky Sports NFL", "NBA Miami Heat Classics"):
            self.assertIsNone(self.names(text), text)

    def test_a_team_channel_finds_its_game_in_its_own_league_only(self):
        club = club_channels.club_of("NFL | Chicago Bears FHD")
        game = match(1, "Miami Dolphins", "Chicago Bears", competition="american_football.nfl", sport="american_football")
        self.assertEqual(club_channels.next_match(club, [game], NOW)[0]["id"], "evt_1")
        self.assertIsNone(club_channels.next_match(club, [dict(game, competition_id="american_football.ncaa")], NOW))

    def test_next_match_and_when(self):
        club = club_channels.club_of("EFL CH | Lake City (Stream 1)")
        first, later = match(1, "Lake City", "Eastport"), match(2, "Hill Town", "Lake City", "2026-12-29T19:45:00Z")
        event, side, when = club_channels.next_match(club, [later, first], NOW)
        self.assertEqual((event["id"], side, when), ("evt_1", 0, "now"))
        event, side, when = club_channels.next_match(club, [later, first], NOW + timedelta(hours=3))
        self.assertEqual((event["id"], side, when), ("evt_2", 1, "later"))

    def test_only_that_club_in_a_competition_the_channel_carries(self):
        club = club_channels.club_of("EFL CH | Lake City (Stream 1)")
        for event in (match(1, "Lake Town", "Eastport"), match(1, "Lake City Women", "Eastport"),
                      match(1, "Lake City", "Eastport", competition="football.fa_cup"),
                      match(1, "Lake City", "Eastport", status_normalized="postponed"),
                      match(1, "Lake City", "Eastport", "2027-01-20T15:00:00Z")):
            self.assertIsNone(club_channels.next_match(club, [event], NOW), event)


class NamesTests(unittest.TestCase):
    def service(self, category, name):
        return dictionary.registry_service(name, coverage.market_of(category, name))

    def test_channels_whose_country_is_written_another_way(self):
        for category, name, expected in (
                ("DSTV | Sports", "DSTV | SS Premier League (HD)", "za.supersport.premier_league"),
                ("AF | Sports", "AF | SuperSport Maximo 1", "za.supersport.maximo"), ("DSTV | Sports", "DSTV | SS Variety 1", None),
                ("Chinese Sport", "HK Now Premier Sports 3 (HD)", "hk.now.sports.premier_league.3"),
                ("Asian Sports", "MY (Astro) Arena Bola 2 [HD]", "my.astro.arena_bola.2")):
            self.assertEqual(self.service(category, name), expected, name)
        self.assertEqual(coverage.market_of("World Sports", "MYS | Astro Premier League"), "MY")

    def test_event_channels_are_waiting_not_unknown(self):
        for category, name in (("SPORTS | ESPN+", "ESPN PLAY 101"), ("SPORTS | Paramount+", "Paramount+ 07"), ("NL | Sports", "NL: Viaplay Xtra 12 (HD)"),
                               ("US | Sports", "NCAAF 09"), ("CA | Sports", "CA-DAZN 4")):
            self.assertEqual(coverage.classify_kind(category, name), "event_slot", name)
        for category, name in (("US | Sports", "US ESPN HD"), ("CA | Sports", "CA: TSN 4 HD"), ("NL | Sports", "NL | Viaplay TV")):
            self.assertEqual(coverage.classify_kind(category, name), "linear", name)

    def test_number_one_is_not_another_name_of_number_two(self):
        rows = [{"id": "ExampleTwo.uk", "name": "Example Two", "country": "UK", "alt_names": ["Old Sports 2", "Old Sports"]},
                {"id": "Fair.uk", "name": "Fair Sports", "country": "UK"}, {"id": "Fair2.uk", "name": "Fair Sports 2", "country": "UK"}]
        resolver = dictionary.Resolver({"channels": rows})
        ids = lambda name: [channel for channel, _ in (resolver.resolve(name, "GB") or {"ids": []})["ids"]]
        self.assertEqual(ids("Old Sports 2"), ["ExampleTwo.uk"])
        self.assertEqual(ids("Old Sports 1"), [])
        self.assertEqual(ids("Fair Sports 1"), ["Fair.uk"])


class SouthAfricaGuideTests(unittest.TestCase):
    def decode(self, title, description, source="mjh_dstv_za"):
        xml = ('<tv><channel id="203.dstv_com"><display-name>SS Premier League</display-name></channel>'
               '<programme channel="203.dstv_com" start="20261226163000 +0200" stop="20261226190000 +0200">'
               '<title>%s</title><desc>%s</desc></programme></tv>' % (title, description)).encode()
        return providers.decode_xmltv(xml, source)["programmes"][0]

    def test_the_full_match_and_live_come_from_the_description(self):
        found = self.decode("PL 26/27: Lake v H Town", "'Premier League - Matchday 18: Lake City vs Hill Town'. LIVE From Lake Park - Lakeham.")
        self.assertEqual((found["subtitle"], found["is_live"], found["description"]),
                         ("Premier League - Matchday 18: Lake City vs Hill Town", True, ""))
        self.assertFalse(self.decode("PL 26/27: Lake v H Town", "'Premier League: Lake City vs Hill Town'. From Lake Park.")["is_live"])
        self.assertEqual(self.decode("News", "Watch live coverage of the news.")["subtitle"], "")
        self.assertEqual(self.decode("X", "'Premier League: Lake City vs Hill Town'. LIVE", "farleyflex")["subtitle"], "")

    def test_it_is_south_africa_and_africa_is_the_playlist_market(self):
        self.assertEqual(guide.canonical_channel("mjh_dstv_za", "203.dstv_com", "SS Premier League"), "za.supersport.premier_league")
        self.assertEqual(linking._broadcast_country("za.supersport.premier_league"), "za")

    def test_it_is_switched_on_once_for_an_install_that_reads_overseas_guides(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.sqlite3"
            enabled = lambda: storage.Store(path).config()["epg"].get("mjh_dstv_za", False)
            self.assertFalse(enabled())
            storage.Store(path).configure({"epg": {"epgshare_my": True}})
            self.assertFalse(enabled())
            storage.Store(path).configure({"epg": {"epgshare_my": True, "epgshare_hk": True}})
            self.assertTrue(enabled())
            storage.Store(path).configure({"epg": {"mjh_dstv_za": False}})
            self.assertFalse(enabled())                          # the owner's later choice stays


class RequestTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name) / "data.sqlite3")
        self.engine = Engine(self.store)
        self.now = datetime.now(timezone.utc)

    def plan(self, *days, league="4554"):
        return [{"scope": "%s|league:%s" % ((self.now + timedelta(days=d)).date().isoformat(), league)} for d in days] + [{"scope": "x|Darts"}]

    def trimmed(self, plan, answer):
        with patch.object(Engine, "_patient_request", side_effect=answer) as asked:
            return [i["scope"] for i in rounds.trim_days(self.engine, plan, self.now, 200)], asked.call_count

    def test_days_without_an_event_are_not_asked(self):
        plan = self.plan(*range(7))
        kept, asked = self.trimmed(plan, lambda *a: [(None, "", (self.now + timedelta(days=4)).date())])
        self.assertEqual((kept, asked), ([i["scope"] for i in plan[3:]], 1))
        kept, asked = self.trimmed(plan, AssertionError)                 # remembered for the day
        self.assertEqual((len(kept), asked), (5, 0))

    def test_no_event_at_all_and_a_failed_check(self):
        self.assertEqual(self.trimmed(self.plan(0, 1), lambda *a: [])[0], ["x|Darts"])
        self.assertEqual(len(self.trimmed(self.plan(0, 1, league="4555"), ValueError("bad"))[0]), 3)

    def test_sports_covered_by_complete_rounds_are_not_asked_again(self):
        conf = self.store.config()
        scopes = [i["scope"] for i in self.engine._plan("thesportsdb", conf, self.now.date(), None)]
        self.assertFalse([s for s in scopes if s.endswith(("|Soccer", "|Rugby", "|Cricket", "|Ice Hockey", "|Basketball"))])
        self.assertTrue([s for s in scopes if s.endswith("|Darts")])
        conf["options"]["thesportsdb_rounds"] = []
        self.assertTrue([i for i in self.engine._plan("thesportsdb", conf, self.now.date(), None) if i["scope"].endswith("|Soccer")])

    def test_the_steady_lane_keeps_its_share_and_says_when_it_stops(self):
        conf = self.store.config()
        with patch.object(season_rounds, "active", return_value=True):
            self.assertEqual(season_rounds.reserve(self.store, conf), season_rounds.DAILY_BUDGET)
        with patch.object(season_rounds, "active", return_value=False):
            self.assertEqual(season_rounds.reserve(self.store, conf), 0)
        notes = []
        season_rounds._say_limit(self.store, self.now, notes)
        season_rounds._say_limit(self.store, self.now, notes)
        self.assertEqual(len(notes), 1)
