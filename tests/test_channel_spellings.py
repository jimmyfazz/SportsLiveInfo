"""0.3.62: more published channel spellings, nicknames across competitions, and community fixtures the league does not have."""
import copy
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sportsliveinfo import dictionary, feed, guide, linking, spellings, taxonomy, teams
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def channel(cid, name, country, alt=(), feeds=(), categories=("sports",), **extra):
    return dict({"id": cid, "name": name, "country": country, "alt_names": list(alt), "categories": list(categories),
                 "feeds": [{"id": "HD", "name": "HD", "main": True}] + [dict(f) for f in feeds]}, **extra)


DOCUMENT = {"channels": [
    channel("FoxSports1.us", "FS1", "US", ["Fox Sports 1"]),
    channel("LakeArena1.de", "Lake Arena 1", "DE"), channel("LakeArena2.de", "Lake Arena 2", "DE"),
    channel("LakeOne.nl", "Lake", "NL"), channel("Lake2.nl", "Lake 2", "NL"),
    channel("HillTV1.uk", "Hill TV 1", "UK", feeds=[{"id": "Germany", "name": "Germany", "areas": ["DE"]},
                                                   {"id": "Plus1", "name": "+1", "areas": ["UK"]}]),
    channel("TwinA.fr", "Twin A", "FR", ["Twin Sport"]), channel("TwinB.fr", "Twin B", "FR", ["Twin Sport"]),
    channel("NewsLake.us", "News Lake Network", "US", ["NLN"], categories=("news",)),
    channel("OldSport.de", "Old Sport", "DE", ["Oldie Sport"], closed="2025-01-01"),
    channel("SkySportsF1.it", "Sky Sport F1", "IT"),
    channel("TNTSports.us", "TNT Sports", "US", ["TNT Sports Network"]),
    channel("LakeNet4K.ca", "Lake Net 4K Channel", "CA", ["Lake Net", "LN Ultra"]),
    channel("LakeNet1.ca", "Lake Net One", "CA"), channel("LakeNet2.ca", "Lake Net Two", "CA"),
    channel("HillSports4.uk", "Hill Sports 4", "UK", ["ESPN", "Hill Extra"]),
    channel("LakeBall.us", "Lake Ball USA", "US", ["Lake Ball"]), channel("LakeBallX.us", "Lake Ball Extra", "US"),
    channel("LakeBallE.us", "Lake Ball Encore", "US"), channel("LakeBallN.us", "Lake Ball Now", "US", ["Lake Ball"]),
    channel("MoorNet4K.ca", "Moor Net 4K", "CA"),
    channel("DaleSport.de", "Dale Sport Liga", "DE", ["Dale Liga"]), channel("DaleSport1.de", "Dale Sport Liga 1", "DE", ["Dale Liga 1"]),
    channel("DaleSport2.de", "Dale Sport Liga 2", "DE", ["Dale Liga 2"]), channel("DaleSport3.de", "Dale Sport Liga 3", "DE", ["Dale Liga 3"]),
    channel("GulfSport.qa", "Gulf Sport", "QA", ["Gulf Sports One"]),
]}


class Tv:
    """What a TV does with the published file alone: name in its market, then the id its letters spell."""

    def __init__(self, document):
        self.exact, joined = {}, {}
        for row in document["services"]:
            for name in row["names"]:
                self.exact.setdefault((row["market"], name), row["id"])
        for (market, name), cid in self.exact.items():
            joined.setdefault((market, name.replace(" ", "")), set()).add(cid)
        self.compact = {key: next(iter(ids)) for key, ids in joined.items() if len(ids) == 1}

    def find(self, name, market):
        key = guide.market_key(name, market)
        letters = re.sub(r"[^a-z0-9]", "", key)
        return (self.exact.get((market, key)) or self.compact.get((market, key.replace(" ", "")))
                or (letters + "." + ("uk" if market == "GB" else market.lower()) if len(letters) >= 4 else None))


