"""0.3.45, owner priority of 22 Dec 2026: football first. Full rounds, season fixtures, guide names, UK television status,
remembered badges and the faster live cadence. Synthetic payloads only; no network."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from sportsliveinfo import engine as engine_module
from sportsliveinfo import feed, hints, linking, providers, rounds, season_fixtures, taxonomy, teams
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def raw(number, day, home, away, rnd="21", league="4396", name="English League 1", clock="15:00:00"):
    return {"idEvent": str(number), "idLeague": league, "strLeague": name, "strSport": "Soccer", "strSeason": "2026-2027",
            "strEvent": "%s vs %s" % (home, away), "strHomeTeam": home, "strAwayTeam": away, "intRound": rnd,
            "dateEvent": day, "strTime": clock, "strTimestamp": "%sT%s" % (day, clock), "strVenue": home + " Park",
            "strStatus": "Not Started"}


REAL_PACE = Engine._pace


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "s.sqlite3")
        self.engine = Engine(self.store)
        pace = patch.object(Engine, "_pace", lambda self, name: None)
        pace.start()
        self.addCleanup(pace.stop)
        self.urls = []

    def options(self, *leagues):
        self.store.configure({"setup_complete": True, "options": {"thesportsdb_rounds": list(leagues)}})
        return self.store.config()

    def collect(self, answer, conf, now=NOW):
        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            self.urls.append(url)
            result = answer(url)
            if isinstance(result, Exception):
                raise result
            return json.dumps({"events": result}).encode()
        with patch.object(providers, "fetch", side_effect=fetch):
            return rounds.collect(self.engine, conf, now, 200)


class RoundTests(Case):
    FULL = [raw(i, "2026-12-26", "Home %d" % i, "Away %d" % i) for i in range(12)]

    def test_the_whole_round_and_the_next_one_are_read_not_three_rows(self):
        def answer(url):
            if "eventsnextleague" in url:
                return self.FULL[:1]
            return self.FULL if "r=21&" in url else [raw(50, "2026-12-29", "Home 1", "Away 2", "22")]
        events, read, notes = self.collect(answer, self.options("4396"))
        self.assertEqual((len(events), read, notes, len(self.urls)), (13, 1, [], 3))
        self.assertEqual(taxonomy.classify(events[0])["competition_id"], "football.league_one")
        self.assertEqual(events[0]["venue"], "Home 0 Park")
        self.assertEqual(self.collect(answer, self.store.config(), NOW + timedelta(hours=8))[1], 0)      # once a day
        self.assertEqual(self.collect(answer, self.store.config(), NOW + timedelta(hours=21))[1], 1)

    def test_rows_are_judged_by_their_own_date_not_their_round(self):
        moved = self.FULL[:10] + [raw(90, "2027-02-20", "A", "B"), raw(91, "2026-11-01", "C", "D")]
        events, _, _ = self.collect(lambda url: moved[:1] if "next" in url else moved if "r=21&" in url else [],
                                    self.options("4396"))
        self.assertEqual(len(events), 10)

    def test_a_rearranged_match_does_not_hide_the_current_round(self):
        played = [raw(i, "2026-10-10", "Home %d" % i, "Away %d" % i, "9") for i in range(11)]
        catch_up = raw(99, "2026-12-23", "Late", "Early", "9")

        def answer(url):
            if "eventsnextleague" in url:
                return [catch_up]
            if "eventsday" in url:
                self.assertIn("d=2026-12-26", url)
                return self.FULL[:3]
            return played + [catch_up] if "r=9&" in url else self.FULL if "r=21&" in url else []
        events, _, _ = self.collect(answer, self.options("4396"))
        self.assertEqual(len(events), 13)
        self.assertIn("thesportsdb:99", {e["id"] for e in events})
        self.assertFalse(any("r=10&" in u for u in self.urls))

    def test_cups_ask_only_for_the_reported_round_and_survive_round_zero(self):
        tie = raw(1, "2027-01-08", "Wolves", "Everton", "64", "4482", "FA Cup")
        self.collect(lambda url: [tie], self.options("4482"))
        self.assertEqual(len(self.urls), 2)
        self.urls.clear()
        cup = raw(2, "2027-01-12", "Liverpool", "Crystal Palace", "0", "4570", "EFL Cup")
        events, _, _ = self.collect(lambda url: [cup], self.options("4570"))
        self.assertEqual([e["id"] for e in events], ["thesportsdb:2"])
        self.assertIn("eventsday.php?d=2027-01-12", self.urls[1])

    def test_budget_is_spent_in_priority_order_and_one_failure_is_contained(self):
        self.assertEqual(list(rounds.COMPETITIONS)[:2], ["4328", "4480"])               # Premier League, Champions League
        with patch.object(rounds, "DAILY_BUDGET", 4):
            _, read, notes = self.collect(lambda url: self.FULL if "round" in url else self.FULL[:1], self.options("4396", "4328"))
        self.assertEqual((read, notes), (1, ["round budget used"]))
        self.assertTrue(all("4328" in u for u in self.urls[:3]))
        failing = self.options("4397", "4330")
        _, read, notes = self.collect(lambda url: providers.UpstreamHTTPError(500) if "4397" in url else self.FULL[:1], failing)
        self.assertEqual((read, len(notes)), (1, 1))

    def test_a_per_minute_limit_is_waited_out_and_nothing_is_lost(self):
        waits, refusals = [], [providers.UpstreamHTTPError(429), providers.UpstreamHTTPError(429, "70")]
        self.engine._sleep = waits.append

        def answer(url):
            if "r=21&" in url and refusals:
                return refusals.pop(0)
            return self.FULL[:1] if "next" in url else self.FULL if "r=21&" in url else []
        events, read, notes = self.collect(answer, self.options("4396"))
        self.assertEqual((len(events), read, notes, len(waits)), (12, 1, [], 2))
        self.assertTrue(all(65 <= wait <= 70 for wait in waits), waits)
        self.assertFalse(self.store._get("sports_backoff:thesportsdb"))

    def test_a_long_or_lasting_limit_still_stops_the_source(self):
        for refusal, expected in ((providers.UpstreamHTTPError(429, "3600"), 0), (providers.UpstreamHTTPError(429), 2)):
            waits = []
            self.engine._sleep = waits.append
            self.store._put("sports_backoff:thesportsdb", None)
            _, read, notes = self.collect(lambda url: refusal, self.options("4396", "4397"))
            self.assertEqual((read, len(notes), len(waits)), (0, 1, expected))
            self.assertTrue(self.store._get("sports_backoff:thesportsdb"))

    def test_the_day_requests_wait_too_and_the_result_is_logged(self):
        self.store.configure({"setup_complete": True, "options": {
            "thesportsdb_sports": ["Soccer"], "thesportsdb_leagues": [], "thesportsdb_rounds": ["4396"]}})
        waits, refusals = [], [providers.UpstreamHTTPError(429)]
        self.engine._sleep = waits.append

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            if refusals:
                raise refusals.pop()
            return json.dumps({"events": self.FULL[:1] if "next" in url else self.FULL if "r=21&" in url else []}).encode()
        with patch.object(providers, "fetch", side_effect=fetch), self.assertLogs("sportsliveinfo", "INFO") as logs, \
                patch.object(rounds, "keep", side_effect=lambda events, today: events):
            self.assertTrue(self.engine._collect_sport("thesportsdb", self.store.config()))
        self.assertEqual(len(waits), 1)
        self.assertIn("1 competitions read as full rounds (12 fixtures)", logs.output[-1])

    def strict_source(self, window, limit=10, penalty=120, leagues=None):
        """A collection against a source that refuses after ``limit`` calls in ``window`` seconds (22 Dec 2026), on a
        simulated clock. Returns (urls answered, refusals, seconds taken)."""
        clock, answered, state = [1000.0], [], {"blocked": 0.0, "refused": 0, "calls": []}

        def advance(seconds):
            clock[0] += seconds

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            state["calls"] = [at for at in state["calls"] if at > clock[0] - window]
            if clock[0] < state["blocked"] or len(state["calls"]) >= limit:
                state["blocked"] = max(state["blocked"], clock[0] + penalty) if clock[0] >= state["blocked"] else state["blocked"]
                state["refused"] += 1
                raise providers.UpstreamHTTPError(429, "%d" % (state["blocked"] - clock[0]))
            state["calls"].append(clock[0])
            answered.append(url)
            return json.dumps({"events": self.FULL[:1] if "next" in url else self.FULL if "round" in url else []}).encode()
        conf = {"setup_complete": True, "options": {} if leagues is None else {"thesportsdb_rounds": leagues}}
        self.store.configure(conf)
        self.engine._sleep = advance
        timer = Mock(monotonic=lambda: clock[0], sleep=advance)
        with patch.object(Engine, "_pace", REAL_PACE), patch("sportsliveinfo.engine.time", timer), \
                patch.object(providers, "_clock", lambda: clock[0]), patch.object(providers, "fetch", side_effect=fetch), \
                patch.object(rounds, "keep", side_effect=lambda events, today: events):
            self.engine._collect_sport("thesportsdb", self.store.config())
        return answered, state["refused"], clock[0] - 1000.0

    def test_a_strict_source_still_gives_the_main_football_rounds_first(self):
        for window in (60, 120):
            with self.subTest(window=window):
                self.setUp()
                answered, refused, seconds = self.strict_source(window)
                self.assertIn("id=4328", answered[0])                        # Premier League before anything else
                read = [league for league in rounds.COMPETITIONS if (self.store._get(rounds.STATE_KEY) or {}).get(league, {}).get("read_at")]
                self.assertEqual(read[:14], list(rounds.COMPETITIONS)[:14])    # all UK football in one run
                self.assertLessEqual(refused, 3)
                self.assertLessEqual(seconds, providers.SOURCE_DEADLINE + 30)

    def test_a_run_out_of_time_uses_no_more_of_the_daily_budget(self):
        clock = [0.0]
        with patch.object(providers, "_clock", lambda: clock[0]), patch.object(providers, "fetch") as fetch, \
                providers.deadline_scope(10):
            clock[0] = 11.0
            with self.assertRaises(providers.DeadlineExceeded):
                self.engine._request("thesportsdb", {"url": "https://www.thesportsdb.com/x", "headers": {}, "decode": json.loads,
                                                     "max_bytes": 1}, 1)
        fetch.assert_not_called()
        self.store.increment("thesportsdb", 1)                                 # nothing was counted

    def test_leagues_keep_their_identity_whatever_country_name_the_source_uses(self):
        for league, name, sport, country, expected in (
                ("4391", "NFL", "American Football", "United States", "american_football.nfl"),
                ("4380", "NHL", "Ice Hockey", "Canada", "ice_hockey.nhl"), ("4387", "NBA", "Basketball", "United States", "basketball.nba"),
                ("4395", "Scottish Championship", "Soccer", "Scotland", "football.scottish_championship"),
                ("4723", "Scottish FA Cup", "Soccer", "Scotland", "football.scottish_cup")):
            row = dict(raw(1, "2026-12-26", "A Town", "B Town", league=league, name=name), strSport=sport, strCountry=country)
            event = providers.thesportsdb_events(json.dumps({"events": [row]}))[0]
            self.assertEqual(taxonomy.classify(event)["competition_id"], expected)
        self.assertEqual(linking.tokens("Inverness CT"), linking.tokens("Inverness Caledonian Thistle"))
        self.assertEqual(taxonomy.classify(ev(1, "A", "B", competition="Championship", competition_country="England"))["competition_id"],
                         "football.championship")

    def test_national_sides_lose_the_sport_from_their_name_but_clubs_keep_it(self):
        row = dict(raw(1, "2026-12-26", "England Cricket", "South Africa Cricket"), strSport="Cricket")
        self.assertEqual(providers.thesportsdb_events(json.dumps({"events": [row]}))[0]["participants"], ["England", "South Africa"])
        club = dict(raw(2, "2026-12-26", "Bath Rugby", "Cardiff Rugby"), strSport="Rugby")
        self.assertEqual(providers.thesportsdb_events(json.dumps({"events": [club]}))[0]["participants"], ["Bath Rugby", "Cardiff Rugby"])


def fd(number, start, home, away, status="TIMED", score=None, winner=None, duration="REGULAR", stage="REGULAR_SEASON"):
    team = lambda t: {"id": t, "name": "Club %d FC" % t, "shortName": "Club %d" % t} if t else {}  # noqa: E731
    return {"id": number, "utcDate": start, "status": status, "matchday": 5, "stage": stage, "homeTeam": team(home),
            "awayTeam": team(away), "competition": {"code": "PL", "name": "Premier League"},
            "score": {"winner": winner, "duration": duration, "fullTime": dict(zip(("home", "away"), score or (None, None)))}}


class SeasonFixtureTests(Case):
    ROWS = [fd(1, "2026-12-01T20:00:00Z", 1, 2, "FINISHED", (2, 0), "HOME_TEAM"),
            fd(2, "2026-12-08T20:00:00Z", 2, 1, "FINISHED", (1, 1), "DRAW"),
            fd(3, "2027-01-20T20:00:00Z", 1, 3), fd(4, "2027-05-01T20:00:00Z", 1, None, "SCHEDULED", stage="FINAL")]

    def doc(self):
        return season_fixtures.decode(json.dumps({"matches": self.ROWS}).encode(), "football.premier_league", "2026-12-22T04:00:00Z")

    def hold(self):
        self.store.save_snapshot(season_fixtures.STORE_KEY, {"competitions": {"football.premier_league": self.doc()}, "tried": {}})

    def test_document_holds_results_fixtures_and_open_ties(self):
        first, _, later, final = self.doc()["matches"]
        self.assertEqual((first["score"], first["result"]), ({"home": 2, "away": 0}, "home"))
        self.assertNotIn("score", later)
        self.assertNotIn("away", final)
        self.assertEqual(final["start_precision"], "provisional")

    def test_form_is_oldest_first_and_fills_only_missing_letters(self):
        self.assertEqual(season_fixtures.form(self.doc()), {"fd:1": "WD", "fd:2": "LD"})
        table = {"competition_id": "football.premier_league", "source": "football_data", "groups": [{"name": None, "rows": [
            {"participant_id": "fd:1"}, {"participant_id": "fd:2", "form": "WWWWW"}, {"participant_id": "fd:9"}]}]}
        rows = season_fixtures.add_form([table], [self.doc()])[0]["groups"][0]["rows"]
        self.assertEqual([r.get("form") for r in rows], ["WD", "WWWWW", None])

    def test_public_needs_the_source_and_scores_need_their_own_approval(self):
        self.hold()
        conf = self.store.config()
        get = lambda **kw: season_fixtures.documents(self.store, conf, NOW, **kw)  # noqa: E731
        self.assertEqual(get(public=True, approved=set()), [])
        hidden = get(public=True, approved={"football_data"})[0]["matches"][0]
        self.assertFalse({"score", "result"} & set(hidden))
        self.assertIn("score", get(public=True, approved={"football_data"}, scores={"football_data"})[0]["matches"][0])
        self.assertEqual(len(get(public=False)), 1)
        self.store.configure({"publish_fixtures": False})
        self.assertEqual(season_fixtures.documents(self.store, self.store.config(), NOW, public=False), [])

    def test_collection_is_daily_for_the_priority_leagues_and_stops_on_a_limit(self):
        self.store.configure({"setup_complete": True, "sports": {"football_data": True}, "keys": {"football_data": "k"}})
        calls = []

        def fetch(url, headers=None, max_bytes=0, response_headers=None):
            calls.append(url.rsplit("/", 2)[1])
            return json.dumps({"matches": self.ROWS}).encode()
        with patch.object(providers, "fetch", side_effect=fetch):
            with patch.object(season_fixtures, "DAILY_BUDGET", 8):
                season_fixtures.collect(self.engine, self.store.config(), NOW)
            self.assertEqual(calls[:3], ["PL", "CL", "ELC"])
            self.assertEqual(len(calls), 8)
            calls.clear()
            with patch.object(season_fixtures, "DAILY_BUDGET", 99):
                season_fixtures.collect(self.engine, self.store.config(), NOW + timedelta(days=1))
            self.assertEqual(calls, ["PL", "CL", "ELC", "PPL"])              # the ninth league waited a day, the rest are fresh


def ev(number, home, away, start="2026-12-26T15:00:00+00:00", **kw):
    row = {"id": "e%d" % number, "sport": "football", "participants": [home, away], "start_utc": start,
           "start_precision": "scheduled", "competition": "Premier League", "competition_id": "football.premier_league",
           "category_id": "football.premier_league", "title": "%s v %s" % (home, away), "status_normalized": "scheduled"}
    return dict(row, **kw)


class GuideNameTests(unittest.TestCase):
    def matches(self, event, text, others=()):
        names = teams.match_names([event, *others])[event["id"]]
        return teams.programme_matches(names["sides"], names["exclude"], text)

    def test_real_guide_spellings_match(self):
        for home, away, text in (
                ("Sheffield United FC", "Middlesbrough FC", "Live EFL:Sheff Utd v Middlesbrough"),
                ("Aston Villa FC", "Leeds United FC", "GameDay Exclusive - Villa v Leeds"),
                ("Tottenham Hotspur FC", "AFC Bournemouth", "Live Premier League Spurs v Bournemouth"),
                ("Manchester United FC", "Nottingham Forest FC", "Super Sunday: Man Utd v Nott'm Forest"),
                ("Brighton & Hove Albion FC", "Wolverhampton Wanderers FC", "Football Brighton v Wolves"),
                ("Bodø/Glimt", "Club Atlético de Madrid", "UEFA Champions League: Bodo/Glimt v Atletico Madrid"),
                ("1. FC Köln", "FC Bayern München", "Bundesliga: Cologne v Bayern Munich")):
            self.assertTrue(self.matches(ev(1, home, away), text), text)

    def test_the_window_admits_a_ninety_minute_build_up(self):
        slot = hints.slot_hint(ev(1, "Aston Villa FC", "Leeds United FC", "2026-12-26T12:30:00+00:00"))
        self.assertLessEqual(slot["starts_from_utc"], "2026-12-26T11:00:00Z")       # TNT Sports 1, 26 Dec 2026
        self.assertEqual(hints.slot_hint(ev(2, "A", "B", sport="motorsport"))["starts_from_utc"], "2026-12-26T14:00:00Z")
        self.assertIn("ends after start_utc", feed.MATCH_NAMES_RULE)

    def test_north_american_listings_name_only_the_city(self):
        game = ev(1, "Detroit Red Wings", "Toronto Maple Leafs", sport="ice_hockey", competition="NHL", competition_id="ice_hockey.nhl")
        self.assertTrue(self.matches(game, "Live NHL: Toronto at Detroit"))
        rangers = ev(2, "New York Rangers", "New York Islanders", sport="ice_hockey", competition="NHL", competition_id="ice_hockey.nhl")
        self.assertNotIn("new york", sum(teams.match_names([rangers])["e2"]["sides"], []))

    def test_other_teams_squads_and_repeats_do_not(self):
        city = ev(1, "Manchester City FC", "Liverpool FC")
        for text in ("Man Utd v Liverpool", "Man City Women v Liverpool Women", "Man City U21 v Liverpool U21",
                     "Premier League Highlights: Man City v Liverpool", "Man City v Everton", "City of Liverpool: a history"):
            self.assertFalse(self.matches(city, text), text)
        women = ev(2, "Arsenal WFC", "Brighton WFC", competition="English Womens Super League", competition_id="football.wsl")
        self.assertTrue(self.matches(women, "Live WSL: Arsenal Women v Brighton Women"))

    def test_a_spelling_two_events_could_claim_is_dropped_from_both(self):
        a, b = ev(1, "Inter", "Lazio"), ev(2, "Inter Turku", "Milan")
        rangers, qpr = ev(3, "Rangers", "Celtic"), ev(4, "Queens Park Rangers FC", "Celtic")
        names = teams.match_names([rangers, qpr, a, b])
        self.assertEqual(names["e3"]["sides"][1][0], "celtic")
        dundee, united = ev(5, "Dundee", "Hearts"), ev(6, "Dundee United", "Hibernian")
        names = teams.match_names([dundee, united])
        self.assertFalse(teams.programme_matches(*(names["e5"][k] for k in ("sides", "exclude")), "Dundee United v Hibs"))
        self.assertEqual(teams.match_names([ev(7, "A Town", "B Town", start_precision="date_only")]), {})


class BadgeTests(unittest.TestCase):
    def test_every_premier_league_spelling_finds_its_badge_from_the_seed(self):
        clubs = [("Brighton & Hove Albion FC", "Brighton"), ("Tottenham Hotspur FC", "Tottenham"), ("Wolverhampton Wanderers FC", "Wolves"),
                 ("Manchester United FC", "Manchester United"), ("AFC Bournemouth", "Bournemouth")]
        for long, short in clubs:
            event = ev(1, long, "Arsenal FC")
            self.assertEqual(teams.recall_crests({}, [event]), 1)
            self.assertEqual(event["participant_crests"][1], {"src": "apisports", "ref": "football/teams/42"})
            self.assertIsNotNone(event["participant_crests"][0], long)
            self.assertEqual(teams.club_key(long), teams.club_key(short))

    def test_memory_replaces_the_seed_and_unnamed_or_womens_sides_stay_apart(self):
        seen = ev(1, "Arsenal", "New Club", participant_crests=[{"src": "apisports", "ref": "football/teams/999"}, None])
        memory = teams.remember_crests({}, [seen], NOW)
        event = ev(2, "Arsenal FC", "New Club")
        teams.recall_crests(memory, [event])
        self.assertEqual(event["participant_crests"][0]["ref"], "football/teams/999")
        women = ev(3, "Arsenal Women", "New Club", competition="Womens Super League", competition_id="football.wsl")
        teams.recall_crests(memory, [women])
        self.assertNotEqual((women.get("participant_crests") or [{}])[0], {"src": "apisports", "ref": "football/teams/999"})
        other = ev(4, "Arsenal", "New Club", competition_id=None)
        self.assertEqual(teams.recall_crests(memory, [other]), 0)


def link(channel, method="registry", confidence="high"):
    return {"canonical_channel_id": channel, "epg_sources": ["farleyflex"], "channel_identity_method": method,
            "match_confidence": confidence, "programme_start_utc": "2026-12-26T15:00:00+00:00", "coverage": "network"}


class UkTelevisionTests(unittest.TestCase):
    def status(self, **kw):
        return feed._event_public(ev(1, "Tottenham Hotspur FC", "AFC Bournemouth", **kw))

    def test_saturday_three_oclock_is_not_televised_even_if_an_irish_feed_lists_it(self):
        self.assertTrue(hints.uk_blackout(ev(1, "A", "B")))
        row = self.status(broadcast_candidates=[link("gb.premier.sports.1")])
        self.assertEqual(row["uk_tv"], {"status": "not_televised", "channels": []})
        self.assertFalse(any(x["binds"] for x in row["broadcast_links"]))
        lifted = self.status(broadcast_candidates=[link("gb.sky.sports.main_event")])            # evidence beats the prior
        self.assertEqual(lifted["uk_tv"]["status"], "on_tv")

    def test_each_answer(self):
        late = dict(start_utc="2026-12-26T17:30:00+00:00")
        sky = dict(link("gb.sky.sports.main_event"), programme_start_utc="2026-12-26T17:00:00+00:00")
        self.assertEqual(self.status(broadcast_candidates=[sky], **late)["uk_tv"],
                         {"status": "on_tv", "channels": ["gb.sky.sports.main_event"]})
        self.assertEqual(self.status(broadcast_candidates=[dict(sky, match_confidence="medium", channel_identity_method="dictionary")],
                                     **late)["uk_tv"]["status"], "may_be_on")
        self.assertEqual(self.status(broadcast_candidates=[dict(sky, canonical_channel_id="nz.sky.sport.1")], **late)["uk_tv"]["status"], "not_listed")
        self.assertEqual(self.status(broadcast_gap="fixture_title_unmatched", **late)["uk_tv"]["status"], "not_listed")
        self.assertEqual(self.status(broadcast_gap="outside_guide_dates", **late)["uk_tv"]["status"], "unknown")
        self.assertNotIn("uk_tv", self.status(status_normalized="finished", **late))


class LivePriorityTests(Case):
    def configure(self, events):
        self.store.configure({"setup_complete": True, "sports": {"api_sports": True}, "keys": {"api_sports": "k"}})
        self.store.save_snapshot("sports", {"events": events, "generated_at": NOW.isoformat()})
        return self.store.config()

    def test_need_counts_shared_slots_once_and_only_priority_matches(self):
        conf = self.configure([ev(1, "A", "B"), ev(2, "C", "D"), ev(3, "E", "F", "2026-12-26T17:30:00+00:00"),
                               ev(4, "G", "H", "2026-12-26T12:00:00+00:00", competition_id="football.league_one")])
        at = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.engine._live_priority(conf, at), (False, 24))                  # 2 h + 2 h, every 10 minutes
        self.assertEqual(self.engine._live_priority(conf, at.replace(hour=16)), (True, 18))
        self.assertEqual(self.engine._live_priority(conf, at.replace(hour=20)), (False, 0))

    def test_tick_runs_every_ten_minutes_only_while_a_priority_match_is_on(self):
        self.assertEqual(engine_module.LIVE_PRIORITY_INTERVAL, timedelta(minutes=feed.LIVE_PRIORITY_INTERVAL_MINUTES))
        # Times relative to a fixed afternoon: the pace depends on what is left of the UTC day.
        start, now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc), datetime(2026, 12, 26, 15, 40, tzinfo=timezone.utc)
        self.store._put("live_lane", {"last_run": (now - timedelta(minutes=12)).isoformat()})
        self.store._put("live_last_call:api_sports", (now - timedelta(minutes=12)).isoformat())
        for kickoff, expected in ((start + timedelta(hours=3), False), (start, True)):
            conf = self.configure([ev(1, "A", "B", kickoff.isoformat())])
            self.assertEqual(self.engine._live_pass_due(conf, now), expected)
        self.store._put("live_lane", {"last_run": (now - timedelta(minutes=4)).isoformat()})
        self.assertFalse(self.engine._live_pass_due(conf, now))


class GuideListingTests(unittest.TestCase):
    def test_studio_shows_are_not_live_football_and_cyclo_cross_is_cycling(self):
        for text in ("live the premier league show", "live premier league pre match", "live football night in america"):
            self.assertTrue(linking._NEGATIVE.search(text), text)
        self.assertEqual(linking._guide_sport("live uci cyclo cross world cup namur", "TNT Sports 4"), "cycling")


if __name__ == "__main__":
    unittest.main()
