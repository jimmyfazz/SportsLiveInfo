"""Basketball quarter scores remain local match detail, sourced from the existing games response."""
import json
import unittest

from sportsliveinfo import feed, linking, providers
from sportsliveinfo.server import UI


def payload(scores):
    return {"errors": [], "response": [{"game": {"id": 71, "date": "2026-12-02T19:00:00Z",
                                                    "status": {"short": "FT"}},
        "league": {"id": 12, "name": "NBA", "season": "2026-2027"},
        "teams": {"home": {"name": "Home"}, "away": {"name": "Away"}}, "scores": scores}]}


class BasketballPeriodDetailTests(unittest.TestCase):
    def test_quarters_render_and_survive_event_fusion_but_stay_off_feed(self):
        scores = {"home": {"quarter_1": 25, "quarter_2": 28, "quarter_3": 30, "quarter_4": 24,
                           "over_time": 0, "total": 107},
                  "away": {"quarter_1": 24, "quarter_2": 27, "quarter_3": 29, "quarter_4": 27,
                           "over_time": 0, "total": 107}}
        event, = providers.api_sports_games_events(json.dumps(payload(scores)).encode(),
                                                    "api_sports_basketball", "basketball")
        merged, = linking.merge_events([event])
        self.assertEqual(merged["scores"][event["id"]]["home"], 107)
        self.assertEqual(merged["basketball_detail"]["period_scores"]["quarter_4"], [24, 27])
        rendered = UI._basketball_match_detail(merged)
        for label in ("Q1 25–24", "Q2 28–27", "Q3 30–29", "Q4 24–27", "OT 0–0"):
            self.assertIn(label, rendered)
        self.assertNotIn("basketball_detail", feed.EVENT_FIELDS)

    def test_invalid_or_incomplete_quarter_pairs_are_omitted(self):
        scores = {"home": {"quarter_1": 20, "quarter_2": True, "quarter_3": 1000},
                  "away": {"quarter_1": 18, "quarter_2": 22, "quarter_3": 19}}
        event, = providers.api_sports_games_events(json.dumps(payload(scores)).encode(),
                                                    "api_sports_basketball", "basketball")
        self.assertEqual(event["basketball_detail"]["period_scores"], {"quarter_1": [20, 18]})
        self.assertNotIn("Q2", UI._basketball_match_detail(event))


if __name__ == "__main__":
    unittest.main()