class ServiceRowTests(unittest.TestCase):
    def setUp(self):
        self.rows = spellings.service_rows(DOCUMENT)
        self.tv = Tv(feed.channels_document(self.rows))

    def test_a_tv_finds_the_channel_by_its_other_names(self):
        for name, market, expected in [("DE | HILL TV 1 FHD", "DE", "HillTV1.uk@Germany"), ("NL | Lake 1 HD", "NL", "LakeOne.nl"),
                                       ("IT | Sky Sports F1 FHD", "IT", "SkySportsF1.it")]:
            with self.subTest(name=name):
                self.assertEqual(self.tv.find(name, market), expected)

    def test_near_names_stay_apart(self):
        published = {(r["market"], n) for r in self.rows for n in r["names"]}
        for name, market in [("DE | Hill TV 1 +1", "DE"), ("DE | Hill TV 2", "DE"), ("NL | Lake 3", "NL"), ("FR | Twin Sport", "FR"),
                             ("DE | Oldie Sport", "DE"), ("DE | Hill TV", "DE"), ("GB | Hill TV 1 Germany", "GB")]:
            with self.subTest(name=name):
                self.assertNotIn((market, guide.market_key(name, market)), published)
                self.assertNotIn(self.tv.find(name, market), {r["id"] for r in self.rows})

    def test_each_name_reads_back_as_its_own_channel_and_only_that_one(self):
        resolver, seen = dictionary.Resolver(DOCUMENT), {}
        for row in self.rows:
            self.assertEqual(sorted(row), ["id", "label", "market", "names"])
            for name in row["names"]:
                hit = resolver.resolve(name, row["market"])
                letters = re.sub(r"[^a-z0-9]", "", row["id"].partition(".")[0].lower())
                if hit or name != letters:            # the id's own letters are published even when no channel is so named
                    self.assertEqual(dictionary.service_identity(hit), row["id"], name)
                self.assertEqual(seen.setdefault((row["market"], name.replace(" ", "")), row["id"]), row["id"])

    def test_a_curated_service_keeps_its_names_and_market(self):
        plain, more = feed.channels_document(), feed.channels_document(self.rows + [
            {"id": "gb.sky.sports.f1", "market": "GB", "names": ["f1 example", "tnt sports 1"]},
            {"id": "gb.sky.sports.golf", "market": "IT", "names": ["golf example"]}])
        after = {row["id"]: row for row in more["services"]}
        for row in plain["services"]:
            self.assertEqual(after[row["id"]]["names"][:len(row["names"])], row["names"])
            self.assertEqual(after[row["id"]]["market"], row["market"])
        self.assertIn("f1 example", after["gb.sky.sports.f1"]["names"])
        self.assertNotIn("tnt sports 1", after["gb.sky.sports.f1"]["names"])       # another service's name
        self.assertNotIn("golf example", after["gb.sky.sports.golf"]["names"])     # another country's row

    def test_a_section_without_a_country_still_reads_the_uk_channel(self):
        """Readers try a name in every market there: "TNT Sports" must not become an American channel."""
        published = {(r["market"], n) for r in self.rows for n in r["names"]}
        self.assertNotIn(("US", "tnt sports"), published)
        self.assertNotIn(("US", "tnt sport"), published)
        self.assertNotIn(("IT", "sky sports f1"), published)
        self.assertIn(("IT", "skysportsf1"), published)

    def test_a_former_name_that_says_only_the_brand_is_left_out(self):
        published = {(r["market"], n): r["id"] for r in self.rows for n in r["names"]}
        self.assertNotIn(("CA", "lake net"), published)                # starts the names of two other channels
        self.assertNotIn(("GB", "espn"), published)                    # another country's channel
        self.assertNotIn(("CA", "moor net"), published)                # the 4K channel's name with its 4K removed
        self.assertNotIn(("US", "lake ball"), published)               # two channels use it
        self.assertEqual(published["DE", "dale liga"], "DaleSport.de") # as much as its present name says
        self.assertEqual(published["CA", "ln ultra"], "LakeNet4K.ca")
        self.assertEqual(published["GB", "hill extra"], "HillSports4.uk")

    def test_other_channels_only_when_linked(self):
        self.assertNotIn("NewsLake.us", {r["id"] for r in self.rows})
        self.assertIn("NewsLake.us", {r["id"] for r in spellings.service_rows(DOCUMENT, linked=["NewsLake.us"])})

    def test_an_alias_carries_the_names_to_the_service_links_use(self):
        rows = {r["id"]: r for r in spellings.service_rows(DOCUMENT, {"FoxSports1.us": "us.example.one"})}
        self.assertNotIn("FoxSports1.us", rows)
        self.assertIn("fox sports 1", rows["us.example.one"]["names"])

    def test_no_dictionary_no_rows(self):
        self.assertEqual(spellings.service_rows(None), [])
        self.assertEqual(spellings.service_rows({"channels": []}), [])

    def test_a_collection_keeps_a_channel_once_linked_and_survives_a_damaged_dictionary(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = SimpleNamespace(store=Store(Path(folder) / "t.db"))
            links = {"e": ("guide_listing_match", [{"canonical_channel_id": "NewsLake.us"}])}
            first = Engine._service_names(engine, DOCUMENT, {}, links)
            engine.store.save_snapshot("guide-map", {"guides": {}, "service_names": first})
            self.assertIn("NewsLake.us", {r["id"] for r in first})
            self.assertEqual(Engine._service_names(engine, DOCUMENT, {}, {}), first)
            self.assertEqual(Engine._service_names(engine, {"channels": [{"name": "no id"}]}, {}, {}), first)

    def test_the_owner_switch_and_the_stored_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "t.db")
            store.save_snapshot("guide-map", {"guides": {}, "service_names": self.rows + ["damaged"]})
            self.assertEqual(feed.service_spellings(store, {"dictionary": {"iptvorg": True}}), self.rows)
            self.assertEqual(feed.service_spellings(store, {"dictionary": {}}), [])


