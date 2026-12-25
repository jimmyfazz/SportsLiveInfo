"""0.3.58: Big Bash and Super League name styles. Public club names, invented channel names; no network."""
import unittest
from datetime import datetime, timezone

from sportsliveinfo import event_slots, teams

NOW = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc)


def event(home, away, sport, competition_id, start="2026-12-26T07:00:00+00:00"):
    row = {"id": "e1", "sport": sport, "participants": [home, away], "start_utc": start, "start_precision": "scheduled",
           "competition": "League", "competition_id": competition_id, "title": "%s v %s" % (home, away), "status_normalized": "scheduled"}
    row["match_names"] = teams.match_names([row])["e1"]
    return row


def linked(name, row):
    parsed = event_slots.parse_slot(name, now=NOW)
    return event_slots.match_slot(parsed, [row], now=NOW) is not None


class NameTests(unittest.TestCase):
    def test_big_bash_short_names_only_in_a_bbl_name(self):
        cricket = event("Sydney Sixers", "Brisbane Heat", "cricket", "cricket.big_bash")
        self.assertTrue(linked("BBL Sixers vs Heat (Sat 07:00 UK)", cricket))
        self.assertFalse(linked("Sixers vs Heat (Sat 07:00 UK)", cricket))       # also how an NBA channel reads
        self.assertFalse(linked("BBL Sixers vs Celtics (Sat 07:00 UK)", cricket))

    def test_super_league_extra_words(self):
        rugby = event("Warrington Wolves", "Castleford Tigers", "rugby_league", "rugby_league.super_league")
        self.assertTrue(linked("Super League Plus Event 4 Warrington Wolves v Castleford Tigers Round 5 Betfred Super League "
                               "// UK Sat 26 Dec 7:00am", rugby))

    def test_a_club_written_without_its_s(self):
        row = event("Boston Celtics", "Portland Trail Blazers", "basketball", "basketball.nba")
        self.assertIn("boston celtic", row["match_names"]["sides"][0])
