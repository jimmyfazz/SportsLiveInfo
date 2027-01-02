"""Guide files for the owner's TVs (contract 4.11, private feed only). Every channel, programme and team here is invented."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import club_channels, coverage, dictionary, feed, guide, guide_supplement as gs, providers, storage
from sportsliveinfo.engine import Engine

NOW = datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc)


def channel(cid, name, country="UK", **more):
    return dict({"id": cid, "name": name, "country": country, "categories": [], "feeds": [{"id": "SD", "name": "SD", "main": True}]}, **more)


DICTIONARY = {"channels": [
    channel("InventedFilm.uk", "Invented Film", categories=["movies"], alt_names=["Borrowed Name"]),
    channel("OldInventedFilm.uk", "Old Invented Film", closed="2024-05-01", replaced_by="InventedFilm.uk"),
    channel("AncientFilm.uk", "Ancient Film", closed="2009-05-01", replaced_by="InventedFilm.uk"),
    channel("InventedToons.uk", "Invented Toons", categories=["kids"]),
    channel("InventedToonsEast.uk", "Invented Toons Eastland", alt_names=["Invented Toons"]),
    channel("BorrowedName.us", "Borrowed Name", "US"),
    channel("InventedRegion.uk", "Invented Region", feeds=[
        {"id": "SD", "name": "SD", "main": True}, {"id": "Northshire", "name": "Northshire"}]),
    channel("InventedNews.fr", "Invented News", "FR", categories=["news"]),
    channel("InventedAction.uk", "Invented Cinema Action", categories=["movies"]),
    channel("InventedAccess1.uk", "Invented Access 1", alt_names=["Invented Access"]),
    channel("InventedAccess2.uk", "Invented Access 2", closed="2025-05-01", replaced_by="InventedAccess1.uk"),
    channel("InventedAdult.uk", "Invented Nights", categories=["xxx"]),
]}


def rows(channel_id, start=NOW - timedelta(minutes=30), count=40, minutes=90, title="Show", **more):
    return [dict({"channel_id": channel_id, "title": "%s %d" % (title, n), "subtitle": "", "description": "About show %d." % n,
                  "start_utc": (start + timedelta(minutes=minutes * n)).isoformat(),
                  "end_utc": (start + timedelta(minutes=minutes * (n + 1))).isoformat()}, **more) for n in range(count)]


def guide_of(channels, **lists):
    return {"channels": channels, "programmes": [row for cid in channels for row in lists.get(cid, rows(cid))]}


def build(guides, **more):
    files, report = gs.build(list(guides), guides.get, NOW, document=DICTIONARY, **more)
    return {market: {c["service"]: c for c in doc["channels"]} for market, (_, doc) in files.items()}, files, report


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.names = gs.Names(DICTIONARY)

    def service(self, name, market="GB", **more):
        return self.names.service(name, market, **more)

    def test_names_that_are_certain(self):
        for name, service in (("Invented Film HD", "InventedFilm.uk"), ("UK | Invented Film FHD", "InventedFilm.uk"),
                              ("Invented Film TV", "InventedFilm.uk"), ("Old Invented Film", "InventedFilm.uk"),
                              ("Invented Toons", "InventedToons.uk"), ("Invented Region Northshire", "InventedRegion.uk@Northshire")):
            self.assertEqual(self.service(name), service, name)

    def test_names_that_are_not(self):
        for name in ("Invented Film +1", "Invented Film Plus 1", "Invented Film Gold", "Borrowed Name", "Invented Nights", "Invented", "", "HD"):
            self.assertIsNone(self.service(name), name)
        self.assertIsNone(self.service("Invented Film", "FR"))
        self.assertIsNone(self.service("Old Invented Film", old_names=False))        # a guide still using a closed channel's name

    def test_us_networks_are_local_stations(self):
        for name in ("ABC", "CBS", "NBC", "FOX", "PBS", "CW"):
            self.assertIsNone(self.service(name, "US"), name)

    def test_an_english_region_is_not_the_national_channel(self):
        names = gs.Names({"channels": [channel("BBCOne.uk", "BBC One", feeds=[
            {"id": "SD", "name": "SD", "main": True}, {"id": "SouthEast", "name": "South East"}])]},
            {"BBCOne.uk": "gb.bbc.one", "BBCOne.uk@SouthEast": "gb.bbc.one"})
        self.assertEqual(names.service("BBC One HD", "GB"), "gb.bbc.one")
        for market in ("GB", "IE"):
            self.assertIsNone(names.service("BBC One South East", market), market)

    def test_a_guide_channel_needs_its_id_to_agree(self):
        def found(cid, name, source="m3upt_sky"):
            return gs.identify(source, cid, name, self.names)
        self.assertEqual(found("InventedFilm.uk@HD", "Invented Film HD"), ("GB", "InventedFilm.uk", False))
        self.assertIsNone(found("InventedToons.uk@SD", "Invented Film"))
        self.assertIsNone(found("IT#12", "Invented Film"))                           # numbered Italian channel in a UK guide
        self.assertIsNone(found("InventedNews.fr@SD", "Invented News"))
        self.assertIsNone(found("InventedFilmRadio.uk", "Invented Film"))
        self.assertIsNone(gs.identify("mjh_pluto_gb", "x", "Invented Film", self.names))

    def test_a_shortened_name_with_the_right_id(self):
        self.assertEqual(gs.identify("m3upt_sky", "InventedAction.uk@HD", "Invented Action HD", self.names)[1], "InventedAction.uk")
        self.assertIsNone(gs.identify("m3upt_sky", "InventedAction.uk@HD", "Invented Winter HD", self.names))

    def test_a_neighbours_channel_in_a_french_guide(self):
        names = gs.Names({"channels": [channel("InventeeUne.be", "Inventée Une", "BE"), channel("InventeeDeux.fr", "Inventée Deux", "FR")]})
        def found(cid, name):
            return gs.identify("fr_mena_grab", cid, name, names)
        self.assertEqual(found("InventeeUne.be", "Inventée Une"), ("FR", "InventeeUne.be", False))
        self.assertIsNone(found("InventeeDeux.be", "Inventée Deux"))                 # the Belgian version of a French channel
        self.assertIsNone(found("InventeeUne.qa", "Inventée Une"))
        self.assertIsNone(found("InventeeUne.fr", "Inventée Une"))                   # an African channel of the same name
        self.assertIsNone(found("InventeeDeux", "Inventée Deux"))                    # this guide also has Arabic channels
        self.assertEqual(found("InventeeDeux", "FR - Inventée Deux")[1], "InventeeDeux.fr")
        self.assertEqual(found("InventeeDeux.fr", "InventeeDeux.fr")[1], "InventeeDeux.fr")      # its id shown as its name

    def test_a_renamed_channels_old_id(self):
        names = gs.Names({"channels": [channel("NeuveChaine.fr", "Neuve Chaine", "FR"),
                                       channel("VieilleChaine.fr", "Vieille Chaine", "FR", closed="2026-01-01", replaced_by="NeuveChaine.fr")]})
        self.assertEqual(gs.identify("fr_mena_grab", "VieilleChaine.fr", "Neuve Chaine", names)[1], "NeuveChaine.fr")

    def test_french_names(self):
        names = gs.Names({"channels": [channel("EuronewsRussian.fr", "Euronews Russian", "FR", alt_names=["Euronews"])]})
        for name, service in (("Euronews HD", "fr.euronews"), ("FR | i24 News", "fr.i24news"), ("E! HD", "fr.e"), ("Djazz TV", "fr.stingray.djazz")):
            self.assertEqual(names.service(name, "FR"), service, name)
        self.assertIsNone(names.service("E", "FR"))

    def test_a_uhd_channel_is_its_own(self):
        self.assertEqual(gs.identify("epgshare_uk", "Invented.Film.UHD.uk", "Invented Film UHD", self.names), ("GB", "InventedFilm.uk@UHD", True))

    def test_numbered_match_channels_are_left_out(self):
        self.assertIsNone(gs.identify("epgshare_uk", "x", "Invented League Pass 4", self.names))


class ListingTests(unittest.TestCase):
    def listings(self, programmes, name="Invented Film"):
        return gs.listings(programmes, name, NOW, NOW + gs.WINDOW)

    def test_the_form_of_a_programme(self):
        first = self.listings(rows("a", subtitle="Part one"))[0]
        self.assertEqual(first, [int((NOW - timedelta(minutes=30)).timestamp()), 90, "Show 0", "Part one. About show 0."])
        self.assertEqual(len(self.listings(rows("a", description=""))[0]), 3)

    def test_in_order_never_overlapping_within_48_hours(self):
        found = self.listings(list(reversed(rows("a", count=60))) + rows("a", count=2))
        self.assertTrue(all(a[0] + a[1] * 60 <= b[0] for a, b in zip(found, found[1:])))
        self.assertLess(found[-1][0], (NOW + gs.WINDOW).timestamp())
        self.assertGreater(found[0][0] + found[0][1] * 60, NOW.timestamp())
        long_one = rows("a", count=12)
        long_one[2] = dict(long_one[2], end_utc=(NOW + timedelta(hours=9)).isoformat())
        found = self.listings(long_one)
        self.assertEqual(found[2][0] + found[2][1] * 60, found[3][0])

    def test_two_schedules_under_one_id_are_refused(self):
        self.assertEqual(self.listings(rows("a") + rows("a", start=NOW + timedelta(minutes=10), title="Other")), [])

    def test_one_programme_listed_twice(self):
        once = rows("a")
        again = [dict(r, start_utc=(datetime.fromisoformat(r["start_utc"]) + timedelta(minutes=3)).isoformat()) for r in once]
        self.assertEqual(len(self.listings(once + again)), len(self.listings(once)))

    def test_at_most_500_programmes(self):
        self.assertEqual(len(gs.listings(rows("a", minutes=4, count=700), "Invented Toons", NOW, NOW + gs.WINDOW)), 500)

    def test_no_real_schedule(self):
        self.assertEqual(self.listings(rows("a", count=2)), [])
        self.assertEqual(self.listings([dict(r, title="To be announced") for r in rows("a")]), [])
        self.assertEqual(self.listings([dict(r, title="Invented Film") for r in rows("a")]), [])
        self.assertEqual(self.listings([dict(r, title="Closed since May", description="") for r in rows("a")]), [])
        self.assertTrue(self.listings([dict(r, title="One Series") for r in rows("a")]))           # a marathon

    def test_text_is_at_most_200_characters(self):
        text = self.listings([dict(r, description="- " + "word " * 90) for r in rows("a")])[0][3]
        self.assertLessEqual(len(text), 200)
        self.assertTrue(text.startswith("word") and text.endswith("…"))


class ChoiceTests(unittest.TestCase):
    def candidate(self, source, count=30, shift=0, family=None):
        start = NOW + timedelta(minutes=shift)
        return {"rows": gs.listings(rows("a", start=start, count=count), "x", NOW, NOW + gs.WINDOW), "source": source, "id": "a",
                "family": family or source}

    def test_the_guide_with_most_programmes(self):
        best, why = gs.choose([self.candidate("one", 12), self.candidate("two", 25)])
        self.assertEqual((best["source"], why), ("two", "agree"))

    def test_starts_some_minutes_apart(self):
        one, later, hour = self.candidate("one")["rows"], self.candidate("two", shift=12)["rows"], self.candidate("two", shift=60)["rows"]
        self.assertEqual(gs.agreement(one, later), 1.0)
        self.assertLess(gs.agreement(one, hour), gs.AGREES)
        news = [[row[0], row[1], "News"] for row in one]
        self.assertLess(gs.agreement(news, [[row[0] + 720, row[1], "News"] for row in one]), gs.AGREES)

    def test_a_contradiction_leaves_the_channel_out(self):
        self.assertEqual(gs.choose([self.candidate("one"), self.candidate("two", shift=45)])[0], None)
        best, why = gs.choose([self.candidate("one", 28), self.candidate("two", 30, shift=45), self.candidate("three", 20)])
        self.assertEqual((best["source"], why), ("one", "majority"))
        # Two files of one publisher are one voice.
        self.assertIsNone(gs.choose([self.candidate("one", family="p"), self.candidate("two", shift=45), self.candidate("three", family="p")])[0])


class FileTests(unittest.TestCase):
    def test_a_file(self):
        found, files, report = build({"epgshare_uk": guide_of({"a": "Invented Film HD", "b": "Invented Toons", "c": "Invented Film +1", "d": "Radio Nobody"})})
        self.assertEqual(sorted(found["GB"]), ["InventedFilm.uk", "InventedToons.uk"])
        document = json.loads(files["GB"][0])
        self.assertEqual(list(document), ["schema", "market", "generated_at", "from_utc", "to_utc", "channels"])
        self.assertEqual((document["schema"], document["market"], document["from_utc"], document["to_utc"]),
                         ("sli.guide-supplement/1", "GB", "2027-01-01T18:00:00Z", "2027-01-03T18:00:00Z"))
        self.assertEqual(found["GB"]["InventedFilm.uk"]["names"][:2], ["Invented Film", "Old Invented Film"])
        self.assertEqual(report["markets"]["GB"]["kinds"], {"movies": 1, "kids": 1})

    def test_an_old_name_with_another_number_is_not_used(self):
        found, _, _ = build({"epgshare_uk": guide_of({"a": "Invented Access 1"})})
        self.assertEqual(found["GB"]["InventedAccess1.uk"]["names"][:2], ["Invented Access 1", "Invented Access"])
        self.assertFalse([name for name in found["GB"]["InventedAccess1.uk"]["names"] if "2" in name])

    def test_rights(self):
        guides = {"epgtalk_uk": guide_of({"a": "Invented Film"}), "epgshare_es": guide_of({"a": "Invented Film"}),
                  "some_new_guide": guide_of({"a": "Invented Film"})}
        found, _, report = build(guides)
        self.assertEqual(found, {})
        self.assertIn("permission", report["left_out"]["epgtalk_uk"])
        self.assertIn("day late", report["left_out"]["epgshare_es"])
        self.assertIn("not been read", report["left_out"]["some_new_guide"])
        for name in providers.EPG:
            if name.startswith("epgtalk"):
                self.assertTrue(gs.withheld(name), name)

    def test_one_file_listed_twice_is_read_once(self):
        use, left = gs.source_names(["epgshare_uk", "iptv_epg_gb"])
        self.assertEqual((use, list(left)), (["epgshare_uk"], ["iptv_epg_gb"]))

    def test_uhd_only_with_a_schedule_of_its_own(self):
        same = {"a": "Invented Film", "b": "Invented Film UHD"}
        found, _, _ = build({"epgshare_uk": guide_of(same)})
        self.assertEqual(list(found["GB"]), ["InventedFilm.uk"])             # one schedule: one entry, with the names of both
        self.assertLessEqual({"Invented Film", "Invented Film UHD", "Invented Film 4K"}, set(found["GB"]["InventedFilm.uk"]["names"]))
        found, _, _ = build({"epgshare_uk": guide_of(same, b=rows("b", start=NOW + timedelta(minutes=40), title="Other"))})
        self.assertEqual(found["GB"]["InventedFilm.uk@UHD"]["names"][:2], ["Invented Film UHD", "Invented Film 4K"])
        self.assertFalse([name for name in found["GB"]["InventedFilm.uk"]["names"] if gs.is_ultra(name)])
        self.assertTrue(all(row[2].startswith("Other") for row in found["GB"]["InventedFilm.uk@UHD"]["programmes"]))
        found, _, _ = build({"epgshare_uk": guide_of({"b": "Invented Film UHD"})})
        self.assertEqual(list(found["GB"]), ["InventedFilm.uk@UHD"])

    def test_channels_for_babies_matter_least(self):
        guides = {"epgshare_uk": guide_of({"a": "Baby Unheard", "b": "Invented Film"}, a=rows("a", minutes=5, count=400))}
        found, _, _ = build(guides)
        self.assertTrue(all(len(row) == 3 for row in found["GB"]["gb.baby.unheard"]["programmes"]))
        self.assertTrue(any(len(row) == 4 for row in found["GB"]["InventedFilm.uk"]["programmes"]))
        with patch.object(gs, "MAX_BYTES", 3000):
            self.assertEqual(list(build(guides)[0]["GB"]), ["InventedFilm.uk"])

    def test_a_plus_one_channel_only_as_such_and_only_an_hour_behind(self):
        hour = timedelta(hours=1)
        names = {"a": "Invented Film", "b": "Invented Film+1"}
        found, _, _ = build({"epgshare_uk": guide_of(names, b=rows("b", start=NOW - timedelta(minutes=30) + hour))})
        later = found["GB"]["InventedFilm.uk@Plus1"]
        self.assertEqual(later["names"][0], "Invented Film +1")
        self.assertTrue(all(name.endswith(" +1") for name in later["names"]))
        self.assertFalse([name for name in found["GB"]["InventedFilm.uk"]["names"] if "1" in name])
        self.assertEqual(later["programmes"][1][0] - found["GB"]["InventedFilm.uk"]["programmes"][1][0], 3600)
        for other in (rows("b"), rows("b", start=NOW + hour / 2, title="Other")):           # not an hour behind, or another channel
            found, _, report = build({"epgshare_uk": guide_of(names, b=other)})
            self.assertEqual((list(found["GB"]), report["markets"]["GB"]["left_out"]), (["InventedFilm.uk"], {"plus_one_not_an_hour_behind": 1}))
        self.assertEqual(build({"epgshare_uk": guide_of({"b": "Invented Film+1"})})[0], {})       # nothing to compare it with

    AMERICAN = {"channels": [channel("InventedLife.us", "Invented Life", "US", alt_names=["Life Invented"]), channel("USANetwork.us", "USA Network", "US")]}

    def american(self, channels, source="epgshare_us", market="US", **lists):
        files, report = gs.build([source], {source: guide_of(channels, **lists)}.get, NOW, document=self.AMERICAN)
        return {c["service"]: c for c in files[market][1]["channels"]} if market in files else {}, report

    def test_a_pacific_feed_is_the_lists_west_channel(self):
        late = rows("b", start=NOW - timedelta(minutes=30) + timedelta(hours=3))
        for name in ("Invented Life HD (Pacific)", "Invented Life (Pacific A Feed)", "Invented Life Pacific", "Invented Life (West)", "Invented Life West"):
            found, _ = self.american({"a": "Invented Life", "b": name}, b=late)
            self.assertEqual(sorted(found), ["InventedLife.us", "InventedLife.us@West"], name)
            west = found["InventedLife.us@West"]["names"]
            for wanted in ("Invented Life West", "Life Invented West", "Invented Life Pacific"):
                self.assertIn(wanted, west)
            self.assertFalse([n for n in west if not n.endswith((" West", " Pacific"))])
            self.assertFalse([n for n in found["InventedLife.us"]["names"] if "West" in n or "Pacific" in n])
            self.assertIn("Invented Life East", found["InventedLife.us"]["names"])

    def test_a_west_feed_runs_three_hours_behind_or_live(self):
        names = {"a": "Invented Life", "b": "Invented Life (Pacific)"}
        self.assertIn("InventedLife.us@West", self.american(names)[0])                    # the same at the same time: live
        for other in (rows("b", start=NOW + timedelta(minutes=30)), rows("b", title="Other")):
            found, report = self.american(names, b=other)
            self.assertEqual((list(found), report["markets"]["US"]["left_out"]), (["InventedLife.us"], {"west_not_three_hours_behind": 1}))

    def test_a_west_feed_never_changes_the_main_channel(self):
        alone = self.american({"a": "The Life Invented", "c": "Wholly Unheard"})[0]
        both = self.american({"a": "The Life Invented", "b": "Invented Life (Pacific)", "c": "Wholly Unheard", "d": "Wholly Unheard (Pacific)"})[0]
        self.assertEqual({k: v["names"] for k, v in both.items() if not k.endswith("@West")}, {k: v["names"] for k, v in alone.items()})
        self.assertIn("Wholly Unheard West", both["us.wholly.unheard@West"]["names"])     # known by the guide's own name only
        self.assertIn("Invented Life West", both["InventedLife.us@West"]["names"])

    def test_west_and_pacific_are_two_channels_in_canada(self):
        found, _ = self.american({"a": "Invented Ice", "b": "Invented Ice (Pacific)", "c": "Invented Ice West"}, "epgshare_ca", "CA")
        self.assertFalse([s for s in found if s.endswith("@West")])
        self.assertFalse([n for c in found.values() for n in c["names"] if "Pacific" in n and "West" in n])

    def test_usa_network_keeps_its_name(self):
        late = rows("b", start=NOW - timedelta(minutes=30) + timedelta(hours=3))
        found, _ = self.american({"a": "USA Network HD", "b": "USA Network HD (Pacific)"}, b=late)
        self.assertEqual(sorted(found), ["USANetwork.us", "USANetwork.us@West"])
        self.assertIn("USA Network", found["USANetwork.us"]["names"])
        self.assertIn("USA Network West", found["USANetwork.us@West"]["names"])
        self.assertFalse([n for c in found.values() for n in c["names"] if n.lower().startswith("network")])

    def test_a_channel_no_list_knows_counts_under_its_own_name(self):
        found, _, _ = build({"epgshare_uk": guide_of({"a": "Wholly Unheard HD"})})
        self.assertEqual(list(found["GB"]), ["gb.wholly.unheard"])
        self.assertEqual(found["GB"]["gb.wholly.unheard"]["names"][0], "Wholly Unheard")
        for cid, name in (("a", "Radio Unheard"), ("a", "Wholly Unheard +1"), ("a", "Wholly Unheard UHD"), ("a", "News"), ("a", "Test 4"),
                          ("InventedFilm.uk", "Wholly Unheard"), ("WhollyUnheard.fr", "Wholly Unheard"), ("x", "Borrowed Name")):
            found, _, _ = build({"epgshare_uk": guide_of({cid: name})})
            self.assertFalse([s for s in found.get("GB", {}) if s.startswith("gb.") and name != "Borrowed Name"], name)
        self.assertEqual(build({"mjh_plex_us": guide_of({"a": "Wholly Unheard"})})[0], {})                  # a platform's own channels

    def test_canadas_names(self):
        document = {"channels": [channel("InventedLife.ca", "Invented Life", "CA"), channel("InventedLife.us", "Invented Life", "US"),
                                 channel("CP24.ca", "CP24", "CA")]}
        files, _ = gs.build(["epgshare_ca"], {"epgshare_ca": guide_of({"a": "Invented Life HD (Canada)", "b": "CTV Two - Inventown",
                                                                      "c": "Cable Pulse 24 (CP24) HD"})}.get, NOW, document=document)
        found = {c["service"]: c["names"] for c in files["CA"][1]["channels"]}
        self.assertIn("InventedLife.ca", found)
        self.assertIn("ctv2 inventown", [name.lower() for name in next(v for k, v in found.items() if "inventown" in k)])
        self.assertIn("CP24", found["CP24.ca"])

    def test_names_are_compared_as_the_tv_app_does(self):
        same = (("RTL9", "RTL 9 HD"), ("Invented & Co", "invented and co"), ("Inventé TV", "INVENTETV"), ("Invented 4K", "Invented UHD"))
        for one, other in same:
            self.assertEqual(gs.reader_key(one), gs.reader_key(other))
        for one, other in (("Sport 1 1", "Sport 11"), ("Invented", "Invented UHD"), ("Invented", "Invented +1"), ("Invented Raw", "Invented")):
            self.assertNotEqual(gs.reader_key(one), gs.reader_key(other))
        self.assertIn("invented network", gs.also_written("The Invented Network"))

    def test_names_are_shared_out_as_the_tv_app_compares_them(self):
        found = gs._one_service_each({("GB", "a"): ["Invented & Co", "Only A"], ("GB", "b"): ["Invented and Co"], ("FR", "c"): ["Only A"]})
        self.assertEqual(found, {("GB", "a"): ["Only A"], ("GB", "b"): [], ("FR", "c"): ["Only A"]})

    def test_a_name_two_services_claim_goes_in_neither(self):
        chosen = {("GB", "InventedFilm.uk"): {}, ("GB", "InventedToons.uk"): {}}
        names = gs.Names(DICTIONARY)
        with patch.object(gs, "spellings_of", lambda *a: ["Shared", "Own " + a[0]]), \
                patch.object(names, "service", lambda name, market, old_names=True: next(
                    (s for s in ("InventedFilm.uk", "InventedToons.uk") if s in name), None) or spoken.pop(0)):
            spoken = ["InventedFilm.uk", "InventedFilm.uk", "InventedToons.uk", "InventedToons.uk"]
            found = gs._spell(chosen, names, (), {}, NOW)
        self.assertTrue(all("Shared" not in row for row in found.values()), found)

    def test_a_guide_others_contradict_supplies_nothing_alone(self):
        found = {("GB", "s%d" % n): [dict(ChoiceTests().candidate("one"), family="one"),
                                     dict(ChoiceTests().candidate("two", shift=45), family="two")] for n in range(8)}
        self.assertEqual(gs.contradicted(found), {("one", "GB"), ("two", "GB")})

    def test_too_large_a_file_loses_text_first(self):
        with patch.object(gs, "MAX_BYTES", 3600):
            _, files, report = build({"epgshare_uk": guide_of({"a": "Invented Film", "b": "Invented Toons"}, a=rows("a", description="word " * 60),
                                                              b=rows("b", description="word " * 60))})
        self.assertLessEqual(len(files["GB"][0]), 3600)
        self.assertEqual(report["markets"]["GB"]["channels"], 2)
        self.assertLess(report["markets"]["GB"]["text_limit"], 200)

    def test_short_descriptions_after_the_first_day_and_in_other_countries(self):
        long = {"a": "Invented Film"}
        found, _, _ = build({"epgshare_uk": guide_of(long, a=rows("a", description="word " * 60))})
        tomorrow = (NOW + timedelta(hours=24)).timestamp()
        programmes = found["GB"]["InventedFilm.uk"]["programmes"]
        today, after = [[len(p[3]) for p in programmes if (p[0] < tomorrow) is first] for first in (True, False)]
        self.assertTrue(150 < max(today) <= 200 and 0 < max(after) <= 80, (today, after))
        found, _, _ = build({"epgshare_pl": guide_of({"a": "Kanał Zmyślony"}, a=rows("a", description="word " * 60))})
        text = [len(p[3]) if len(p) > 3 else 0 for c in found["PL"].values() for p in c["programmes"]]
        self.assertTrue(0 < max(text) <= 90 and min(text) == 0, text)


class DescriptionTests(unittest.TestCase):
    XML = ('<tv><channel id="a"><display-name>Invented Film</display-name></channel>%s</tv>' % "".join(
        '<programme channel="a" start="%s +0000" stop="%s +0000"><title>Show</title><desc>Some\n text</desc></programme>' % (s, e)
        for s, e in (("20270101190000", "20270101200000"), ("20270109190000", "20270109200000")))).encode()

    def test_kept_only_when_asked_and_only_for_the_next_days(self):
        plain = providers.decode_xmltv(self.XML, "epgshare_uk")
        self.assertEqual([p["description"] for p in plain["programmes"]], ["", ""])
        kept = providers.decode_xmltv(self.XML, "epgshare_uk", describe=(NOW, NOW + timedelta(hours=72)))
        self.assertEqual([p["description"] for p in kept["programmes"]], ["Some text", ""])

    def test_only_for_allowed_guides_and_the_private_feed(self):
        on = {"private_feed": {"enabled": True}}
        self.assertTrue(gs.text_window(on, "epgshare_uk", NOW))
        self.assertIsNone(gs.text_window(on, "epgtalk_uk", NOW))
        self.assertIsNone(gs.text_window({"private_feed": {"enabled": False}}, "epgshare_uk", NOW))
        self.assertIsNone(gs.text_window(dict(on, publish_guide_supplement=False), "epgshare_uk", NOW))


class PublishingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name) / "sli.db")
        self.store.configure({"private_feed": {"owner": "o", "repository": "r", "branch": "main", "enabled": True}})
        self.store.save_snapshots({"sports": {"events": [], "generated_at": NOW.isoformat()}})

    def refresh(self, now=NOW, title="Show"):
        self.store.save_snapshots({"epg:epgshare_uk": guide_of({"a": "Invented Film"}, a=rows("a", count=90, title=title))})
        return gs.refresh(self.store, self.store.config(), ["epgshare_uk"], now, document=DICTIONARY)

    def made(self):
        return len(self.store.snapshot("guide-supplement:GB")["data"]["made"])

    def test_only_in_the_private_feed(self):
        before, before_files = feed.build_feed(self.store, now=NOW)
        self.refresh()
        public, public_files = feed.build_feed(self.store, now=NOW)
        self.assertEqual(json.dumps(public, sort_keys=True), json.dumps(before, sort_keys=True))
        self.assertEqual(public_files, before_files)
        self.assertNotIn(b"Invented Film", b"".join(public_files.values()))
        manifest, files = feed.build_feed(self.store, now=NOW, private=True)
        asset = next(a for a in manifest["assets"] if a["kind"] == "guide_supplement:GB")
        self.assertEqual((asset["schema"], asset["required"], asset["bytes"], asset["records"]),
                         ("sli.guide-supplement/1", False, len(files[asset["path"]]), 1))
        self.assertTrue(asset["path"].startswith("v1/assets/guide_supplement/"))
        self.assertIn("guide_supplement", manifest["capabilities"])
        self.assertEqual(manifest["rights"]["epg_programmes"], "not_published")
        self.assertIn("not_a_licence", manifest["rights"]["guide_supplement"])
        without, _ = feed.build_feed(self.store, now=NOW, private=True, guides=False)
        self.assertNotIn("guide_supplement", without["capabilities"])

    def test_the_switch_and_an_expired_file(self):
        self.refresh()
        self.assertEqual(len(gs.assets(self.store, self.store.config(), NOW)), 1)
        self.assertEqual(gs.assets(self.store, self.store.config(), NOW + timedelta(hours=49)), [])
        self.store.configure({"publish_guide_supplement": False})
        self.assertEqual(gs.assets(self.store, self.store.config(), NOW), [])

    def test_a_new_file_only_when_something_changed(self):
        self.refresh()
        first = self.store.snapshot("guide-supplement:GB")["data"]
        self.refresh(NOW + timedelta(hours=8))                # only eight more hours at the far end
        self.assertEqual(self.store.snapshot("guide-supplement:GB")["data"], first)
        self.refresh(NOW + timedelta(hours=19))               # the file reaches less than 30 hours ahead
        self.assertEqual(self.made(), 2)
        self.refresh(NOW + timedelta(hours=20), title="Changed")
        self.assertEqual(self.made(), 3)

    def test_a_change_counts_when_it_is_near(self):
        def document(title, hours, now=NOW):
            stamp = lambda when: when.isoformat().replace("+00:00", "Z")
            first = int(NOW.timestamp()) + 3600
            return {"from_utc": stamp(now), "to_utc": stamp(now + timedelta(hours=48)), "channels": [{"service": "s", "names": ["S"], "programmes": [
                [first, 60, "Soon", "text"], [first + hours * 3600, 60, title]]}]}
        self.assertFalse(gs.changed(document("A", 30), document("B", 30)))
        self.assertTrue(gs.changed(document("A", 10), document("B", 10)))
        self.assertTrue(gs.changed(None, document("A", 10)))

    def test_at_most_four_a_day(self):
        for n in range(7):
            self.refresh(NOW + timedelta(hours=n), title="Version %d" % n)
        self.assertEqual(self.made(), 4)
        self.refresh(NOW + timedelta(hours=25), title="Next day")
        self.assertIn("Next day", self.store.snapshot("guide-supplement:GB")["data"]["json"])

    def test_a_failure_keeps_the_last_file(self):
        self.refresh()
        with patch.object(gs, "build", side_effect=ValueError("x")), self.assertLogs("sportsliveinfo", "ERROR"):
            self.assertIsNone(self.refresh())
        self.assertEqual(len(gs.assets(self.store, self.store.config(), NOW)), 1)
        self.assertEqual(self.store.recent_jobs(1, provider="guide-supplement")[0]["state"], "failed")

    def test_matches_are_published_when_the_guide_files_cannot_be_uploaded(self):
        self.refresh(datetime.now(timezone.utc))
        self.store.configure({"setup_complete": True})
        engine, sent = Engine(self.store), []

        def commit(owner, repository, branch, token, manifest, files, *rest, **more):
            sent.append("guide_supplement" in manifest["capabilities"])
            if sent == [True]:
                raise RuntimeError("Could not reach GitHub while uploading feed files (URLError, 3 attempts); publish again")
            return "committed", "r1"
        now = datetime.now(timezone.utc)
        self.store.save_snapshots({"epg:epgshare_uk": guide_of({"a": "Invented Film"}, a=rows("a", start=now, count=90))})
        gs.refresh(self.store, self.store.config(), ["epgshare_uk"], now, document=DICTIONARY)
        with patch.object(engine, "_commit_feed", commit), patch.object(engine, "_private_target", return_value=("o", "r", "main", "t")):
            self.assertEqual(engine._publish_private(), "r1")
        self.assertEqual(sent, [True, False])


class NameRuleTests(unittest.TestCase):
    def test_marks_say_nothing_about_the_channel(self):
        for name, market, key in (
                ("Invented Sport 1 [MATCH TIME ONLY]", "DE", "invented sport 1"), ("DE | Invented Sport 2 [EVENTS] HD", "DE", "invented sport 2"),
                ("(SP2) US Invented Faith HD", "US", "invented faith"), ("(MX) (IZ) Invented Norte", "LATAM", "invented norte"),
                ("[M+] Invented Liga", "ES", "invented liga"), ("TRK | Invented Haber", "TR", "invented haber"),
                ("MG DE: Invented Musik 1 HD", "DE", "invented musik 1"), ("F Invented Info HD", "CA", "invented info"),
                ("F | Invented Info", "CA", "invented info"), ("CA-F | Invented Info", "CA", "invented info"),
                ("FR (C+FR) Invented Box", "FR", "invented box"), ("C+FR | Invented Box", "FR", "invented box"),
                ("C+PL | Invented Kino", "PL", "invented kino"), ("IS| Invented Sport FHD", "IS", "invented sport")):
            self.assertEqual(guide.market_key(name, market), key, name)

    def test_marks_without_a_known_country(self):
        for name in ("MG DE: Invented Musik", "CA-F | Invented Musik", "IS| Invented Musik", "C+PL | Invented Musik", "Invented Musik [EVENTS]"):
            self.assertEqual(guide.normalized_name(name), "invented musik", name)

    def test_names_that_only_look_like_marks(self):
        self.assertEqual(guide.market_key("F Invented Info", "GB"), "f invented info")
        self.assertEqual(guide.market_key("F1 Invented", "CA"), "f1 invented")
        self.assertEqual(guide.normalized_name("Is Invented"), "is invented")
        self.assertEqual(guide.normalized_name("Trk Invented"), "trk invented")
        self.assertTrue(guide.normalized_name("[EVENTS]"))

    def test_team_channels_keep_their_team_with_the_marks(self):
        for name, team in (("(SP2) US NBA Miami Heat", "miami heat"), ("NHL | St. Louis Blues [EVENTS]", "st louis blues"),
                           ("MLB Toronto Blue Jays [MATCH TIME ONLY]", "toronto blue jays"), ("NFL Buffalo Bills HD [EVENTS]", "buffalo bills")):
            self.assertEqual(club_channels.club_of(name)["names"][0], team, name)
        self.assertIn("lake city", club_channels.club_of("LAKE CITY F.C [MATCH-TIME ONLY]")["names"])
        for name in ("NBA League Pass 4 [EVENTS]", "NHL Network [EVENTS]", "MLB 03 [MATCH TIME ONLY]"):
            self.assertIsNone(club_channels.club_of(name), name)

    def test_a_bein_letter_is_not_a_country(self):
        for name in ("beIN Sports 1 (G)", "beIN Sports 2 (N)", "beIN Sports 3 (F)"):
            for market in ("GB", "FR", "TR", "US", "AU"):
                self.assertIsNone(dictionary.registry_service(name, market), name)
                self.assertIsNone(gs.Names(DICTIONARY).service(name, market), name)

    def test_the_marks_are_published_as_data(self):
        marks = feed.channels_document()["normalisation"]["name_marks"]
        self.assertEqual((marks["anywhere"], marks["leading"]), (list(guide.NAME_MARKS), list(guide.NAME_PREFIXES)))
        self.assertIn("CA", marks["leading_by_market"])

    def test_this_countrys_own_channel_wins_over_another_countrys_id(self):
        resolver = dictionary.Resolver({"channels": [channel("SPOTV.id", "SPOTV", "ID"), channel("SPOTV2.id", "SPOTV 2", "ID")]})
        def read(name, tvg, category="MY | Sports"):
            row = coverage.reconcile_channel({"category": category, "name": name, "tvg_id": tvg}, resolver=resolver)
            return row["identity"], row["identity_method"]
        self.assertEqual(read("MY | SPOTV FHD", "SPOTV.id"), ("my.spotv", "name_over_id"))
        self.assertEqual(read("MY | SPOTV 2 HD", "SPOTV2.id"), ("my.spotv.2", "name_over_id"))
        self.assertEqual(read("MY | SPOTV FHD", "SPOTV.my")[0], "my.spotv")


if __name__ == "__main__":
    unittest.main()