def fixture(eid, home, away, start, competition, sport="ice_hockey"):
    return {"id": eid, "sport": sport, "competition_id": competition, "competition": competition, "participants": [home, away],
            "start_utc": start, "start_precision": "exact"}


class NicknameTests(unittest.TestCase):
    AT = "2027-01-03T00:00:00+00:00"

    def test_a_college_side_does_not_take_the_nhl_nickname(self):
        names = teams.match_names([fixture("nhl", "Winnipeg Jets", "San Jose Sharks", self.AT, "ice_hockey.nhl"),
                                   fixture("college", "Long Island Sharks", "Army Black Knights", self.AT, "ice_hockey.ncaa")])
        self.assertTrue(teams.programme_matches(names["nhl"]["sides"], names["nhl"]["exclude"], "7pm Sharks @ Jets"))
        self.assertFalse(teams.programme_matches(names["college"]["sides"], names["college"]["exclude"], "7pm Sharks @ Jets"))

    def test_the_same_pair_of_nicknames_is_still_refused(self):
        names = teams.match_names([fixture("nhl", "Winnipeg Jets", "San Jose Sharks", self.AT, "ice_hockey.nhl"),
                                   fixture("minor", "Example Jets", "Long Island Sharks", self.AT, "ice_hockey.other")])
        for eid in ("nhl", "minor"):
            self.assertFalse(teams.programme_matches(names[eid]["sides"], names[eid]["exclude"], "7pm Sharks @ Jets"), eid)

    def test_one_competition_keeps_the_strict_rule(self):
        """Club channels are read by one side within a competition, so a shared spelling stays out there."""
        names = teams.match_names([fixture("a", "Lake Tigers", "Hill Bears", self.AT, "basketball.other", "basketball"),
                                   fixture("b", "Moor Tigers", "Dale Wolves", self.AT, "basketball.other", "basketball")])
        self.assertNotIn("tigers", names["a"]["sides"][0])
        self.assertNotIn("tigers", names["b"]["sides"][0])


def football(eid, source, home, away, start, competition="La Liga", country="Spain"):
    return taxonomy.classify({"id": eid, "source_id": source, "sport": "football", "competition": competition,
                              "competition_country": country, "event_type": "match", "title": home + " v " + away,
                              "participants": [home, away], "start_utc": start, "start_precision": "scheduled",
                              "status_normalized": "scheduled"})


class CommunityFixtureTests(unittest.TestCase):
    AT = "2027-01-03T14:30:00+00:00"

    def kept(self, events):
        before = copy.deepcopy(events)
        out = [e["id"] for e in linking.without_doubtful(events)]
        self.assertEqual(events, before)
        return out

    def test_a_match_the_league_does_not_have_is_left_out(self):
        events = [football("fd:1", "football_data", "Sevilla FC", "Real Betis", "2027-01-03T13:00:00+00:00"),
                  football("old:1", "openligadb", "Racing Santander", "AFC Ajax", self.AT),
                  football("old:2", "openligadb", "Sevilla", "Betis", "2027-01-03T13:00:00+00:00")]
        self.assertEqual(self.kept(events), ["fd:1", "old:2"])

    def test_another_source_confirms_it(self):
        events = [football("fd:1", "football_data", "Sevilla FC", "Real Betis", "2027-01-03T13:00:00+00:00"),
                  football("old:1", "openligadb", "Getafe", "Villarreal", self.AT),
                  football("tsdb:1", "thesportsdb", "Getafe", "Villarreal", self.AT)]
        self.assertEqual(self.kept(events), ["fd:1", "old:1", "tsdb:1"])

    def test_leagues_and_dates_the_official_list_does_not_cover_keep_everything(self):
        far = (NOW + timedelta(days=20)).isoformat()
        events = [football("fd:1", "football_data", "Sevilla FC", "Real Betis", "2027-01-03T13:00:00+00:00"),
                  football("old:1", "openligadb", "Getafe", "Villarreal", far),
                  football("old:3", "openligadb", "SV Lake", "FC Hill", self.AT, "3. Liga", "Germany")]
        self.assertEqual(self.kept(events), ["fd:1", "old:1", "old:3"])


if __name__ == "__main__":
    unittest.main()
