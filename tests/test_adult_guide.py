"""The guide file of adult stations (contract 4.11, private feed only). Every station and title here is invented and harmless."""
import json
import logging
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sportsliveinfo import adult_guide as ag, dictionary, feed, guide_supplement as gs, server, storage
from sportsliveinfo.engine import Engine

NOW = datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc)
CHANNELS = """id,name,alt_names,network,owners,country,categories,is_nsfw,launched,closed,replaced_by,website
VelvetTV.nl,Velvet TV,Old Velvet,,,NL,xxx,TRUE,,,,
LanternXXX.nl,Lantern XXX,,,,NL,xxx,TRUE,,,,
LanternTV.nl,Lantern TV,,,,NL,xxx,TRUE,,,,
MeadowTV.us,Meadow TV,,,,US,xxx,TRUE,,,,
MeadowTVEurope.nl,Meadow TV Europe,,,,NL,xxx,TRUE,,,,
Harbour.si,Harbour,,,,SI,xxx,TRUE,,,,
Thimble.si,Thimble,,,,SI,xxx,TRUE,,,,
QuietLake.cz,Quiet Lake,,,,CZ,,TRUE,,,,
GoneLake.cz,Gone Lake,,,,CZ,xxx,TRUE,,2020-01-01,,
MarkedKids.us,Marked Kids,,,,US,kids,TRUE,,,,
Harbour.us,Harbour,,,,US,general,FALSE,,,,
InventedFilm.uk,Invented Film,,,,UK,movies,FALSE,,,,
"""
DIRECTORY = ag.directory(CHANNELS)
DOCUMENT = {"channels": [{"id": "InventedFilm.uk", "name": "Invented Film", "country": "UK", "categories": ["movies"],
                          "feeds": [{"id": "SD", "name": "SD", "main": True}]}]}


def rows(channel_id, start=NOW - timedelta(minutes=30), count=40, minutes=90, title="Walk %d", **more):
    out = []
    for n in range(count):
        begins = start + timedelta(minutes=minutes * n)
        out.append(dict({"channel_id": channel_id, "start_utc": begins.isoformat(), "end_utc": (begins + timedelta(minutes=minutes)).isoformat(),
                         "title": title % n if "%d" in title else title, "subtitle": "", "description": "", "categories": []}, **more))
    return out


def guide_of(channels, **schedules):
    return {"channels": channels, "programmes": [row for cid in channels for row in schedules.get(cid, rows(cid))]}


def make(guides, **more):
    """({service: channel}, report row, the reader) of the adult file."""
    reader = ag.Reader(DIRECTORY, NOW, {"InventedFilm.uk"})
    for name, guide in guides.items():
        reader.read(name, guide)
    made = reader.file(**more)
    return {c["service"]: c for c in made[1]["channels"]} if made else {}, made and made[2], reader


class DirectoryTests(unittest.TestCase):
    def test_the_stations_and_the_names_others_have_too(self):
        ids = [station["id"] for station in DIRECTORY["stations"]]
        self.assertIn("QuietLake.cz", ids)
        for other in ("GoneLake.cz", "MarkedKids.us", "Harbour.us", "InventedFilm.uk"):
            self.assertNotIn(other, ids)
        self.assertEqual(DIRECTORY["shared"], ["harbour"])

    def test_the_public_dictionary_stays_without_them(self):
        document = dictionary.build_document(CHANNELS, "channel,id,name,alt_names,is_main,broadcast_area\n", "", dictionary.REGIONS)
        self.assertEqual({channel["id"] for channel in document["channels"]}, {"Harbour.us", "InventedFilm.uk"})

    def test_made_from_the_same_download(self):
        with tempfile.TemporaryDirectory() as folder:
            store, asked = storage.Store(Path(folder) / "sli.db"), []
            many = CHANNELS + "".join("Other%d.uk,Other %d,,,,UK,,FALSE,,,,\n" % (n, n) for n in range(1000))

            def fetch(url, headers, max_bytes, response_headers):
                asked.append(dict(headers))
                response_headers["ETag"] = "e"
                return None if headers else (many if url == dictionary.CHANNELS_URL else "code,countries,channel,id\n").encode()
            self.assertEqual(dictionary.refresh(store, now=NOW, fetch=fetch), "updated")
            self.assertIsNone(store.snapshot(ag.DIRECTORY))
            public = store.snapshot("channel-dictionary")["data"]["document"]
            also = (ag.DIRECTORY, ag.directory)
            self.assertEqual(dictionary.refresh(store, now=NOW, fetch=fetch, also=also), "updated")     # once in full, although fresh
            self.assertEqual(store.snapshot("channel-dictionary")["data"]["document"], public)
            self.assertEqual(len(store.snapshot(ag.DIRECTORY)["data"]["stations"]), len(DIRECTORY["stations"]))
            self.assertEqual(len(asked), 6)
            self.assertEqual(dictionary.refresh(store, now=NOW, fetch=fetch, also=also), "fresh")
            self.assertEqual(dictionary.refresh(store, now=NOW + timedelta(days=2), fetch=fetch, also=also), "unchanged")
            self.assertEqual(len(store.snapshot(ag.DIRECTORY)["data"]["stations"]), len(DIRECTORY["stations"]))


