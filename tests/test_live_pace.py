"""Sharing the day's free requests between matches (live_pace.py), and whole match days replayed through the engine.
Synthetic teams and answers; no network."""
import json
import random
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sportsliveinfo import feed, live_pace, match_details, providers
from sportsliveinfo.engine import Engine, LIVE_SLOT_GUARD, _within

try:
    import test_match_details as details
except ImportError:
    from tests import test_match_details as details

DAY = datetime(2026, 12, 26, tzinfo=timezone.utc)
MIDNIGHT = DAY + timedelta(days=1)


def at(clock):
    return DAY + timedelta(hours=int(clock[:2]), minutes=int(clock[3:]))


def match(clock, phase="before", second=True, **needs):
    needs = dict(dict(needs_lineups=True, needs_half=True, needs_final=True, needs_stats_final=True), **needs)
    return live_pace.Match(phase=phase, start=at(clock), second=second, **needs)


class PlanTests(unittest.TestCase):
    def test_known_days(self):
        cases = (("Boxing Day", ["12:30"] + ["15:00"] * 4 + ["17:30", "20:00"], (9, 12), (14, 20)),
                 ("Saturday", ["12:30"] + ["15:00"] * 5 + ["17:30", "20:00"], (9, 12), (16, 25)),
                 ("one evening match", ["20:00"], (5, 5), (5, 5)),
                 ("eighteen at once", ["20:00"] * 18, (5, 6), (45, 45)))
        for name, clocks, board, stats in cases:
            with self.subTest(name):
                found = live_pace.plan([match(c) for c in clocks], at("12:00"), 60, 65)
                self.assertTrue(board[0] <= found.board <= board[1], found)
                self.assertTrue(stats[0] <= found.stats <= stats[1], found)

    def test_random_days_never_plan_more_than_is_left(self):
        rng = random.Random(7)
        for _ in range(3000):
            now = DAY + timedelta(minutes=rng.randrange(1440))
            matches = [match("%02d:%02d" % (rng.randrange(11, 22), rng.choice((0, 15, 30, 45))), second=rng.random() < .8,
                             phase=rng.choice(live_pace.ACTIVE + ("over", "off")), needs_lineups=rng.random() < .5,
                             needs_final=rng.random() < .8) for _ in range(rng.randrange(0, 19))]
            api, second = rng.randrange(0, 61), rng.randrange(0, 81)
            found = live_pace.plan(matches, now, api, second)
            if found.board < live_pace.BOARD_CEILING:
                self.assertLessEqual(found.owed_api + found.board_minutes / found.board, api + 1e-6)
            if found.stats and found.stats < live_pace.STATS_CEILING:
                self.assertLessEqual(found.owed_second + found.match_minutes / found.stats, second + 1e-6)

    def test_matches_at_one_time_share_the_board_but_not_the_statistics(self):
        one, ten = (live_pace.plan([match("15:00")] * n, at("15:00"), 60, 70) for n in (1, 10))
        self.assertEqual(one.board_minutes, ten.board_minutes)
        self.assertEqual(ten.match_minutes, 10 * one.match_minutes)

    def test_extra_time_a_postponement_and_midnight(self):
        self.assertTrue(live_pace.plan([match("17:00", "play")], at("19:20"), 60, 60).playing)
        self.assertEqual(live_pace.plan([match("15:00", "off")], at("15:10"), 60, 60).owed_api, 0)
        self.assertEqual(live_pace.plan([match("23:00", "play")], at("23:00"), 60, 60).board_minutes, 60)

    def test_nothing_left_means_no_pace(self):
        found = live_pace.plan([match("15:00", "play")], at("15:00"), 0, 0)
        self.assertEqual((found.board, found.stats), (live_pace.BOARD_CEILING, None))


HOME, AWAY = details.HOME, details.AWAY
NAMES = (("Shots on target", 4), ("Shots off target", 3), ("Blocked shots", 2), ("Corners", 5), ("Possession", .6))


