"""Test match innings already in CricketData's match row stay local and are labelled match-wide."""
import json
import unittest
from datetime import datetime, timezone

from sportsliveinfo import feed, linking, providers, taxonomy
from sportsliveinfo.server import UI


class CricketTestMatchDetailTests(unittest.TestCase):
    def setUp(self):
        payload = {"status": "success", "data": [{
            "id": "test-1", "name": "England v Example, 1st Test, Sample Series", "matchType": "test",
            "series": "Sample Series", "dateTimeGMT": "2026-12-01T04:00:00Z",
            "teams": ["England", "Example"], "matchStarted": True, "matchEnded": False,
            "score": [{"inning": "England 1st Innings", "r": 301, "w": 8, "o": "89.4"},
                      {"inning": "Example 1st Innings", "r": 155, "w": 10, "o": "51.2"}],
        }]}
        self.events = providers.cricketdata_events(json.dumps(payload), horizon_days=5,
                                                    now=datetime(2026, 12, 2, 12, tzinfo=timezone.utc))

    def test_match_wide_innings_are_available_on_each_test_day(self):
        self.assertEqual(len(self.events), 5)
        for event in self.events:
            self.assertEqual(event["cricket_scorecard_scope"], "match")
            self.assertEqual(event["cricket_scorecard"][0],
                             {"inning": "England 1st Innings", "runs": 301, "wickets": 8, "overs": "89.4"})
            detail = UI._cricket_scorecard(None, event)
            self.assertIn("England 1st Innings: 301 runs · 8 wickets · 89.4 overs", detail)
            self.assertIn("Match-wide figures are repeated on each Test day.", detail)

    def test_test_scorecard_remains_excluded_from_feed(self):
        row = feed._event_public(self.events[0])
        self.assertNotIn("cricket_scorecard", row)
        self.assertNotIn("cricket_scorecard_scope", row)

    def test_fusion_preserves_match_wide_scope_from_cricketdata(self):
        cricket = taxonomy.classify(self.events[1])
        corroborating = taxonomy.classify({
            "id": "thesportsdb:test-1", "source_id": "thesportsdb", "sport": "cricket",
            "title": "England v Example", "participants": ["England", "Example"],
            "competition": "Sample Series", "start_utc": cricket["start_utc"],
        })
        merged = linking.merge_events([cricket, corroborating])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["cricket_scorecard_scope"], "match")
        self.assertIn("Match-wide figures are repeated on each Test day.",
                      UI._cricket_scorecard(None, merged[0]))


if __name__ == "__main__":
    unittest.main()
