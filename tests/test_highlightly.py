"""Offline contract tests for Highlightly's mapped and private-only fields."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sportsliveinfo import feed, providers, taxonomy
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store


class HighlightlyMappingTests(unittest.TestCase):
    def test_fixture_mappers_preserve_sport_specific_scores_and_unknown_status(self):
        football = {
            "data": [{"id": 101, "date": "2026-12-06T16:30:00Z",
                      "homeTeam": {"id": 1, "name": "Home FC"}, "awayTeam": {"id": 2, "name": "Away FC"},
                      "league": {"id": 39, "name": "Premier League", "season": 2026},
                      "state": {"description": "Finished", "score": {"current": "2 - 1"}}}]
        }
        row = providers.highlightly_events(json.dumps(football).encode())[0]
        self.assertEqual(row["score"], {"home": 2, "away": 1, "period": "FT"})
        self.assertEqual(row["participants"], ["Home FC", "Away FC"])
        self.assertEqual(row["highlightly_match_id"], "101")

        unknown = json.loads(json.dumps(football))
        unknown["data"][0]["state"] = {"description": "Suspended for review", "score": {"current": "2 - 1"}}
        unknown_row = providers.highlightly_events(json.dumps(unknown).encode())[0]
        self.assertEqual(unknown_row["status_normalized"], "unknown")
        self.assertNotIn("score", unknown_row)

        cricket = {"data": [{"id": 202, "startDate": "2026-12-06",
                             "homeTeam": {"id": 3, "name": "England"},
                             "awayTeam": {"id": 4, "name": "Australia"},
                             "league": {"name": "Test Series"}, "format": "TEST", "dayType": "DAY",
                             "state": {"description": "Stumps", "teams": {
                                 "home": {"score": "139/4", "info": "Lead by 12"},
                                 "away": {"score": "127/10"}}}}]}
        cricket_row = providers.highlightly_events(json.dumps(cricket).encode(), sport_prefix="cricket")[0]
        self.assertEqual(cricket_row["start_precision"], "date_only")
        self.assertEqual(cricket_row["time_basis"], "provider_date_only")
        self.assertEqual(cricket_row["start_utc"], "2026-12-06T00:00:00+00:00")
        self.assertNotIn("score", cricket_row)
        self.assertEqual(cricket_row["highlightly_score_display"]["teams"]["home"]["score"], "139/4")

    def test_basketball_periods_and_rugby_scores_are_mapped(self):
        base = {"id": 303, "date": "2026-12-06T12:00:00Z", "homeTeam": {"name": "A"},
                "awayTeam": {"name": "B"}, "league": {"name": "Example"}}
        basketball = {"data": [{**base, "state": {"description": "Finished", "score": {
            "current": "91 - 88", "q1": "20-21", "q2": "22-20", "q3": "25-23", "q4": "24-24"}}}]}
        basketball_row = providers.highlightly_events(json.dumps(basketball).encode(), sport_prefix="basketball")[0]
        self.assertEqual((basketball_row["score"]["home"], basketball_row["score"]["away"]), (91, 88))
        self.assertEqual(basketball_row["highlightly_period_scores"]["q4"], "24-24")

        rugby = {"data": [{**base, "state": {"description": "Finished", "score": "19 - 12"}}]}
        rugby_row = providers.highlightly_events(json.dumps(rugby).encode(), sport_prefix="rugby")[0]
        self.assertEqual((rugby_row["sport"], rugby_row["score"]["home"], rugby_row["score"]["away"]),
                         ("rugby", 19, 12))

    def test_football_detail_is_bounded_and_sanitized(self):
        payload = [{"id": 404, "venue": {"name": "Example Ground", "city": "Example", "capacity": "60,000"},
                    "referee": {"name": "Official", "nationality": "England"},
                    "statistics": [{"team": {"name": "Home FC"},
                                    "statistics": [{"displayName": "Shots", "value": 12},
                                                   {"displayName": "bad", "value": True}]}],
                    "events": [{"type": "Goal", "time": "45+1", "team": {"name": "Home FC"},
                                "player": "Player", "assist": "Assistant"}],
                    "homeTeam": {"name": "Home FC", "shots": [{"playerName": "Player", "time": "3'",
                                                                     "outcome": "Missed", "goalTarget": "High"}]},
                    "news": [{"url": "https://example.invalid/private"}], "predictions": {"winner": "Home FC"}}]
        result = providers.highlightly_match_detail(json.dumps(payload).encode(), expected_match_id="404")
        self.assertEqual(result["venue"]["capacity"], 60000)
        self.assertEqual(result["statistics"][0]["values"], [{"name": "Shots", "value": 12}])
        self.assertEqual(result["events"][0]["player"], "Player")
        self.assertNotIn("news", result)
        self.assertNotIn("predictions", result)
        self.assertNotIn("shots", result["unavailable_fields"])

    def test_nonfootball_detail_extracts_only_explicit_venue_facts(self):
        payload = [{"id": 405, "venue": {"name": "Stade Jean Bouin", "city": "Paris",
                                            "country": "France", "capacity": "20,000"},
                    "statistics": [{"shape_not_yet_mapped": True}], "news": [{"url": "https://invalid.example"}]}]
        result = providers.highlightly_match_venue(json.dumps(payload).encode(), expected_match_id="405")
        self.assertEqual(result, {"venue": {"name": "Stade Jean Bouin", "city": "Paris",
                                             "country": "France", "capacity": 20000}})
        self.assertNotIn("statistics", result)
        self.assertEqual(providers.highlightly_match_venue(b'[{"id":405}]', expected_match_id="405"),
                         {"unavailable_fields": ["venue"]})

    def test_private_collector_requests_nonfootball_venue_details_with_one_shared_key(self):
        class Store:
            def __init__(self):
                self.calls = {}
            def config(self):
                return {"keys": {"highlightly": "test-key"}, "options": {
                    "highlightly_sports": ["football", "cricket", "rugby", "basketball"],
                    "highlightly_leagues": ["Premier League"]}}
            def usage(self):
                return dict(self.calls)
            def increment(self, name, limit):
                self.calls[name] = self.calls.get(name, 0) + 1

        store = Store()
        engine = object.__new__(Engine)
        engine.store = store
        requested = []
        engine._check_sport_backoff = lambda name: None
        engine._pace = lambda name: None
        engine._defer_sport = lambda name, exc: None
        def fetch(name, item, url):
            requested.append(url)
            return json.dumps([{"id": "901", "venue": {"name": "Lord's", "city": "London",
                                                               "country": "England", "capacity": 31100}}]).encode()
        engine._fetch_sport = fetch
        event = {"id": "highlightly:cricket:901", "source_id": "highlightly",
                 "highlightly_match_id": "901", "highlightly_sport_prefix": "cricket",
                 "competition": "Test Series", "status_normalized": "scheduled",
                 "start_utc": "2026-12-11T12:00:00+00:00"}
        refreshed, unavailable = engine._collect_highlightly_details([event], 80,
            datetime(2026, 12, 11, 12, tzinfo=timezone.utc))
        self.assertEqual((refreshed, unavailable), (1, 0))
        self.assertIn("/cricket/matches/901", requested[0])
        self.assertEqual(event["venue"], "Lord's")
        self.assertEqual(event["venue_city"], "London")
        self.assertEqual(event["venue_country"], "England")
        self.assertEqual(event["venue_capacity"], 31100)
        self.assertEqual(event["venue_city_source_ids"], ["highlightly"])
        self.assertEqual(event["highlightly_detail"]["sport_prefix"], "cricket")

    def test_only_verified_matching_https_clips_are_kept(self):
        payload = {"data": [
            {"match": {"id": 505}, "title": "Official recap", "type": "VERIFIED",
             "url": "https://video.example/recap", "source": "YouTube", "channel": "Club TV",
             "thumbnail": "https://img.example/thumb.jpg"},
            {"match": {"id": 505}, "title": "Unverified", "type": "UNVERIFIED",
             "url": "https://video.example/unverified"},
            {"match": {"id": 505}, "title": "Unsafe scheme", "type": "VERIFIED", "url": "javascript:alert(1)"},
            {"match": {"id": 999}, "title": "Other match", "type": "VERIFIED",
             "url": "https://video.example/other"},
        ], "plan": {"message": "Some clips hidden on free plan"}}
        result = providers.highlightly_match_highlights(json.dumps(payload).encode(), expected_match_id="505")
        self.assertEqual(len(result["clips"]), 1)
        self.assertEqual(result["clips"][0]["url"], "https://video.example/recap")
        self.assertTrue(result["coverage_limited"])
        self.assertTrue(result["unverified_excluded"])
        self.assertNotIn("thumbnail", result["clips"][0])

    def test_detail_extensions_are_private_only(self):
        event = {"id": "highlightly:football:1", "source_id": "highlightly", "sources": ["highlightly"],
                 "highlightly_detail": {"available": True, "statistics": []},
                 "highlightly_highlights": {"available": True, "clips": []},
                 "highlightly_score_display": {"source": "Highlightly"}}
        public = feed._event_public(event, private=False)
        private = feed._event_public(event, private=True)
        for field in ("highlightly_detail", "highlightly_highlights", "highlightly_score_display"):
            self.assertNotIn(field, public)
            self.assertIn(field, private)

    def test_structured_venue_details_are_private_and_keep_per_field_sources(self):
        event = {"id": "rugby:1", "source_id": "highlightly", "sources": ["highlightly"],
                 "venue": "Stade Jean Bouin", "venue_source_ids": ["highlightly"],
                 "venue_city": "Paris", "venue_city_source_ids": ["highlightly"],
                 "venue_country": "France", "venue_country_source_ids": ["highlightly"],
                 "venue_capacity": 20000, "venue_capacity_source_ids": ["highlightly"]}
        public = feed._event_public(event, private=False)
        private = feed._event_public(event, private=True)
        self.assertNotIn("venue_details", public)
        self.assertEqual(private["venue_details"], {
            "name": "Stade Jean Bouin", "city": "Paris", "country": "France", "capacity": 20000,
            "schema": "sli.venue-details/1",
            "source_ids": {"name": ["highlightly"], "city": ["highlightly"],
                           "country": ["highlightly"], "capacity": ["highlightly"]}})

    def test_private_feed_advertises_venue_details_but_public_feed_does_not(self):
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        event = taxonomy.classify({"id": "highlightly:rugby:1", "source_id": "highlightly",
            "sources": ["highlightly"], "sport": "rugby_union", "competition": "Champions Cup",
            "title": "Stade Français v Northampton", "participants": ["Stade Français", "Northampton"],
            "start_utc": now.isoformat(), "start_precision": "scheduled", "status_normalized": "scheduled",
            "venue": "Stade Jean Bouin", "venue_city": "Paris", "venue_city_source_ids": ["highlightly"],
            "venue_country": "France", "venue_country_source_ids": ["highlightly"],
            "venue_capacity": 20000, "venue_capacity_source_ids": ["highlightly"]})
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "sli.sqlite3")
            store.save_snapshot("sports", {"events": [event], "generated_at": now.isoformat()})
            private_manifest, private_files = feed.build_feed(store, now=now, private=True)
            public_manifest, public_files = feed.build_feed(store, now=now, private=False)
        self.assertIn("venue_details_private", private_manifest["capabilities"])
        self.assertNotIn("venue_details_private", public_manifest["capabilities"])
        private_text = b"".join(private_files[path] for path in private_files if "/events/" in path)
        public_text = b"".join(public_files[path] for path in public_files if "/events/" in path)
        self.assertIn(b'"venue_details"', private_text)
        self.assertNotIn(b'"venue_details"', public_text)


if __name__ == "__main__":
    unittest.main()
