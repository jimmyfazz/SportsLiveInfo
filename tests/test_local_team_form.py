"""The local football event detail can reuse form already supplied with a fresh table."""

import unittest

from sportsliveinfo.server import UI


class LocalTeamFormTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "sport": "football",
            "competition_id": "football.premier_league",
            "participants": ["Tottenham Hotspur", "Arsenal"],
        }
        self.table = {
            "competition_id": "football.premier_league",
            "season": "2026-27",
            "table_complete": True,
            "observed_at": "2026-12-02T12:00:00Z",
            "groups": [{"rows": [
                {"participant": "Tottenham Hotspur", "position": 8, "points": 18, "form": "WWLDWW"},
                {"participant": "Arsenal", "position": 1, "points": 29, "form": "WWDDD"},
            ]}],
        }

    def test_shows_recent_form_from_the_fresh_competition_table(self):
        rendered = UI._local_standings_summary(self.event, [self.table])
        self.assertIn("Tottenham Hotspur 8th (18 pts)", rendered)
        self.assertIn("Arsenal 1st (29 pts)", rendered)
        self.assertIn("Recent form (oldest to newest): Tottenham Hotspur W L D W W", rendered)
        self.assertIn("Arsenal W W D D D", rendered)

    def test_omits_form_when_it_is_missing_or_malformed(self):
        self.table["groups"][0]["rows"][0]["form"] = "W;D<script>"
        del self.table["groups"][0]["rows"][1]["form"]
        rendered = UI._local_standings_summary(self.event, [self.table])
        self.assertNotIn("Recent form", rendered)

    def test_does_not_join_a_different_competition(self):
        self.table["competition_id"] = "football.la_liga"
        self.assertEqual(UI._local_standings_summary(self.event, [self.table]), "")


if __name__ == "__main__":
    unittest.main()
