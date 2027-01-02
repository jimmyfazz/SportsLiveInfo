"""0.3.74: America's local stations by call sign, and the British names. Every station, programme and city is invented; no network."""
import gzip
import io
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed, guide_supplement as gs, providers, storage, us_stations as us
from sportsliveinfo.guide import market_key

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
ABC = ["KAA" + c for c in "ABCDEFGH"]
NBC = ["WBB" + c for c in "ABCDEFGH"]


def xml(channels):
    """A guide: {channel id: [title per hour]}."""
    rows = []
    for cid, titles in channels.items():
        rows.append('<channel id="%s"><display-name>%s</display-name></channel>' % (cid, cid))
        for hour, title in enumerate(titles):
            at = NOW + timedelta(hours=hour)
            rows.append('<programme start="%s +0000" stop="%s +0000" channel="%s">\n<title lang="en">%s</title><desc>About.</desc></programme>'
                        % (at.strftime("%Y%m%d%H%M%S"), (at + timedelta(hours=1)).strftime("%Y%m%d%H%M%S"), cid, title))
    return ("<?xml version='1.0'?><tv>" + "\n".join(rows) + "</tv>").encode()


def day(network, sign, own=6):
    """Network programmes, and a few of the station's own."""
    return ["%s Show %d" % (network, hour) if hour % 4 else "%s Local %d" % (sign, hour) for hour in range(60)]


def stations():
    found = {sign + "-DT.us_locals1": day("Alpha", sign) for sign in ABC}
    found.update({sign + "-DT.us_locals1": day("Beta", sign) for sign in NBC})
    found["KAAA-DT2.us_locals1"] = ["Second Channel %d" % hour for hour in range(60)]
    found["KZZZ-DT.us_locals1"] = ["Own %d" % hour for hour in range(60)]                # shows no network
    found["KAAH-LD.us_locals1"] = day("Beta", "KAAHLD")
    found["WCCC-LD.us_locals1"] = day("Beta", "WCCCLD")
    return found


def document():
    def channel(cid, signs):
        return {"id": cid, "name": cid, "country": "US", "feeds": [{"id": "East", "name": "East"}] + [{"id": s, "name": s} for s in signs]}
    return {"channels": [channel("ABC.us", ABC + ["KZZZDT", "WBBA"]), channel("NBC.us", [s + "DT" for s in NBC] + ["KAAHLD", "WCCCLD"])]}


def read(channels):
    return us.read(io.BytesIO(xml(channels)), NOW, NOW + us.KEEP)


class ReadingTests(unittest.TestCase):
    def test_main_channels_only(self):
        found = read(stations())
        self.assertEqual(found["KAAA"][1], [int(NOW.timestamp()) + 3600, 60, "Alpha Show 1"])
        self.assertIn("KAAHLD", found)
        self.assertFalse(any("Second" in row[2] for rows in found.values() for row in rows))

    def test_small_pieces_give_the_same(self):
        raw = xml(stations())
        self.assertEqual(us.read(io.BytesIO(raw), NOW, NOW + us.KEEP, piece=700), read(stations()))

    def test_times_with_an_offset(self):
        seen = {}
        self.assertEqual(us._seconds("20270102070000 -0500", seen), int(NOW.timestamp()))
        self.assertEqual(us._seconds("20270102133000 +0130", seen), int(NOW.timestamp()))
        self.assertIsNone(us._seconds("soon", seen))

    def test_too_large_or_damaged(self):
        with self.assertRaises(ValueError):
            us.read(io.BytesIO(xml(stations())), NOW, NOW + us.KEEP, max_expanded=1000)
        with self.assertRaises(ValueError):
            us.read(io.BytesIO(b"x" * 9000), NOW, NOW + us.KEEP, piece=1000)

    def test_two_channels_under_one_call_sign(self):
        self.assertNotIn("KAAA", read({"KAAA-DT.us_locals1": day("Alpha", "a"), "KAAA.us_locals1": day("Beta", "b")}))


