"""One listing per match when a source writes short club names, and competitions added to a saved list. Invented clubs."""
import tempfile
import unittest
from pathlib import Path

from sportsliveinfo import linking, rounds, storage


def game(source, home, away, competition="Lake League", start="2026-12-30T17:30:00+00:00", sport="basketball", **more):
    return dict({"id": "%s:%s-%s" % (source, home, away), "source_id": source, "sport": sport, "competition": competition,
                 "competition_id": sport + ".other", "title": "%s v %s" % (home, away), "participants": [home, away],
                 "start_utc": start, "start_precision": "scheduled", "status_normalized": "scheduled"}, **more)


class OneListingTests(unittest.TestCase):
    def count(self, *events):
        return len(linking.merge_events(list(events)))

    def pair(self, first, second, **more):
        return self.count(game("api_sports_basketball", *first), game("highlightly", *second, **more))

    def test_short_and_full_names_are_one_match(self):
        for first, second in ((("Lakeham", "Hilton"), ("Lakeham Grouse", "Hilton Bay Pilots")), (("Lakeham", "Hilton-Moor"), ("Lakeham Grouse", "Hilton")),
                              (("Lakeham", "Hilton"), ("Lakeham", "Hilton 99 Miners")), (("Lakeham", "Basket Hilton"), ("Pallacanestro Lakeham 2.015", "Basket Hilton"))):
            self.assertEqual(self.pair(first, second), 1, (first, second))
        self.assertEqual(self.pair(("Lakeham", "Hilton"), ("Lakeham Grouse", "Hilton Pilots"), competition="Lake League Basketball"), 1)
        self.assertEqual(self.count(game("highlightly", "Lakeham", "Hilton 92", sport="rugby_union"),
                                    game("thesportsdb", "Lakeham OU", "Hilton Metro 92", sport="rugby_union")), 1)

    def test_anything_less_certain_stays_two(self):
        first = ("Lakeham", "Hilton")
        for second, more in ((("Lakeham Grouse W", "Hilton Pilots W"), {}), (("Lakeham Grouse U18", "Hilton Pilots U18"), {}),
                             (("Lakeham Grouse II", "Hilton Pilots"), {}), (("Hilton Pilots", "Lakeham Grouse"), {}),
                             (("Lakeham State", "Hilton Pilots"), {}), (("Lakeham North", "Hilton Pilots"), {}), (("Lakeham Grouse", "Eastport Pilots"), {}),
                             (("Lakeham Grouse", "Hilton Pilots"), {"competition": "Hill League"}),
                             (("Lakeham Grouse", "Hilton Pilots"), {"competition": "Women Lakes"}),
                             (("Lakeham Grouse", "Hilton Pilots"), {"start": "2026-12-30T18:30:00+00:00"}),
                             (("Lakeham Grouse", "Hilton Pilots"), {"competition_id": "basketball.euroleague"})):
            self.assertEqual(self.pair(first, second, **more), 2, (second, more))

    def test_college_and_football_are_left_to_their_own_rules(self):
        self.assertEqual(self.count(game("api_sports_basketball", "Lakeham", "Hilton", "NCAA"),
                                    game("highlightly", "Lakeham Grouse", "Hilton Bay Sailors", "NCAA")), 2)
        self.assertEqual(self.count(game("api_sports", "Lakeham", "Hilton", sport="football"),
                                    game("highlightly", "Lakeham Grouse", "Hilton Sailors", sport="football")), 2)

    def test_two_that_fit_are_left_alone(self):
        self.assertEqual(self.count(game("api_sports_basketball", "Lakeham", "Hilton"), game("highlightly", "Lakeham Grouse", "Hilton Pilots"),
                                    game("highlightly", "Lakeham Miners", "Hilton Sailors")), 3)

    def test_one_source_never_joins_its_own_games(self):
        self.assertEqual(self.count(game("highlightly", "Lakeham", "Hilton"), game("highlightly", "Lakeham Grouse", "Hilton Pilots")), 2)


class SavedListTests(unittest.TestCase):
    def test_new_competitions_reach_an_install_that_saved_its_list(self):
        old = [league for league in rounds.COMPETITIONS if league not in storage.REQUESTED_ROUNDS]
        for saved, expected in ((old, set(rounds.COMPETITIONS)), (["4328"], {"4328", *storage.REQUESTED_ROUNDS}), ([], set())):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "data.sqlite3"
                store = storage.Store(path)
                store.configure({"options": {"thesportsdb_rounds": saved}})
                store._put("requested_rounds", [])                      # as 0.3.64 left it
                chosen = lambda: storage.Store(path).config()["options"]["thesportsdb_rounds"]
                self.assertEqual(set(chosen()), expected)
                self.assertEqual(len(chosen()), len(expected))
                storage.Store(path).configure({"options": {"thesportsdb_rounds": ["4328"]}})
                self.assertEqual(chosen(), ["4328"])                    # the owner's later choice stays
                self.assertEqual(rounds.selected(storage.Store(path).config()["options"]), ["4328"])


if __name__ == "__main__":
    unittest.main()