class NameTests(unittest.TestCase):
    def setUp(self):
        self.stations = ag.Stations(DIRECTORY)

    def names(self, *published):
        return self.stations.names(published)

    def test_every_other_spelling(self):
        names = self.names("VelvetTV.nl")["VelvetTV.nl"]
        self.assertEqual(names[:2], ["Velvet TV", "Old Velvet"])
        self.assertLessEqual({"Velvet", "Velvet Channel", "Velvet Europe", "Velvet TV Europe", "Velvet XXX"}, set(names))

    def test_the_us_and_the_european_station(self):
        found = self.names("MeadowTV.us", "MeadowTVEurope.nl")
        self.assertEqual(found["MeadowTVEurope.nl"][:2], ["Meadow TV Europe", "Meadow Europe"])
        for name in ("Meadow TV", "Meadow"):
            self.assertIsNone(self.stations.owner(gs.reader_key(name)))
            self.assertNotIn(name, found["MeadowTV.us"] + found["MeadowTVEurope.nl"])

    def test_the_plain_station_and_its_xxx_sister(self):
        both = self.names("LanternTV.nl", "LanternXXX.nl")
        self.assertIn("Lantern", both["LanternTV.nl"])
        self.assertIn("Lantern XXX", both["LanternXXX.nl"])
        self.assertNotIn("Lantern", both["LanternXXX.nl"])
        self.assertNotIn("Lantern XXX", both["LanternTV.nl"])
        # Without the sister in the file the TV would read "Lantern XXX" as "Lantern".
        alone = self.names("LanternTV.nl")["LanternTV.nl"]
        self.assertNotIn("Lantern", alone)
        self.assertIn("Lantern TV", alone)

    def test_no_two_stations_share_a_name(self):
        found = self.names(*self.stations.by_id)
        keys = [gs.reader_key(name) for names in found.values() for name in names]
        self.assertEqual(len(keys), len(set(keys)))


class IdentityTests(unittest.TestCase):
    def found(self, cid, name, source="epgshare_pl", adult=False):
        return ag.Stations(DIRECTORY).identify(source, cid, name, lambda: adult, {"InventedFilm.uk"})

    def test_any_country_lists_them(self):
        for source in ("epgshare_pl", "epgshare_cz", "epgshare_ro", "pt_m3upt", "iptv_epg_ru"):
            self.assertEqual(self.found("x", "Velvet TV HD", source), "VelvetTV.nl", source)

    def test_a_name_that_says_little_needs_more(self):
        self.assertIsNone(self.found("x", "Thimble"))
        self.assertEqual(self.found("x", "Thimble", adult=True), "Thimble.si")
        self.assertEqual(self.found("Thimble.si", "Thimble"), "Thimble.si")
        self.assertIsNone(self.found("x", "Harbour"))                                # an ordinary channel has this name too
        self.assertEqual(self.found("x", "Harbour", adult=True), "Harbour.si")

    def test_the_guides_id_must_agree(self):
        self.assertEqual(self.found("MeadowTVEurope.nl@HD", "Meadow TV"), "MeadowTVEurope.nl")
        self.assertIsNone(self.found("VelvetTV.nl", "Lantern TV"))
        self.assertIsNone(self.found("InventedFilm.uk", "Velvet TV"))
        self.assertIsNone(self.found("VelvetTV.nl@Plus1", "Velvet TV"))
        self.assertEqual(self.found("VelvetTV.fr", "VelvetTV.fr"), "VelvetTV.nl")     # the id shown as the name

    def test_what_is_left_out(self):
        for name in ("Meadow TV", "Velvet TV +1", "Velvet TV UHD", "Velvet Gold", "Invented Film", ""):
            self.assertIsNone(self.found("x", name, adult=True), name)