class NetworkTests(unittest.TestCase):
    def test_the_schedule_decides(self):
        found = us.carried(read(stations()), us.claims(document()))
        self.assertEqual({found[s] for s in ABC}, {"abc"})
        self.assertEqual({found[s] for s in NBC}, {"nbc"})               # the database also gives WBBA to ABC
        self.assertEqual(found["KAAHLD"], "nbc")
        self.assertNotIn("KZZZ", found)

    def test_a_network_known_by_few_stations_shows_nothing(self):
        self.assertEqual(us.carried(read({k: v for k, v in stations().items() if k[:4] in ABC[:3]}), us.claims(document())), {})

    def big(self, newsroom=3):
        """24 stations of each of two networks; five programmes are on all of a network's own."""
        def titles(network, sign, own):
            marks = ["%s Mark %d" % (network, n) for n in range(5)]
            return marks + ["%s Show %d" % (network, n) if (n + ord(sign)) % 5 else "%s Film %d" % (sign, n) for n in range(own)] + ["%s News %d" % (sign, n) for n in range(50 - own)]
        letters = "ABCDEFGHIJKLMNOPQRSTUVWX"
        guide = {"KA%sA-DT.us_locals1" % c: titles("Alpha", c, 40) for c in letters}
        guide.update({"WB%sB-DT.us_locals1" % c: titles("Beta", c, 40) for c in letters})
        guide["KNEW-DT.us_locals1"] = ["KNEW News %d" % n for n in range(50)] + ["Alpha Mark %d" % n for n in range(4)]
        guide["KONE-DT.us_locals1"] = ["KONE News %d" % n for n in range(50)] + ["Alpha Mark 1", "Alpha Mark 2"]
        guide["KTWO-DT.us_locals1"] = (["KTWO News %d" % n for n in range(40)] + ["Alpha Mark %d" % n for n in range(4)]
                                       + ["Beta Mark %d" % n for n in range(3)])
        doc = {"channels": [{"id": cid, "feeds": [{"id": s} for s in signs]} for cid, signs in
                            (("ABC.us", ["KA%sA" % c for c in letters] + ["KTWO"]), ("NBC.us", ["WB%sB" % c for c in letters]))]}
        return read(guide), us.claims(doc)

    def test_a_station_of_mostly_local_news_is_told_by_what_all_others_have(self):
        found = us.carried(*self.big())
        self.assertEqual((found["KAAA"], found["WBAB"]), ("abc", "nbc"))
        self.assertEqual(found.get("KNEW"), "abc")                    # four of the five, and no others
        self.assertNotIn("KONE", found)                               # two of the five
        self.assertNotIn("KTWO", found)                               # and another network's

    def test_few_marks_need_the_database_as_well(self):
        titles = {"K%d" % n: {"m1", "m2", "m3"} for n in range(20)}
        titles.update(KNOW={"m1", "m2", "m3"}, KNOT={"m1", "m2", "m3"})
        known = {"K%d" % n: "abc" for n in range(20)}
        claimed = dict({sign: {"abc"} for sign in known}, KNOW={"abc"})
        found = us._by_fingerprint(titles, known, claimed)
        self.assertEqual((found.get("KNOW"), found.get("KNOT")), ("abc", None))


