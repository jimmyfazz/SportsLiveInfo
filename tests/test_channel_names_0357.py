"""0.3.57: channel name styles, wrong-match guards and the preview filter. Public names only; no network."""
import unittest
from datetime import datetime, timedelta, timezone

from sportsliveinfo import club_channels, coverage, dictionary, event_slots, linking, teams

NOW = datetime(2026, 12, 26, 14, 40, tzinfo=timezone.utc)


def event(home, away, start="2026-12-26T15:00:00+00:00", sport="football", competition_id="football.premier_league"):
    row = {"id": "e1", "sport": sport, "participants": [home, away], "start_utc": start, "start_precision": "scheduled",
           "competition": "League", "competition_id": competition_id, "title": "%s v %s" % (home, away), "status_normalized": "scheduled"}
    row["match_names"] = teams.match_names([row])["e1"]
    return row


def linked(name, row):
    return event_slots.match_slot(event_slots.parse_slot(name, now=NOW), [row], now=NOW) is not None


class NameTests(unittest.TestCase):
    def test_styles_that_were_missed(self):
        row = event("Everton FC", "Sunderland AFC")
        for name in ("Everton vs Sunderland 15:00", "EPL 01: Everton v Sunderland HEVC", "Everton v Sunderland \u1d34\u1d30",
                     "Everton v Sunderland BACKUP"):
            self.assertTrue(linked(name, row), name)

    def test_cricket(self):
        row = event("Sydney Sixers", "Brisbane Heat", "2026-12-26T15:00:00+00:00", "cricket", "cricket.big_bash")
        self.assertTrue(linked("BBL Sydney Sixers vs Brisbane Heat (Sat 15:00 UK)", row))
        row = event("South Africa", "England", "2026-12-26T08:00:00+00:00", "cricket", "cricket.test")
        self.assertTrue(linked("2nd Test South Africa vs England (Sat-Wed 08:00 UK)", row))

    def test_a_shared_short_name_never_picks_the_cricket_side(self):
        row = event("Sydney Sixers", "Brisbane Heat", sport="cricket", competition_id="cricket.big_bash")
        self.assertFalse(linked("Sixers vs Heat", row))          # also how an NBA channel names Philadelphia v Miami

    def test_not_the_senior_match(self):
        row = event("Everton FC", "Sunderland AFC")
        for extra in ("Everton W v Sunderland W", "Everton (W) v Sunderland (W)", "WSL: Everton v Sunderland",
                      "PL2: Everton v Sunderland", "Everton U21 v Sunderland U21", "eSports FC26: Everton v Sunderland"):
            self.assertFalse(linked(extra, row), extra)

    def test_supersport_and_hong_kong_names(self):
        for name, service in (("SS Premier League", "za.supersport.premier_league"), ("SS Maximo 1", "za.supersport.maximo")):
            self.assertEqual(dictionary.registry_service(name, coverage.market_of("SPORTS | World Sports", name)), service)
        self.assertEqual(dictionary.registry_service("Now HK Premier League TV", "HK"), "hk.now.sports.premier_league")

    def test_nba_team_channel(self):
        club = club_channels.club_of("NBA Boston Celtics")
        row = event("Boston Celtics", "Miami Heat", sport="basketball", competition_id="basketball.nba")
        self.assertEqual(club_channels.side_of(club, row), 0)


class PreviewListingTests(unittest.TestCase):
    def test_a_teamless_listing_in_another_script_is_left_out(self):
        start = datetime(2026, 12, 28, 19, 0, tzinfo=timezone.utc)

        def titles(title):
            row = {"channel_id": "ss", "start_utc": start.isoformat(), "end_utc": (start + timedelta(hours=1)).isoformat(),
                   "title": title, "subtitle": "", "is_live": True, "is_repeat": False}
            found = []
            linking.broadcast_candidates([], {"farleyflex": {"source_id": "farleyflex", "channels": {"ss": "Sky Sports Football"},
                                                             "programmes": [row]}},
                                         start - timedelta(days=1), guide_events=found, gaps={})
            return [e["title"] for e in found]

        self.assertEqual(titles("Premier League Matchday"), ["Premier League Matchday"])
        self.assertEqual(titles("\u03a0\u03c1\u03bf\u03b5\u03c0\u03b9\u03c3\u03ba\u03cc\u03c0\u03b7\u03c3\u03b7 Premier League"), [])
