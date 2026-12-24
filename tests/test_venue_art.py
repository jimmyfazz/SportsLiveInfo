"""The owner-created venue-art roster resolves by exact identity and is private-feed-only."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from sportsliveinfo import feed, taxonomy, venue_art
from sportsliveinfo.storage import Store


class VenueArtRosterTests(unittest.TestCase):
    def test_every_picture_belongs_to_one_ground_with_a_hash(self):
        catalog = venue_art.catalog_document()
        venues = catalog["venues"]
        self.assertEqual(len({row["venue_id"] for row in venues}), len(venues))
        self.assertEqual(catalog["source"]["venue_count"], len(venues))
        images = [image for row in venues for image in row["images"]]
        self.assertEqual((len(venues), len(images)), (407, 488))
        self.assertEqual(len({image["path"] for image in images}), len(images))
        self.assertTrue(all(len(image["sha256"]) == 64 for image in images))
        self.assertTrue(all(sport in taxonomy.SPORTS for image in images for sport in image.get("sports", [])))
        self.assertTrue(all(sport in taxonomy.SPORTS for row in venues for sport in row.get("sports", [])))

    def test_no_name_belongs_to_two_grounds_unless_it_is_a_shared_name(self):
        owners = {}
        for row in venue_art.catalog_document()["venues"]:
            for alias in row["aliases"]:
                owners.setdefault(venue_art.normalize_venue_name(alias), set()).add(row["venue_id"])
        self.assertEqual({name: ids for name, ids in owners.items() if len(ids) > 1}, {})
        ids = {row["venue_id"] for row in venue_art.catalog_document()["venues"]}
        self.assertTrue(all(rule[3] in ids for rules in venue_art.SHARED_NAMES.values() for rule in rules))

    def ground(self, *args, **kwargs):
        found = venue_art.resolve_venue_art(*args, **kwargs)
        return found and found["venue_id"][len("venue."):]

    def test_allianz_stadium_is_turin_twickenham_or_sydney(self):
        name = "Allianz Stadium"
        self.assertEqual(self.ground(name, "football", "Juventus FC"), "allianz-stadium")
        self.assertEqual(self.ground(name, "football", "Italy", "Italy"), "allianz-stadium")
        self.assertEqual(self.ground(name, "rugby_union", "England"), "twickenham-stadium")
        self.assertEqual(self.ground(name, "rugby_union", "Harlequins"), "twickenham-stadium")
        self.assertEqual(self.ground(name, "rugby_union", "NSW Waratahs"), "sydney-football-stadium-moore-park")
        self.assertEqual(self.ground(name, "rugby_league", "Sydney Roosters"), "sydney-football-stadium-moore-park")
        self.assertEqual(self.ground(name, "football", "Sydney FC", "Australia"), "sydney-football-stadium-moore-park")
        self.assertIsNone(self.ground(name, "football", "Italy"))
        self.assertIsNone(self.ground(name))
        # Never the Turin picture on a rugby match: the ground is known, and has no picture yet.
        self.assertEqual(venue_art.resolve_venue_art(name, "rugby_union", "England")["image_refs"], [])

    def test_st_james_park_is_newcastle_or_exeter(self):
        self.assertEqual(self.ground("St James' Park", "football", "Newcastle United FC"), "st-james-park")
        self.assertEqual(self.ground("St. James Park", "football", "Exeter City"), "st-james-park-exeter")
        self.assertEqual(self.ground("St James Park Exeter", "football", "Exeter City"), "st-james-park-exeter")

    def test_a_common_name_counts_only_for_its_sport(self):
        self.assertEqual(self.ground("Windsor Park", "football", "Northern Ireland"), "windsor-park")
        self.assertIsNone(self.ground("Windsor Park", "cricket", "West Indies"))

    def test_pictures_made_for_one_sport_are_offered_only_for_it(self):
        def variants(name, sport):
            return [ref["variant_id"] for ref in venue_art.resolve_venue_art(name, sport)["image_refs"]]
        self.assertEqual(variants("Eden Park", "cricket"), ["eden-park-cricket"])
        self.assertEqual(variants("Eden Park", "rugby_union"), ["eden-park"])
        self.assertEqual(variants("Principality Stadium", "rugby_union"),
                         ["principality-stadium", "principality-stadium-interior"])
        self.assertEqual(variants("Principality Stadium", "boxing"), ["principality-stadium-boxing"])
        self.assertEqual(variants("Ball Arena", "ice_hockey"), [])

    def test_sponsor_names_in_the_feed_reach_the_ground(self):
        for name, slug in (("The Coventry Building Society Arena", "coventry-building-society-arena"),
                           ("St Andrew's @ Knighthead Park", "st-andrews-birmingham"),
                           ("St. Mary's Stadium", "st-marys-stadium"), ("MATRADE Loftus Road", "loftus-road"),
                           ("SToK Cae Ras", "racecourse-ground"), ("Accu Stadium", "kirklees-stadium"),
                           ("Global Energy Stadium", "victoria-park-dingwall"), ("Ibrox Stadium", "ibrox")):
            self.assertEqual(self.ground(name, "football"), slug, name)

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
        venue = venue_art.resolve_venue_art("Twickenham Stadium")
        self.assertEqual(venue["venue_id"], "venue.twickenham-stadium")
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
        self.assertIn(b'"path":"images/stade-de-france-football.png"', private_day)
        self.assertNotIn(b'"venue_art"', public_day)
        catalog_path = next(asset["path"] for asset in private_manifest["assets"]
                            if asset["kind"] == "venue_art_catalog")
        self.assertIn(catalog_path, private_files)
        payload = json.loads(private_files[catalog_path])
        self.assertEqual(payload["schema"], "sli.venue-art-roster/1")
        self.assertEqual(len(payload["venues"]), 407)


if __name__ == "__main__":
    unittest.main()