class NameTests(unittest.TestCase):
    """What a TV does: the published rules on the normalised name, then an exact service name."""
    def setUp(self):
        held = {"stations": {s: {"network": n, "rows": []} for s, n in
                             [(s, "abc") for s in ABC] + [(s, "nbc") for s in NBC] + [("KAAHLD", "nbc"), ("WCCCLD", "nbc")]}}
        listed = set(held["stations"])
        self.names = {name: us.service_of(one["network"], sign) for sign, one in held["stations"].items()
                      for name in us._names(sign, one["network"], listed)}

    def find(self, name):
        key = market_key(name, "US")
        for pattern, target in us.RULES:
            service = self.names.get(re.sub(pattern, target, key, count=1)) if re.search(pattern, key) else None
            if service:
                return service

    def test_found(self):
        for name, service in (("US ABC 7 (KAAA) Inventown", "us.abc.kaaa"), ("US ABC7 (KAAB-DT) Inventown", "us.abc.kaab"),
                              ("US ABC (KAAC - Inventown, XX)", "us.abc.kaac"), ("US NBC 4/12 (WBBA) New Inventown HD", "us.nbc.wbba"),
                              ("US NBC (KAAH-LD) Inventown", "us.nbc.kaahld"), ("US NBC 9 (WCCC) Inventown", "us.nbc.wcccld"),
                              ("US Inventown, XX KAAA ABC 7", "us.abc.kaaa"), ("US St. Inventown, KAAB-DT ABC 12", "us.abc.kaab"),
                              ("US New Inventown, XX WBBADT NBC 4", "us.nbc.wbba"), ("US ABC (KAAC -Inventown, XX)", "us.abc.kaac"),
                              ("US ABC (KAAD Inventown)", "us.abc.kaad"), ("CA ABC 7 (KAAA) Inventown", "us.abc.kaaa")):
            self.assertEqual(self.find(name), service, name)

    def test_not_found(self):
        for name in ("US NBC 7 (KAAA) Inventown",            # the station carries another network
                     "US ABC 7 (KAAA-DT2) Inventown", "US ABC 7.2 (KAAA) 7.2 Inventown", "US ABC 7 Inventown", "US ABC (WEST)",
                     "US ABC 7 (KAAZ) Inventown", "US ABC News (KAAA) Inventown", "US ABC 8 (KAAH-LD) Inventown",
                     "US Inventown, XX KAAA NBC 7", "US Inventown, XX KAAA-D2 ABC 7", "US Inventown, XX KAAA ABC 7.2",
                     "US Inventown, XX KAAA ABC 7 News", "US NBC (WBBA ld)", "US ABC (KAAH LD)", "US ABC 7 (KAAA-D2) Inventown", "US ABC 7 (KAAA DT3 Inventown)", "US Inventown KAAA ABC 7"):
            self.assertIsNone(self.find(name), name)

    def test_labels(self):
        self.assertEqual([us._label(*one) for one in (("abc", "KAAA"), ("nbc", "KAAHLD"), ("nbc", "WHOLD"), ("telemundo", "WHO"))],
                         ["ABC (KAAA)", "NBC (KAAH-LD)", "NBC (WHO-LD)", "Telemundo (WHO)"])

    def test_the_large_file_may_take_longer_than_other_requests(self):
        with providers.deadline_scope(us.DEADLINE, request=us.DEADLINE):
            self.assertGreater(providers._request_deadline().remaining(), providers.REQUEST_DEADLINE + 60)
        with providers.deadline_scope(us.DEADLINE):
            self.assertLessEqual(providers._request_deadline().remaining(), providers.REQUEST_DEADLINE)

    def test_a_low_power_station_needs_its_mark_beside_a_full_one(self):
        self.assertEqual(us._names("KAAHLD", "nbc", {"KAAHLD", "KAAH"}), ["nbc kaah ld"])
        self.assertEqual(us._names("WCCCLD", "nbc", {"WCCCLD"}), ["nbc wccc ld", "nbc wccc"])
        self.assertEqual(us._names("WHOLD", "nbc", {"WHOLD", "WHO"}), ["nbc who ld"])


class PublishingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name) / "sli.db")
        self.store.configure({"private_feed": {"owner": "o", "repository": "r", "branch": "main", "enabled": True}})
        self.store.save_snapshots({"sports": {"events": [], "generated_at": NOW.isoformat()}})
        self.asked = []
        more = {"K%s%s%s-DT.us_locals1" % (a, b, c): day("Alpha", a + b + c) for a in "CD" for b in "AB" for c in "ABCDE"}
        self.guide = gzip.compress(xml(dict(stations(), **more)))

    def fetch(self, url, max_bytes):
        self.asked.append(url)
        return self.guide

    def refresh(self, now=NOW):
        return us.refresh(self.store, self.store.config(), now, document(), fetch=self.fetch)

    def test_once_a_day_and_20_hours_ahead(self):
        self.assertEqual(self.refresh(), "ok")
        self.assertEqual(self.refresh(NOW + timedelta(hours=8)), "fresh")
        self.assertEqual(self.refresh(NOW + timedelta(hours=21)), "ok")
        self.assertEqual(self.asked, [us.URL] * 2)
        rows = {e["service"]: e for e in us.entries(self.store, self.store.config(), NOW + timedelta(hours=21))}["us.abc.kaaa"]["programmes"]
        self.assertEqual((len(rows), len(rows[0])), (20, 3))

    def test_a_new_proof_reads_the_guide_again_at_once(self):
        self.refresh()
        held = dict(self.store.snapshot(us.SNAPSHOT)["data"])
        del held["proof"]                                     # as an earlier version saved it
        self.store.save_snapshot(us.SNAPSHOT, held)
        self.assertEqual(self.refresh(NOW + timedelta(hours=8)), "ok")
        self.assertEqual(self.refresh(NOW + timedelta(hours=9)), "fresh")

    def test_a_failure_keeps_the_last(self):
        self.refresh()
        self.guide = b"not a guide"
        self.assertIsNone(self.refresh(NOW + timedelta(hours=21)))
        self.assertTrue(us.entries(self.store, self.store.config(), NOW + timedelta(hours=2)))
        self.assertEqual(self.store.recent_jobs(1, provider=us.JOB)[0]["state"], "failed")

    def test_only_in_the_private_feed(self):
        before = feed.build_feed(self.store, now=NOW)
        self.refresh()
        self.store.save_snapshots({"epg:epgshare_us": {"channels": {}, "programmes": []}})
        conf = self.store.config()
        gs.refresh(self.store, conf, ["epgshare_us"], NOW, document=document(), stations=us.entries(self.store, conf, NOW))
        public = feed.build_feed(self.store, now=NOW)
        self.assertEqual(json.dumps(public[0], sort_keys=True), json.dumps(before[0], sort_keys=True))
        self.assertEqual(public[1], before[1])
        manifest, files = feed.build_feed(self.store, now=NOW, private=True)
        def asset(kind):
            return json.loads(files[next(a["path"] for a in manifest["assets"] if a["kind"] == kind)])
        channels = asset("channels")
        self.assertIn({"id": "us.abc.kaaa", "market": "US", "names": ["abc kaaa"], "label": "ABC (KAAA)"}, channels["services"])
        self.assertIn({"id": "FX.us", "market": "US", "names": ["fx"]}, channels["services"])
        self.assertEqual([r["replacement"] for r in channels["aliases"]["US"]][-4:], [r"\1 \2", r"\1 \2 ld", r"\1 \2 cd", r"\2 \1"])
        listed = {c["service"]: c for c in asset("guide_supplement:US")["channels"]}
        self.assertEqual(listed["us.abc.kaaa"]["names"], ["ABC (KAAA)"])
        self.assertNotIn("us.abc.kzzz", listed)

    def test_the_switch(self):
        self.refresh()
        self.store.configure({"publish_us_stations": False})
        conf = self.store.config()
        self.assertEqual((us.entries(self.store, conf, NOW), us.service_rows(self.store, conf), us.refresh(self.store, conf, NOW, document())),
                         ([], [], None))

    def test_a_station_alone_does_not_make_every_file_new(self):
        def file(start, reach):
            rows = [[int((start + timedelta(hours=h)).timestamp()), 60, "Show %s" % (start + timedelta(hours=h)).hour] for h in range(reach)]
            return {"from_utc": gs._stamp(start), "to_utc": gs._stamp(start + gs.WINDOW), "channels": [{"service": "us.abc.kaaa", "names": ["n"], "programmes": rows}]}
        self.assertFalse(gs.changed(file(NOW, 24), file(NOW + timedelta(hours=8), 24)))
        self.assertTrue(gs.changed(file(NOW, 24), file(NOW + timedelta(hours=13), 24)))


class BritishNameTests(unittest.TestCase):
    def test_parts_of_stv_central_have_stv_s_timetable(self):
        for market in ("GB", "IE"):
            chosen, spelled = {(market, "gb.stv"): {}}, {(market, "gb.stv"): ["STV"]}
            gs._also_called(chosen, spelled)
            self.assertEqual(spelled[market, "gb.stv"], ["STV", "STV East", "STV West"])


class SizeTests(unittest.TestCase):
    def test_a_full_file_keeps_descriptions_for_what_is_on_soon(self):
        start = int(NOW.timestamp())
        document = {"market": "US", "from_utc": gs._stamp(NOW), "channels": [{"service": "s%d" % c, "names": ["Invented %d" % c],
                    "programmes": [[start + 3600 * h, 60, "Show", "word " * 40] for h in range(48)]} for c in range(40)]}
        with patch.object(gs, "MAX_BYTES", 120_000):
            data, limit, dropped = gs._fitted(document)
        rows = document["channels"][0]["programmes"]
        self.assertLessEqual(len(data), 120_000)
        self.assertEqual((limit, dropped, [len(row) for row in rows]), (90, 0, [4] * 20 + [3] * 28))