class ListingTests(unittest.TestCase):
    def test_a_file(self):
        found, report, _ = make({"epgshare_pl": guide_of({"a": "Velvet TV HD", "b": "Nobody Knows", "c": "Invented Film"})})
        self.assertEqual(list(found), ["VelvetTV.nl"])
        self.assertEqual(found["VelvetTV.nl"]["programmes"][0], [int((NOW - timedelta(minutes=30)).timestamp()), 90, "Walk 0"])
        self.assertEqual((report["channels"], report["programmes"]), (1, len(found["VelvetTV.nl"]["programmes"])))

    def test_one_title_all_day_is_no_schedule(self):
        for title in ("Night programme", "Velvet TV"):
            varied = [dict(row, description="Part %d" % n) for n, row in enumerate(rows("a", title=title))]
            self.assertEqual(make({"epgshare_pl": guide_of({"a": "Velvet TV"}, a=varied)})[0], {}, title)
        mostly = [dict(row, title="Night programme") if n % 5 else row for n, row in enumerate(rows("a"))]
        self.assertEqual(make({"epgshare_pl": guide_of({"a": "Velvet TV"}, a=mostly)})[0], {})

    def test_guides_that_contradict(self):
        velvet = {"a": "Velvet TV"}
        other = guide_of(velvet, a=rows("a", start=NOW + timedelta(minutes=10), title="Other %d"))
        found, _, reader = make({"epgshare_pl": guide_of(velvet), "pt_m3upt": other})
        self.assertEqual((found, len(reader.found["VelvetTV.nl"])), ({}, 2))
        found, report, _ = make({"epgshare_pl": guide_of(velvet), "pt_m3upt": other, "es_doblem": guide_of(velvet)})
        self.assertEqual(found["VelvetTV.nl"]["programmes"][0][2], "Walk 0")
        self.assertNotIn("pt_m3upt", report["sources"])

    def test_a_feed_some_hours_apart_is_another_feed(self):
        def listed(**more):
            return gs.listings(rows("a", count=60, minutes=60, **more), "x", NOW, NOW + gs.WINDOW)
        here, later = listed(), listed(start=NOW + timedelta(minutes=90))
        self.assertEqual(gs.agreement(here, later), 1.0)                               # starts alone do not tell
        self.assertEqual(ag.same_hours(here, later), 0.0)
        self.assertEqual(ag.same_hours(here, listed()), 1.0)
        self.assertEqual(ag.same_hours(here, listed(title="Spacer %d")), 0.0)          # translated, and every hour looks alike
        uneven = [[row[0] + n * n % 50 * 60, 30, row[2]] for n, row in enumerate(here)]
        self.assertEqual(ag.same_hours(uneven, [[row[0], 30, "Other " + row[2]] for row in uneven]), 1.0)

    def test_a_guide_others_contradict_is_not_believed_alone(self):
        self.assertEqual(make({"epgshare_pl": guide_of({"a": "Velvet TV"})}, doubtful={"epgshare_pl"})[0], {})

    def test_the_size_limit(self):
        guides = {"epgshare_pl": guide_of({"a": "Velvet TV", "b": "Lantern TV"}, a=rows("a", description="word " * 60),
                                          b=rows("b", count=20, description="word " * 60))}
        with patch.object(gs, "MAX_BYTES", 1900):
            found, report, _ = make(guides)
        self.assertEqual((list(found), report["left_out"]["file_full"], report["text_limit"]), (["VelvetTV.nl"], 1, 0))
        self.assertLessEqual(report["bytes"], 1900)

    def test_a_failure_says_no_title(self):
        with patch.object(gs, "listings", side_effect=ValueError("Walk 3")), self.assertLogs("sportsliveinfo", "ERROR") as logs:
            found, _, reader = make({"epgshare_pl": guide_of({"a": "Velvet TV"})})
        self.assertEqual((found, reader.failed), ({}, "ValueError"))
        self.assertNotIn("Walk", "".join(logs.output))


