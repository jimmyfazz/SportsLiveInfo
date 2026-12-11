"""The owner-created venue-art roster resolves by exact identity and is private-feed-only."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from sportsliveinfo import feed, taxonomy, venue_art
from sportsliveinfo.storage import Store


class VenueArtRosterTests(unittest.TestCase):
    def test_roster_has_200_stable_ids_and_200_hashed_image_references(self):
        catalog = venue_art.catalog_document()
        self.assertEqual(len(catalog["venues"]), 200)
        self.assertEqual(len({row["venue_id"] for row in catalog["venues"]}), 200)
        images = [image for row in catalog["venues"] for image in row["images"]]
        self.assertEqual(len(images), 200)
        self.assertTrue(all(len(image["sha256"]) == 64 for image in images))

    def test_exact_names_resolve_stade_de_france_and_san_siro_alternates(self):
        stade = venue_art.resolve_venue_art("Stade de France")
        self.assertEqual(stade["venue_id"], "venue.stade-de-france")
        self.assertEqual(stade["image_refs"][0]["path"], "images/stade-de-france.png")
        san_siro = venue_art.resolve_venue_art("Stadio Giuseppe Meazza")
        self.assertEqual(san_siro["venue_id"], "venue.san-siro-stadio-giuseppe-meazza")
        san_paths = [image["path"] for image in san_siro["image_refs"]]
        self.assertEqual(san_paths[0], "images/san-siro-stadio-giuseppe-meazza.png")
        self.assertIn("review-variants/san-siro-webuild-interior.png", san_paths)
        self.assertEqual(san_siro["rotation"], "reader_cycles_ordered_refs")

    def test_identified_venue_without_art_has_empty_refs_for_gradient_fallback(self):
        venue = venue_art.resolve_venue_art("UFC Apex")
        self.assertEqual(venue["venue_id"], "venue.ufc-apex")
        self.assertFalse(venue["art_available"])
        self.assertEqual(venue["image_refs"], [])

    def test_unknown_or_event_label_does_not_fuzzy_match_a_venue(self):
        self.assertIsNone(venue_art.resolve_venue_art("SFmatch"))
        self.assertIsNone(venue_art.resolve_venue_art("a match in Paris"))

    def test_private_feed_includes_catalog_and_event_reference_but_public_does_not(self):
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        event = taxonomy.classify({"id": "example:1", "source_id": "highlightly", "sources": ["highlightly"],
            "sport": "football", "competition": "International friendly", "title": "France v England",
            "participants": ["France", "England"], "start_utc": now.isoformat(),
            "status_normalized": "scheduled", "venue": "Stade de France"})
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "sli.sqlite3")
            store.save_snapshot("sports", {"events": [event], "generated_at": now.isoformat()})
            private_manifest, private_files = feed.build_feed(store, now=now, private=True)
            public_manifest, public_files = feed.build_feed(store, now=now, private=False)
        private_day = b"".join(value for path, value in private_files.items() if "/events/" in path)
        public_day = b"".join(value for path, value in public_files.items() if "/events/" in path)
        self.assertIn("venue_art_catalog_private", private_manifest["capabilities"])
        self.assertIn("venue_art_private", private_manifest["capabilities"])
        self.assertIn("venue_art_catalog", [asset["kind"] for asset in private_manifest["assets"]])
        self.assertNotIn("venue_art_catalog_private", public_manifest["capabilities"])
        self.assertNotIn("venue_art_catalog", [asset["kind"] for asset in public_manifest["assets"]])
        self.assertIn(b'"venue_id":"venue.stade-de-france"', private_day)
        self.assertIn(b'"path":"images/stade-de-france.png"', private_day)
        self.assertNotIn(b'"venue_art"', public_day)
        catalog_path = next(asset["path"] for asset in private_manifest["assets"]
                            if asset["kind"] == "venue_art_catalog")
        self.assertIn(catalog_path, private_files)
        payload = json.loads(private_files[catalog_path])
        self.assertEqual(payload["schema"], "sli.venue-art-roster/1")
        self.assertEqual(len(payload["venues"]), 200)


if __name__ == "__main__":
    unittest.main()