class BritishTests(unittest.TestCase):
    def rows(self, cid, news="Show 3", shift=0):
        out = []
        for n in range(30):
            at = NOW + timedelta(hours=n, minutes=shift)
            out.append({"channel_id": cid, "title": news if n == 3 else "Show %d" % n, "start_utc": at.isoformat(), "end_utc": (at + timedelta(hours=1)).isoformat()})
        return out

    def build(self, source, channels, programmes):
        files, _ = gs.build([source], {source: {"channels": channels, "programmes": programmes}}.get, NOW, document={"channels": [
            {"id": "TrueCrime.uk", "name": "True Crime", "country": "UK", "feeds": [{"id": "SD", "name": "SD", "main": True}]}]})
        return {market: {c["service"]: c for c in doc["channels"]} for market, (_, doc) in files.items()}

    def test_an_english_region_shares_the_national_entry(self):
        made = self.build("uk_freeview", {"n": "BBC One", "r": "BBC One North West", "w": "BBC One Wales"},
                          self.rows("n", "BBC Regional News") + self.rows("r", "Invented Tonight") + self.rows("w", "Wales Invented"))["GB"]
        self.assertNotIn("gb.bbc.one.north.west", made)
        self.assertIn("BBC One North West", made["gb.bbc.one"]["names"])
        self.assertEqual(made["gb.bbc.one"]["programmes"][3][2], "BBC Regional News")
        self.assertEqual(made["gb.bbc.one.wales"]["programmes"][3][2], "Wales Invented")

    def test_a_region_with_hours_of_its_own_stays_apart(self):
        made = self.build("uk_freeview", {"n": "BBC One", "r": "BBC One North West"}, self.rows("n") + self.rows("r", shift=10))["GB"]
        self.assertNotIn("BBC One North West", made["gb.bbc.one"]["names"])

    def test_s4c_in_both_countries(self):
        made = self.build("uk_freeview", {"s": "S4C"}, self.rows("s"))
        self.assertIn({"id": "gb.s4c", "market": "IE", "names": ["s4c"]}, gs.short_name_rows())
        self.assertEqual(made["IE"]["gb.s4c"], made["GB"]["gb.s4c"])

    def test_names_lists_use(self):
        made = self.build("uk_freeview", {"t": "True Crime"}, self.rows("t"))["GB"]
        self.assertIn("CBS Reality", made["TrueCrime.uk"]["names"])

    def test_older_and_longer_names_of_british_channels(self):
        made = self.build("uk_freeview", {"b": "BBC One"}, self.rows("b"))["GB"]
        self.assertIn("BBC One Yorkshire & North Midlands", made["gb.bbc.one"]["names"])
        self.assertEqual([gs.ALSO_CALLED["GB"]["GREAT%s.uk" % kind] for kind in ("movies", "action", "tv")],
                         [("Sony Great! Movies",), ("Sony Great! Action",), ("Sony Great! TV",)])

    def test_other_ways_to_write_a_name(self):
        self.assertEqual(gs.word_forms("Invented Nature TV", "GB"), ["Invented Nature"])
        self.assertEqual(gs.word_forms("Nature TV", "US"), [])                  # one word says too little
        self.assertEqual(gs.word_forms("The Invented Film", "US", west=True),
                         ["The Invented Film TV", "The Invented Film Network", "Invented Film", "The Invented Film East"])

        self.assertEqual(gs.word_forms("Invented Film", "GB"), [])
        self.assertEqual(gs.word_forms("Invented Film Channel", "US"), [])

    def test_a_form_that_is_another_channel_s_name_is_not_used(self):
        def entry(cid, name, **more):
            return dict({"id": cid, "name": name, "country": "US", "feeds": [{"id": "SD", "name": "SD", "main": True}]}, **more)
        document = {"channels": [entry("InventedNature.us", "Invented Nature TV"), entry("InventedLaw.us", "Invented Law"),
                                 entry("Other.us", "Other", closed="2020-01-01", alt_names=["Invented Law Network"])]}
        files, _ = gs.build(["epgshare_us"], {"epgshare_us": {"channels": {"n": "Invented Nature TV", "l": "Invented Law"},
                            "programmes": self.rows("n") + self.rows("l")}}.get, NOW, document=document)
        names = {c["service"]: c["names"] for c in files["US"][1]["channels"]}
        self.assertIn("Invented Nature", names["InventedNature.us"])
        self.assertIn("Invented Law TV", names["InventedLaw.us"])
        self.assertNotIn("Invented Law Network", names["InventedLaw.us"])

    def test_a_guest_under_its_database_id(self):
        made = self.build("m3upt_sky", {"CGTN.cn@SD": "CGTN", "Other.cn@SD": "Other"}, self.rows("CGTN.cn@SD") + self.rows("Other.cn@SD"))["GB"]
        self.assertEqual(list(made), ["gb.cgtn"])
        self.assertEqual(made["gb.cgtn"]["names"], ["CGTN", "CGTN News"])

    def test_one_channel_only_from_a_streaming_platform(self):
        made = self.build("mjh_samsung_gb", {"GB2700013Y7": "Sky Sports Stories", "x": "True Crime"}, self.rows("GB2700013Y7") + self.rows("x"))["GB"]
        self.assertEqual(list(made), ["gb.sky.sports.stories"])


if __name__ == "__main__":
    unittest.main()
