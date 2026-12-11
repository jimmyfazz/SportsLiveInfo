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

    def test_venue_country_and_name_provenance_merge_only_matching_facts(self):
        rows = [
            {"id": "a:1", "source_id": "api_sports", "sport": "rugby_union", "participants": ["A", "B"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": "Stade Jean Bouin", "venue_city": "Paris",
             "venue_city_source_ids": ["api_sports"], "venue_country": "France",
             "venue_country_source_ids": ["api_sports"]},
            {"id": "b:1", "source_id": "highlightly", "sport": "rugby_union", "participants": ["A", "B"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": " stade   jean bouin ", "venue_city": "Paris",
             "venue_city_source_ids": ["highlightly"], "venue_country": "France",
             "venue_country_source_ids": ["highlightly"]},
        ]
        event, = linking.merge_events([taxonomy.classify(row) for row in rows])
        self.assertEqual(event["venue_source_ids"], ["api_sports", "highlightly"])
        self.assertEqual(event["venue_city_source_ids"], ["api_sports", "highlightly"])
        self.assertEqual(event["venue_country_source_ids"], ["api_sports", "highlightly"])

    def test_borrowed_venue_facts_keep_provenance_for_each_field(self):
        rows = [
            {"id": "a:1", "source_id": "football_data", "sport": "football", "participants": ["A", "B"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": "Example Park"},
            {"id": "b:1", "source_id": "api_sports", "sport": "football", "participants": ["A", "B"],
             "start_utc": "2026-12-02T19:00:00+00:00", "venue": "Example Park", "venue_city": "Example City",
             "venue_city_source_ids": ["api_sports"], "venue_country": "England",
             "venue_country_source_ids": ["api_sports"], "venue_capacity": 41000,
             "venue_capacity_source_ids": ["api_sports"]},
        ]
        event, = linking.merge_events([taxonomy.classify(row) for row in rows])
        self.assertEqual(event["venue_city_source_ids"], ["api_sports"])
        self.assertEqual(event["venue_country_source_ids"], ["api_sports"])
        self.assertEqual(event["venue_capacity_source_ids"], ["api_sports"])

    def test_f1_calendar_sources_keep_circuit_location_and_country(self):
        payload = {"MRData": {"RaceTable": {"Races": [{"season": "2026", "round": "1", "raceName": "Example GP",
            "date": "2026-03-01", "time": "12:00:00Z", "Circuit": {"circuitId": "example",
                "circuitName": "Example Circuit", "Location": {"locality": "Example City", "country": "Exampleland"}}}]}}}
        event, = providers.f1_events(json.dumps(payload).encode())
        self.assertEqual((event["venue"], event["venue_city"], event["venue_country"]),
                         ("Example Circuit", "Example City", "Exampleland"))
        self.assertEqual(event["venue_city_source_ids"], ["jolpica"])
        self.assertEqual(event["venue_country_source_ids"], ["jolpica"])


if __name__ == "__main__":
    unittest.main()
