"""API-Sports baseball inning runs/hits/errors stay local and survive fusion."""
import json
import unittest
from types import SimpleNamespace

from sportsliveinfo import feed, linking, providers
from sportsliveinfo.server import UI


def payload(scores):
    return {"errors": [], "response": [{"game": {"id": 59647, "date": "2026-12-02T18:05:00Z",
        "status": {"short": "FT"}}, "league": {"id": 1, "name": "MLB", "season": 2026},
        "teams": {"home": {"name": "Boston Red Sox"}, "away": {"name": "Chicago Cubs"}},
        "scores": scores}]}


class BaseballLocalDetailTests(unittest.TestCase):
    def test_innings_hits_errors_render_after_fusion_and_stay_off_feed(self):
        scores = {
            "home": {"hits": 6, "errors": 2, "innings": {"1": 0, "2": 0, "3": 0, "4": 0,
                                                                  "5": 0, "6": 3, "7": None, "extra": None}, "total": 3},
            "away": {"hits": 4, "errors": 0, "innings": {"1": 0, "2": 0, "3": 0, "4": 0,
                                                                  "5": 0, "6": 0, "7": 0, "extra": None}, "total": 0},
        }
        event, = providers.api_sports_games_events(json.dumps(payload(scores)), "api_sports_baseball", "baseball")
        merged, = linking.merge_events([event])
        self.assertEqual(merged["scores"][event["id"]]["home"], 3)
        self.assertEqual(merged["baseball_detail"]["innings"][5], {"inning": "6", "runs": [3, 0]})
        rendered = UI._baseball_match_detail(merged)
        self.assertIn("Hits 6–4", rendered)
        self.assertIn("Errors 2–0", rendered)
        self.assertIn("Inn. 6: 3–0", rendered)
        self.assertNotIn("baseball_detail", feed.EVENT_FIELDS)

    def test_nulls_invalid_values_and_excess_innings_are_bounded(self):
        huge_inning = "9" * 5000
        scores = {"home": {"hits": True, "errors": 100, "innings": {"1": None, "2": 1, "21": 5, huge_inning: 8}},
                  "away": {"hits": -1, "errors": 2, "innings": {"1": None, "2": 0, "21": 5, huge_inning: 8}}}
        event, = providers.api_sports_games_events(json.dumps(payload(scores)), "api_sports_baseball", "baseball")
        self.assertEqual(event["baseball_detail"], {
            "team_stats": {"away": {"errors": 2}}, "innings": [{"inning": "2", "runs": [1, 0]}]})
        rendered = UI._baseball_match_detail(event)
        self.assertIn("Errors —–2", rendered)

    def test_detail_coverage_and_gap_classifier_count_baseball(self):
        event = {"sport": "baseball", "source_id": "api_sports_baseball", "sources": ["api_sports_baseball"],
                 "baseball_detail": {"innings": [{"inning": "1", "runs": [1, 0]}],
                                     "team_stats": {"home": {"hits": 3}}}}
        fake_ui = SimpleNamespace(store=SimpleNamespace(config=lambda: {}))
        html = UI._local_detail_coverage(fake_ui, [event], [{"id": "api_sports_baseball"}])
        self.assertIn("Baseball innings", html)
        self.assertIn("1/1 (100%; 0 missing)", html)
        self.assertTrue(UI._event_has_detail(event, "score_detail"))
        self.assertTrue(UI._event_has_detail(event, "sport_detail"))
        stats_only = {"sport": "baseball", "baseball_detail": {"team_stats": {"home": {"hits": 3}}}}
        self.assertFalse(UI._event_has_detail(stats_only, "score_detail"))
        self.assertTrue(UI._event_has_detail(stats_only, "sport_detail"))


if __name__ == "__main__":
    unittest.main()
