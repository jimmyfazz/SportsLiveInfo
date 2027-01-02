"""0.3.75: college basketball badges, and a listing under a club's other name. Colleges and references here are invented."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sportsliveinfo import linking, rounds, storage, teams

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def game(home, away, refs=None, competition="NCAA", **more):
    event = {"sport": "basketball", "competition": competition, "participants": [home, away]}
    if refs:
        event["participant_crests"] = [{"src": "apisports", "ref": "basketball/teams/%d" % ref} if ref else None for ref in refs]
    return dict(event, **more)


class CollegeBadgeTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(teams, "crest_seed", lambda: {"college|quillham": "basketball/teams/90", "basketball|lakeham": "basketball/teams/91"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def badges(self, memory, *names, competition="NCAA"):
        event = game(*names, competition=competition)
        teams.recall_crests(memory, [event])
        return [ref and int(ref["ref"].rsplit("/", 1)[1]) for ref in event.get("participant_crests") or [None, None]]

    def test_a_college_is_found_with_or_without_its_nickname(self):
        memory = teams.remember_crests({}, [game("Lakeham State", "Hilton Golden Eagles", (1, 2))], NOW)
        self.assertEqual(self.badges(memory, "Lakeham State Tigers", "Hilton"), [1, 2])
        self.assertEqual(self.badges(memory, "Lakeham State", "Hilton Golden Eagles"), [1, 2])
        self.assertEqual(self.badges(memory, "Quillham Bears", "Nowhere"), [90, None])

    def test_another_college_or_a_professional_club_is_never_used(self):
        memory = teams.remember_crests({}, [game("Hilton", "Hilton State", (1, 2)),
                                            game("Eastport Hornets", "X", (3, None), "Pro League", competition_id="basketball.nba")], NOW)
        self.assertEqual(self.badges(memory, "Hilton Tech Tigers", "Hilton Upstate"), [None, None])
        self.assertEqual(self.badges(memory, "Lakeham", "Eastport"), [None, None])           # only professional sides have these
        self.assertEqual(self.badges(memory, "Hilton", "Hilton State", competition="Pro League"), [None, None])

    def test_colleges_that_share_a_name_need_their_nickname(self):
        memory = teams.remember_crests({}, [game("Miami", "Hilton Bears", (1, 2)), game("Hilton Lions", "Y", (3, None))], NOW)
        self.assertEqual(self.badges(memory, "Miami Redhawks", "Hilton"), [None, None])      # and two Hiltons disagree
        self.assertEqual(self.badges(memory, "Miami", "Y"), [1, None])

    def test_the_womens_side_uses_its_own_badge_then_the_colleges(self):
        memory = teams.remember_crests({}, [game("Lakeham W", "Hilton", (1, 2), "NCAA Women"), game("Lakeham", "Quillham", (5, 6))], NOW)
        self.assertEqual(self.badges(memory, "Lakeham Tigers Women", "Quillham Women", competition="NCAA Women"), [1, 6])


class OtherNameTests(unittest.TestCase):
    def found(self, *listed, sport="football"):
        event = {"sport": sport, "participants": ["Athletic Bilbao", "Eastport"]}
        key = linking._listing_key(sport, list(listed), " v ".join(listed))
        return linking._feed_event_for(key, NOW, [(event, NOW)]) is event

    def test_a_clubs_other_name_is_the_same_match(self):
        self.assertTrue(self.found("Athletic Club", "Eastport"))
        self.assertTrue(self.found("Eastport", "Athletic Club"))
        self.assertFalse(self.found("Athletic Club", "Lakeham"))
        self.assertFalse(self.found("Hilton", "Eastport"))
        self.assertFalse(self.found("Athletic Club", "Eastport", sport="rugby_union"))


class NationalCupTests(unittest.TestCase):
    def test_the_national_cups_reach_an_install_that_saved_its_list(self):
        for league in ("4483", "4506", "4485", "4484"):
            self.assertEqual(rounds.COMPETITIONS[league][1], "cup")
            self.assertIn(league, storage.REQUESTED_ROUNDS)


if __name__ == "__main__":
    unittest.main()
