"""Whole seasons of the lower leagues, read a few rounds at a time (season_rounds.py). Synthetic payloads; no network."""
import json
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from sportsliveinfo import engine as engine_module
from sportsliveinfo import feed, providers, result_tables, rounds, season_rounds, selfcheck
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store
from test_feed import validate

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
TEAMS = ["Ashford", "Barnham", "Colwick", "Denholm", "Elsworth", "Fenton"]
SCHEMA = json.loads((Path(__file__).parents[1] / "schemas" / "sli-fixtures.schema.json").read_text())


class Source:
    """TheSportsDB with a season of weekly Saturday rounds per league; round 20 was played on 19 Dec 2026."""

    def __init__(self, last=24):
        self.last, self.calls, self.fail, self.pointer, self.moved = last, [], {}, 21, {}

    def day(self, number):
        return datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc) + timedelta(days=7 * (number - 20))

    def rows(self, league, number, now):
        if not 1 <= number <= self.last:
            return None
        rows = []
        for index in range(3):
            key = (number, index)
            start = self.moved.get(key, self.day(number))
            done = start + timedelta(hours=2) <= now
            rows.append({"idEvent": "%s%02d%d" % (league, number, index), "idLeague": league, "strLeague": "League " + league,
                         "strSport": "Soccer", "strSeason": "2026-2027", "intRound": str(number),
                         "strHomeTeam": TEAMS[index * 2], "strAwayTeam": TEAMS[index * 2 + 1], "idHomeTeam": str(index * 2 + 1),
                         "idAwayTeam": str(index * 2 + 2), "strEvent": "x", "dateEvent": start.date().isoformat(),
                         "strTimestamp": start.strftime("%Y-%m-%dT%H:%M:%S"), "strVenue": TEAMS[index * 2] + " Park",
                         "strStatus": "FT" if done else "Not Started", "intHomeScore": "2" if done else None,
                         "intAwayScore": str(index * 2) if done else None})
        return rows

    def fetch(self, url, headers=None, max_bytes=0, response_headers=None):
        providers.verify_url(url)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.calls.append((query["id"], int(query["r"]) if "r" in query else None))
        problem = self.fail.get(query["id"], self.fail.get("*"))
        if problem:
            raise problem
        if "eventsnextleague" in url:
            return json.dumps({"events": self.rows(query["id"], self.pointer, self.now)}).encode()
        return json.dumps({"events": self.rows(query["id"], int(query["r"]), self.now)}).encode()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "data.sqlite3")
        self.engine = Engine(self.store)
        self.store.configure({"setup_complete": True, "sports": {"thesportsdb": True},
                              "private_feed": {"owner": "example", "repository": "private", "enabled": True}})
        self.store.save_snapshot("sports:thesportsdb", {"events": []})
        self.source = Source()
        self.now = NOW
        for patcher in (patch.object(Engine, "_pace"), patch.object(engine_module.providers, "fetch", self.source.fetch)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def once(self, minutes=10):
        self.source.now = self.now
        ready = season_rounds.collect(self.engine, self.now)
        self.now += timedelta(minutes=minutes)
        return ready

    def run_until_ready(self, limit=12):
        for count in range(1, limit + 1):
            if self.once():
                return count
        self.fail("never ready")

    def saved(self):
        return self.store.snapshot("sports:thesportsdb")["data"]["events"]


class PlanTests(Case):
    def test_every_league_has_its_next_two_rounds_within_the_hour(self):
        passes = self.run_until_ready()
        self.assertLessEqual(passes, 6)                                    # a pass every ten minutes
        found = {(e["competition_code"], e["round"]) for e in self.saved()}
        self.assertEqual(found, {("tsdb:" + league, number) for league, _ in season_rounds.COMPETITIONS.values()
                                 for number in ("21", "22")})
        self.assertTrue(all(e["venue"] for e in self.saved()))
        self.assertTrue(all(season_rounds.fresh(self.store, league, self.now) for league in season_rounds.BY_LEAGUE))
        self.assertLessEqual(len(self.source.calls), 24)
        self.assertEqual([c[0] for c in self.source.calls[:4]], ["4396", "4396", "4396", "4397"])      # owner's order

    def test_a_pass_is_small_and_the_season_fills_nearest_first(self):
        self.run_until_ready()
        done = len(self.source.calls)
        before = done
        self.once()
        self.assertLessEqual(len(self.source.calls) - before, season_rounds.CALLS)
        cups = {league for league, _, _ in season_rounds.CUPS.values()}
        self.assertEqual({number for league, number in self.source.calls[done:] if league not in cups} - {20}, set())
        with patch.object(season_rounds, "DAILY_BUDGET", 999), patch.object(season_rounds, "KEEP_ROUTINE", -999):
            for _ in range(60):
                self.once(minutes=1)
        held = season_rounds._held(self.store)
        for cid in season_rounds.COMPETITIONS:
            self.assertEqual(sorted(map(int, held[cid]["rounds"])), list(range(1, 26)))                 # 25 is the empty one
        calls = len(self.source.calls)
        self.assertFalse(self.once())
        self.assertEqual(len(self.source.calls), calls)                    # a complete season asks for nothing


class CupTests(Case):
    FA = ("4482", "football.fa_cup")
    EFL = ("4570", "football.efl_cup")

    def row(self, number, home, away, code, day="2027-01-09", status="Not Started", score=(None, None), league="4482"):
        return {"idEvent": str(number), "idLeague": league, "strLeague": "Cup", "strSport": "Soccer", "strSeason": "2026-2027",
                "intRound": str(code), "strHomeTeam": TEAMS[home], "strAwayTeam": TEAMS[away], "idHomeTeam": str(home + 1),
                "idAwayTeam": str(away + 1), "strEvent": "x", "dateEvent": day, "strTimestamp": day + "T15:00:00",
                "strVenue": "Park", "strStatus": status, "intHomeScore": score[0], "intAwayScore": score[1]}

    def serve(self, rounds_by_league):
        normal = self.source.rows
        cups = {league for league, _, _ in season_rounds.CUPS.values()}
        patcher = patch.object(self.source, "rows", lambda league, number, now: rounds_by_league.get((league, number))
                               if league in cups else normal(league, number, now))
        patcher.start()
        self.addCleanup(patcher.stop)

    def document(self, cid, public=False):
        docs = season_rounds.documents(self.store, self.store.config(), self.now, public=public, approved=("thesportsdb",))
        return next((doc for doc in docs if doc["competition_id"] == cid), None)

    EL, ECL = ("4481", "football.europa_league"), ("5071", "football.conference_league")

    def european(self, number, code, day, league="4481", **more):
        return dict(self.row(number, number % 3, 3 + number % 3, code, day, league=league), **more)

    def test_a_european_league_phase_keeps_its_matchday_and_leaves_the_summer_out(self):
        rows = [self.european(1, 1, "2026-07-09", strStatus="FT", intHomeScore="1", intAwayScore="0"),
                self.european(2, 1, "2026-09-16", strStatus="FT", intHomeScore="2", intAwayScore="2")]
        later = {("4481", code): [self.european(10 + code, code, day)] for code, day in
                 [(n, "2026-%02d-20" % (8 + n // 2)) for n in range(2, 8)] + [(8, "2027-01-28"), (32, "2027-02-18")]}
        self.serve({("4481", 1): rows, **later})
        self.run_until_ready()
        for _ in range(16):
            self.once()
        doc = self.document(self.EL[1])
        validate(doc, SCHEMA, SCHEMA)
        found = [(m["stage"], m.get("matchday"), m["start_utc"][:10]) for m in doc["matches"]]
        self.assertEqual(sorted(day for _, day, _ in found if day), list(range(1, 9)))
        self.assertEqual((found[0], found[-1]), (("LEAGUE_STAGE", 1, "2026-09-16"), ("ROUND_OF_32", None, "2027-02-18")))
        self.assertFalse(doc["complete"])
        self.assertNotIn("clubs", doc)
        self.assertIsNone(self.document(self.ECL[1]))

    def test_the_conference_league_asks_only_for_matchdays_the_source_returns_whole(self):
        self.assertEqual([n for n, stage in season_rounds.CUPS[self.ECL[1]][2] if stage == "LEAGUE_STAGE"], [4, 5, 6])
        self.assertNotIn((self.ECL[1], 4), season_rounds.STAGES)            # a matchday is never turned into a stage

    def test_a_drawn_round_is_published_with_its_stage_and_later_rounds_wait_for_the_draw(self):
        self.serve({("4482", 64): [self.row(1, 0, 1, 64), self.row(2, 2, 3, 64)]})
        self.run_until_ready()
        for _ in range(6):
            self.once()
        doc = self.document("football.fa_cup")
        validate(doc, SCHEMA, SCHEMA)
        self.assertEqual([(m["stage"], m["home"]["name"]) for m in doc["matches"]], [("THIRD_ROUND", "Ashford"), ("THIRD_ROUND", "Colwick")])
        self.assertNotIn("matchday", doc["matches"][0])
        self.assertFalse(doc["complete"])
        self.assertNotIn("clubs", doc)
        asked = [number for league, number in self.source.calls if league == "4482"]
        self.assertEqual(asked, [64, 32, 16])                              # two undrawn rounds ahead, once
        self.assertIsNone(self.document("football.efl_cup"))               # nothing held: no empty document

    def test_an_undrawn_round_is_asked_again_after_two_days(self):
        rows = {("4482", 64): [self.row(1, 0, 1, 64, day="2027-02-20")]}
        self.serve(rows)
        self.run_until_ready()
        for _ in range(6):
            self.once()
        rows[("4482", 32)] = [self.row(3, 1, 2, 32, day="2027-02-27")]
        self.now += timedelta(days=2, hours=1)
        for _ in range(12):
            self.once()
        self.assertIn("FOURTH_ROUND", [m["stage"] for m in self.document("football.fa_cup")["matches"]])

    def test_extra_time_and_penalties_follow_the_contract(self):
        rows = [self.row(1, 0, 1, 64, "2026-12-19", "FT", ("2", "0")), self.row(2, 2, 3, 64, "2026-12-19", "AET", ("2", "1")),
                self.row(3, 4, 5, 64, "2026-12-19", "PEN", ("1", "1"))]
        matches, _ = season_rounds.decode_cup("4482", 64, "THIRD_ROUND", self.now, json.dumps({"events": rows}).encode())
        self.assertEqual([(m.get("score"), m.get("result")) for m in matches],
                         [({"home": 2, "away": 0}, "home"), (None, "home"), (None, None)])

    def test_only_two_legged_ties_are_taken_from_the_round_without_a_number(self):
        rows = [self.row(1, 0, 1, 0, "2026-08-01", league="4570"), self.row(2, 2, 3, 0, "2027-01-12", league="4570"),
                self.row(3, 3, 2, 0, "2027-02-02", league="4570")]
        matches, _ = season_rounds.decode_cup("4570", 0, "SEMI_FINALS", self.now, json.dumps({"events": rows}).encode())
        self.assertEqual([m["id"] for m in matches], ["thesportsdb:2", "thesportsdb:3"])

    def test_last_seasons_rounds_are_dropped(self):
        self.serve({("4482", 64): [self.row(1, 0, 1, 64)]})
        self.run_until_ready()
        for _ in range(6):
            self.once()
        self.assertIsNotNone(self.document("football.fa_cup"))
        self.now = datetime(2027, 8, 20, 9, 0, tzinfo=timezone.utc)
        self.assertIsNone(self.document("football.fa_cup"))
        self.assertEqual(season_rounds._cup_due(season_rounds._held(self.store)["football.fa_cup"], "football.fa_cup", self.now)[0], (False, 64))

    def test_cup_scores_stay_out_of_the_public_feed(self):
        self.serve({("4482", 64): [self.row(1, 0, 1, 64, "2026-12-19", "FT", ("2", "0"))]})
        self.run_until_ready()
        for _ in range(6):
            self.once()
        self.assertIn("score", self.document("football.fa_cup")["matches"][0])
        self.assertNotIn("score", self.document("football.fa_cup", public=True)["matches"][0])

    def test_results_are_read_soon_after_the_final_whistle_and_only_then(self):
        self.run_until_ready()
        with patch.object(season_rounds, "KEEP_ROUTINE", 999):             # leave the season fill out
            self.now = datetime(2026, 12, 26, 16, 0, tzinfo=timezone.utc)
            self.once()                                                    # daily look
            for _ in range(6):
                self.once()
            self.source.calls.clear()
            self.now = datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc)
            self.once()
            self.assertEqual(self.source.calls, [])
            self.now = datetime(2026, 12, 26, 17, 20, tzinfo=timezone.utc)
            self.run_until_ready()
        self.assertEqual({number for _, number in self.source.calls}, {21})
        match = season_rounds._held(self.store)["football.league_one"]["rounds"]["21"]["matches"][0]
        self.assertEqual((match["status"], match["score"], match["result"]), ("finished", {"home": 2, "away": 0}, "home"))

    def test_a_rearranged_next_match_does_not_hide_the_weekend(self):
        for pointer, moved in ((17, {(17, 0): NOW + timedelta(days=1)}), (24, {(24, 0): NOW + timedelta(days=1)})):
            with self.subTest(pointer=pointer):
                self.source.pointer, self.source.moved = pointer, moved
                self.store.save_snapshot(season_rounds.STORE_KEY, {})
                self.now = NOW
                with patch.object(season_rounds, "DAILY_BUDGET", 999):
                    self.run_until_ready(20)
                held = season_rounds._held(self.store)["football.league_one"]
                self.assertEqual(held["current"], 21)
                self.assertTrue({"21", "22"} <= set(held["rounds"]))

    def test_a_new_season_starts_empty(self):
        self.run_until_ready()
        self.source.rows, old = (lambda league, number, now: [dict(r, strSeason="2027-2028") for r in old(league, number, now)]), self.source.rows
        self.now += timedelta(days=2)
        self.once()
        league = season_rounds._held(self.store)["football.league_one"]
        self.assertEqual(league["season"], "2027-2028")
        self.assertLessEqual(len(league["rounds"]), 3)


class FailureTests(Case):
    def test_a_refusal_pauses_and_keeps_everything(self):
        self.run_until_ready()
        held, events = season_rounds._held(self.store), self.saved()
        self.source.fail["*"] = providers.UpstreamHTTPError(429, "120")
        calls = len(self.source.calls)
        self.assertFalse(self.once())
        self.assertEqual(len(self.source.calls), calls + 1)                # one refused call, no waiting, no second try
        self.assertEqual(season_rounds._held(self.store)["football.league_one"]["rounds"].keys(), held["football.league_one"]["rounds"].keys())
        self.assertEqual(self.saved(), events)
        self.assertFalse(season_rounds.due(self.store, self.now + timedelta(minutes=5)))
        self.assertTrue(season_rounds.due(self.store, self.now + timedelta(minutes=30)))
        self.assertIsNone(self.store._get("sports_backoff:thesportsdb"))   # the scheduled collections are not held back

    def test_one_broken_league_does_not_stop_the_others(self):
        self.source.fail["4396"] = providers.UpstreamHTTPError(500)
        for _ in range(6):
            self.once()
        held = season_rounds._held(self.store)
        self.assertFalse(held["football.league_one"].get("current"))
        self.assertTrue(season_rounds.fresh(self.store, "4397", self.now) and season_rounds.fresh(self.store, "4330", self.now))
        self.source.fail.clear()
        self.now += timedelta(hours=1)
        for _ in range(3):
            self.once()
        self.assertTrue(season_rounds.fresh(self.store, "4396", self.now))

    def test_an_empty_answer_does_not_erase_a_round(self):
        self.run_until_ready()
        self.source.rows = lambda league, number, now: None
        self.now += timedelta(days=1)
        self.once()
        self.assertTrue(season_rounds._held(self.store)["football.league_one"]["rounds"]["21"]["matches"])

    def test_calls_are_left_for_the_scheduled_collections(self):
        for _ in range(providers.SPORTS["thesportsdb"][3] - season_rounds.KEEP_URGENT):
            self.store.increment("thesportsdb", 200)
        self.assertFalse(self.once())
        self.assertEqual(self.source.calls, [])

    def test_the_scheduled_collection_skips_a_league_held_here_and_reads_one_that_is_not(self):
        self.run_until_ready()
        self.source.calls.clear()
        with patch.object(rounds, "COMPETITIONS", {"4396": rounds.COMPETITIONS["4396"], "4329": rounds.COMPETITIONS["4329"]}):
            rounds.collect(self.engine, self.store.config(), self.now, 200)
            self.assertEqual({league for league, _ in self.source.calls}, {"4329"})
            self.store.save_snapshot(season_rounds.STORE_KEY, {})
            rounds.collect(self.engine, self.store.config(), self.now, 200)
        self.assertIn("4396", {league for league, _ in self.source.calls})

    def test_ticks_stay_clear_of_the_collections_and_follow_the_switch(self):
        run = Mock()
        with patch.object(self.engine, "_in_background", run):
            conf = self.store.config()
            for clock, expected in (("11:50", 0), ("12:01", 0), ("10:00", 1)):
                run.reset_mock()
                self.engine._season_rounds_tick(conf, datetime.fromisoformat("2026-12-22T%s:00+00:00" % clock))
                self.assertEqual(run.call_count, expected, clock)
            run.reset_mock()
            self.engine._season_rounds_tick(dict(conf, publish_fixtures=False), datetime.fromisoformat("2026-12-22T10:00:00+00:00"))
            run.assert_not_called()


class DocumentTests(Case):
    def fill(self):
        with patch.object(season_rounds, "DAILY_BUDGET", 999), patch.object(season_rounds, "KEEP_ROUTINE", -999):
            for _ in range(60):
                self.once(minutes=1)

    def documents(self, **options):
        return {d["competition_id"]: d for d in season_rounds.documents(self.store, self.store.config(), self.now, **options)}

    def test_a_partial_season_says_so_and_has_no_club_records(self):
        self.run_until_ready()
        doc = self.documents(public=False)["football.league_one"]
        validate(doc, SCHEMA, SCHEMA)
        self.assertEqual((doc["complete"], doc["source"]), (False, "thesportsdb"))
        self.assertTrue({21, 22} <= {match["matchday"] for match in doc["matches"]})
        self.assertNotIn("clubs", doc)

    def test_a_whole_season_has_results_form_and_next_matches(self):
        self.fill()
        doc = self.documents(public=False)["football.league_two"]
        validate(doc, SCHEMA, SCHEMA)
        self.assertEqual((doc["complete"], len(doc["matches"])), (True, 72))
        club = doc["clubs"]["tsdb:1"]
        self.assertEqual((club["name"], club["form"], club["home"]["won"], len(club["next"])), ("Ashford", "WWWWW", 20, 4))

    def test_scores_stay_out_of_the_public_feed_and_approval_is_needed(self):
        self.fill()
        self.assertEqual(self.documents(public=True), {})
        doc = self.documents(public=True, approved={"thesportsdb"})["football.league_one"]
        self.assertFalse(any("score" in m or "result" in m for m in doc["matches"]))
        self.assertNotIn("form", doc["clubs"]["tsdb:1"])

    def test_old_data_is_not_published(self):
        self.run_until_ready()
        self.now += timedelta(days=9)
        self.assertEqual(self.documents(public=False), {})

    def test_the_private_feed_carries_the_season_and_links_events_to_it(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        shift = self.now - NOW
        day = self.source.day
        self.source.day = lambda number: (day(number) + shift).replace(minute=0, second=0)
        self.run_until_ready()
        manifest, files = feed.build_feed(self.store, private=True)
        kinds = {a["kind"]: a["path"] for a in manifest["assets"]}
        self.assertTrue({"fixtures:" + cid for cid in season_rounds.COMPETITIONS} <= set(kinds))
        self.assertFalse(any(kind.startswith("standings:") for kind in kinds))          # rounds are still missing: no table
        rows = [e for a in manifest["assets"] if a["kind"].startswith("events") for e in json.loads(files[a["path"]])["events"]]
        league_one = [e for e in rows if e.get("season_ref", {}).get("competition_id") == "football.league_one"]
        self.assertTrue(league_one)

    def test_a_whole_season_gives_a_table_in_the_private_feed_only(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        shift, day = self.now - NOW, self.source.day
        self.source.day = lambda number: (day(number) + shift).replace(minute=0, second=0)
        with patch.object(season_rounds, "DAILY_BUDGET", 999), patch.object(season_rounds, "KEEP_ROUTINE", -999):
            for _ in range(45):
                self.once(minutes=0)
        self.store.configure({"publication_approvals": ["thesportsdb"]})
        with patch.dict(result_tables.COMPETITIONS, {"football.league_one": 6}):
            manifest, files = feed.build_feed(self.store, private=True)
            public, _ = feed.build_feed(self.store)
        asset = next(a for a in manifest["assets"] if a["kind"] == "standings:football.league_one")
        table = json.loads(files[asset["path"]])
        self.assertEqual((table["teams"], table["calculated"], table["source"]), (6, True, "thesportsdb"))
        self.assertEqual({row["played"] for row in table["groups"][0]["rows"]}, {20})
        self.assertIn("thesportsdb", [row["source"] for row in manifest["rights"]["standings"]["sources"]])
        self.assertFalse(any(a["kind"].startswith("standings:") for a in public["assets"]))
        self.store.configure({"publish_standings": False})
        with patch.dict(result_tables.COMPETITIONS, {"football.league_one": 6}):
            manifest, _ = feed.build_feed(self.store, private=True)
        self.assertFalse(any(a["kind"].startswith("standings:") for a in manifest["assets"]))

    def test_the_self_check_does_not_report_a_league_held_here(self):
        self.store.job("thesportsdb", "ok", "x")
        self.store.job("collector", "finished", "x")
        self.run_until_ready()
        with patch.object(selfcheck, "_last_collection", return_value=self.now):
            codes = {row["code"] for row in selfcheck.findings(self.store, self.store.config(), self.now)}
        self.assertNotIn("round:4396", codes)
        self.assertIn("round:4328", codes)


if __name__ == "__main__":
    unittest.main()
