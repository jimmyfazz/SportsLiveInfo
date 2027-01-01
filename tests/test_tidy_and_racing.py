"""0.3.66: British race meetings and their channels, a main list without general entries, overseas and Irish channels, spellings
of other countries' guides, and a self-check that does not call a postponed retry a repair. Programme texts are invented."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed, linking, providers, racing, selfcheck, storage, taxonomy

NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
DAY = datetime(2027, 1, 2, tzinfo=timezone.utc)


def meeting(course, session="Afternoon Jump", day=DAY):
    return {"id": "bha:%s" % course, "source_id": "bha_racing", "sport": "horse_racing", "event_type": "meeting",
            "title": "%s (%s)" % (course, session), "venue": course, "session": session, "participants": [],
            "start_utc": (day + timedelta(hours=12)).isoformat(), "start_precision": "date_only"}


def xmltv(*rows, channel="Racing.TV.HD.uk", name="Racing TV HD"):
    body = "".join('<programme start="%s +0000" stop="%s +0000" channel="%s"><title>%s</title><desc>%s</desc></programme>'
                   % (start.strftime("%Y%m%d%H%M%S"), (start + timedelta(hours=hours)).strftime("%Y%m%d%H%M%S"), channel, title, desc)
                   for start, hours, title, desc in rows)
    return ('<?xml version="1.0"?><tv><channel id="%s"><display-name>%s</display-name></channel>%s</tv>' % (channel, name, body)).encode()


def match(events, guides, listed=None):
    return linking.broadcast_candidates(events, guides, NOW, gaps={}, guide_events=listed if listed is not None else [])


class RacingTests(unittest.TestCase):
    def guide(self, *rows, source="epgshare_uk", **kw):
        return {source: providers.decode_xmltv(xmltv(*rows, **kw), source)}

    def test_only_the_course_names_are_read_from_a_description(self):
        guide = self.guide((DAY + timedelta(hours=11), 6, "Live Racing", "The team bring you secret words from Ayr and Sandown."))
        programme = guide["epgshare_uk"]["programmes"][0]
        self.assertEqual(programme["subtitle"], "Ayr, Sandown")
        self.assertTrue(programme["is_live"])
        self.assertNotIn("secret", repr(programme))

    def test_repeats_previews_and_other_racing_are_refused(self):
        for title, desc in (("Racing Replay", "Another chance to watch the live racing from Ayr."), ("Live Greyhound Racing", "From Ayr."),
                            ("Racing Preview", "Live look ahead to Ayr."), ("Motor Racing", "Live from Ayr."), ("Live Cooking", "At Ayr."),
                            ("Racing", "A documentary about Ayr.")):
            with self.subTest(title=title):
                self.assertEqual(racing.courses_named(title, "", desc), [])

    def test_a_meeting_gets_its_channel_and_an_afternoon_one_its_time(self):
        ayr, york, night = meeting("Ayr"), meeting("York"), meeting("Kempton Park", "Floodlit Flat")
        found = match([ayr, york, night], self.guide((DAY + timedelta(hours=11, minutes=45), 6, "Live Racing", "From Ayr and Kempton.")))
        self.assertNotIn(york["id"], [key for key, value in found.items() if value[1]])
        for event in (ayr, night):
            event["broadcast_status"], event["broadcast_candidates"] = found[event["id"]]
            self.assertEqual([c["canonical_channel_id"] for c in event["broadcast_candidates"]], ["gb.racing.tv"])
            racing.time_from_guide(event)
        self.assertEqual((ayr["start_utc"][11:16], ayr["start_precision"]), ("11:45", "estimated"))
        self.assertEqual(night["start_precision"], "date_only")

    def test_another_day_or_an_overseas_guide_never_links(self):
        ayr = meeting("Ayr")
        later = self.guide((DAY + timedelta(days=1, hours=12), 5, "Live Racing", "From Ayr."))
        abroad = self.guide((DAY + timedelta(hours=12), 5, "Live Racing", "From Ayr."), source="epgshare_au")
        for guides in (later, abroad):
            self.assertFalse(match([ayr], guides).get(ayr["id"], ("", []))[1])

    def test_newmarket_is_not_market_rasen_and_york_is_not_new_york(self):
        self.assertEqual(racing.courses_named("Live Racing", "", "From Newmarket and New York."), ["newmarket"])
        self.assertEqual(racing.course(meeting("Catterick Bridge")), "catterick")
        self.assertIsNone(racing.course(meeting("Fairyhouse")))


class MainListTests(unittest.TestCase):
    def listing(self, sport, title, channel="us.fox.fs1", **kw):
        return taxonomy.classify({"id": "g:1", "origin": "guide_listing", "sport": sport, "title": title, "participants": [],
                                  "start_utc": DAY.isoformat(), "broadcast_candidates": [{"canonical_channel_id": channel}], **kw})

    def test_a_general_entry_leaves_the_main_list_only_beside_the_leagues_own_matches(self):
        entry = self.listing("basketball", "NBA Basketball")
        self.assertTrue(linking.general_listing(entry, {"basketball.nba"}))
        self.assertFalse(linking.general_listing(entry, set()))
        self.assertEqual(feed.event_tier(dict(entry, general_listing=True)), "extra")
        self.assertEqual(feed.event_tier(entry), "core")

    def test_named_matches_sessions_and_shows_of_their_own_stay(self):
        held = {"basketball.nba", "american_football.nfl", "football.premier_league", "football.la_liga"}
        for sport, title in (("darts", "World Darts Championship: Final"), ("tennis", "United Cup Day 2"), ("other", "Ski Jumping World Cup"),
                             ("american_football", "NFL RedZone"), ("football", "Women's Premier League")):
            with self.subTest(title=title):
                self.assertFalse(linking.general_listing(self.listing(sport, title), held))
        pair = dict(self.listing("basketball", "NBA: Hawks v Nets"), participants=["Hawks", "Nets"])
        self.assertFalse(linking.general_listing(pair, held))

    def test_rolling_racing_stays_only_on_a_british_or_irish_channel(self):
        self.assertTrue(linking.general_listing(self.listing("horse_racing", "Race Night", "SkyRacing1.au"), set()))
        self.assertFalse(linking.general_listing(self.listing("horse_racing", "Raceday", "gb.sky.sports.racing"), set()))


class ChannelCountryTests(unittest.TestCase):
    def test_a_foreign_feed_of_a_british_brand_is_not_british(self):
        for channel, country in (("DAZN3.uk@Spain", "es"), ("DAZN2.uk@PortugalHD", "pt"), ("DAZN1.uk@Germany", "de"),
                                 ("BBCOne.uk@London", "gb"), ("BBCOne.uk@Wales", "gb"), ("DAZN1.uk", "gb"), ("TBS.us@East", "us")):
            with self.subTest(channel=channel):
                self.assertEqual(linking.channel_market(channel), country)

    def test_the_irish_service_is_shown_as_irish(self):
        event = taxonomy.classify({"id": "f:1", "source": "football_data", "sport": "football", "competition": "Premier League",
                                   "country": "England", "title": "Liverpool FC v Coventry City FC",
                                   "participants": ["Liverpool FC", "Coventry City FC"], "start_utc": "2027-01-02T15:00:00+00:00",
                                   "start_precision": "exact", "broadcast_status": "multi_guide_match"})
        event["broadcast_candidates"] = [{"canonical_channel_id": "gb.premier.sports.1", "epg_sources": ["farleyflex"],
                                          "channel_identity_method": "registry", "match_confidence": "high", "coverage": "network",
                                          "programme_start_utc": "2027-01-02T15:00:00+00:00"}]
        with patch.object(linking, "confirmed_in", return_value="GB"):
            row = feed._event_public(event)
        link = row["broadcast_links"][0]
        self.assertEqual((link["confirmed_in"], link["home_market"], link["binds"]), ("IE", False, False))
        self.assertEqual(row["uk_tv"]["status"], "not_televised")


class SpellingTests(unittest.TestCase):
    def linked(self, sides, sport, title, subtitle="", competition=""):
        kick = DAY + timedelta(hours=15)
        event = {"id": "x", "source_id": "s", "sport": sport, "title": " v ".join(sides), "participants": list(sides),
                 "competition": competition, "start_utc": kick.isoformat(), "start_precision": "exact"}
        guide = {"channels": {"b": "BBC One"}, "programmes": [
            {"channel_id": "b", "title": title, "subtitle": subtitle, "is_live": True,
             "start_utc": kick.isoformat(), "end_utc": (kick + timedelta(hours=2)).isoformat()}]}
        return bool(match([event], {"epgshare_uk": guide}).get("x", ("", []))[1])

    def test_names_and_formats_of_other_guides(self):
        for sides, sport, title, subtitle, competition in (
                (("Colwyn Bay", "Flint Town"), "football", "Bae Colwyn v Flint", "", ""),
                (("Al-Nassr", "Al-Hilal Saudi FC"), "football", "LIVE: Saudi Pro League - Al Nassr - Al Hilal", "", "Saudi Pro League"),
                (("Lyon OU", "Racing M\u00e9tro 92"), "rugby_union", "Top 14 - Lyon / Racing 92", "", "Top 14"),
                (("Venezia FC", "AS Roma"), "football", "Serie A 26/27: FC Venedig - AS Rom", "", "Serie A"),
                (("Torino FC", "Venezia FC"), "football", "Serie A: Torino-Venezia Etapa 17", "", "Serie A")):
            with self.subTest(title=title):
                self.assertTrue(self.linked(sides, sport, title, subtitle, competition))

    def test_another_club_of_the_city_is_not_the_club(self):
        self.assertFalse(self.linked(("Juventus FC", "Torino FC"), "football", "Juventus Turin - Lazio Rom"))
        self.assertFalse(self.linked(("SS Lazio", "AS Roma"), "football", "Serie A 26/27: FC Venedig - AS Rom"))
        self.assertFalse(self.linked(("Partick Thistle", "Celtic FC"), "football", "Glasgow Rangers - Celtic Glasgow"))

    def test_a_german_listing_names_its_teams(self):
        self.assertEqual(linking._guide_listing("FC Porto - Benfica Lissabon", "Fussball", "football")[2], ["FC Porto", "Benfica Lissabon"])
        self.assertEqual(linking._guide_listing("Wintersport - Biathlon", "", "other")[2], [])


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data.sqlite3"
        self.store = storage.Store(self.path)

    def guide_gaps(self):
        now = datetime.now(timezone.utc)
        return [item["code"] for item in selfcheck.findings(self.store, self.store.config(), now) if item["code"].startswith("guide:")]

    def test_a_postponed_retry_is_not_a_repair(self):
        self.store.configure({"setup_complete": True, "epg": {"mjh_samsung_gb": True}})
        self.store.save_snapshot("epg:mjh_samsung_gb", {"channels": {}, "programmes": []})
        self.store.job("collector", "ok", "")
        self.store.job("mjh_samsung_gb", "failed", "timed out")
        self.assertEqual(self.guide_gaps(), ["guide:mjh_samsung_gb"])
        self.store.job("mjh_samsung_gb", "deferred", "Remaining guide requests reserved")
        self.assertEqual(self.guide_gaps(), ["guide:mjh_samsung_gb"])
        self.store.job("mjh_samsung_gb", "ok", "")
        self.assertEqual(self.guide_gaps(), [])

    def test_the_two_dead_guides_are_switched_off_once(self):
        self.store.configure({"setup_complete": True, "epg": {"fr_xmltv": True, "mjh_kayo_au": True, "epgshare_fr": True}})
        self.store._put("retired_guides", [])                                          # as 0.3.65 left it
        guides = storage.Store(self.path).config()["epg"]
        self.assertEqual([guides[name] for name in ("fr_xmltv", "mjh_kayo_au", "epgshare_fr")], [False, False, True])
        storage.Store(self.path).configure({"epg": {"fr_xmltv": True}})
        self.assertTrue(storage.Store(self.path).config()["epg"]["fr_xmltv"])          # the owner's later choice stays


if __name__ == "__main__":
    unittest.main()
