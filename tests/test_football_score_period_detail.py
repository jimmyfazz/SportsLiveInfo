"""football-data period scores are visible locally without changing score publication gates."""
import json
import unittest

from sportsliveinfo import feed, providers
from sportsliveinfo.server import UI


def payload(score):
    return {"matches": [{"id": 101, "utcDate": "2026-12-02T19:00:00Z", "status": "FINISHED",
                         "homeTeam": {"name": "Home FC"}, "awayTeam": {"name": "Away FC"},
                         "competition": {"name": "Cup", "code": "CUP"}, "score": score}]}


class FootballScorePeriodDetailTests(unittest.TestCase):
    def test_half_full_extra_and_penalty_scores_render_from_existing_match_payload(self):
        score = {"duration": "PENALTY_SHOOTOUT",
                 "halfTime": {"homeTeam": 1, "awayTeam": 0},
                 "fullTime": {"homeTeam": 1, "awayTeam": 1},
                 "extraTime": {"homeTeam": 2, "awayTeam": 1},
                 "penalties": {"homeTeam": 5, "awayTeam": 4}}
        event, = providers.football_data_events(json.dumps(payload(score)))
        self.assertNotIn("score", event)  # Knockout scores still do not enter the approved score lane.
        rendered = UI._football_match_detail(event)
        for label in ("Half-time 1–0", "Full-time 1–1", "Extra time 2–1", "Penalties 5–4", "Penalty shootout"):
            self.assertIn(label, rendered)
        self.assertNotIn("football_detail", feed.EVENT_FIELDS)

    def test_only_bounded_integer_score_pairs_are_retained(self):
        score = {"duration": "UNKNOWN", "halfTime": {"homeTeam": True, "awayTeam": 0},
                 "fullTime": {"homeTeam": 100, "awayTeam": 1},
                 "extraTime": {"homeTeam": 0, "awayTeam": 0},
                 "penalties": {"homeTeam": None, "awayTeam": None}}
        event, = providers.football_data_events(json.dumps(payload(score)))
        self.assertEqual(event["football_detail"]["score_periods"], {"extra_time": [0, 0]})
        self.assertNotIn("duration", event["football_detail"])
        rendered = UI._football_match_detail(event)
        self.assertIn("Extra time 0–0", rendered)
        self.assertNotIn("Half-time", rendered)
        self.assertNotIn("Full-time", rendered)


if __name__ == "__main__":
    unittest.main()
