"""0.3.53: a badge for every club, a logo for every named competition, a country for every national side. No network."""
import json
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sportsliveinfo import badges, feed, highlights, metadata, nations, season_fixtures, taxonomy, teams
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store
from test_feed import load_schema, validate

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


def ev(home, away, competition="Premier League", competition_id="football.premier_league", sport="football", **extra):
    return dict({"id": "tsdb:%s-%s" % (home, away), "source_id": "thesportsdb", "sources": ["thesportsdb"], "sport": sport,
                 "title": "%s v %s" % (home, away), "participants": [home, away], "competition": competition,
                 "competition_id": competition_id, "start_utc": "2026-12-26T15:00:00+00:00", "start_precision": "scheduled",
                 "status_normalized": "scheduled"}, **extra)


def crest(name, competition_id, sport="football", memory=None, competition=""):
    found = teams.known_crest(memory or {}, {"sport": sport, "competition_id": competition_id, "competition": competition}, name)
    return found and found["ref"]


class ClubTests(unittest.TestCase):
    def test_other_sources_spellings_find_the_clubs_own_badge(self):
        for competition, sport, names, ref in (
                ("football.primeira_liga", "football", ("Sporting Clube de Braga", "SC Braga"), "football/teams/217"),
                ("football.primeira_liga", "football", ("Sporting Clube de Portugal", "Sporting CP"), "football/teams/228"),
                ("football.primeira_liga", "football", ("CF Estrela da Amadora",), "football/teams/15130"),
                ("football.league_two", "football", ("Accrington Stanley", "Accrington ST"), "football/teams/1360"),
                ("football.national_league", "football", ("Hartlepool United", "Hartlepool"), "football/teams/1366"),
                ("football.scottish_championship", "football", ("Dunfermline Athletic", "Dunfermline"), "football/teams/1388"),
                ("rugby_union.top_14", "rugby_union", ("Racing Métro 92", "Racing 92"), "rugby/teams/104"),
                ("rugby_union.premiership", "rugby_union", ("Bath Rugby", "Bath"), "rugby/teams/58"),
                ("rugby_union.urc", "rugby_union", ("Glasgow", "Glasgow Warriors"), "rugby/teams/406")):
            for name in names:
                self.assertEqual(crest(name, competition, sport), ref, name)

    def test_two_clubs_with_one_name_are_never_mixed_up(self):
        self.assertEqual(crest("Barcelona", "football.la_liga"), "football/teams/529")
        self.assertIsNone(crest("Barcelona", "football.libertadores"))            # Barcelona SC of Ecuador
        self.assertIsNone(crest("Liverpool", "football.libertadores"))            # Liverpool of Montevideo
        # ... and a sighting there never replaces the badge used at home.
        there = ev("Liverpool", "Nacional", "Libertadores", "football.libertadores",
                   participant_crests=[{"src": "apisports", "ref": "football/teams/9999"}, None])
        memory = teams.remember_crests({}, [there], NOW)
        self.assertEqual(crest("Liverpool", "football.premier_league", memory=memory), "football/teams/40")
        # The same unknown name on two clubs in one day: neither.
        pair = [ev("Newtown Stars", "X", participant_crests=[{"src": "apisports", "ref": "football/teams/%d" % n}, None]) for n in (1, 2)]
        self.assertIsNone(crest("Newtown Stars", "football.premier_league", memory=teams.remember_crests({}, pair, NOW)))
        self.assertIsNone(crest("Santos FC", "football.brasileirao"))             # not in the checked table: no guess

    def test_a_womens_side_has_its_own_badge_in_every_spelling(self):
        refs = {crest(name, "football.wsl") for name in ("Arsenal W", "Arsenal WFC", "Arsenal Women")}
        self.assertEqual(len(refs), 1)
        self.assertNotIn(None, refs)
        self.assertNotEqual(refs, {crest("Arsenal", "football.premier_league")})
        self.assertIsNotNone(crest("Bayern Munich W", "football.womens_champions_league"))

    def test_the_table_holds_valid_references_and_known_competitions(self):
        seed = json.loads((Path(teams.__file__).with_name("crest_seed.json")).read_text(encoding="utf-8"))
        ids = {c["id"] for table in taxonomy.COMPETITIONS.values() for c in table}
        self.assertTrue(all(feed.CREST_REF.match(ref) for ref in seed["clubs"].values()))
        self.assertTrue(all(metadata.LEAGUE_REF.match(ref) for ref in seed["competitions"].values()))
        self.assertLessEqual({key.split("|")[0] for key in seed["competitions"]}, ids)
        self.assertLessEqual({cid for allowed in seed["home_only"].values() for cid in allowed}, ids)
        self.assertNotIn("http", json.dumps(seed))


