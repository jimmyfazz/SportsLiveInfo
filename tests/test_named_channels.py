"""0.3.54: provider spellings of well-known channels, and channels that never show a live match."""
import re
import unittest
from datetime import datetime, timezone

from sportsliveinfo import coverage, dictionary, hints, linking
from sportsliveinfo.feed import channels_document
from sportsliveinfo.guide import NEVER_LIVE, SERVICES, canonical_channel

NOW = datetime(2026, 12, 26, 10, tzinfo=timezone.utc)


def service(name, category=""):
    return dictionary.registry_service(name, coverage.market_of(category, name))


class NamedChannelTests(unittest.TestCase):
    def test_provider_spellings_reach_the_published_service(self):
        for name, expected in [
                ("GR | MAGENTA Sport 1", "gr.cosmote.sport.1"), ("GR | COSMOTE Sport 9 HD", "gr.cosmote.sport.9"),
                ("BE | DAZN Pro League 3 (FR) FHD", "be.dazn.pro.league.3"), ("BE | Eleven Pro League 3 NL", "be.dazn.pro.league.3"),
                ("BE | DAZN Sports 2 FHD", "be.dazn.2"), ("BE | Eleven Sports 1", "be.dazn.1"),
                ("US CBS Sports Golazo Network", "us.cbs.sports.golazo"), ("US ESPN ACC Network", "us.acc.network"),
                ("US ESPNU College Sports", "us.espnu"), ("NFL NETWORK USA (DZ)", "us.nfl.network"),
                ("US Willow Cricket HD", "us.willow"), ("US Willow Cricket Extra", "us.willow.xtra"),
                ("US SportsNet New York (SNY)", "us.sny"), ("MYS | SPOTV 2 HD", "my.spotv.2"),
                ("UK| Sky Sports Classics FHD", "gb.sky.sports.classics")]:
            with self.subTest(name=name):
                self.assertEqual(service(name, "US | SPORTS" if name.startswith(("US", "NFL")) else ""), expected)

    def test_near_names_stay_unknown(self):
        for name in ["GR | MAGENTA Sport 10", "BE | DAZN Sports 7", "BE | Eleven Sports", "GR | MAGENTA Sport", "US Golazo", "MY | SPOTV 3",
                     "US Bally Sports Example", "UK-DAZN TV"]:
            with self.subTest(name=name):
                self.assertIsNone(service(name))

    def test_a_country_code_is_read_only_as_a_code(self):
        self.assertEqual(coverage.market_of("", "IS| STÖÐ 2 SPORT FHD"), "IS")
        self.assertEqual(coverage.market_of("", "BD | Example Sports HD"), "BD")
        self.assertIsNone(coverage.market_of("", "This is Sport"))

    def test_every_published_alias_ends_at_a_name_and_is_stable(self):
        """A rule's result must not be rewritten by the same market's rules again (readers apply one rule once)."""
        for market, rules in dictionary.ALIASES.items():
            for pattern, target in rules:
                fixed = re.sub(r"\\\d", "1", target)
                self.assertEqual(re.sub(pattern, target, fixed), fixed, (market, pattern))

    def test_a_reader_can_name_them_from_the_channels_file(self):
        published = {row["id"]: row for row in channels_document()["services"]}
        for cid in ("gr.cosmote.sport.1", "be.dazn.pro.league.1", "us.cbs.sports.golazo", "gb.sky.sports.classics"):
            self.assertIn(cid, published)
        self.assertEqual(published["gr.cosmote.sport.1"]["names"], ["cosmote sport 1", "magenta sport 1"])


class NeverLiveTests(unittest.TestCase):
    def links(self, source, channel_id, name):
        guide = {source: {"channels": {channel_id: name}, "programmes": [
            {"channel_id": channel_id, "start_utc": "2026-12-26T12:00:00+00:00", "end_utc": "2026-12-26T15:00:00+00:00",
             "title": "Lake City v Hill Town", "subtitle": ""}]}}
        event = {"id": "m", "sport": "football", "source_id": "x", "event_name": "Lake City v Hill Town", "competition": "Premier League",
                 "competition_id": "football.premier_league", "participants": ["Lake City", "Hill Town"], "status_normalized": "scheduled",
                 "start_utc": "2026-12-26T12:30:00+00:00", "start_precision": "exact"}
        return linking.broadcast_candidates([event], guide, NOW)

    def test_a_channel_of_old_matches_is_never_offered_for_a_match(self):
        self.assertTrue(self.links("mjh_sky_uk", "c", "Sky Sports Main Event"))
        for source, name in [("mjh_samsung_gb", "Sky Sports Classics"), ("mjh_samsung_gb", "Sky Sports Stories"),
                             ("epgshare_gr", "COSMOTE Sport Highlights HD")]:
            with self.subTest(name=name):
                self.assertIn(canonical_channel(source, "c", name), NEVER_LIVE)
                self.assertFalse(self.links(source, "c", name))

    def test_hints_do_not_rank_them_as_sports_channels(self):
        entries = hints.channel_entries()
        self.assertTrue(NEVER_LIVE <= {cid for table in SERVICES.values() for cid in table.values()})
        for cid in NEVER_LIVE:
            self.assertEqual((entries[cid]["sports_class"], entries[cid]["tier"]), ("other", 5))


if __name__ == "__main__":
    unittest.main()
