"""Tennis live-board detail is useful locally and remains outside the feed schema."""
import json
import unittest

from sportsliveinfo import feed, linking, providers, taxonomy
from sportsliveinfo.server import UI


def live_row(**overrides):
    row = {"matchKey": "11-22-33-4", "tourType": "atp", "status": "InPlay",
           "startTimestamp": 1796238000, "league": "Sample Open", "participant1": "Player One",
           "participant2": "Player Two", "score": "6-4,3-2", "points": "30-15", "indicator": "1,0",
           "tournament": {"name": "Sample Open", "surface": "Hard", "level": "ATP 500", "country": "Exampleland"}}
    row.update(overrides)
    return row


class TennisLocalDetailTests(unittest.TestCase):
    def parse(self, row):
        return providers.tennis_api_events(json.dumps({"success": True, "results": [row]}), live=True)[0]

    def test_embedded_score_server_surface_and_tournament_are_retained(self):
        event = self.parse(live_row())
        self.assertEqual(event["tennis_detail"], {"set_score": "6-4,3-2", "game_points": "30-15", "server": 1,
                                                  "surface": "Hard", "level": "ATP 500",
                                                  "tournament_country": "Exampleland"})
        self.assertEqual(UI._tennis_match_detail(event),
                         "Tennis · Sets 6–4, 3–2 · Current game 30–15 · Serving: Player One · "
                         "Surface Hard · Tournament level ATP 500 · Tournament country Exampleland")

    def test_invalid_score_points_and_server_are_omitted_but_safe_tournament_meta_survives(self):
        event = self.parse(live_row(score="home 6-4", points="love-15", indicator="1,1"))
        self.assertEqual(event["tennis_detail"], {"surface": "Hard", "level": "ATP 500",
                                                  "tournament_country": "Exampleland"})
        self.assertNotIn("Sets ", UI._tennis_match_detail(event))
        self.assertNotIn("Current game", UI._tennis_match_detail(event))
        self.assertNotIn("Serving:", UI._tennis_match_detail(event))

    def test_merge_keeps_exact_tennis_api_detail_for_local_rendering(self):
        tennis = taxonomy.classify(self.parse(live_row()))
        other = taxonomy.classify({"id": "other:1", "source_id": "thesportsdb", "sport": "tennis",
                                   "participants": ["Player One", "Player Two"], "title": "Player One v Player Two",
                                   "start_utc": tennis["start_utc"], "competition": "Sample Open"})
        merged = linking.merge_events([tennis, other])
        self.assertEqual(len(merged), 1)
        event = next(row for row in merged if row.get("tennis_detail"))
        self.assertEqual(event["tennis_detail"]["set_score"], "6-4,3-2")

    def test_tennis_detail_is_excluded_from_feed_event_fields(self):
        self.assertNotIn("tennis_detail", feed.EVENT_FIELDS)


if __name__ == "__main__":
    unittest.main()