class LogoTests(unittest.TestCase):
    def test_a_match_from_another_source_gets_its_competitions_logo(self):
        event = ev("Aston Villa", "Leeds United")
        self.assertEqual(teams.recall_logos({}, [event]), 1)
        self.assertEqual(event["competition_logo"], {"src": "apisports", "ref": "football/leagues/39"})
        self.assertIsNone(teams.known_logo({}, {"competition_id": None, "competition": "Premier League"}))

    def test_a_group_of_competitions_goes_by_name_only(self):
        cup = {"competition_id": "football.domestic_cups_europe", "competition": "Copa del Rey"}
        self.assertEqual(teams.known_logo({}, cup)["ref"], "football/leagues/143")
        self.assertIsNone(teams.known_logo({}, dict(cup, competition="Some Cup")))

    def test_new_competitions_are_learned_and_a_disagreement_gives_none(self):
        def seen(ref):
            return ev("Wales", "France", "Six Nations", "rugby_union.six_nations", "rugby_union",
                      competition_logo={"src": "apisports", "ref": ref})
        memory = teams.remember_logos({}, [seen("rugby/leagues/51")])
        self.assertEqual(teams.known_logo(memory, {"competition_id": "rugby_union.six_nations"})["ref"], "rugby/leagues/51")
        memory = teams.remember_logos(memory, [seen("rugby/leagues/99")])
        memory = teams.remember_logos(memory, [seen("rugby/leagues/51")])
        self.assertIsNone(teams.known_logo(memory, {"competition_id": "rugby_union.six_nations"}))


class CountryTests(unittest.TestCase):
    def codes(self, home, away, competition, competition_id=None, sport="football", country=""):
        return nations.countries(ev(home, away, competition, competition_id, sport, competition_country=country))

    def test_national_sides_get_their_code(self):
        self.assertEqual(self.codes("England", "Northern Ireland", "UEFA Nations League", "football.nations_league"), ["gb-eng", "gb-nir"])
        self.assertEqual(self.codes("Scotland U21", "Wales Women", "Friendlies", "football.international_friendly"), ["gb-sct", "gb-wls"])
        self.assertEqual(self.codes("Rep. Of Ireland", "Georgia", "World Cup", "football.world_cup"), ["ie", "ge"])
        self.assertEqual(self.codes("South Africa", "England", "ICC World Test Championship", "cricket.test_championship", "cricket"), ["za", "gb-eng"])
        self.assertEqual(self.codes("India", "Sri Lanka", "Twenty20 International Series", None, "cricket"), ["in", "lk"])
        self.assertEqual(self.codes("Finland U20", "USA U20", "Friendly International", None, "ice_hockey", "World"), ["fi", "us"])
        self.assertEqual(self.codes("Côte d'Ivoire", "Türkiye", "World Cup", "football.world_cup"), ["ci", "tr"])

    def test_clubs_and_colleges_with_a_countrys_name_get_none(self):
        self.assertIsNone(self.codes("Georgia", "Georgia Tech", "NCAA", "american_football.ncaa", "american_football", "USA"))
        self.assertIsNone(self.codes("Georgia", "Jordan", "NCAA", None, "basketball", "USA"))
        self.assertIsNone(self.codes("Monaco", "Lens", "Ligue 1", "football.ligue_1", country="France"))
        self.assertIsNone(self.codes("Brighton", "Monaco", "UEFA Conference League", "football.conference_league", country="World"))
        self.assertIsNone(self.codes("El Salvador", "Burgos", "Division de Honor", None, "rugby", "Spain"))
        self.assertIsNone(self.codes("France", "Spain", "Some Cup", None, "esports"))

    def test_sides_without_one_country_stay_null(self):
        self.assertEqual(self.codes("West Indies", "Pakistan", "Pakistan tour of West Indies", None, "cricket"), [None, "pk"])
        self.assertEqual(self.codes("Ireland", "Wales", "Six Nations", "rugby_union.six_nations", "rugby_union"), [None, "gb-wls"])
        self.assertEqual(self.codes("Kosovo", "Israel", "UEFA Nations League", "football.nations_league"), [None, "il"])
        self.assertEqual(self.codes("Australia", "British and Irish Lions", "Test match", "rugby_union.test_matches", "rugby_union"), ["au", None])

    def test_every_code_and_name_is_well_formed(self):
        self.assertTrue(all(re.fullmatch(r"[a-z]{2}(?:-(?:eng|sct|wls|nir))?", code) for code in nations.CODES.values()))
        self.assertEqual([name for name in nations.CODES if taxonomy.norm(name) != name], [])
        self.assertEqual(sum(len(names.split("|")) for names in nations._NAMES.values()), len(nations.CODES))
        ids = {c["id"] for table in taxonomy.COMPETITIONS.values() for c in table}
        self.assertLessEqual(nations.COMPETITIONS, ids)


class FeedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "s.sqlite3")
        self.store.configure({"setup_complete": True, "sports": {"thesportsdb": True}, "publish_crest_refs": True,
                              "publication_approvals": ["api_sports", "thesportsdb"]})
        rows = [ev("Forest Green Rovers", "Hartlepool United", "English National League", None, competition_code="tsdb:4590"),
                ev("South Africa", "England", "ICC World Test Championship", None, "cricket", competition_code="tsdb:5100"),
                ev("Sydney Sixers", "Perth Scorchers", "Australian Big Bash League", None, "cricket", competition_code="tsdb:4461")]
        self.store.save_snapshot("sports:thesportsdb", {"events": rows, "observed_at": NOW.isoformat()})
        Engine(self.store)._materialize(NOW)

    def build(self, private=False):
        manifest, files = feed.build_feed(self.store, now=NOW, private=private)
        rows = {tuple(e["participants"]): e for path, data in files.items() if "/assets/events" in path for e in json.loads(data)["events"]}
        health = json.loads(files[next(a["path"] for a in manifest["assets"] if a["kind"] == "health")])
        return manifest, rows, health

    def test_an_event_from_one_other_source_carries_everything(self):
        for private in (False, True):
            manifest, rows, health = self.build(private)
            club = rows[("Forest Green Rovers", "Hartlepool United")]
            self.assertEqual([c["ref"] for c in club["participant_crests"]], ["football/teams/1378", "football/teams/1366"])
            self.assertEqual(club["competition_logo"]["ref"], "football/leagues/43")
            self.assertNotIn("participant_countries", club)
            self.assertEqual(rows[("South Africa", "England")]["participant_countries"], ["za", "gb-eng"])
            self.assertIn("participant_countries", manifest["capabilities"])
            self.assertEqual(manifest["compatibility"]["min_reader_minor"], 0)
            schema = load_schema("sli.events-day/1")
            for row in rows.values():
                validate(row, schema["properties"]["events"]["items"], schema)
            report = health["badges"]
            self.assertEqual((report["sides"], report["identified"], report["missing_total"]), (6, 4, 2))
            self.assertEqual({row["name"] for row in report["missing"]}, {"Sydney Sixers", "Perth Scorchers"})
            validate(health, load_schema("sli.health/1"), load_schema("sli.health/1"))

    def test_the_kill_switch_removes_references_but_not_countries(self):
        self.store.configure({"publish_crest_refs": False})
        _, rows, _ = self.build()
        self.assertFalse([row for row in rows.values() if "participant_crests" in row or "competition_logo" in row])
        self.assertEqual(rows[("South Africa", "England")]["participant_countries"], ["za", "gb-eng"])


class OtherFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "s.sqlite3")

    def test_season_files_name_each_clubs_badge_once(self):
        match = {"id": "football-data:1", "start_utc": "2026-12-26T12:30:00Z", "start_precision": "scheduled", "status": "scheduled",
                 "home": {"name": "Aston Villa FC", "short": "Aston Villa", "id": "fd:58"},
                 "away": {"name": "Unknown Rovers", "short": "Unknown", "id": "fd:9"}}
        doc = {"schema": season_fixtures.SCHEMA, "competition_id": "football.premier_league", "competition": "Premier League",
               "source": "football_data", "observed_at": "2026-12-24T04:00:00Z", "matches": [match, dict(match, id="football-data:2")]}
        out = badges.Badges(self.store, True).season(doc)
        self.assertEqual(out["crests"], {"fd:58": {"src": "apisports", "ref": "football/teams/66"}})
        self.assertEqual(out["competition_logo"]["ref"], "football/leagues/39")
        self.assertNotIn("countries", out)
        validate(out, load_schema("sli.fixtures/1"), load_schema("sli.fixtures/1"))
        self.assertEqual(badges.Badges(self.store, False).season(doc), doc)

    def test_highlights_carry_the_same_fields_as_events(self):
        row = {"sport": "football", "competition": "UEFA Nations League", "competition_id": "football.nations_league", "home": "England",
               "away": "Spain", "start_utc": "2026-12-22T19:45:00Z", "participant_crests": [None, {"src": "apisports", "ref": "football/teams/9"}],
               "videos": [{"video_id": "a" * 11, "url": "https://www.youtube.com/watch?v=" + "a" * 11, "title": "t", "channel": "c",
                           "extended": False, "embeddable": True}]}
        out = badges.Badges(self.store, True).highlight(row)
        self.assertEqual(out["participant_countries"], ["gb-eng", "es"])
        self.assertEqual(out["participant_crests"], row["participant_crests"])
        schema = json.loads((Path(__file__).parents[1] / "schemas" / "sli-highlights.schema.json").read_text(encoding="utf-8"))
        validate({"schema": highlights.SCHEMA, "matches": [out], "latest": []}, schema, schema)
        self.assertNotIn("participant_crests", badges.Badges(self.store, False).highlight(row))
        club = badges.Badges(self.store, True).highlight(dict(row, competition="Premier League", competition_id="football.premier_league",
                                                              home="Chelsea FC", away="Aston Villa FC", participant_crests=None))
        self.assertEqual([c["ref"] for c in club["participant_crests"]], ["football/teams/49", "football/teams/66"])
        self.assertEqual(club["competition_logo"]["ref"], "football/leagues/39")


if __name__ == "__main__":
    unittest.main()
