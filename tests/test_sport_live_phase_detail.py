"""Sport-specific live phases are readable in the local UI and stay out of the feed."""
import unittest
from types import SimpleNamespace

from sportsliveinfo import feed
from sportsliveinfo.server import UI


class SportLivePhaseDetailTests(unittest.TestCase):
    def test_known_phases_render_as_plain_language(self):
        cases = (
            ("football", "1H", "First half"),
            ("football", "HT", "Half-time"),
            ("rugby", "2H", "Second half"),
            ("handball", "ET", "Extra time"),
            ("ice_hockey", "P1", "First period"),
            ("ice_hockey", "P3", "Third period"),
            ("ice_hockey", "OT", "Overtime"),
            ("basketball", "Q2", "Second quarter"),
            ("american_football", "Q4", "Fourth quarter"),
            ("aussie_rules", "QT", "Quarter break"),
            ("volleyball", "S5", "Set 5"),
            ("baseball", "IN9", "Inning 9"),
            ("mma", "EOR", "End of round"),
        )
        for sport, status, expected in cases:
            with self.subTest(sport=sport, status=status):
                self.assertEqual(UI._live_phase_detail({
                    "sport": sport, "status": status, "status_normalized": "live", "live_state": "live",
                }), "Live phase · " + expected)

    def test_unknown_stale_or_out_of_range_codes_are_not_presented_as_live_phase(self):
        cases = (
            {"sport": "ice_hockey", "status": "P1", "status_normalized": "unknown"},
            {"sport": "ice_hockey", "status": "FUTURE", "status_normalized": "live"},
            {"sport": "ice_hockey", "status": "P1", "status_normalized": "live", "live_state": "unknown"},
            {"sport": "baseball", "status": "IN21", "status_normalized": "live"},
            {"sport": "volleyball", "status": "S6", "status_normalized": "live"},
            {"sport": "rugby", "status": "P1", "status_normalized": "live"},
        )
        for event in cases:
            with self.subTest(event=event):
                self.assertEqual(UI._live_phase_detail(event), "")

    def test_phase_labels_are_local_only(self):
        self.assertNotIn("live_phase", feed.EVENT_FIELDS)
        self.assertNotIn("status_label", feed.EVENT_FIELDS)

    def test_local_event_detail_includes_the_phase_label(self):
        ui = object.__new__(UI)
        ui.server = SimpleNamespace(store=SimpleNamespace(config=lambda: {"score_approvals": []}))
        rendered = ui._local_event_detail({
            "sport": "ice_hockey", "status": "P2", "status_normalized": "live", "live_state": "live",
            "participants": ["Home", "Away"],
        })
        self.assertIn("Live phase · Second period", rendered)


if __name__ == "__main__":
    unittest.main()
