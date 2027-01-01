"""0.3.69: an entry known only from TV guides is listed once however each guide words it, and a brand's foreign channel is
confirmed in its own country. Programme texts are invented; national sides are only named as countries."""
import unittest
from datetime import datetime, timedelta, timezone

from sportsliveinfo import linking, providers

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
START = datetime(2027, 1, 2, 9, tzinfo=timezone.utc)
MAIN, TENNIS = ("SkySp.MainEvent.uk", "Sky Sports Main Event"), ("SkySp.Tennis.uk", "Sky Sports Tennis")


def guide(source, *rows):
    """rows: ((channel id, channel name), start, title, subtitle)"""
    body = "".join('<channel id="%s"><display-name>%s</display-name></channel>' % pair for pair in dict.fromkeys(r[0] for r in rows))
    body += "".join('<programme start="%s +0000" stop="%s +0000" channel="%s"><title>%s</title><sub-title>%s</sub-title></programme>'
                    % (start.strftime("%Y%m%d%H%M%S"), (start + timedelta(hours=3)).strftime("%Y%m%d%H%M%S"), pair[0], title, sub)
                    for pair, start, title, sub in rows)
    return {source: providers.decode_xmltv(('<?xml version="1.0"?><tv>%s</tv>' % body).encode(), source)}


def listings(guides):
    found = []
    linking.broadcast_candidates([], guides, NOW, gaps={}, guide_events=found)
    return found


def entry(identity="guide:1", channels=("gb.sky.sports.tennis",), source="a", feed=None, hours=3):
    return {"_feed_event_id": feed, "id": identity, "title": "Lake Cup", "epg_sources": [source], "corroboration": 1,
            "start_utc": START.isoformat(), "end_utc": (START + timedelta(hours=hours)).isoformat(),
            "broadcast_candidates": [{"canonical_channel_id": c, "epg_sources": [source], "epg_live_flag": source == "b",
                                      "programme_start_utc": START.isoformat(),
                                      "programme_end_utc": (START + timedelta(hours=hours)).isoformat()} for c in channels]}


class OneEntryTests(unittest.TestCase):
    def test_entries_with_one_id_become_one_with_every_channel(self):
        out = linking._one_per_id([entry(), entry(channels=("gb.sky.sports.tennis", "gb.sky.sports.main_event"), source="b", hours=4)])
        self.assertEqual(len(out), 1)
        by_id = {c["canonical_channel_id"]: c for c in out[0]["broadcast_candidates"]}
        self.assertEqual(set(by_id), {"gb.sky.sports.tennis", "gb.sky.sports.main_event"})
        self.assertEqual(by_id["gb.sky.sports.tennis"]["epg_sources"], ["a", "b"])
        self.assertTrue(by_id["gb.sky.sports.tennis"]["epg_live_flag"])
        self.assertEqual((out[0]["epg_sources"], out[0]["corroboration"]), (["a", "b"], 2))
        self.assertEqual(out[0]["end_utc"], (START + timedelta(hours=4)).isoformat())

    def test_other_ids_and_feed_fixtures_are_left_alone(self):
        rows = [entry(), entry("guide:2"), entry(feed="fixture:9"), entry(feed="fixture:9")]
        self.assertEqual(len(linking._one_per_id(rows)), 4)

    def test_usa_and_united_states_are_one_team(self):
        found = listings({**guide("epgshare_uk", (MAIN, START, "Live: Lake Cup Tennis", "USA v Kazakhstan")),
                          **guide("farleyflex", (TENNIS, START, "Live: Lake Cup Tennis", "United States v Kazakhstan"))})
        self.assertEqual(len(found), 1, [e["title"] for e in found])
        self.assertEqual(len(found[0]["broadcast_candidates"]), 2)

    def test_the_owners_channels_say_when_it_begins(self):
        abroad = ("SkySport6.nz", "Sky Sport 6 NZ")
        early = START - timedelta(hours=2)
        found = listings({**guide("mjh_skygo_nz", (abroad, early, "Tennis: Lake Cup", "LIVE Lake Cup: Day 3 GER v SUI")),
                          **guide("epgshare_uk", (TENNIS, START, "Live: Lake Cup Tennis", "Germany v Switzerland"))})
        home = [e for e in found if any(c["canonical_channel_id"] == "gb.sky.sports.tennis" for c in e["broadcast_candidates"])]
        self.assertEqual([(e["title"], e["start_utc"]) for e in home], [("Germany v Switzerland", START.isoformat(timespec="seconds"))])


class TitleTests(unittest.TestCase):
    def read(self, title, subtitle="", sport="tennis"):
        return linking._guide_listing(title, subtitle, sport)

    def test_the_session_the_year_and_a_genre_list_leave_the_title(self):
        self.assertEqual(self.read("Lake Cup Tennis \u00b7 D6 Day Session Quarter Finals 2027 - 2", "Tennis,Sports")[0],
                         "Lake Cup Tennis \u00b7 Quarter Finals")
        self.assertEqual(self.read("Lake Cup Tennis \u00b7 D3 Night Session 2027")[0], "Lake Cup Tennis")

    def test_a_real_subtitle_stays(self):
        self.assertEqual(self.read("Lake Darts", "Day 3, Session 2", "darts")[0], "Lake Darts: Day 3, Session 2")
        self.assertEqual(self.read("Lake Cup \u00b7 The Final 2027")[0], "Lake Cup \u00b7 The Final 2027")

    def test_nation_codes_are_read_only_when_both_sides_are_codes(self):
        self.assertEqual(self.read("LIVE Lake Cup: Night 2 USA v KAZ")[2], ["United States", "Kazakhstan"])
        for home, away in (("Can", "Ita"), ("ABC", "DEF"), ("GER", "Hilton")):
            self.assertEqual(self.read("%s v %s" % (home, away))[2], [home, away])
        self.assertEqual(self.read("POL v GER", sport="football")[2], ["POL", "GER"])


class CountryTests(unittest.TestCase):
    def test_a_brands_foreign_channel_is_in_its_own_country(self):
        for channel, country in (("DAZN1.uk@Germany", "de"), ("DAZN3.uk@Portugal", "pt"), ("DAZN1.uk", "gb"),
                                 ("beINSports3.qa@Australia", "au"), ("BBCOne.uk@London", "gb"), ("ESPN.us@West", "")):
            self.assertEqual(linking._broadcast_country(channel), country, channel)


if __name__ == "__main__":
    unittest.main()
