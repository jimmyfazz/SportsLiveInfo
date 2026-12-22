"""0.3.48: official highlights videos (private feed only) and the self-check that repairs what a collection left out.
Synthetic clubs and titles in the channels' real shape; no network."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed, health, highlights, linking, providers, rounds, season_fixtures, selfcheck, taxonomy
from sportsliveinfo.engine import Engine, LONDON
from sportsliveinfo.storage import Store

try:
    from test_feed import validate
except ImportError:
    from tests.test_feed import validate

NOW = datetime(2026, 12, 26, 17, 30, tzinfo=timezone.utc)
KICKOFF = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
SKY, SCOTS, DARTS = (highlights.BY_NAME[n] for n in ("Sky Sports Premier League", "SPFL", "Professional Darts Corporation"))


def event(home, away, eid="football-data:1", start=KICKOFF, sport="football", competition="Premier League",
          status="finished", score=(2, 1), **extra):
    row = {"id": eid, "source": "football_data", "sport": sport, "competition": competition, "country": "England",
           "title": "%s v %s" % (home, away), "participants": [home, away], "start_utc": start.isoformat(),
           "start_precision": "exact", "status_normalized": status, **extra}
    if score:
        row["score"] = {"home": score[0], "away": score[1]}
    return taxonomy.classify(row)


def listing(channel, *videos, owner=None):
    rows = "".join("<entry><yt:videoId>%s</yt:videoId><yt:channelId>%s</yt:channelId><title>%s</title><published>%s</published>"
                   "</entry>" % (vid, owner or channel.id, title, when.isoformat()) for vid, title, when in videos)
    return ('<?xml version="1.0"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
            'xmlns="http://www.w3.org/2005/Atom">%s</feed>' % rows).encode()


class TitleTests(unittest.TestCase):
    def parsed(self, title):
        found = highlights.parse_title(title, 2026)
        return found and (found["a"], found["b"], found["score"])

    def test_the_fixture_is_read_from_each_channels_style(self):
        for title, expected in (
                ("Ten men hold on! 🔥 | Chelsea 0-2 Aston Villa | Premier League Highlights", ("Chelsea", "Aston Villa", (0, 2))),
                ("Celtic cruise to victory at Pittodrie! | Aberdeen 0-3 Celtic | Highlights", ("Aberdeen", "Celtic", (0, 3))),
                ("Top at Christmas! Brighton 1-2 Chelsea | Women's Super League Highlights", ("Brighton", "Chelsea", (1, 2))),
                ("WHAT A CONTEST | Bath vs Sale Sharks | Rugby Highlights", ("Bath", "Sale Sharks", None)),
                ("EXTENDED: PACERS at LAKERS | FULL GAME HIGHLIGHTS | December 21, 2026", ("PACERS", "LAKERS", None)),
                ("Jets vs Bills Game Highlights | 2026 NFL Season Week 15", ("Jets", "Bills", None))):
            with self.subTest(title=title):
                self.assertEqual(self.parsed(title), expected)

    def test_other_videos_are_refused(self):
        for title in ("Carra full Chelsea 0-2 Aston Villa analysis", "Chelsea 0-2 Aston Villa | Pundits react | Highlights",
                      "Liverpool v Spurs | 1980/81 Classic Highlights", "Chelsea 0-2 Aston Villa U21 | Highlights",
                      "Chelsea 3-0 Aston Villa | 2019/20 | Highlights", "EVERY Sprint Highlight Of The 2026 Season",
                      "United beaten, City win and Chelsea draw | WSL Highlights"):
            with self.subTest(title=title):
                self.assertIsNone(self.parsed(title))


class MatchTests(unittest.TestCase):
    def find(self, title, *events, after=timedelta(hours=2, minutes=20), sports=("football",)):
        fixtures = [row for row in map(highlights._from_event, events) if row]
        video = {"id": "v" * 11, "title": title, "published": KICKOFF + after}
        found = highlights.match(video, highlights.parse_title(title, 2026), fixtures, sports)
        return found and found["ids"][0]

    def test_nicknames_reversed_order_and_score(self):
        spurs = event("Tottenham Hotspur FC", "Wolverhampton Wanderers FC")
        self.assertEqual(self.find("Spurs 2-1 Wolves | Highlights", spurs), "football-data:1")
        self.assertEqual(self.find("Wolves 1-2 Spurs | Highlights", spurs), "football-data:1")
        self.assertIsNone(self.find("Spurs 3-1 Wolves | Highlights", spurs))          # another meeting
        self.assertIsNone(self.find("Spurs 2-1 Everton | Highlights", spurs))

    def test_time_window(self):
        match = event("Chelsea FC", "Aston Villa FC")
        self.assertIsNone(self.find("Chelsea 2-1 Aston Villa | Highlights", match, after=timedelta(minutes=50)))
        self.assertIsNone(self.find("Chelsea 2-1 Aston Villa | Highlights", match, after=timedelta(days=5)))

    def test_women_and_men_are_never_mixed(self):
        men = event("Chelsea FC", "Aston Villa FC", eid="m:1")
        women = event("Chelsea Women", "Aston Villa WFC", eid="w:1", competition="Women's Super League")
        self.assertEqual(self.find("Chelsea 2-1 Aston Villa | WSL Highlights", men, women), "w:1")
        self.assertEqual(self.find("Chelsea 2-1 Aston Villa | Premier League Highlights", men, women), "m:1")
        self.assertIsNone(self.find("Chelsea 2-1 Aston Villa | WSL Highlights", men))

    def test_one_match_from_two_sources_is_one_match_but_two_matches_are_none(self):
        one, same = event("Atalanta BC", "SSC Napoli", eid="a:1"), event("Atalanta", "Napoli", eid="b:1")
        self.assertIsNotNone(self.find("Atalanta 2-1 Napoli | Highlights", one, same))
        rival = dict(highlights._from_event(event("Paris FC", "Lens", eid="c:1")), names=[["paris"], ["lens"]])
        other = dict(rival, ids=["d:1"], names=[["paris", "psg"], ["lens", "rc lens"]])
        video = {"published": KICKOFF + timedelta(hours=3)}
        wanted = highlights.parse_title("Paris 2-1 Lens | Highlights", 2026)
        self.assertIsNotNone(highlights.match(video, wanted, [rival, other], ("football",)))
        other = dict(other, names=[["paris"], ["lens b"]])
        wanted["b"] = "lens"
        self.assertEqual(highlights.match(video, wanted, [rival, other], ("football",))["ids"], ["c:1"])

    def test_the_latest_of_two_meetings(self):
        first = event("Chelsea FC", "Aston Villa FC", eid="old", start=KICKOFF - timedelta(days=3), score=None)
        self.assertEqual(self.find("Chelsea 2-1 Aston Villa | Highlights", first, event("Chelsea FC", "Aston Villa FC", eid="new")), "new")


class CollectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "data.sqlite3")
        self.engine = Engine(self.store)
        self.store.configure({"setup_complete": True, "private_feed": {"owner": "example", "repository": "private", "enabled": True}})
        self.pages, self.videos, self.calls = {}, {}, []

    def fetch(self, url, headers=None, max_bytes=0, response_headers=None):
        providers.verify_url(url)
        self.calls.append(url)
        if "/oembed" in url:
            found = self.videos.get(url[-11:], 404)
            if isinstance(found, int):
                raise providers.UpstreamHTTPError(found)
            return json.dumps(dict(zip(("author_name", "author_url", "title"), found))).encode()
        for channel in highlights.CHANNELS:
            if channel.id[2:] in url:
                page = self.pages.get(channel.name)
                if isinstance(page, int):
                    raise providers.UpstreamHTTPError(page)
                return page or listing(channel)
        raise AssertionError(url)

    def collect(self, now=NOW, **options):
        with patch.object(highlights.providers, "fetch", self.fetch):
            return highlights.collect(self.engine, now, **options)

    def save(self, *events):
        self.store.save_snapshot("sports", {"events": list(events)})

    def document(self, events=()):
        return highlights.document(self.store, self.store.config(), events)

    def test_a_video_reaches_the_document_once_it_was_looked_up(self):
        match = event("Chelsea FC", "Aston Villa FC", source_events=["football-data:1", "api-sports:9"])
        self.save(match)
        self.pages[SKY.name] = listing(SKY, ("abcdefghij1", "Drama! | Chelsea 2-1 Aston Villa | Premier League Highlights", NOW))
        self.videos["abcdefghij1"] = ("Sky Sports Premier League", "https://www.youtube.com/@x", "t")
        self.assertTrue(self.collect())
        document = self.document([match])
        schema = json.loads((Path(__file__).parents[1] / "schemas" / "sli-highlights.schema.json").read_text())
        validate(document, schema, schema)
        row = document["matches"][0]
        self.assertEqual((row["event_id"], row["season_match_id"], row["competition_id"]),
                         ("football-data:1", "football-data:1", "football.premier_league"))
        self.assertEqual(row["videos"][0]["url"], "https://www.youtube.com/watch?v=abcdefghij1")
        self.assertTrue(row["videos"][0]["embeddable"] and row["videos"][0]["uk_available"])
        self.assertFalse(self.collect(NOW + timedelta(minutes=1)))                    # nothing due, nothing new

    def test_an_event_without_competition_or_status_stops_nothing(self):
        # App log, 22 Dec 2026: KeyError 'competition_id' ended the first pass of 0.3.48.
        good = event("Chelsea FC", "Aston Villa FC")
        self.pages[SKY.name] = listing(SKY, ("abcdefghij1", "Drama! | Chelsea 2-1 Aston Villa | Premier League Highlights", NOW),
                                       ("abcdefghij2", "Late winner | Northtown 1-0 Southport | FA Cup Highlights", NOW))
        for video in ("abcdefghij1", "abcdefghij2"):
            self.videos[video] = ("Sky Sports Premier League", "https://www.youtube.com/@x", "t")
        schema = json.loads((Path(__file__).parents[1] / "schemas" / "sli-highlights.schema.json").read_text())
        for field in ("competition_id", "competition", "status_normalized", "score", "participants_short", "source_events", "sport"):
            for drop in (True, False):
                with self.subTest(field=field, drop=drop):
                    self.store._put(highlights.STORE_KEY, None)
                    bare = dict(event("Northtown", "Southport", "example:2"), **{field: None})
                    if drop:
                        del bare[field]
                    self.save(bare, good)
                    self.collect()
                    self.collect(NOW + timedelta(hours=7))                             # over the remembered fixtures
                    document = self.document([bare, good])
                    validate(document, schema, schema)
                    self.assertIn("Chelsea FC", [row["home"] for row in document["matches"]])
                    self.assertTrue(all(row.get("competition_id", "x") for row in document["matches"]))

    def test_channels_are_read_often_only_while_a_match_waits(self):
        fixtures = [highlights._from_event(event("Chelsea FC", "Aston Villa FC"))]
        self.assertEqual(highlights._interval(SKY, fixtures, {}, NOW), highlights.EVERY_URGENT)
        self.assertEqual(highlights._interval(SKY, fixtures, {}, NOW + timedelta(hours=20)), highlights.EVERY_WAITING)
        self.assertEqual(highlights._interval(SCOTS, fixtures, {}, NOW), highlights.EVERY_IDLE)
        done = {"x": {"ids": ["football-data:1"], "videos": [{"id": "v"}]}}
        self.assertEqual(highlights._interval(SKY, fixtures, done, NOW), highlights.EVERY_IDLE)

    def test_embedding_refused_is_kept_gone_is_dropped_and_unknown_is_asked_again(self):
        self.save(event("Chelsea FC", "Aston Villa FC"))
        self.pages[SKY.name] = listing(SKY, ("abcdefghij1", "Chelsea 2-1 Aston Villa | Highlights", NOW),
                                       ("abcdefghij2", "Chelsea 2-1 Aston Villa | Extended Highlights", NOW),
                                       ("abcdefghij3", "Look back! | Chelsea 2-1 Aston Villa | Highlights", NOW))
        self.videos.update(abcdefghij1=401, abcdefghij2=404, abcdefghij3=500)
        self.collect()
        self.assertEqual([(v["video_id"], v["embeddable"]) for v in self.document()["matches"][0]["videos"]], [("abcdefghij1", False)])
        self.videos["abcdefghij3"] = ("Sky", "https://www.youtube.com/@x", "t")
        self.collect(NOW + timedelta(minutes=11))
        self.assertEqual({v["video_id"] for v in self.document()["matches"][0]["videos"]}, {"abcdefghij1", "abcdefghij3"})

    def test_supplied_links_need_an_official_account_and_both_names(self):
        def supplied(number, home, away):
            return event(home, away, eid="thesportsdb:%d" % number, sport="basketball", competition="NBA", score=None,
                         highlight_url="https://www.youtube.com/watch?v=abcdefghij%d" % number)
        self.save(supplied(1, "Miami Heat", "Chicago Bulls"), supplied(2, "Phoenix Suns", "Utah Jazz"), supplied(3, "Boston Celtics", "Detroit Pistons"))
        self.videos.update(abcdefghij1=("NBA", "https://www.youtube.com/@NBA", "Bulls at Heat | Full Game Highlights"),
                           abcdefghij2=("Copycat", "https://www.youtube.com/@copycat", "Suns vs Jazz Highlights"),
                           abcdefghij3=("NBA", "https://www.youtube.com/@NBA", "Lakers vs Pistons Highlights"))
        self.collect()
        self.assertEqual([r["home"] for r in self.document()["matches"]], ["Miami Heat"])
        self.assertNotIn("published_at", self.document()["matches"][0]["videos"][0])
        calls = len(self.calls)
        self.collect(NOW + timedelta(minutes=6))
        self.assertFalse([u for u in self.calls[calls:] if "/oembed" in u])            # refused once, not asked again

    def test_latest_for_sports_without_two_sides(self):
        self.save()
        self.pages[DARTS.name] = listing(DARTS, ("abcdefghij1", "WINS! | World Championship | Day Nine Afternoon Highlights", NOW),
                                         ("abcdefghij2", "Pub to Pro - Episode One", NOW))
        self.videos["abcdefghij1"] = ("PDC", "https://www.youtube.com/@x", "t")
        self.collect()
        self.assertEqual([(v["sport"], v["video_id"]) for v in self.document()["latest"]], [("darts", "abcdefghij1")])

    def test_one_broken_channel_keeps_the_rest_and_the_old_videos(self):
        self.save(event("Chelsea FC", "Aston Villa FC"))
        self.pages[SKY.name] = listing(SKY, ("abcdefghij1", "Chelsea 2-1 Aston Villa | Highlights", NOW))
        self.videos["abcdefghij1"] = ("Sky", "https://www.youtube.com/@x", "t")
        self.collect()
        self.pages[SKY.name] = 500
        self.collect(NOW + timedelta(hours=7))
        self.assertEqual(len(self.document()["matches"]), 1)
        self.assertIn("Sky Sports Premier League", self.store.recent_jobs(1, provider="highlights")[0]["details"])

    def test_a_listing_with_a_doctype_or_another_owner_is_refused(self):
        with self.assertRaises(ValueError):
            highlights.decode_listing(b"<!DOCTYPE x><feed/>", SKY.id)
        self.assertEqual(highlights.decode_listing(listing(SKY, ("abcdefghij1", "t", NOW), owner="UCother"), SKY.id), [])

    def test_only_the_private_feed_carries_them_and_the_switch_removes_them(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        match = event("Chelsea FC", "Aston Villa FC", start=now - timedelta(hours=3))
        self.store.configure({"publication_approvals": ["football_data"]})
        self.store.save_snapshots({"sports": {"events": [match]}, "sports-public": {"events": [match], "approved": ["football_data"]}})
        self.pages[SKY.name] = listing(SKY, ("abcdefghij1", "Chelsea 2-1 Aston Villa | Highlights", now))
        self.videos["abcdefghij1"] = ("Sky", "https://www.youtube.com/@x", "t")
        self.collect(now)
        kinds = lambda private: {a["kind"] for a in feed.build_feed(self.store, private=private)[0]["assets"]}  # noqa: E731
        self.assertIn("highlights", kinds(True))
        self.assertIn("highlights_private", feed.build_feed(self.store, private=True)[0]["capabilities"])
        manifest, files = feed.build_feed(self.store)
        self.assertNotIn("highlights", {a["kind"] for a in manifest["assets"]})
        self.assertFalse([name for name, data in files.items() if b"youtube" in (data if isinstance(data, bytes) else data.encode())])
        self.store.configure({"publish_highlights": False})
        self.assertNotIn("highlights", kinds(True))
        self.assertEqual(self.collect(now + timedelta(days=1)), 0)


class SelfCheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "data.sqlite3")
        self.engine = Engine(self.store)
        conf = self.store.config()
        self.store.configure({"setup_complete": True, "sports": {k: k in ("thesportsdb", "football_data") for k in conf["sports"]},
                              "epg": {k: k == "epgshare_uk" for k in conf["epg"]}, "keys": {"football_data": "k" * 32},
                              "options": {"thesportsdb_rounds": ["4328", "4396"]}})
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        soon = self.now + timedelta(days=1)
        self.match = event("Chelsea FC", "Aston Villa FC", start=soon, status="scheduled", score=None, venue="Ground")
        side = lambda i, n: {"id": "football-data:t%d" % i, "name": n, "short": n}  # noqa: E731
        self.season = {cid: {"schema": "sli.fixtures/1", "competition_id": cid, "source": "football_data", "matches": [],
                             "observed_at": self.now.isoformat()} for cid in season_fixtures.COMPETITIONS}
        self.season["football.premier_league"]["matches"] = [
            {"id": "football-data:1", "start_utc": soon.isoformat(), "status": "scheduled", "home": side(1, "A"), "away": side(2, "B")}]
        self.good()

    def good(self):
        read = {"read_at": self.now.isoformat(), "due_at": (self.now + timedelta(hours=20)).isoformat(), "events": 10}
        self.store._put(rounds.STATE_KEY, {"4328": read, "4396": read})
        self.store.save_snapshots({"sports": {"events": [self.match]}, "sports:thesportsdb": {"events": []},
                                   "sports:football_data": {"events": []}, "epg:epgshare_uk": {"channels": [], "programmes": []},
                                   "season-fixtures": {"competitions": self.season, "tried": {}}})
        self.store.job("collector", "finished", "test")

    def codes(self, now=None):
        return [f["code"] for f in selfcheck.findings(self.store, self.store.config(), now or self.now)]

    def test_nothing_is_reported_after_a_complete_collection_or_before_any(self):
        self.assertEqual(self.codes(), [])

    def test_each_kind_of_gap(self):
        self.store._put(rounds.STATE_KEY, {"4328": {"read_at": "x", "due_at": (self.now + timedelta(hours=2)).isoformat(), "failed_at": "x"},
                                           "4396": (self.store._get(rounds.STATE_KEY))["4396"]})
        self.assertEqual(self.codes(), ["round:4328"])
        self.good()
        self.store.save_snapshot("sports", {"events": [dict(self.match, venue=None)]})
        self.assertEqual(self.codes(), ["venue:football.premier_league"])
        self.store.save_snapshot("sports", {"events": []})
        self.assertEqual(self.codes(), ["missing:football.premier_league"])
        self.good()
        self.store.job("football_data", "failed", "Provider timeout")
        self.store.job("epgshare_uk", "failed", "HTTP 503")
        self.assertEqual(self.codes(), ["sport:football_data", "guide:epgshare_uk"])
        self.assertNotIn("guide:epgshare_uk", self.codes(self.now + timedelta(days=4)))       # long dead, not a passing fault
        self.assertIn("season:football.premier_league", self.codes(self.now + timedelta(days=4)))

    def test_a_used_up_budget_is_not_retried(self):
        self.store.job("football_data", "failed", "Local daily request budget exhausted")
        self.assertEqual(self.codes(), [])

    def test_repair_waits_is_limited_and_reports_only_after_all_attempts(self):
        self.store.save_snapshot("sports", {"events": []})
        tried = []
        with patch.object(selfcheck, "_repair", lambda engine, conf, targets, now: tried.append((now, targets))), \
                patch.object(self.engine, "_materialize"):
            day = self.now.astimezone(LONDON).replace(hour=6, minute=0).astimezone(timezone.utc)
            for minutes in range(0, 12 * 60, 10):
                selfcheck.run(self.engine, day + timedelta(minutes=minutes))
                if len(tried) < 3:
                    self.assertEqual(selfcheck.unresolved(self.store), [])
        self.assertEqual([round((at - day).total_seconds() / 60) for at, _ in tried], [10, 40, 130])
        self.assertEqual(tried[0][1], {("sport", "football_data")})
        self.assertEqual(selfcheck.unresolved(self.store), ["1 of 1 Premier League matches missing"])
        self.assertIn("content_gap", [r["code"] for r in health.raw_reasons(health.snapshot(self.store), self.now, {})])

    def test_a_repaired_gap_is_published_recorded_and_silent(self):
        self.store.save_snapshot("sports", {"events": []})
        def repair(engine, conf, targets, now):
            self.store.save_snapshot("sports", {"events": [self.match]})
        with patch.object(selfcheck, "_repair", repair), patch.object(self.engine, "_materialize"):
            self.assertFalse(selfcheck.run(self.engine, self.now))
            self.assertTrue(selfcheck.run(self.engine, self.now + timedelta(minutes=10)))
        self.assertEqual(selfcheck.summary(self.store), "nothing")
        self.assertEqual(self.store.recent_jobs(1, provider="selfcheck")[0]["state"], "ok")
        self.assertEqual(selfcheck.unresolved(self.store), [])

    def test_round_repair_adds_to_the_saved_source_and_keeps_the_rest(self):
        self.store.save_snapshot("sports:thesportsdb", {"events": [{"id": "keep"}], "scopes_ok": ["x"]})
        with patch.object(rounds, "collect", lambda *a: ([{"id": "thesportsdb:5"}], 1, [])):
            rounds.repair(self.engine, self.store.config(), self.now, ["4396"])
        data = self.store.snapshot("sports:thesportsdb")["data"]
        self.assertEqual(({e["id"] for e in data["events"]}, data["scopes_ok"]), ({"keep", "thesportsdb:5"}, ["x"]))
        self.assertTrue(rounds.due(self.store._get(rounds.STATE_KEY)["4396"], self.now))

    def test_ticks_leave_the_scheduled_collections_alone_and_respect_the_switch(self):
        conf = self.store.config()
        at = lambda clock: datetime(2026, 12, 26, *clock, tzinfo=LONDON)  # noqa: E731
        with patch.object(self.engine, "_in_background") as run:
            for clock, starts in (((11, 50), 0), ((12, 2), 0), ((13, 0), 1)):
                run.reset_mock()
                self.engine._selfcheck_tick(conf, at(clock))
                self.assertEqual(run.call_count, starts, clock)
            run.reset_mock()
            self.engine._selfcheck_tick(dict(conf, self_repair=False), at((13, 0)))
            self.engine._highlights_tick(conf, at((13, 0)))                  # no private feed: nothing to collect for
            self.assertEqual(run.call_count, 0)

    def test_background_work_frees_the_lock_even_when_it_fails(self):
        import threading
        def boom():
            raise RuntimeError("x")
        with self.assertLogs("sportsliveinfo", "ERROR"):
            self.assertTrue(self.engine._in_background("test", boom))
            for thread in threading.enumerate():
                if thread.name == "sportsliveinfo-test":
                    thread.join(5)
        self.assertTrue(self.engine._busy.acquire(timeout=2))
        self.assertFalse(self.engine._in_background("test", boom))
        self.engine._busy.release()


class GuideSportTests(unittest.TestCase):
    def test_darts_may_be_on_the_f1_channel_but_golf_may_not(self):
        self.assertTrue(linking._channel_sport_eligible("darts", "SkySp F1 sky sports f1"))
        self.assertTrue(linking._channel_sport_eligible("motorsport", "Sky Sports F1"))
        self.assertFalse(linking._channel_sport_eligible("golf", "Sky Sports F1"))
        self.assertFalse(linking._channel_sport_eligible("darts", "Sky Sports Golf"))

    def test_super_cups_are_football(self):
        self.assertEqual(linking._guide_sport("live italian supercup northtown v southport", "Premier Sports 1"), "football")

    def test_a_dated_day_gives_way_to_its_listed_sessions(self):
        day = {"sport": "darts", "title": "Example World Darts Championship Round 2 Day 3", "start_precision": "date_only",
               "start_utc": "2026-12-22T00:00:00+00:00", "participants": []}
        session = {"sport": "darts", "title": "World Darts Championship", "start_utc": "2026-12-22T19:00:00+00:00"}
        self.assertTrue(linking.replaced_by_sessions(day, [session]))
        self.assertFalse(linking.replaced_by_sessions(day, [dict(session, start_utc="2026-12-23T19:00:00+00:00")]))
        self.assertFalse(linking.replaced_by_sessions(day, [dict(session, title="Grand Slam of Darts")]))
        self.assertFalse(linking.replaced_by_sessions(day, [dict(session, title="Women's World Darts Championship")]))
        self.assertFalse(linking.replaced_by_sessions(dict(day, start_precision="exact"), [session]))
        self.assertFalse(linking.replaced_by_sessions(day, []))


if __name__ == "__main__":
    unittest.main()
