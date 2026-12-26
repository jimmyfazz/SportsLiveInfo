"""Suppliers that word one ground differently: the match keeps its ground, and a real disagreement still gives none."""
import unittest
from unittest import mock

from sportsliveinfo import linking, venue_art

GROUNDS = venue_art.Catalog({"venues": [
    {"venue_id": "venue.mill-lane", "display_name": "Mill Lane Stadium", "aliases": ["Mill Lane Stadium", "The Mill Lane Stadium"], "images": []},
    {"venue_id": "venue.cup-park", "display_name": "Cup Park", "aliases": ["Cup Park"], "images": []},
]})


def record(source, venue=None, city=None, home="Testham Town", **extra):
    row = {"id": f"{source}:1", "source_id": source, "sport": "football", "competition_id": "football.premier_league",
           "competition": "Premier League", "participants": [home, "Sample Rovers"], "title": f"{home} v Sample Rovers",
           "start_utc": "2026-12-26T15:00:00+00:00", "start_precision": "scheduled", "status_normalized": "scheduled",
           "status_observed_at": "2026-12-26T04:00:00+00:00", "venue": venue or "", **extra}
    if city:
        row["venue_city"] = city
    return row


class GroundNames(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(venue_art, "built_in", return_value=GROUNDS)
        patch.start()
        self.addCleanup(patch.stop)

    def ground(self, *rows):
        events = linking.merge_events(list(rows))
        self.assertEqual(len(events), 1, events)
        return events[0].get("venue") or None

    def test_two_wordings_of_one_known_ground(self):
        self.assertIn(self.ground(record("football_data"), record("thesportsdb", "The Mill Lane Stadium"),
                                  record("api_sports", "Mill Lane Stadium", "Testham")),
                      ("The Mill Lane Stadium", "Mill Lane Stadium"))

    def test_an_unknown_wording_that_only_adds_the_town(self):
        self.assertEqual(self.ground(record("football_data", home="AFC Sample"), record("thesportsdb", "Mill Lane Stadium", home="AFC Sample"),
                                     record("api_sports", "Mill Lane, Testham", "Testham", home="AFC Sample")), "Mill Lane Stadium")

    def test_an_unknown_name_in_the_home_sides_own_town(self):
        self.assertEqual(self.ground(record("football_data"), record("thesportsdb", "Mill Lane Stadium"),
                                     record("api_sports", "Sponsor Bowl", "Testham, Testshire")), "Mill Lane Stadium")

    def test_a_different_known_ground_is_a_disagreement(self):
        self.assertIsNone(self.ground(record("football_data"), record("thesportsdb", "Mill Lane Stadium"),
                                      record("api_sports", "Cup Park", "Testham")))

    def test_an_unknown_ground_elsewhere_is_a_disagreement(self):
        for city in ("Farville", None):
            with self.subTest(city=city):
                self.assertIsNone(self.ground(record("football_data"), record("thesportsdb", "Mill Lane Stadium"),
                                              record("api_sports", "Neutral Bowl", city)))

    def test_two_unknown_names_are_not_guessed(self):
        self.assertIsNone(self.ground(record("football_data"), record("thesportsdb", "Old Bowl"), record("api_sports", "New Bowl", "Testham")))

    def test_no_source_names_a_ground(self):
        self.assertIsNone(self.ground(record("football_data"), record("api_sports", None, "Testham")))

    def test_the_published_names_of_the_boxing_day_grounds(self):
        mock.patch.stopall()
        real = venue_art.Catalog(__import__("json").loads(
            (venue_art.Path(venue_art.__file__).with_name("venue_art_roster.json")).read_text(encoding="utf-8")))
        with mock.patch.object(venue_art, "built_in", return_value=real):
            for home, first, second, city in (("Hull City", "The MKM Stadium", "MKM Stadium", "Hull"),
                                              ("Coventry City", "The Coventry Building Society Arena", "Coventry Building Society Arena", "Coventry"),
                                              ("Ipswich Town", "Portman Road", "Portman Road Stadium", "Ipswich")):
                with self.subTest(home=home):
                    got = self.ground(record("football_data", home=home), record("thesportsdb", first, home=home),
                                      record("api_sports", second, city, home=home))
                    self.assertIsNotNone(venue_art.resolve_venue_art(got, "football", home))


if __name__ == "__main__":
    unittest.main()