class PublishingTests(unittest.TestCase):
    GUIDE = {"a": "Velvet TV", "b": "Invented Film"}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name) / "sli.db")
        self.store.configure({"private_feed": {"owner": "o", "repository": "r", "branch": "main", "enabled": True}})
        self.store.save_snapshots({"sports": {"events": [], "generated_at": NOW.isoformat()}, ag.DIRECTORY: DIRECTORY,
                                   "epg:epgshare_uk": guide_of(self.GUIDE, a=rows("a", title="Secret walk %d"))})

    def refresh(self, now=NOW):
        conf = self.store.config()
        return gs.refresh(self.store, conf, ["epgshare_uk"], now, document=DOCUMENT, adult=ag.reader(self.store, conf, now, DOCUMENT))

    def kinds(self, **more):
        manifest, files = feed.build_feed(self.store, now=NOW, **more)
        return {a["kind"]: (a, files[a["path"]]) for a in manifest["assets"] if a["kind"].startswith("guide_supplement")}, files

    def test_only_in_the_private_feed(self):
        before = feed.build_feed(self.store, now=NOW)
        with patch.object(logging.getLogger("sportsliveinfo"), "handle") as logged:
            self.refresh()
        logged.assert_not_called()
        after = feed.build_feed(self.store, now=NOW)
        self.assertEqual(json.dumps(before[0], sort_keys=True), json.dumps(after[0], sort_keys=True))
        self.assertEqual(before[1], after[1])
        self.assertNotIn(b"Velvet", b"".join(after[1].values()))
        private, files = self.kinds(private=True)
        asset, data = private["guide_supplement:ADULT"]
        document = json.loads(data)
        self.assertEqual((asset["schema"], asset["required"], asset["market"], asset["records"]), (gs.SCHEMA, False, "ADULT", 1))
        self.assertEqual((document["market"], [c["service"] for c in document["channels"]]), ("ADULT", ["VelvetTV.nl"]))
        self.assertIn(b"Secret walk", data)
        for path, other in files.items():                 # no other asset names the station as one of the database's
            self.assertTrue(path == asset["path"] or b"VelvetTV.nl" not in other, path)
        job = self.store.recent_jobs(1, provider=ag.JOB)[0]
        self.assertRegex(job["details"], r"^1 stations, \d+ programmes$")

    def test_the_switch(self):
        self.refresh()
        self.store.configure({"publish_adult_guide": False})
        self.assertEqual(list(self.kinds(private=True)[0]), ["guide_supplement:GB"])
        self.assertIsNone(ag.reader(self.store, self.store.config(), NOW))
        self.refresh()
        self.assertEqual(list(self.kinds(private=True)[0]), ["guide_supplement:GB"])
        self.store.configure({"publish_adult_guide": True, "publish_guide_supplement": False})
        self.assertEqual(self.kinds(private=True)[0], {})
        self.assertIsNone(ag.reader(self.store, self.store.config(), NOW))

    def test_the_settings_page_has_the_switch_and_numbers_only(self):
        self.refresh()
        page = SimpleNamespace(store=self.store, _form=lambda action, form: form)
        for on in (True, False):
            self.store.configure({"publish_adult_guide": on})
            card = server.UI._standings_card(page, self.store.config())
            self.assertIn('name="adult_guide" value="on" %s>' % ("checked" if on else ""), card)
            self.assertIn("1 stations", card)
            self.assertNotIn("Velvet", card)
            self.assertNotIn("walk", card)

    def test_the_countries_files_stay_byte_for_byte(self):
        guide = self.store.snapshot("epg:epgshare_uk")["data"]
        without, report = gs.build(["epgshare_uk"], lambda name: guide, NOW, document=DOCUMENT)
        reader = ag.reader(self.store, self.store.config(), NOW, DOCUMENT)
        with_it, other = gs.build(["epgshare_uk"], lambda name: guide, NOW, document=DOCUMENT, also=reader.read)
        self.assertEqual((without, report), (with_it, other))
        self.refresh()
        kept = self.store.snapshot("guide-supplement:GB")["data"]["json"]
        self.assertEqual(kept.encode(), without["GB"][0])

    def test_a_failure_keeps_the_countries_files_and_the_last_one(self):
        self.refresh()
        with patch.object(ag, "repeated", side_effect=ValueError("x")), self.assertLogs("sportsliveinfo", "ERROR"):
            self.assertIsNotNone(self.refresh(NOW + timedelta(hours=1)))
        self.assertEqual(set(self.kinds(private=True)[0]), {"guide_supplement:GB", "guide_supplement:ADULT"})
        self.assertEqual([self.store.recent_jobs(1, provider=p)[0]["state"] for p in (ag.JOB, gs.REPORT)], ["failed", "ok"])

    def test_the_engine_makes_it(self):
        now = datetime.now(timezone.utc)
        self.store.configure({"epg": dict(self.store.config()["epg"], epgshare_uk=True)})
        self.store.save_snapshots({"channel-dictionary": {"document": DOCUMENT}, "epg:epgshare_uk": guide_of(self.GUIDE, a=rows("a", start=now))})
        Engine(self.store)._refresh_guide_supplement()
        self.assertEqual(len(json.loads(self.store.snapshot("guide-supplement:ADULT")["data"]["json"])["channels"]), 1)


if __name__ == "__main__":
    unittest.main()
