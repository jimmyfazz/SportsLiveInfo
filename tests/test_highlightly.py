"""Offline contract tests for Highlightly's mapped and private-only fields."""
import json
import unittest

from sportsliveinfo import feed, providers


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


if __name__ == "__main__":
    unittest.main()
