"""Venue city/capacity facts retain source attribution without entering the feed contract."""
import json
import unittest
from types import SimpleNamespace

from sportsliveinfo import feed, linking, providers, taxonomy
from sportsliveinfo.server import UI


class VenueFactProvenanceTests(unittest.TestCase):
    def test_api_sports_facts_name_the_exact_source(self):
        payload = {"paging": {"current": 1, "total": 1}, "response": [{
            "fixture": {"id": 7, "date": "2026-12-02T19:00:00Z", "status": {"short": "NS"},
                        "venue": {"id": 42, "name": "Example Ground", "city": "Example City", "capacity": 52000}},
            "league": {"id": 39, "name": "Premier League", "country": "England"},
            "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
        }]}
        event, = providers.api_sports_events(json.dumps(payload).encode())
        self.assertEqual(event["venue_city_source_ids"], ["api_sports"])
        self.assertEqual(event["venue_capacity_source_ids"], ["api_sports"])

    def test_agreed_facts_keep_all_sources_and_render_them_locally(self):
        rows = [
            {"id": "fd:1", "source_id": "football_data", "sport": "football", "participants": ["Arsenal", "Chelsea"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": "Example Ground", "venue_city": "Example City",
             "venue_city_source_ids": ["football_data"], "venue_capacity": 52000,
             "venue_capacity_source_ids": ["football_data"]},
            {"id": "as:1", "source_id": "api_sports", "sport": "football", "participants": ["Arsenal", "Chelsea"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": "Example Ground", "venue_city": "Example City",
             "venue_city_source_ids": ["api_sports"], "venue_capacity": 52000,
             "venue_capacity_source_ids": ["api_sports"]},
        ]
        event, = linking.merge_events([taxonomy.classify(row) for row in rows])
        self.assertEqual(event["venue_city_source_ids"], ["api_sports", "football_data"])
        self.assertEqual(event["venue_capacity_source_ids"], ["api_sports", "football_data"])
        ui = object.__new__(UI)
        ui.server = SimpleNamespace(store=SimpleNamespace(config=lambda: {"score_approvals": []}))
        rendered = ui._local_event_detail(event)
        self.assertIn("Location source: API-Sports, football-data.org", rendered)
        self.assertIn("Venue capacity 52,000 · source: API-Sports, football-data.org", rendered)

    def test_provenance_remains_outside_public_feed_allowlist(self):
        self.assertNotIn("venue_city_source_ids", feed.EVENT_FIELDS)
        self.assertNotIn("venue_capacity_source_ids", feed.EVENT_FIELDS)


if __name__ == "__main__":
    unittest.main()
