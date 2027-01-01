"""0.3.68: recordings are not live matches, a tennis tie is titled by its teams, a round or session is not a team, and an
overseas channel's blocks of racing are not events. Programme texts and teams are invented."""
import unittest
from datetime import datetime, timedelta, timezone

from sportsliveinfo import linking, providers, teams

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
START = datetime(2027, 1, 2, 9, tzinfo=timezone.utc)


def guide(*rows, source="epgshare_uk"):
    """rows: (channel id, channel name, start, title, subtitle)"""
    names = dict((cid, name) for cid, name, *_ in rows)
    body = "".join('<channel id="%s"><display-name>%s</display-name></channel>' % pair for pair in names.items())
    body += "".join('<programme start="%s +0000" stop="%s +0000" channel="%s"><title>%s</title><sub-title>%s</sub-title></programme>'
                    % (start.strftime("%Y%m%d%H%M%S"), (start + timedelta(hours=3)).strftime("%Y%m%d%H%M%S"), cid, title, sub)
                    for cid, _, start, title, sub in rows)
    return {source: providers.decode_xmltv(('<?xml version="1.0"?><tv>%s</tv>' % body).encode(), source)}


MAIN, TENNIS, PLUS = ("SkySp.MainEvent.uk", "Sky Sports Main Event"), ("SkySp.Tennis.uk", "Sky Sports Tennis"), ("SkySp.Plus.uk", "Sky Sports+")
RACING_AU = ("SkyRacing1.au", "Sky Racing 1")


def listings(guides, events=()):
    found = []
    result = linking.broadcast_candidates(list(events), guides, NOW, gaps={}, guide_events=found)
    return found, result


class TitleTests(unittest.TestCase):
    def read(self, title, subtitle="", sport="tennis"):
        return linking._guide_listing(title, subtitle, sport)

    def test_the_session_and_year_are_not_part_of_a_team(self):
        for text in ("D2 Night Session Lakeland v Hilland 2027", "Day 2 Evening Session Lakeland v Hilland", "Day Session Lakeland v Hilland",
                     "Lakeland v Hilland"):
            self.assertEqual(self.read("Lake Cup Tennis", text), ("Lakeland v Hilland", "Lake Cup Tennis", ["Lakeland", "Hilland"]), text)

    def test_names_that_only_look_like_a_session_are_kept(self):
        for home, away in (("Day City", "Night Town"), ("Session Road", "Hilton 05"), ("Dayton", "Roundhay")):
            self.assertEqual(self.read("%s v %s" % (home, away), sport="football")[2], [home, away])

    def test_a_round_or_session_is_not_a_team(self):
        for text in ("Viertelfinale - Session 1", "Halbfinale - Session 2", "Quarter-final v Session 1", "Runde 2 - Tag 3"):
            self.assertEqual(self.read("Lake Darts Championship 26/27: " + text, sport="darts")[2], [], text)

    def test_a_season_and_a_league_before_the_match_are_its_competition(self):
        self.assertEqual(self.read("S27 - Lake League - Hilton v Lakeham", sport="football"), ("Hilton v Lakeham", "S27, Lake League", ["Hilton", "Lakeham"]))

    def test_a_college_ranking_is_not_part_of_a_team(self):
        self.assertEqual(self.read("#24 Lakeham at #8 Hilton", sport="basketball")[2], ["Lakeham", "Hilton"])


class RecordingTests(unittest.TestCase):
    def test_a_recording_is_not_a_live_match(self):
        event = {"id": "x:1", "source_id": "x", "sport": "ice_hockey", "title": "Lakeham v Hilton", "participants": ["Lakeham", "Hilton"],
                 "start_utc": START.isoformat(), "start_precision": "scheduled", "competition": "NHL"}
        for note, expected in (("", 1), ("(Recorded)", 0), ("(Aufzeichnung)", 0)):
            _, result = listings(guide((*MAIN, START, "NHL %s: Lakeham v Hilton" % note, "")), [event])
            self.assertEqual(len(result.get("x:1", ("", []))[1]), expected, note)

    def test_readers_are_told_the_word(self):
        self.assertIn("recorded", teams.EXCLUDE)
        self.assertIn("acc stanley", teams._form_index()["accrington stanley"][1])


class OneTieTests(unittest.TestCase):
    def test_a_general_title_beside_the_tie_does_not_make_two(self):
        found, _ = listings(guide((*MAIN, START, "Live Lake Cup Tennis", ""), (*TENNIS, START, "Live Lake Cup Tennis", "D2 Day Session Lakeland v Hilland 2027"),
                                  (*MAIN, START + timedelta(minutes=10), "Live Lake Cup Tennis", "D2 Day Session Lakeland v Hilland 2027")))
        self.assertEqual([e["title"] for e in found], ["Lakeland v Hilland"])
        self.assertEqual(len(found[0]["broadcast_candidates"]), 2)

    def test_a_channel_with_only_the_general_title_is_not_given_to_a_tie(self):
        found, _ = listings(guide((*MAIN, START, "Live Lake Cup Tennis", ""), (*PLUS, START, "Live Lake Cup Tennis", ""),
                                  (*MAIN, START + timedelta(minutes=10), "Live Lake Cup Tennis", "Lakeland v Hilland")))
        tie = next(e for e in found if e["participants"])
        self.assertEqual([c["canonical_channel_id"] for c in tie["broadcast_candidates"]], ["gb.sky.sports.main_event"])
        self.assertEqual(len([e for e in found if not e["participants"]]), 1)


class RacingBlockTests(unittest.TestCase):
    def block(self, title, channel="Lake Racing 1", cid="LakeRacing1.au", participants=()):
        return linking.rolling_racing({"origin": "guide_listing", "sport": "horse_racing", "title": title, "participants": list(participants),
                                       "broadcast_candidates": [{"canonical_channel_id": cid, "channel_name": channel}]})

    def test_a_block_that_names_no_meeting_is_not_an_event(self):
        for title in ("Lake Racing 1 Early Morning", "Lake Racing 1 Race Day", "Race Day Sunday", "Horse Racing", "Racing Live - Monday"):
            self.assertTrue(self.block(title), title)

    def test_a_named_meeting_and_british_and_irish_channels_are_kept(self):
        self.assertFalse(self.block("Lakeham Cup Race Day"))
        self.assertFalse(self.block("Racing", "Racing TV", "gb.racing.tv"))

    def test_a_club_called_racing_plays_football(self):
        for text in ("la liga racing santander v athletic club", "racing santander v hilton"):
            self.assertEqual(linking._guide_sport(text, "Lake Sports 1"), "football")
        self.assertEqual(linking._guide_sport("live racing from lakeham", "Lake Sports 1"), "horse_racing")

    def test_two_clubs_with_only_everyday_words_must_be_the_same(self):
        self.assertTrue(linking._same_side(frozenset({"athletic"}), frozenset({"athletic"})))
        self.assertFalse(linking._same_side(frozenset({"athletic"}), frozenset({"united"})))


if __name__ == "__main__":
    unittest.main()