def second_answer(number, minute, home=None, away=None, statistics=True, state=None):
    """One Highlightly match read."""
    home, away = home or {"id": 1, "name": "Northtown FC"}, away or {"id": 2, "name": "Southport"}

    def block(team, extra):
        rows = [{"displayName": name, "value": (value if extra == 0 else 1 - value) if name == "Possession"
                 else value + extra + int(minute // 5)} for name, value in NAMES]
        return {"team": team, "statistics": rows}
    return [{"id": number, "homeTeam": home, "awayTeam": away, "state": {"description": state or "Second half"},
             "statistics": [block(home, 0), block(away, 1)] if statistics else []}]


class ReplayCase(details.Case):
    """A UTC day in one-minute steps through ``_live_pass_due`` and ``_live_pass``, as the scheduler runs them."""
    LENGTH = 112

    def day(self, clocks, second=True, statistics=lambda n: True, ids=False, spent=20, refuse=lambda now, url: None,
            length=None, late=None):
        length, late = length or {}, late or {}
        self.store.configure({"sports": {"api_sports": True, "highlightly": second}, "keys": {"api_sports": "k", "highlightly": "h"},
                              "schedule": ["04:00", "12:00", "17:00"], "score_approvals": ["api_sports"]})
        if not ids:
            self.store._put("match_details_single", (DAY + timedelta(days=5)).isoformat())
        for provider, number in (("highlightly", spent), ("api_sports", min(spent, 16))):      # the collections' own calls
            for _ in range(number):
                self.store.increment(provider, 80)
        events = []
        for number, clock in enumerate(clocks, 1):
            sid, hid = "api-sports:%d" % number, "highlightly:football:%d" % (900 + number)
            events.append({"id": "football-data:%d" % number, "source_events": [sid, hid], "score_align": {sid: 1, hid: 1},
                           "sport": "football", "competition": "Premier League", "competition_country": "England",
                           "competition_id": "football.premier_league", "category_id": "football.premier_league",
                           "title": "Northtown v Southport",
                           "participants": ["Northtown", "Southport"], "start_utc": at(clock).isoformat(),
                           "start_precision": "scheduled", "status_normalized": "scheduled"})
        self.store.save_snapshot("sports", {"events": events})
        self.reads, self.boards, self.published = {n: [] for n in range(1, len(clocks) + 1)}, [], []
        starts = {n: at(c) + timedelta(minutes=late.get(n, 0)) for n, c in enumerate(clocks, 1)}
        now = min(starts.values()) - timedelta(minutes=75)               # nothing is due before that
        stop = min(MIDNIGHT, max(starts.values()) + timedelta(hours=4))

        def minute(n):
            return (now - starts[n]).total_seconds() / 60

        def record(n):
            m, full = minute(n), length.get(n, self.LENGTH)
            short = "NS" if m < 0 else "1H" if m < 47 else "HT" if m < 62 else "2H" if m < full else "FT"
            row = details.fixture(n, short, (None, None) if m < 0 else (0, 0))
            row["fixture"]["date"] = at(clocks[n - 1]).isoformat()
            row["lineups"] = [details.lineup(HOME, 100), details.lineup(AWAY, 200)] if m >= -32 else []
            row["statistics"] = json.loads(json.dumps(details.STATISTICS)) if m > 5 else []
            if m > 5:
                row["statistics"][0]["statistics"][0]["value"] = int(m // 5)
            row["events"] = []
            return row

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            problem = refuse(now, url)
            if problem:
                raise problem
            if "/football/matches/" in url:
                n = int(url.rsplit("/", 1)[1]) - 900
                self.reads[n].append(("second", now, round(minute(n))))
                over = minute(n) >= length.get(n, self.LENGTH)
                return json.dumps(second_answer(900 + n, minute(n), statistics=statistics(n) and minute(n) > 0,
                                                state="Finished" if over else "Second half")).encode()
            query, errors, rows = url.split("?")[1], [], []
            if query == "live=all":
                self.boards.append(now)
                rows = [{k: v for k, v in record(n).items() if k not in ("lineups", "statistics")}
                        for n in starts if 0 <= minute(n) < length.get(n, self.LENGTH)]
            elif query.startswith("ids=") and not ids:
                errors = {"plan": "Free plans do not have access to this parameter."}
            elif query.startswith("id"):
                numbers = [int(x) for x in query.split("=")[1].split("-")]
                for n in numbers:
                    self.reads[n].append(("api", now, round(minute(n))))
                rows = [record(n) for n in numbers]
            else:
                rows = [record(n) for n in starts]
            return json.dumps({"response": rows, "errors": errors}).encode()
        slots = [at(s) for s in ("04:00", "12:00", "17:00")]
        with patch.object(providers, "fetch", side_effect=fetch):
            while now < stop:
                if all(abs(now - slot) > timedelta(minutes=LIVE_SLOT_GUARD) for slot in slots) \
                        and self.engine._live_pass_due(self.store.config(), now):
                    if self.engine._live_pass(now):
                        self.published.append(now)
                now += timedelta(minutes=1)
        return self.store._get(match_details.STORE_KEY)["matches"]

    def gaps(self, n, kind="second"):
        """Longest wait between reads of match ``n`` during play, half-time left out."""
        marks = [m if m < 62 else m - 15 for k, _, m in self.reads[n] if k == kind and 0 < m < self.LENGTH and not 47 <= m < 62]
        return max(b - a for a, b in zip([0] + marks, marks + [self.LENGTH - 15]))


class MatchDayTests(ReplayCase):
    BOXING_DAY = ["12:30", "15:00", "15:00", "15:00", "15:00", "17:30", "20:00"]

    def check(self, held, count):
        usage = self.store.usage()
        self.assertLessEqual(usage["live:api_sports"], 60)
        self.assertLessEqual(usage["api_sports"], 80)
        self.assertLessEqual(usage.get("highlightly", 0), 80)
        self.assertEqual(len(held), count)
        for sid, entry in held.items():
            self.assertTrue(entry.get("lineups"), sid)
            self.assertTrue(entry.get("statistics"), sid)
            self.assertTrue(entry.get("final"), sid)
        status = self.store._get("live_observations")["events"]
        self.assertEqual({row["status_normalized"] for row in status.values()}, {"finished"})

    def test_boxing_day_serves_the_evening_as_well_as_the_afternoon(self):
        held = self.day(self.BOXING_DAY)
        self.check(held, 7)
        for n in self.reads:
            self.assertLessEqual(self.gaps(n), 30, n)
            self.assertGreaterEqual(sum(k == "second" for k, _, _ in self.reads[n]), 6, n)
            self.assertEqual(held["api-sports:%d" % n]["statistics_source"], "highlightly")
        self.assertTrue(all(e["stats_final"] and not e.get("gave_up") for e in held.values()))
        self.assertLessEqual(len(self.published), 60)

    def test_one_evening_match_is_read_about_every_five_minutes(self):
        self.check(self.day(["20:00"]), 1)
        self.assertLessEqual(self.gaps(1), 11)
        self.assertGreaterEqual(len(self.boards), 20)

    def test_eighteen_at_once_all_get_lineups_half_time_and_full_time(self):
        held = self.day(["20:00"] * 18)
        self.check(held, 18)
        self.assertTrue(all(e.get("half") and e.get("stats_final") for e in held.values()))

    def test_a_match_highlightly_does_not_serve_falls_back_alone(self):
        held = self.day(self.BOXING_DAY, statistics=lambda n: n != 6)
        self.check(held, 7)
        self.assertEqual({sid for sid, e in held.items() if e["statistics_source"] == "api_sports"}, {"api-sports:6"})

    def test_without_highlightly_every_match_still_has_half_time_and_full_time(self):
        held = self.day(self.BOXING_DAY, second=False)
        self.check(held, 7)
        for n, reads in self.reads.items():
            self.assertEqual({k for k, _, _ in reads}, {"api"})
            self.assertTrue(any(47 <= m < 80 for _, _, m in reads), n)
            self.assertTrue(any(m >= self.LENGTH for _, _, m in reads), n)

    def test_highlightly_refusing_in_the_afternoon(self):
        def refuse(now, url):
            return providers.UpstreamHTTPError(403) if "/football/matches/" in url and now >= at("15:30") else None
        self.check(self.day(self.BOXING_DAY, refuse=refuse), 7)

    def test_a_late_start_and_extra_time(self):
        held = self.day(["15:00", "17:30"], late={1: 35}, length={2: 155})
        self.check(held, 2)
        self.assertGreater(max(m for _, _, m in self.reads[2]), 150)
        self.assertTrue(any(k == "second" and m > 60 for k, _, m in self.reads[1]))
        self.assertFalse([m for k, _, m in self.reads[1] if k == "second" and m < 0])

    def test_where_several_matches_fit_one_request(self):
        self.check(self.day(self.BOXING_DAY, ids=True), 7)

    def test_a_restart_causes_no_burst(self):
        # Every decision is made from the store: a new engine on the same store continues where the old one stopped.
        self.day(["15:00"])
        now = at("15:30")
        self.store._put("live_lane", {"last_run": (now - timedelta(minutes=2)).isoformat()})
        self.assertFalse(Engine(self.store)._live_pass_due(self.store.config(), now))


class SecondSupplierTests(details.Case):
    def setUp(self):
        super().setUp()
        self.store.configure({"sports": {"api_sports": True, "highlightly": True}, "keys": {"api_sports": "k", "highlightly": "h"}})

    def test_names_sides_and_derived_values(self):
        rows, over = match_details.parse_second(json.dumps(second_answer(901, 10, state="Finished")), "901")
        found = {row["name"]: (row["home"], row["away"]) for row in rows}
        self.assertTrue(over)
        self.assertEqual(found["possession"], (60, 40))
        self.assertEqual(found["shots_on_target"], (6, 7))
        self.assertEqual(found["shots"], (15, 18))                                         # on target, off target, blocked

    def test_a_team_that_is_neither_side_is_left_out(self):
        answer = second_answer(901, 10)
        answer[0]["statistics"][1]["team"] = {"id": 3, "name": "Northtown City"}
        self.assertEqual(match_details.parse_second(json.dumps(answer), "901")[0], [])
        with self.assertRaises(ValueError):
            match_details.parse_second(json.dumps(answer), "902")

    def read(self, align, now=details.KICKOFF + timedelta(minutes=50)):
        self.event.update(source_events=["api-sports:77", "highlightly:football:901"], score_align=align)
        self.snapshot(status_normalized="live", status="2H", status_observed_at=now.isoformat())

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            self.urls.append(url)
            if "/football/matches/" in url:
                return json.dumps(second_answer(901, 50)).encode()
            return json.dumps({"response": [], "errors": []}).encode()
        with patch.object(providers, "fetch", side_effect=fetch):
            match_details.collect(self.engine, now)
        return (match_details.document(self.store, self.store.config(), [self.event], ("api_sports",)) or {}).get("matches")

    def test_sides_follow_the_event_and_an_uncertain_match_is_never_used(self):
        straight = self.read({"api-sports:77": 1, "highlightly:football:901": 1})["football-data:5"]
        self.assertEqual((straight["statistics_source"], straight["source"]), ("highlightly", "api_sports"))
        possession = lambda row: next(s["home"] for s in row["statistics"] if s["name"] == "possession")  # noqa: E731
        self.assertEqual(possession(straight), 60)
        self.store._put(match_details.STORE_KEY, {})
        self.assertEqual(possession(self.read({"api-sports:77": 1, "highlightly:football:901": -1})["football-data:5"]), 40)
        self.store._put(match_details.STORE_KEY, {})
        self.urls.clear()
        self.assertIsNone(self.read({"api-sports:77": 1}))                                 # orientation unknown
        self.assertFalse([u for u in self.urls if "/football/matches/" in u])

    def test_the_suppliers_own_count_wins_until_its_day_ends(self):
        now = datetime.now(timezone.utc)

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            response_headers.update({"x-ratelimit-requests-remaining": "9", "x-ratelimit-requests-reset": "3600"})
            return b"{}"
        with patch.object(providers, "fetch", side_effect=fetch):
            self.engine.highlightly_match("901", match_details.SECOND_COUNTER)
        self.assertEqual(self.engine.supplier_room("highlightly", now), 6)
        self.assertEqual(self.engine.supplier_room("highlightly", now + timedelta(hours=2)), 79)

    def test_the_schedule_leaves_todays_matches_their_requests(self):
        now = details.KICKOFF.replace(hour=4)
        self.assertEqual(match_details.held_for_statistics(self.engine, self.store.config(), now), 26)
        self.snapshot(status_normalized="postponed")
        self.assertEqual(match_details.held_for_statistics(self.engine, self.store.config(), now), 0)

    def test_a_scheduled_collection_stops_at_what_the_matches_need(self):
        morning = details.KICKOFF.replace(hour=12)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return morning.astimezone(tz)
        held = match_details.held_for_statistics(self.engine, self.store.config(), morning)
        self.assertEqual(held, 26)
        answer = json.dumps({"data": [], "pagination": {"totalCount": 0, "limit": 100, "offset": 0}}).encode()
        for used, reads in ((0, True), (60, False)):
            for _ in range(used - self.store.usage().get("highlightly", 0)):
                self.store.increment("highlightly", 80)
            before = self.store.usage().get("highlightly", 0)
            with patch.object(providers, "fetch", return_value=answer) as fetch, patch("sportsliveinfo.engine.datetime", Clock):
                self.assertTrue(self.engine._collect_sport_run("highlightly", self.store.config()))
            calls = self.store.usage().get("highlightly", 0) - before
            self.assertEqual((bool(calls), fetch.call_count), (reads, calls))
            self.assertLessEqual(calls, 80 - held)

    def test_lists_todays_football_first_then_the_longest_unread(self):
        def item(scope):
            return {"scope": scope}
        plan = [item("2026-12-26|cricket"), item("2026-12-26|football:Premier League"), item("2026-12-27|cricket"),
                item("2026-12-28|cricket"), item("2026-12-29|cricket")]
        got = [i["scope"] for i in _within(plan, "2026-12-26", {"2026-12-27|cricket": "2026-12-25"}, 5)]
        self.assertEqual(got, ["2026-12-26|football:Premier League", "2026-12-26|cricket", "2026-12-28|cricket"])
        self.assertEqual(len(_within(plan, "2026-12-26", {}, 80)), 5)
        self.assertEqual(_within(plan, "2026-12-26", {}, 0), [])

    def test_tvs_look_more_often_around_a_match_in_the_private_feed_only(self):
        minutes = lambda now, **kw: feed.build_feed(self.store, now=now, **kw)[0]["refresh"]["reader_poll_minutes"]  # noqa: E731
        self.store.configure({"publication_approvals": ["api_sports", "football_data"]})
        for now, expected in ((-90, 30), (-50, 5), (60, 5), (240, 30)):
            self.assertEqual(minutes(details.KICKOFF + timedelta(minutes=now), private=True), expected, now)
        self.assertEqual(minutes(details.KICKOFF), 30)

    def test_nothing_of_highlightly_reaches_the_public_feed(self):
        self.event.update(source_id="football_data", sources=["api_sports", "football_data", "highlightly"],
                          category_id="football.premier_league")
        self.store.configure({"publication_approvals": ["api_sports", "football_data"], "score_approvals": ["api_sports"]})
        before = feed.build_feed(self.store, now=details.KICKOFF)
        self.store._put(match_details.STORE_KEY, {"matches": {"api-sports:77": {
            "start": details.KICKOFF.isoformat(), "observed_at": details.KICKOFF.isoformat(), "statistics_source": "highlightly",
            "statistics": [{"name": "shots", "home": 1, "away": 2}]}}})
        after = feed.build_feed(self.store, now=details.KICKOFF)
        self.assertEqual(before[1], after[1])
        self.assertFalse([path for path, data in after[1].items() if b"match_details" in data or b"statistics_source" in data])


class CounterTests(unittest.TestCase):
    def test_phases_seen_from_the_status(self):
        row = match_details.Row({}, "api-sports:1", at("15:00"), "live", "HT", None, None)
        phase = lambda clock, **kw: match_details._phase(row._replace(**kw), at(clock))  # noqa: E731
        got = Counter({"half": phase("15:50") == "half_time", "play": phase("16:10", raw="2H") == "play",
                       "over": phase("16:55", status="unknown", raw="left the live board") == "over",
                       "early": phase("15:30", status="unknown", raw="left the live board") == "waiting",
                       "off": phase("15:30", status="postponed") == "off"})
        self.assertEqual(sum(got.values()), 5, got)


if __name__ == "__main__":
    unittest.main()
