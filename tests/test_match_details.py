"""0.3.47: scorers, line-ups and statistics (private feed only), season links and country-confirmed channels.
Synthetic payloads in API-Sports' documented shape; no network."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed, linking, match_details, providers, season_fixtures
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

try:
    from test_feed import validate
except ImportError:
    from tests.test_feed import validate

KICKOFF = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
HOME, AWAY = {"id": 1, "name": "Northtown"}, {"id": 2, "name": "Southport"}


def incident(kind, detail, minute, team, player=(None, None), assist=(None, None), extra=None, comments=None):
    named = lambda p: {"id": p[0], "name": p[1]}  # noqa: E731
    return {"time": {"elapsed": minute, "extra": extra}, "team": team, "player": named(player), "assist": named(assist),
            "type": kind, "detail": detail, "comments": comments}


def lineup(team, base):
    player = lambda i, grid: {"player": {"id": base + i, "name": "Player %d" % (base + i), "number": i, "pos": "M", "grid": grid}}  # noqa: E731
    return {"team": team, "formation": "4-3-3", "coach": {"name": "Coach %d" % base},
            "startXI": [player(i, "1:%d" % i) for i in range(1, 12)], "substitutes": [player(i, None) for i in range(12, 16)]}


def fixture(number=77, short="2H", goals=(1, 0), **sections):
    return dict({"fixture": {"id": number, "date": KICKOFF.isoformat(), "status": {"short": short}},
                 "league": {"id": 39, "name": "Premier League", "country": "England", "season": 2026},
                 "teams": {"home": HOME, "away": AWAY}, "goals": {"home": goals[0], "away": goals[1]}}, **sections)


GOAL = incident("Goal", "Normal Goal", 45, HOME, (109, "Player 109"), (110, "Player 110"), extra=2)
STATISTICS = [{"team": HOME, "statistics": [{"type": "Shots on Goal", "value": 5}, {"type": "Ball Possession", "value": "55%"},
                                             {"type": "Offsides", "value": None}, {"type": "Unheard Of", "value": 3}]},
              {"team": AWAY, "statistics": [{"type": "Shots on Goal", "value": 2}, {"type": "Ball Possession", "value": "45%"},
                                             {"type": "Offsides", "value": 1}]}]


class ParseTests(unittest.TestCase):
    def test_goal_card_and_statistics(self):
        out = match_details.parse(fixture(events=[GOAL, incident("Card", "Yellow Card", 60, AWAY, (205, "Player 205"))],
                                          statistics=STATISTICS))
        self.assertEqual(out["events"], [
            {"type": "goal", "minute": 45, "extra": 2, "side": "home", "player": "Player 109", "assist": "Player 110"},
            {"type": "yellow_card", "minute": 60, "side": "away", "player": "Player 205"}])
        self.assertEqual(out["statistics"], [{"name": "shots_on_target", "home": 5, "away": 2},
                                             {"name": "possession", "home": 55, "away": 45}])
        self.assertNotIn("lineups", out)

    def test_own_goal_goes_to_the_side_the_score_proves(self):
        own = incident("Goal", "Own Goal", 10, HOME, (105, "Player 105"))
        side = lambda goals, *rows: [r.get("side") for r in match_details.parse(fixture(goals=goals, events=list(rows)))["events"]]  # noqa: E731
        self.assertEqual(side((1, 0), own), ["home"])
        self.assertEqual(side((0, 1), own), ["away"])
        self.assertEqual(side((1, 1), own, incident("Goal", "Own Goal", 20, AWAY, (205, "P"))), [None, None])

    def test_goals_that_do_not_fit_the_score_are_withheld_but_cards_stay(self):
        red = incident("Card", "Red Card", 70, HOME, (103, "Player 103"))
        rows = match_details.parse(fixture(goals=(0, 0), events=[GOAL, red]))["events"]
        self.assertEqual([r["type"] for r in rows], ["red_card"])
        self.assertEqual([r["type"] for r in match_details.parse(fixture(goals=(None, None), events=[GOAL, red]))["events"]], ["red_card"])

    def test_shootout_kicks_are_not_goals(self):
        kick = incident("Goal", "Penalty", 120, AWAY, (209, "P"), comments="Penalty Shootout")
        self.assertEqual(len(match_details.parse(fixture(events=[GOAL, kick]))["events"]), 1)

    def test_a_substitution_direction_comes_from_the_lineups(self):
        teams = [lineup(HOME, 100), lineup(AWAY, 200)]
        one = incident("subst", "Substitution 1", 60, HOME, (103, "Player 103"), (112, "Player 112"))
        other = incident("subst", "Substitution 2", 70, HOME, (113, "Player 113"), (112, "Player 112"))
        rows = match_details.parse(fixture(goals=(0, 0), events=[one, other], lineups=teams))["events"]
        self.assertEqual([(r["player"], r["assist"]) for r in rows], [("Player 103", "Player 112"), ("Player 112", "Player 113")])
        self.assertEqual(match_details.parse(fixture(goals=(0, 0), events=[one]))["events"], [])      # unknown: left out

    def test_lineups_need_eleven_named_players(self):
        short = lineup(AWAY, 200)
        short["startXI"] = short["startXI"][:10]
        out = match_details.parse(fixture(lineups=[lineup(HOME, 100), short]))["lineups"]
        self.assertEqual(list(out), ["home"])
        self.assertEqual((out["home"]["formation"], out["home"]["coach"], len(out["home"]["bench"])), ("4-3-3", "Coach 100", 4))

    def test_malformed_sections_never_raise(self):
        for bad in ({"events": [None, {}, {"type": 3}]}, {"lineups": [None, {"team": None}]}, {"statistics": [None, {"statistics": 4}]},
                    {"teams": None}, {"goals": None, "events": [GOAL]}):
            match_details.parse(dict(fixture(), **bad))


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "s.sqlite3")
        self.engine = Engine(self.store)
        pace = patch.object(Engine, "_pace", lambda self, name: None)
        pace.start()
        self.addCleanup(pace.stop)
        self.store.configure({"setup_complete": True, "sports": {"api_sports": True}, "keys": {"api_sports": "k"},
                              "private_feed": {"enabled": True}})
        self.event = {"id": "football-data:5", "source_events": ["api-sports:77", "football-data:5"],
                      "score_align": {"api-sports:77": 1, "football-data:5": 1}, "sport": "football",
                      "competition_id": "football.premier_league", "competition": "Premier League",
                      "participants": ["Northtown", "Southport"], "title": "Northtown v Southport",
                      "start_utc": KICKOFF.isoformat(), "start_precision": "scheduled", "status_normalized": "scheduled"}
        self.snapshot()
        self.urls = []

    def snapshot(self, **kw):
        self.event.update(kw)
        self.store.save_snapshot("sports", {"events": [self.event]})

    def collect(self, now, answer):
        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            self.urls.append(url.split("?")[1])
            return json.dumps(answer if isinstance(answer, dict) else {"response": answer, "errors": []}).encode()
        with patch.object(providers, "fetch", side_effect=fetch):
            return match_details.collect(self.engine, now)

    def document(self, scores=("api_sports",)):
        return match_details.document(self.store, self.store.config(), [self.event], scores)


class CollectTests(Case):
    def test_lineups_then_play_then_one_final_read(self):
        teams = [lineup(HOME, 100), lineup(AWAY, 200)]
        self.assertEqual(self.collect(KICKOFF - timedelta(hours=2), []), 0)
        self.assertEqual(self.urls, [])                                                     # not due yet
        self.assertEqual(self.collect(KICKOFF - timedelta(minutes=30), [fixture(short="NS", goals=(None, None), lineups=[])]), 0)
        self.assertIsNone(self.document())
        self.assertEqual(self.collect(KICKOFF - timedelta(minutes=15), [fixture(short="NS", goals=(None, None), lineups=teams)]), 1)
        self.assertEqual(self.collect(KICKOFF - timedelta(minutes=5), []), 0)               # held: no further call
        self.assertEqual(self.urls, ["ids=77", "ids=77"])
        self.snapshot(status_normalized="live", status="2H")
        self.assertEqual(self.collect(KICKOFF + timedelta(minutes=50), [fixture(events=[GOAL], lineups=teams)]), 1)
        self.snapshot(status_normalized="finished")
        final = [fixture(short="FT", events=[GOAL], lineups=teams, statistics=STATISTICS)]
        self.assertEqual(self.collect(KICKOFF + timedelta(hours=2, minutes=10), final), 1)
        self.assertEqual(self.collect(KICKOFF + timedelta(hours=5), final), 0)
        self.assertEqual(len(self.urls), 4)
        document = self.document()
        schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "sli-match-details.schema.json").read_text())
        validate(document, schema, schema)
        row = document["matches"]["football-data:5"]
        self.assertEqual(sorted(row), ["events", "lineups", "observed_at", "source", "statistics"])
        self.assertEqual(self.store.usage()["live:api_sports"], 4)                          # inside the live budget

    def test_statistics_never_take_the_last_calls_and_nothing_passes_the_daily_limit(self):
        def spend(number):
            for _ in range(number):
                self.store.increment("live:api_sports", 60)
                self.store.increment("api_sports", 80)
        spend(58)
        self.snapshot(status_normalized="live", status="2H")
        self.store._put(match_details.STORE_KEY, {"matches": {"api-sports:77": {
            "start": KICKOFF.isoformat(), "lineups": {"home": {}, "away": {}}, "half": True}}})
        self.collect(KICKOFF + timedelta(minutes=70), [])
        self.assertEqual(self.urls, [])                                # what is left is for the board and full time
        self.snapshot(status_normalized="finished")
        self.collect(KICKOFF + timedelta(minutes=115), [])
        self.assertEqual(self.urls, ["ids=77"])
        spend(1)
        self.collect(KICKOFF + timedelta(minutes=130), [])
        self.assertEqual(self.urls, ["ids=77"])
        self.assertEqual(self.store.usage()["live:api_sports"], 60)

    def test_a_plan_without_ids_is_asked_one_match_at_a_time_then_left_alone(self):
        refused = {"errors": {"plan": "Free plans do not have access to this parameter."}, "response": []}
        now = KICKOFF - timedelta(minutes=30)
        self.collect(now, refused)
        self.collect(now + timedelta(minutes=10), refused)
        self.collect(now + timedelta(minutes=20), refused)
        self.assertEqual(self.urls, ["ids=77", "id=77"])

    def test_only_the_two_competitions_and_only_with_a_private_feed(self):
        self.snapshot(competition_id="football.la_liga")
        self.collect(KICKOFF - timedelta(minutes=20), [])
        self.snapshot(competition_id="football.champions_league")
        self.store.configure({"publish_match_details": False})
        self.collect(KICKOFF - timedelta(minutes=20), [])
        self.store.configure({"publish_match_details": True, "private_feed": {"enabled": False}})
        self.collect(KICKOFF - timedelta(minutes=20), [])
        self.assertEqual(self.urls, [])

    def test_scorers_come_from_the_live_board_without_another_call(self):
        now = KICKOFF + timedelta(minutes=50)

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            self.urls.append(url.split("?")[1])
            return json.dumps({"response": [fixture(events=[GOAL])], "errors": []}).encode()
        with patch.object(providers, "fetch", side_effect=fetch):
            self.assertGreaterEqual(self.engine.live_lane(now), 1)
        self.assertEqual(self.urls, ["live=all"])
        self.assertEqual(self.document()["matches"]["football-data:5"]["events"][0]["player"], "Player 109")

    def test_the_live_board_keeps_known_substitutions(self):
        teams = [lineup(HOME, 100), lineup(AWAY, 200)]
        sub = incident("subst", "Substitution 1", 46, HOME, (103, "Player 103"), (112, "Player 112"))
        now = KICKOFF + timedelta(minutes=65)
        self.collect(now, [fixture(events=[GOAL, sub], lineups=teams)])
        board = {"api-sports:77": {"match_detail": match_details.parse(fixture(events=[GOAL, sub]))}}
        self.assertEqual(match_details.absorb(self.store, board, now), 0)
        self.assertEqual([r["type"] for r in self.document()["matches"]["football-data:5"]["events"]], ["goal", "substitution"])

    def test_document_follows_the_events_own_side_order_and_the_score_switch(self):
        self.collect(KICKOFF + timedelta(minutes=50), [fixture(events=[GOAL], lineups=[lineup(HOME, 100)], statistics=STATISTICS)])
        self.event["score_align"]["api-sports:77"] = -1
        row = self.document()["matches"]["football-data:5"]
        self.assertEqual((row["events"][0]["side"], list(row["lineups"]), row["statistics"][0]["home"]), ("away", ["away"], 2))
        self.assertEqual(sorted(self.document(scores=())["matches"]["football-data:5"]), ["lineups", "observed_at", "source"])
        del self.event["score_align"]["api-sports:77"]                                      # orientation unknown
        self.assertIsNone(self.document())

    def test_the_public_feed_never_carries_it(self):
        self.store.configure({"publication_approvals": ["api_sports", "football_data"], "score_approvals": ["api_sports"]})
        self.event.update(source_id="football_data", sources=["api_sports", "football_data"], category_id="football.premier_league",
                          start_utc=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds"))
        self.snapshot()
        self.store._put(match_details.STORE_KEY, {"matches": {"api-sports:77": {
            "start": self.event["start_utc"], "observed_at": KICKOFF.isoformat(), "lineups": {"home": {"start": [{"name": "Player 1"}]}}}}})
        kinds = lambda **kw: {a["kind"] for a in feed.build_feed(self.store, **kw)[0]["assets"]}  # noqa: E731
        self.assertIn("match_details", kinds(private=True))
        self.assertNotIn("match_details", kinds())


class SeasonTests(unittest.TestCase):
    DOC = {"competition_id": "football.premier_league", "matches": [
        {"id": "football-data:%d" % n, "status": status, "stage": "REGULAR_SEASON", **extra,
         "home": {"id": "fd:1", "name": "Northtown United", "short": "Northtown"} if n % 2 else {"id": "fd:2", "name": "Southport", "short": "Southport"},
         "away": {"id": "fd:2", "name": "Southport", "short": "Southport"} if n % 2 else {"id": "fd:1", "name": "Northtown United", "short": "Northtown"}}
        for n, status, extra in ((1, "finished", {"result": "home", "score": {"home": 2, "away": 1}}),
                                 (2, "finished", {"result": "draw", "score": {"home": 0, "away": 0}}),
                                 (3, "postponed", {}), (4, "scheduled", {}))]}

    def test_clubs(self):
        club = season_fixtures.clubs(self.DOC)["fd:1"]
        self.assertEqual((club["form"], club["last"], club["next"]), ("WD", ["football-data:2", "football-data:1"], ["football-data:4"]))
        self.assertEqual(club["home"], {"played": 1, "won": 1, "drawn": 0, "lost": 0, "for": 2, "against": 1})
        self.assertEqual(club["away"]["drawn"], 1)
        hidden = dict(self.DOC, matches=[{k: v for k, v in m.items() if k not in ("score", "result")} for m in self.DOC["matches"]])
        self.assertEqual(set(season_fixtures.clubs(hidden)["fd:1"]), {"name", "short", "last", "next"})

    def test_season_ref_follows_the_events_side_order(self):
        refs = season_fixtures.season_refs([self.DOC])
        event = {"id": "api-sports:9", "source_events": ["api-sports:9", "football-data:1"],
                 "score_align": {"api-sports:9": 1, "football-data:1": -1}}
        self.assertEqual(season_fixtures.season_ref(event, refs), {
            "competition_id": "football.premier_league", "match_id": "football-data:1", "home": "fd:2", "away": "fd:1"})
        event["score_align"].pop("football-data:1")
        self.assertIsNone(season_fixtures.season_ref(event, refs))
        self.assertIsNone(season_fixtures.season_ref({"id": "x"}, refs))


class ConfirmedInTests(unittest.TestCase):
    def event(self, number=1, home="Everton", away="Sunderland", start=KICKOFF, channel="nz.sky.sport.1", **candidate):
        return {"id": "e%d" % number, "sport": "football", "participants": [home, away], "start_utc": start.isoformat(),
                "start_precision": "scheduled", "status_normalized": "scheduled", "broadcast_status": "single_guide_match",
                "competition_country": "England", "competition_id": "football.championship",
                "broadcast_candidates": [dict({"canonical_channel_id": channel, "match_confidence": "high", "epg_sources": ["nz"],
                                               "programme_start_utc": start.isoformat()}, **candidate)]}

    def link(self, event, others=()):
        return feed._broadcast_links(event, False, feed.LinkPolicy(clashes=linking.double_booked([event, *others])))[0]

    def test_a_strong_foreign_link_is_confirmed_in_its_country_and_still_does_not_bind(self):
        link = self.link(self.event())
        self.assertEqual((link["confirmed_in"], link["binds"]), ("NZ", False))

    def test_the_feed_country_wins_over_the_channels_own(self):
        self.assertEqual(self.link(self.event(channel="beINSports3.qa@Australia"))["confirmed_in"], "AU")
        self.assertNotIn("confirmed_in", self.link(self.event(channel="beINSports3.qa@Asia")))

    def test_weak_or_badly_timed_links_are_not_confirmed(self):
        self.assertNotIn("confirmed_in", self.link(self.event(match_confidence="medium")))
        early = (KICKOFF - timedelta(hours=3)).isoformat()
        self.assertNotIn("confirmed_in", self.link(self.event(programme_start_utc=early)))
        self.assertNotIn("confirmed_in", self.link(dict(self.event(), start_precision="time_tbc")))

    def test_one_channel_on_two_overlapping_matches_confirms_neither(self):
        other = self.event(2, "Celta Vigo", "Atletico Madrid", KICKOFF + timedelta(minutes=45))
        self.assertNotIn("confirmed_in", self.link(self.event(), [other]))
        self.assertNotIn("confirmed_in", self.link(other, [self.event()]))
        later = self.event(2, "Celta Vigo", "Atletico Madrid", KICKOFF + timedelta(hours=2))
        self.assertIn("confirmed_in", self.link(self.event(), [later]))

    def test_an_unmerged_copy_of_the_same_match_is_not_a_clash(self):
        copy = self.event(2, "Everton FC", "Sunderland AFC")
        self.assertIn("confirmed_in", self.link(self.event(), [copy]))


if __name__ == "__main__":
    unittest.main()
