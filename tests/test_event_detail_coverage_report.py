"""Local detail coverage keeps source attribution and missing-field rates explicit."""
import unittest
from types import SimpleNamespace

from sportsliveinfo.server import UI


class EventDetailCoverageReportTests(unittest.TestCase):
    def test_coverage_is_by_sport_and_contributing_source_with_freshness(self):
        events = [
            {"sport": "football", "source_id": "api_sports", "sources": ["api_sports", "football_data"],
             "football_detail": {"score_periods": {"half_time": [1, 0]}, "timeline": [{"kind": "goal"}]},
             "football_score_sources": ["api_sports"], "football_other_detail_sources": ["football_data"],
             "venue_city": "London", "venue_city_source_ids": ["api_sports"],
             "venue_capacity": 60000, "venue_capacity_source_ids": ["api_sports"]},
            {"sport": "football", "source_id": "football_data", "sources": ["football_data"]},
            {"sport": "tennis", "source_id": "tennis_api", "sources": ["tennis_api"],
             "tennis_detail": {"set_score": "6-4,3-6,6-2", "surface": "Clay"}},
        ]
        source_rows = [
            {"id": "api_sports", "last_success": "2026-12-02T10:00:00+00:00"},
            {"id": "football_data", "last_success": "2026-12-02T11:00:00+00:00"},
            {"id": "tennis_api", "last_success": "2026-12-02T11:30:00+00:00"},
        ]
        fake_ui = SimpleNamespace(store=SimpleNamespace(config=lambda: {}))
        html = UI._local_detail_coverage(fake_ui, events, source_rows)
        self.assertIn("Coverage by sport and source", html)
        self.assertIn("Score detail", html)
        self.assertIn("Other match detail", html)
        self.assertIn("Last collected", html)
        self.assertIn("1/1 (100%; 0 missing)", html)
        self.assertIn("0/2 (0%; 2 missing)", html)
        self.assertIn("does not prove the provider lacks it", html)


if __name__ == "__main__":
    unittest.main()
