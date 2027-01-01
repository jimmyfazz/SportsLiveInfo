"""Tables worked out from results, results that arrive late, the Irish service of a channel. Invented clubs; no network."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import hints, linking, result_tables, season_fixtures, standings, teams
from test_feed import validate

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
SCHEMA = json.loads((Path(__file__).parents[1] / "schemas" / "sli-standings.schema.json").read_text())
CID = "football.league_one"


def match(number, home, away, score=None, day=1, status=None, **more):
    row = {"id": "x:%d" % number, "start_utc": (NOW - timedelta(days=30) + timedelta(days=day)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "start_precision": "scheduled", "status": status or ("finished" if score else "scheduled"), "matchday": day,
           "home": {"id": "t:" + home, "name": home, "short": home}, "away": {"id": "t:" + away, "name": away, "short": away}}
    if score:
        row.update(score={"home": score[0], "away": score[1]},
                   result="home" if score[0] > score[1] else "away" if score[1] > score[0] else "draw")
    return dict(row, **more)


def season(matches, cid=CID, **more):
    doc = {"schema": season_fixtures.SCHEMA, "competition_id": cid, "competition": "Example League", "season": "2026-2027",
           "source": "thesportsdb", "observed_at": "2026-12-21T09:00:00Z", "complete": True, "matches": matches}
    doc["clubs"] = season_fixtures.clubs(doc)
    return dict(doc, **more)


class TableTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(result_tables.COMPETITIONS, {CID: 4})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.matches = [match(1, "Ash", "Birch", (2, 0), 1), match(2, "Cedar", "Dene", (1, 1), 1),
                        match(3, "Birch", "Cedar", (3, 0), 8), match(4, "Dene", "Ash", (0, 0), 8), match(5, "Ash", "Cedar", day=40)]

    def rows(self, doc):
        return [(r["position"], r["participant"], r["played"], r["goal_diff"], r["points"]) for r in doc["groups"][0]["rows"]]

    def test_order_is_points_then_goal_difference_then_goals(self):
        doc = result_tables.table(season(self.matches), NOW)
        validate(doc, SCHEMA, SCHEMA)
        self.assertEqual(self.rows(doc), [(1, "Ash", 2, 2, 4), (2, "Birch", 2, 1, 3), (3, "Dene", 2, 0, 2), (4, "Cedar", 2, -3, 1)])
        self.assertTrue(doc["calculated"] and doc["table_complete"])
        self.assertEqual((doc["season"], doc["season_start_year"], doc["source"]), ("2026-27", 2026, "thesportsdb"))
        self.assertEqual(doc["groups"][0]["rows"][0]["form"], "WD")

    def test_a_confirmed_deduction_is_taken_off_and_shown(self):
        with patch.dict(result_tables.DEDUCTIONS, {(CID, 2026): {"t:Ash": 3}}):
            doc = result_tables.table(season(self.matches), NOW)
        self.assertEqual([r["participant"] for r in doc["groups"][0]["rows"]], ["Birch", "Dene", "Ash", "Cedar"])
        self.assertEqual(doc["groups"][0]["rows"][2]["points_deducted"], 3)

    def test_no_table_when_it_could_be_wrong(self):
        late = [match(number, "Ash", "Dene", day=20) for number in (6, 7)]
        self.assertIsNotNone(result_tables.table(season(self.matches + late[:1]), NOW))      # one abandoned match may wait
        self.assertIsNone(result_tables.table(season(self.matches + late), NOW))
        self.assertIsNone(result_tables.table(season(self.matches, complete=False), NOW))
        without = season(self.matches)
        del without["clubs"]                                                                # a round played so far is not held
        self.assertIsNone(result_tables.table(without, NOW))
        self.assertIsNone(result_tables.table(season(self.matches[:1] + self.matches[3:4]), NOW))      # a club is missing
        hidden = season([{k: v for k, v in m.items() if k not in ("score", "result")} for m in self.matches])
        self.assertIsNone(result_tables.table(hidden, NOW))                                 # a feed without scores has no table

    def test_a_match_in_play_or_postponed_is_not_a_gap(self):
        today = [dict(match(number, "Ash", "Dene"), start_utc="2026-12-22T07:30:00Z", status="live") for number in (6, 7)]
        off = [match(number, "Birch", "Dene", day=20, status="postponed") for number in (8, 9)]
        self.assertIsNotNone(result_tables.table(season(self.matches + today + off), NOW))

    def test_a_split_league_keeps_its_halves(self):
        played = self.matches[:4] + [match(6, "Dene", "Cedar", (5, 0), 9, matchday=9), match(7, "Cedar", "Dene", (0, 5), 10, matchday=10)]
        plain = result_tables.table(season(played), NOW)
        self.assertEqual(plain["groups"][0]["rows"][0]["participant"], "Dene")
        with patch.dict(result_tables.SPLIT, {CID: (8, 2)}):
            split = result_tables.table(season(played), NOW)
        self.assertEqual([r["participant"] for r in split["groups"][0]["rows"]], ["Ash", "Birch", "Dene", "Cedar"])

    def test_a_table_from_a_source_wins_and_an_old_one_is_not_published(self):
        own = {"competition_id": CID, "source": "football_data"}
        self.assertEqual(result_tables.fill([own], [season(self.matches)], NOW), [own])
        made = result_tables.fill([], [season(self.matches)], NOW, {CID: "2026-12-22T08:00:00+00:00"})
        self.assertEqual(made[0]["observed_at"], "2026-12-22T08:00:00Z")
        self.assertEqual(result_tables.fill([], [season(self.matches)], NOW + timedelta(days=standings.MAX_AGE_DAYS)), [])


class LateResultTests(unittest.TestCase):
    def doc(self, read, start="2026-12-21T20:00:00Z", status="scheduled"):
        return {"observed_at": read, "matches": [{"id": "x", "start_utc": start, "status": status}]}

    def test_a_league_is_read_again_once_a_match_has_ended(self):
        self.assertTrue(season_fixtures.behind(self.doc("2026-12-21T12:00:00Z"), NOW))        # read before it ended
        self.assertFalse(season_fixtures.behind(self.doc("2026-12-22T06:00:00Z"), NOW))       # read after: give the source time
        self.assertTrue(season_fixtures.behind(self.doc("2026-12-22T04:00:00Z"), NOW))
        self.assertFalse(season_fixtures.behind(self.doc("2026-12-21T12:00:00Z", status="finished"), NOW))
        self.assertFalse(season_fixtures.behind(self.doc("2026-12-21T12:00:00Z", "2026-12-22T08:00:00Z"), NOW))     # in play
        self.assertFalse(season_fixtures.behind(self.doc("2026-12-21T12:00:00Z", "2026-12-10T20:00:00Z"), NOW))     # abandoned
        self.assertFalse(season_fixtures.behind(None, NOW))


class IrishServiceTests(unittest.TestCase):
    def event(self, number, cid, sport, title):
        candidate = {"canonical_channel_id": "gb.premier.sports.1", "match_confidence": "high"}
        return {"id": "e%d" % number, "sport": sport, "competition_id": cid, "start_utc": "2027-01-02T15:00:00+00:00",
                "start_precision": "scheduled", "title": title, "participants": title.split(" v "), "broadcast_candidates": [candidate]}

    def test_the_irish_service_does_not_clash_with_the_british_one(self):
        football = self.event(1, "football.premier_league", "football", "Ashford v Barnham")
        rugby = self.event(2, "rugby_union.urc", "rugby_union", "Colwick v Denholm")
        other = self.event(3, "football.premier_league", "football", "Elsworth v Fenton")
        with patch.object(linking, "_confirmable", return_value=True):
            self.assertEqual(linking.double_booked([football, rugby], hints.irish_service), set())
            self.assertEqual(len(linking.double_booked([football, rugby])), 2)
            self.assertEqual(len(linking.double_booked([football, other], hints.irish_service)), 2)     # both on the Irish one


class BadgeTests(unittest.TestCase):
    def test_other_spellings_of_known_clubs_have_their_badge(self):
        def ref(name, cid):
            return (teams.known_crest({}, {"sport": "football", "competition_id": cid, "competition": "x"}, name) or {}).get("ref")
        for spelling, known in (("Greenock Morton", "Morton"), ("Ayr United", "Ayr Utd"), ("Benfica Lissabon", "Benfica")):
            self.assertIsNotNone(ref(known, "football.scottish_championship"))
            self.assertEqual(ref(spelling, "football.scottish_championship"), ref(known, "football.scottish_championship"))


if __name__ == "__main__":
    unittest.main()
