"""API-Sports NFL quarter scores are displayed from the existing games payload, locally only."""
import json
import unittest

from sportsliveinfo import feed, linking, providers
from sportsliveinfo.server import UI


def payload(scores):
    return {"errors": [], "response": [{"game": {"id": 88, "date": {"timestamp": 1796231700},
        "status": {"short": "FT"}}, "league": {"id": 1, "name": "NFL", "season": 2025},
        "teams": {"home": {"name": "Denver Broncos"}, "away": {"name": "Cincinnati Bengals"}},
        "scores": scores}]}


class NflPeriodDetailTests(unittest.TestCase):
    def test_period_scores_render_after_fusion_and_stay_off_feed(self):
        scores = {"home": {"quarter_1": 7, "quarter_2": 14, "quarter_3": 0, "quarter_4": 7,
                           "overtime": None, "total": 28},
                  "away": {"quarter_1": 3, "quarter_2": 0, "quarter_3": 0, "quarter_4": 0,
                           "overtime": None, "total": 3}}
        event, = providers.api_sports_games_events(json.dumps(payload(scores)).encode(),
                                                    "api_sports_nfl", "american_football")
        merged, = linking.merge_events([event])
        self.assertEqual(merged["scores"][event["id"]]["home"], 28)
        rendered = UI._american_football_match_detail(merged)
        for label in ("Q1 7–3", "Q2 14–0", "Q3 0–0", "Q4 7–0"):
            self.assertIn(label, rendered)
        self.assertNotIn("american_football_detail", feed.EVENT_FIELDS)

    def test_invalid_or_unpaired_period_values_are_omitted(self):
        scores = {"home": {"quarter_1": 9999, "quarter_2": True, "quarter_3": 0},
                  "away": {"quarter_1": 2, "quarter_2": 3, "quarter_3": None}}
        event, = providers.api_sports_games_events(json.dumps(payload(scores)).encode(),
                                                    "api_sports_nfl", "american_football")
        self.assertNotIn("american_football_detail", event)


if __name__ == "__main__":
    unittest.main()
