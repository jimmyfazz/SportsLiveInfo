"""API-Sports football score periods are local detail; aggregate score approval remains separate."""
import json
import unittest

from sportsliveinfo import feed, linking, providers
from sportsliveinfo.server import UI


def api_payload():
    return {"errors": [], "paging": {"current": 1, "total": 1}, "response": [{
        "fixture": {"id": 501, "date": "2026-12-02T19:00:00Z", "status": {"short": "PEN"}},
        "league": {"id": 39, "name": "Cup", "country": "England", "season": 2026},
        "teams": {"home": {"name": "Home FC"}, "away": {"name": "Away FC"}},
        "goals": {"home": 2, "away": 1},
        "score": {"halftime": "1-0", "fulltime": "1-1", "extratime": "2-1", "penalty": "5-4"}}]}


def football_data_payload():
    return {"matches": [{"id": 502, "utcDate": "2026-12-02T19:00:00Z", "status": "FINISHED",
        "homeTeam": {"name": "Home FC"}, "awayTeam": {"name": "Away FC"},
        "competition": {"name": "Cup", "code": "CUP"},
        "minute": 90, "injuryTime": 7, "attendance": 16871,
        "referees": [{"name": "Referee One", "type": "REFEREE"}],
        "score": {"duration": "PENALTY_SHOOTOUT", "halfTime": {"homeTeam": 1, "awayTeam": 0},
                  "fullTime": {"homeTeam": 1, "awayTeam": 1}, "extraTime": {"homeTeam": 2, "awayTeam": 1},
                  "penalties": {"homeTeam": 5, "awayTeam": 4}}}]}


class ApiSportsFootballPeriodDetailTests(unittest.TestCase):
    def test_api_sports_periods_render_and_fuse_with_football_data(self):
        api_event, = providers.api_sports_events(json.dumps(api_payload()).encode())
        self.assertEqual(api_event["football_detail"]["score_periods"]["half_time"], [1, 0])
        fd_event, = providers.football_data_events(json.dumps(football_data_payload()))
        merged, = linking.merge_events([api_event, fd_event])
        self.assertEqual(merged["football_score_sources"], ["api_sports", "football_data"])
        self.assertEqual(merged["football_other_detail_sources"], ["football_data"])
        self.assertEqual(merged["football_detail"]["attendance"], 16871)
        rendered = UI._football_match_detail(merged)
        for label in ("Half-time 1–0", "Full-time 1–1", "Extra time 2–1", "Penalties 5–4"):
            self.assertIn(label, rendered)
        self.assertIn("Attendance 16,871", rendered)
        self.assertIn("Referee: Referee One", rendered)
        self.assertNotIn("football_detail", feed.EVENT_FIELDS)

    def test_invalid_and_missing_score_period_pairs_are_ignored(self):
        payload = api_payload()
        payload["response"][0]["score"] = {"halftime": "100-0", "fulltime": "100-1",
            "extratime": None, "penalty": {"home": True, "away": 0}}
        event, = providers.api_sports_events(json.dumps(payload).encode())
        self.assertNotIn("football_detail", event)


if __name__ == "__main__":
    unittest.main()
