"""sli/1 feed contract: schemas, golden fixtures, content addressing, rights and atomic publishing."""
import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "schemas" / "fixtures" / "sli-v1"
BROWSE_FIXTURES = ROOT / "schemas" / "fixtures" / "sli-v1-browse"
SCHEMAS = {"sli.manifest/1": "sli-manifest", "sli.taxonomy/1": "sli-taxonomy", "sli.channels/1": "sli-channels",
           "sli.events-day/1": "sli-events-day", "sli.today/1": "sli-today", "sli.health/1": "sli-health",
           "sli.identity/1": "sli-identity", "sli.dictionary/1": "sli-dictionary", "sli.guide-map/1": "sli-guide-map",
           "sli.live/1": "sli-live", "sli.match-details/1": "sli-match-details", "sli.standings/1": "sli-standings", "sli.fixtures/1": "sli-fixtures", "sli.channel-hints/1": "sli-channel-hints",
           "sli.sports-catalog/1": "sli-sports-catalog", "sli.browse-day/1": "sli-browse-day"}
NOW = datetime(2026, 11, 14, 14, 0, tzinfo=timezone.utc)
_spec = importlib.util.spec_from_file_location("feed_fixtures", ROOT / "tools" / "generate_feed_fixtures.py")
fixtures_tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures_tool)

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool, "null": type(None)}


def validate(value, schema, root, where="$"):
    """Minimal JSON Schema subset (type, const, enum, required, properties, items, pattern, minimum, $ref)."""
    import re
    if "$ref" in schema:
        name = schema["$ref"].split("/")[-1]
        return validate(value, root["$defs"][name], root, where)
    kinds = schema.get("type")
    if kinds:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        ok = any(isinstance(value, TYPES[k]) and not (k in ("integer", "number") and isinstance(value, bool)) for k in kinds)
        assert ok, "%s: expected %s, got %r" % (where, kinds, type(value).__name__)
    if "const" in schema:
        assert value == schema["const"], "%s: expected const %r" % (where, schema["const"])
    if "enum" in schema:
        assert value in schema["enum"], where
    if isinstance(value, str) and "pattern" in schema:
        assert re.search(schema["pattern"], value), "%s: %r !~ %s" % (where, value, schema["pattern"])
    if isinstance(value, (int, float)) and "minimum" in schema:
        assert value >= schema["minimum"], where
    if isinstance(value, dict):
        for key in schema.get("required", []):
            assert key in value, "%s: missing %s" % (where, key)
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                validate(value[key], sub, root, where + "." + key)
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            validate(item, schema["items"], root, "%s[%d]" % (where, i))


def load_schema(schema_id):
    return json.loads((ROOT / "schemas" / (SCHEMAS[schema_id] + ".schema.json")).read_text())


class GoldenFixtureContractTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((FIXTURES / "v1" / "manifest.json").read_text())

    def test_fixtures_match_current_code(self):
        manifest, files = fixtures_tool.build()
        self.assertEqual(feed._json(manifest), (FIXTURES / "v1" / "manifest.json").read_bytes(),
                         "feed changed: run tools/generate_feed_fixtures.py and update the B1 reader fixtures")
        for path, data in files.items():
            self.assertEqual(data, (FIXTURES / path).read_bytes(), path)
        self.assertEqual(fixtures_tool.matching_cases(), json.loads((FIXTURES / "matching-cases.json").read_text()))
        self.assertEqual(fixtures_tool.dictionary_cases(), json.loads((FIXTURES / "dictionary-cases.json").read_text()))
        self.assertEqual(fixtures_tool.slot_cases(), json.loads((FIXTURES / "slot-cases.json").read_text()))
        self.assertEqual(fixtures_tool.service_name_cases(), json.loads((FIXTURES / "service-name-cases.json").read_text()))
        self.assertEqual(fixtures_tool.club_cases(), json.loads((FIXTURES / "club-cases.json").read_text()))
        self.assertEqual(fixtures_tool.guide_choice_cases(), json.loads((FIXTURES / "guide-choice-cases.json").read_text()))
        self.assertEqual(fixtures_tool.reconcile_cases(), json.loads(
            (FIXTURES / "dictionary-conformance" / "reconcile-cases.json").read_text(encoding="utf-8")))
        self.assertEqual(fixtures_tool.standalone_cases(),
                         json.loads((FIXTURES / "standalone" / "expected.json").read_text(encoding="utf-8")))
        self.assertEqual(fixtures_tool.dictionary_rules(),
                         json.loads((FIXTURES / "standalone" / "dictionary-rules.json").read_text(encoding="utf-8")))
        self.assertEqual(fixtures_tool.slot_conformance_cases(),
                         json.loads((FIXTURES / "slot-conformance.json").read_text(encoding="utf-8")))
        self.assertEqual(fixtures_tool.dictionary_conformance_cases(),
                         json.loads((FIXTURES / "dictionary-conformance" / "cases.json").read_text(encoding="utf-8")))

    def test_an_asset_over_the_tv_limit_is_never_published(self):
        big = {"schema": "sli.dictionary/1", "channels": [{"id": "X%05d.uk" % i, "name": "x" * 40, "country": "UK"}
                                                           for i in range(2000)]}
        with patch.object(feed, "MAX_READER_ASSET_BYTES", 70_000), patch.object(feed, "dictionary_document",
                                                                                return_value=big):
            manifest, _files = fixtures_tool.build()
        kinds = {a["kind"] for a in manifest["assets"]}
        # 0.3.25: not dropped but published as parts, each under the cap (see tests/test_ops_hardening.py).
        self.assertTrue(any(k.startswith("dictionary:uk-eu") for k in kinds))
        self.assertIn("guide_map", kinds)
        self.assertTrue(all(a["bytes"] <= 70_000 for a in manifest["assets"]))
        with patch.object(feed, "MAX_READER_ASSET_BYTES", 1_000):
            with self.assertRaises(ValueError):                   # required: fail loudly, never publish a dead feed
                fixtures_tool.build()

    def test_matching_cases_cover_positive_and_hard_negative_identities(self):
        cases = {(c["source_id"], c["name"]): c["canonical_id"] for c in json.loads((FIXTURES / "matching-cases.json").read_text())["cases"]}
        self.assertEqual(cases[("epgshare_my", "MYS | Astro Premier League FHD")], "my.astro.premier_league")
        # Identity-bearing qualifiers resolve to their own service, never the parent or a sibling.
        self.assertEqual(cases[("farleyflex", "Sky Sports+")], "gb.sky.sports.plus")
        self.assertEqual(cases[("farleyflex", "BBC One Scotland")], "gb.bbc.one.scotland")
        self.assertEqual(cases[("mjh_sky_uk", "TNT Sports 8")], "gb.tnt.sports.8")   # UK name in a UK guide
        for negative in [("epgshare_us", "TNT Sports 8"),
                         ("epgshare_uk", "Setanta Sports 1"), ("epgtalk_sports", "Sky Sports Main Event"), ("fr_xmltv", "beIN Sports 4")]:
            self.assertIsNone(cases[negative], negative)

    def test_every_asset_validates_and_hash_verifies(self):
        validate(self.manifest, load_schema("sli.manifest/1"), load_schema("sli.manifest/1"))
        kinds = set()
        for asset in self.manifest["assets"]:
            data = (FIXTURES / asset["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), asset["sha256"], asset["path"])
            self.assertEqual(len(data), asset["bytes"])
            self.assertIn(asset["sha256"][:24], asset["path"])
            schema = load_schema(asset["schema"])
            validate(json.loads(data), schema, schema)
            kinds.add(asset["kind"].split(":")[0])
        self.assertEqual(kinds, {"taxonomy", "channels", "identity", "dictionary", "guide_map", "events", "events_extra",
                                 "today", "live", "standings", "fixtures", "health", "channel_hints"})
        guide_map = self.asset("guide_map")
        channels = {(g["source_id"], c["id"]): c for g in guide_map["guides"] for c in g["channels"]}
        self.assertEqual(channels[("epgtalk_uk", "SkySpMainEvHD.uk")]["service"], "gb.sky.sports.main_event")
        self.assertNotIn("service", channels[("epgtalk_uk", "SkySpMainEv1.uk")])     # +1 is never the base service
        self.assertNotIn("title", json.dumps(guide_map))                            # no programme text
        self.assertEqual(guide_map["service_aliases"], {"SkySportsMainEvent.uk": "gb.sky.sports.main_event"})
        self.assertEqual(sum(a["kind"].startswith("events:") for a in self.manifest["assets"]), 9)   # 8 days + history

    def test_reader_foundation_and_browse_index_are_fixture_backed(self):
        """Exercise feed-to-reader semantics without an app reader or live provider calls."""
        manifest, files = fixtures_tool.build(scores=True, browse=True)
        self.assertEqual(manifest["format"], "sli/1.8")
        self.assertEqual(feed._json(manifest), (BROWSE_FIXTURES / "v1" / "manifest.json").read_bytes())
        for path, data in files.items():
            self.assertEqual(data, (BROWSE_FIXTURES / path).read_bytes(), path)
        validate(manifest, load_schema("sli.manifest/1"), load_schema("sli.manifest/1"))
        for entry in manifest["assets"]:
            data = files[entry["path"]]
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
            schema = load_schema(entry["schema"])
            validate(json.loads(data), schema, schema)
        def browse_asset(kind):
            entry = next(a for a in manifest["assets"] if a["kind"] == kind)
            return json.loads(files[entry["path"]])
        self.assertEqual(manifest["compatibility"]["unknown_assets"], "ignore")
        self.assertEqual(manifest["rights"]["epg_programmes"], "not_published")
        day_assets = {a["date"]: browse_asset(a["kind"]) for a in manifest["assets"]
                      if a["kind"].startswith("events:") and not a.get("history")}
        extra_assets = {a["date"]: browse_asset(a["kind"]) for a in manifest["assets"]
                        if a["kind"].startswith("events_extra:")}
        all_window_ids = set()
        for day, browse in ((a["date"], browse_asset(a["kind"])) for a in manifest["assets"]
                            if a["kind"].startswith("browse:")):
            rows = day_assets.get(day, {"events": []})["events"] + extra_assets.get(day, {"events": []})["events"]
            ids = {row["id"] for row in rows}
            self.assertEqual(set(browse["ordered_event_ids"]), ids)
            self.assertEqual(browse["coverage"]["published_event_count"], len(ids))
            self.assertEqual({eid for group in browse["groups"] for eid in group["event_ids"]}, ids)
            self.assertEqual(browse["coverage"]["state"], "unknown")
            self.assertEqual(feed.browse_day_document(day, list(reversed(rows)), browse["coverage"]["state"],
                                                     browse["coverage"]["reason"]), browse)
            all_window_ids |= ids
        catalog = browse_asset("sports_catalog")
        self.assertTrue(catalog["participants"])
        self.assertTrue(catalog["competitions"])
        participants = {row["id"]: row for row in catalog["participants"]}
        self.assertTrue(all(row["alias_reviewed"] is False for row in participants.values()))
        self.assertTrue(all(row["participant_type"] == "unknown" for row in participants.values()))
        self.assertNotIn("country", json.dumps(catalog["participants"]))
        for row in (event for asset in day_assets.values() for event in asset["events"]):
            self.assertEqual(len(row.get("participant_entity_ids", [])), len(row.get("participants", [])))
            for entity_id in row.get("participant_entity_ids", []):
                if entity_id:
                    self.assertIn(entity_id, participants)
            self.assertTrue(row["competition_entity_id"].startswith("sli:competition:"))

        # Time and live semantics remain the existing canonical contract: UTC timestamps, date-only London midnight,
        # a stale/unobserved live flag is not trusted, and approved rugby scores stay attached to the live row.
        date_only = next(row for asset in day_assets.values() for row in asset["events"]
                         if row["id"] == "thesportsdb:6002")
        self.assertEqual(date_only["start_utc"], "2026-11-16T00:00:00+00:00")
        self.assertEqual(date_only["start_precision"], "date_only")
        live = browse_asset("live")["events"]
        rugby = next(row for row in live if row["id"] == "api-sports-rugby:301")
        self.assertEqual(rugby["status_normalized"], "live")
        self.assertEqual(rugby["live_until_utc"], "2026-11-14T15:05:00Z")
        self.assertEqual((rugby["score"]["home"], rugby["score"]["away"]), (17, 10))
        self.assertTrue(manifest["compatibility"]["scores"]["enabled"])

    def test_browse_ids_do_not_migrate_when_provider_ids_arrive(self):
        first = {"sport": "football", "participants": ["Example United"],
                 "participant_crests": [None]}
        second = {"sport": "football", "participants": ["Example United"],
                  "participant_crests": [{"src": "apisports", "ref": "football/teams/42"}]}
        self.assertEqual(feed.metadata.participant_entity_ids(first), feed.metadata.participant_entity_ids(second))
        self.assertNotEqual(feed.metadata.participant_ids(first), feed.metadata.participant_ids(second))
        self.assertNotEqual(feed.metadata.participant_entity_ids({"sport": "football", "participants": ["Arsenal FC"]}),
                            feed.metadata.participant_entity_ids({"sport": "football", "participants": ["Arsenal"]}))

    def test_browse_publication_is_disabled_by_default(self):
        manifest, files = fixtures_tool.build(scores=True)
        kinds = {asset["kind"] for asset in manifest["assets"]}
        self.assertFalse(any(kind == "sports_catalog" or kind.startswith("browse:") for kind in kinds))
        self.assertNotIn("sports_catalog", manifest["capabilities"])
        self.assertNotIn("day_browse", manifest["capabilities"])
        self.assertEqual(manifest["format"], "sli/1.7")
        for asset in manifest["assets"]:
            if asset["kind"].startswith(("events:", "events_extra:")):
                rows = json.loads(files[asset["path"]])["events"]
                self.assertTrue(all("participant_entity_ids" not in row and "competition_entity_id" not in row
                                    for row in rows))

    def test_scores_standings_and_broadcast_mapping_are_fixture_backed(self):
        scores_manifest, scores_files = fixtures_tool.build(scores=True)
        self.assertEqual(scores_manifest["format"], "sli/1.7")
        score_compat = scores_manifest["compatibility"]["scores"]
        self.assertTrue(score_compat["enabled"])
        day_rows = {}
        for asset in scores_manifest["assets"]:
            if asset["kind"].startswith("events:") and not asset.get("history"):
                day_rows.update({row["id"]: row for row in json.loads(scores_files[asset["path"]])["events"]})
        football = day_rows["football-data:5008"]
        self.assertEqual(football["participants"], ["Tottenham Hotspur FC", "Chelsea FC"])
        self.assertEqual((football["score"]["home"], football["score"]["away"]), (1, 2))
        self.assertEqual(football["score"]["source"], "football_data")
        self.assertEqual(football["score"]["period"], "FT")
        rugby_live_asset = next(a for a in scores_manifest["assets"] if a["kind"] == "live")
        rugby = json.loads(scores_files[rugby_live_asset["path"]])["events"][0]
        self.assertEqual((rugby["status_normalized"], rugby["score"]["home"], rugby["score"]["away"]),
                         ("live", 17, 10))

        standings_assets = [a for a in scores_manifest["assets"] if a["kind"].startswith("standings:")]
        self.assertTrue(standings_assets)
        partial = next(a for a in standings_assets if a["kind"].endswith("champions_league"))
        table = json.loads(scores_files[partial["path"]])
        self.assertFalse(table["table_complete"])
        self.assertEqual(table["teams"], 3)
        self.assertTrue(scores_manifest["compatibility"]["standings"]["enabled"])

        premiere = next(row for row in day_rows.values() if row["id"] == "football-data:5001")
        link = premiere["broadcast_links"][0]
        self.assertEqual(link["status"], "guide_corroborated")
        self.assertTrue(link["binds"])
        self.assertFalse(premiere["broadcast_verified"])

    def asset(self, kind):
        entry = next(a for a in self.manifest["assets"] if a["kind"] == kind)
        return json.loads((FIXTURES / entry["path"]).read_text())

    def events(self, prefix="events:"):
        out = []
        for a in self.manifest["assets"]:
            if a["kind"].startswith(prefix):
                out.extend(json.loads((FIXTURES / a["path"]).read_text())["events"])
        return {e["id"]: e for e in out}

    def test_events_are_fused_classified_and_whitelisted(self):
        events = self.events()
        self.assertEqual(len(events), 16)      # 14 + yesterday's finished match + a date-only event
        pl = events["football-data:5001"]
        self.assertEqual((pl["category_id"], pl["fixture_confidence"], pl["sources"]),
                         ("football.premier_league", "corroborated", ["api_sports", "football_data"]))
        self.assertEqual(events["api-sports:9002"]["category_id"], "football.intl.england")
        self.assertEqual(events["api-sports:9005"]["category_id"], "football.intl.england_women")
        self.assertEqual(events["api-sports:9004"]["category_id"], "football.europa_league")
        self.assertEqual(events["football-data:5002"]["category_id"], "football.champions_league")
        self.assertEqual(events["api-sports:9003"]["category_id"], "football.fa_cup")
        f1 = events["f1:2026:22:race"]
        self.assertEqual((f1["end_utc"], f1["b1g_priority_group"]), ("2026-11-21T08:00:00+00:00", "Formula 1"))
        self.assertIn("ppv", events["api-sports-mma:77"]["tags"])
        self.assertEqual(events["cricketdata:ash1:d1"]["category_id"], "cricket.intl.england")
        self.assertEqual(events["api-sports-rugby:301"]["b1g_priority_group"], "Rugby")
        allowed = set(feed.EVENT_FIELDS) | {"b1g_priority_group", "broadcasts", "broadcast_links", "live_until_utc",
                                            "display_state", "state_until_utc", "finished_at_utc", "slot_hint",
                                            "broadcast_gap", "uk_tv", "match_names", "participant_countries"}
        # D8: guide-listed links are canonical ids and confidence only, never "verified". 1.6: the strict match is
        # listed at the same slot by two independent guide families (mytelly and Schedules Direct): corroborated.
        self.assertEqual(events["football-data:5001"]["broadcast_links"],
                         [{"canonical_channel_id": "gb.sky.sports.main_event", "confidence": "high", "coverage": "network",
                           "guides": 2, "status": "guide_corroborated", "verification": "independent_guides_v1",
                           "binds": True, "rank": 1, "home_market": True, "confirmed_in": "GB"}])
        self.assertEqual(self.manifest["coverage"]["guide_corroborated_broadcasts"], 1)
        self.assertEqual(self.manifest["coverage"]["verified_broadcasts"], 0)
        self.assertEqual(self.manifest["rights"]["broadcast_candidates"], "channel_links_published_unverified")
        self.assertIn("broadcast_links", self.manifest["capabilities"])
        blob = json.dumps(events)
        for event in events.values():
            self.assertLessEqual(set(event), allowed, event["id"])
            self.assertFalse(event["broadcast_verified"])
        for private in ("broadcast_candidates", "Live Premier League", "fetch_scope", "live_state", "skysportsmainevent"):
            self.assertNotIn(private, blob)

    def test_tiers_live_overlay_and_observation_times(self):
        core, extra = self.events(), self.events("events_extra:")
        self.assertEqual(set(extra), {"api-sports:9007"})                      # low-tier football abroad
        self.assertEqual(core["api-sports:9006"]["tier"], "core")              # English league, not named
        self.assertTrue(all(e["tier"] == "core" for e in core.values()))
        self.assertTrue(all(e["tier"] == "extra" for e in extra.values()))
        self.assertEqual(self.manifest["coverage"]["tiers"], {"core": 16, "extra": 1})
        today = self.asset("today")
        referenced = {i for g in today["groups"] for c in g["categories"] for i in c["event_ids"]}
        self.assertNotIn("api-sports:9007", referenced)
        extra_asset = next(a for a in self.manifest["assets"] if a["kind"].startswith("events_extra:"))
        self.assertFalse(extra_asset["required"])
        for event in list(core.values()) + list(extra.values()):
            self.assertRegex(event["status_observed_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(core["football-data:5001"]["expected_end_utc"], "2026-11-14T17:00:00Z")   # football 2 h
        self.assertEqual(core["f1:2026:22:race"]["expected_end_utc"], "2026-11-21T08:00:00Z")      # source end
        self.assertEqual(core["cricketdata:ash1:d1"]["expected_end_utc"], "2026-11-21T07:00:00Z")  # Test day 7 h 30
        live = self.asset("live")
        self.assertEqual(live, {"schema": "sli.live/1", "generated_at": "2026-11-14T13:55:00Z",
                                "events": [{"id": "api-sports-rugby:301", "status_normalized": "live",
                                            "status_observed_at": "2026-11-14T13:55:00Z",
                                            "live_until_utc": "2026-11-14T15:05:00Z",
                                            "display_state": "live", "state_until_utc": "2026-11-14T15:05:00Z"}]})
        self.assertEqual(self.manifest["compatibility"]["link_order"], "best_first")
        self.assertEqual(self.manifest["compatibility"]["live_max_age_minutes"], 70)
        self.assertEqual(core["api-sports-rugby:301"]["status_observed_at"], "2026-11-14T12:00:00Z")
        self.assertIn("70 minutes", self.manifest["compatibility"]["live_state_rule"])
        self.assertEqual(self.manifest["format"], "sli/1.6")

    def test_registry_is_data_for_the_reader(self):
        taxonomy = self.asset("taxonomy")
        groups = {s["id"]: s["b1g_priority_group"] for s in taxonomy["sports"]}
        self.assertEqual((groups["football"], groups["rugby_league"], groups["darts"]), ("Football", "Rugby", "Darts"))
        comp = {c["id"]: c for c in taxonomy["competitions"]}
        self.assertEqual(comp["motorsport.motogp"]["b1g_priority_group"], "Motorbike racing")
        self.assertIn("football.conference_league", comp)
        self.assertTrue(any(n["id"] == "football.intl.england" and "england" in n["nations"] for n in taxonomy["national_categories"]))
        channels = self.asset("channels")
        crosswalk = next(row for row in channels["source_crosswalk"] if row["source_id"] == "farleyflex")
        self.assertEqual(crosswalk["ids"]["skysportspremiereleague.uk"], "gb.sky.sports.premier_league")
        self.assertTrue(any(s["id"] == "ge.setanta.sports.1" for s in channels["services"]))
        self.assertTrue(any(f["id"] == "now_sports_hk" for f in channels["families"]))
        guide_ids = {g["id"] for g in channels["guide_catalogue"]}
        self.assertTrue({"epgshare_hk", "mjh_nz", "mjh_au_sydney"} <= guide_ids)
        self.assertNotIn("iptv_epg_ge", guide_ids)  # GE1 is missing from the upstream index (HTTP 404).
        self.assertNotIn("mjh_sky_uk", guide_ids)
        self.assertFalse(any(g["automatic_fallback"] for g in channels["guide_catalogue"]))

    def test_today_references_existing_events_and_featured_row(self):
        today = self.asset("today")
        day_events = self.asset("events:" + today["date"])["events"]
        ids = {e["id"] for e in day_events}
        referenced = {i for g in today["groups"] for c in g["categories"] for i in c["event_ids"]}
        self.assertEqual(referenced, ids)
        # Contract 4.3 (metadata): the featured row is the best events by feature_rank, not "every featured tag".
        self.assertEqual(today["featured_event_ids"], today["ordered_event_ids"][:10])
        self.assertEqual(set(today["ordered_event_ids"]), ids)
        self.assertEqual(today["featured_event_ids"][:2], ["api-sports:9002", "api-sports-rugby:301"])
        self.assertEqual(today["groups"][0]["categories"][0]["id"], "football.intl.england")

    def test_manifest_compatibility_and_rights_blocks(self):
        m = self.manifest
        self.assertEqual((m["format_major"], m["compatibility"]["unknown_fields"], m["compatibility"]["unknown_enum_fallback"]["sport"]),
                         (1, "ignore", "other"))
        self.assertEqual(m["rights"]["epg_programmes"], "not_published")
        self.assertEqual({a["source"] for a in m["rights"]["attribution"]},
                         {"api_sports", "cricketdata", "football_data", "jolpica", "openf1", "thesportsdb",
                      "iptv_org_database"})
        jolpica = next(a for a in m["rights"]["attribution"] if a["source"] == "jolpica")
        self.assertEqual(jolpica["licence"], "CC BY-NC-SA 4.0")
        self.assertTrue({"taxonomy", "channel_registry", "guide_catalogue", "today"} <= set(m["capabilities"]))
        self.assertEqual(m["refresh"]["expected_interval_minutes"], 660)


class FeedBehaviourTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "s.sqlite3")
        self.store.configure({"setup_complete": True, "publication_approvals": ["openligadb"],
                              "github": {"enabled": True, "owner": "o", "repository": "feed", "branch": "main", "token": "t"}})

    def tearDown(self):
        self.temp.cleanup()

    def events(self, *ids):
        return {"events": [{"id": i, "source_id": "openligadb", "sport": "football", "category_id": "football.bundesliga",
                            "title": i, "start_utc": "2026-11-14T15:30:00+00:00", "start_precision": "scheduled"} for i in ids]}

    def test_unapproved_sources_omitted_and_reported(self):
        snap = self.events("openligadb:1")
        snap["events"].append({"id": "api-sports:1", "source_id": "api_sports", "sport": "football", "category_id": "x",
                               "title": "t", "start_utc": "2026-11-14T15:00:00+00:00", "start_precision": "scheduled"})
        self.store.save_snapshot("sports", snap)
        manifest, files = feed.build_feed(self.store, now=NOW)
        blob = b"".join(files.values()).decode()
        self.assertIn("openligadb:1", blob)
        self.assertNotIn("api-sports:1", blob)
        self.assertEqual(manifest["rights"]["events"]["omitted_unapproved_sources"], ["api_sports"])

    def test_content_addressing_reuses_unchanged_assets(self):
        self.store.save_snapshot("sports", self.events("openligadb:1"))
        m1, f1 = feed.build_feed(self.store, now=NOW)
        m2, _ = feed.build_feed(self.store, now=NOW.replace(minute=30))
        self.assertEqual(m1["revision"], m2["revision"], "regeneration without data change keeps the revision")
        self.store.save_snapshot("sports", self.events("openligadb:1", "openligadb:2"))
        m3, _ = feed.build_feed(self.store, now=NOW)
        paths = lambda m, k: next(a["path"] for a in m["assets"] if a["kind"] == k)
        self.assertNotEqual(m1["revision"], m3["revision"])
        self.assertEqual(paths(m1, "taxonomy"), paths(m3, "taxonomy"))
        self.assertEqual(paths(m1, "channels"), paths(m3, "channels"))
        self.assertNotEqual(paths(m1, "today"), paths(m3, "today"))

    def test_atomic_publish_uploads_only_new_files_skips_unchanged_and_retains_ten(self):
        commits = []
        engine = Engine(self.store)
        with patch.object(Engine, "_github_commit", side_effect=lambda *a, **k: commits.append(a)), \
             patch("sportsliveinfo.feed.datetime") as clock:
            clock.now.return_value = NOW
            clock.fromisoformat = datetime.fromisoformat
            self.store.save_snapshot("sports", self.events("openligadb:0"))
            first = engine.publish()
            self.assertEqual(engine.publish(), first)
            self.assertEqual(len(commits), 1, "unchanged revision is not re-committed")
            self.assertIn("v1/manifest.json", commits[0][4])
            self.assertIn("v1/manifests/%s.json" % first, commits[0][4])
            for n in range(1, 11):
                self.store.save_snapshot("sports", self.events(*["openligadb:%d" % i for i in range(n + 1)]))
                engine.publish()
        second_uploads = commits[1][4]
        self.assertFalse(any("/assets/taxonomy/" in p or "/assets/channels/" in p for p in second_uploads),
                         "unchanged registry assets are not re-uploaded")
        last_deletions = commits[-1][5]
        self.assertIn("v1/manifests/%s.json" % first, last_deletions)
        state = self.store._get("feed_state")
        self.assertEqual(len(state["revisions"]), 10)
        live = {p for h in state["revisions"] for p in h["assets"]}
        self.assertFalse(live & set(last_deletions), "never delete an asset a retained manifest references")

    def test_preview_writes_complete_feed_without_upload(self):
        self.store.save_snapshot("sports", self.events("openligadb:1"))
        with patch.object(Engine, "_github_commit") as commit:
            manifest = Engine(self.store).preview_feed(out_dir=self.temp.name)
        commit.assert_not_called()
        out = Path(self.temp.name) / "feed-preview"
        self.assertEqual(json.loads((out / "v1" / "manifest.json").read_text())["revision"], manifest["revision"])
        for asset in manifest["assets"]:
            self.assertEqual(hashlib.sha256((out / asset["path"]).read_bytes()).hexdigest(), asset["sha256"])
        self.assertEqual(self.store._get("feed_preview")["revision"], manifest["revision"])

    def test_auto_publish_only_after_a_successful_collection(self):
        self.store.configure({"sports": {"jolpica": False}})
        with patch.object(Engine, "publish") as publish:
            self.assertFalse(Engine(self.store).collect())
            publish.assert_not_called()
            self.store.configure({"github": {"auto_publish": True}})
            self.assertFalse(Engine(self.store).collect())
            publish.assert_not_called()
            self.store.configure({"sports": {"jolpica": True}})
            payload = json.dumps({"MRData": {"RaceTable": {"Races": []}}}).encode()
            with patch("sportsliveinfo.providers.fetch", return_value=payload):
                self.assertTrue(Engine(self.store).collect())
            publish.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class LooseLinkPublicationTests(unittest.TestCase):
    """Audit 15 Nov (P1): links from the looser guide-listing matcher never reach the public feed."""

    CANDIDATE = {"canonical_channel_id": "gb.sky.sports.main_event", "match_confidence": "high",
                 "epg_sources": ["uk_freeview"], "channel_name": "Sky Sports Main Event",
                 "programme_start_utc": "2026-11-21T14:30:00+00:00"}

    def test_loose_match_links_are_private_only(self):
        event = {"broadcast_status": "guide_listing_match", "broadcast_candidates": [dict(self.CANDIDATE)]}
        self.assertEqual(feed._broadcast_links(event), [])
        private = feed._broadcast_links(event, private=True)
        self.assertEqual([link["canonical_channel_id"] for link in private], ["gb.sky.sports.main_event"])

    def test_strict_match_links_are_still_published(self):
        for status in ("single_guide_match", "multi_guide_match"):
            event = {"broadcast_status": status, "broadcast_candidates": [dict(self.CANDIDATE)]}
            links = feed._broadcast_links(event)
            self.assertEqual([link["canonical_channel_id"] for link in links], ["gb.sky.sports.main_event"])
            self.assertNotIn("channel_name", links[0])
