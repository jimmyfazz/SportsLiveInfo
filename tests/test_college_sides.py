"""US college matches: one source names the school, another adds the nickname; it is still one match."""
import unittest

from sportsliveinfo import linking


def event(source, sides, start="2026-12-23T02:00:00+00:00", competition="NCAA", sport="basketball"):
    return {"id": source + ":" + sides[0], "source_id": source, "sources": [source], "sport": sport,
            "competition": competition, "competition_id": sport + ".other", "title": " v ".join(sides),
            "participants": list(sides), "start_utc": start, "status_normalized": "scheduled"}


class CollegeSideTests(unittest.TestCase):
    def merged(self, first, second, **second_kwargs):
        return len(linking.merge_events([event("api_sports_basketball", first),
                                         event("highlightly", second, **second_kwargs)]))

    def test_nickname_does_not_make_a_second_match(self):
        for first, second in ((("Boise State", "New Mexico"), ("Boise State Broncos", "New Mexico Lobos")),
                              (("Miami (Ohio)", "Wright State"), ("Miami Red Hawks", "Wright State Raiders")),
                              (("East Tennessee St", "Furman"), ("East Tennessee State Buccaneers", "Furman Paladins")),
                              (("SMU Mustangs", "Oklahoma"), ("Southern Methodist Mustangs", "Oklahoma Sooners")),
                              (("Stanford", "St. Thomas (Minn.)"), ("Stanford Cardinal", "St. Thomas Tommies"))):
            self.assertEqual(self.merged(first, second), 1, first)

    def test_womens_sides_are_recognised_in_both_spellings_and_stay_apart_from_the_mens(self):
        women = ("Dayton Flyers Women", "Coppin State Eagles Women")
        rows = [event("api_sports_basketball", ("Dayton W", "Coppin State W"), competition="NCAA Women"),
                event("highlightly", women, competition="NCAA Women")]
        self.assertEqual(len(linking.merge_events(rows)), 1)
        self.assertEqual(self.merged(("Dayton", "Coppin State"), women, competition="NCAA Women"), 2)

    def test_a_different_school_with_a_longer_name_stays_apart(self):
        for school, other in (("Texas", "Texas Southern Tigers"), ("North Carolina", "North Carolina Central Eagles"),
                              ("Indiana", "Indiana State Sycamores"), ("Tennessee", "Tennessee Martin Skyhawks"),
                              ("Bowling Green", "Green Bay Phoenix")):
            self.assertNotEqual(linking.college_key(school), linking.college_key(other), school)
        self.assertEqual(linking.college_key("Bowling Green Falcons"), linking.college_key("Bowling Green"))

    def test_professional_sides_keep_their_names(self):
        first = event("api_sports_basketball", ("Boston Celtics", "Chicago Bulls"), competition="NBA")
        self.assertEqual(linking._event_teams(first)[1], linking.team_key("Chicago Bulls"))


if __name__ == "__main__":
    unittest.main()
