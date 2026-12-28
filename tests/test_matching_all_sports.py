"""0.3.61: one bout or match per listing, and the names guides use for it, in every sport (football and boxing first)."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sportsliveinfo import combat, feed, linking, providers, taxonomy, teams
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

NOW = datetime(2027, 1, 30, 9, tzinfo=timezone.utc)
SKY, TNT = "gb.sky.sports.main_event", "gb.tnt.sports.1"


def programme(channel, start, hours, title, subtitle="", live=False):
    return {"channel_id": channel, "start_utc": start.isoformat(), "end_utc": (start + timedelta(hours=hours)).isoformat(),
            "title": title, "subtitle": subtitle, "is_live": live}


def guide(*programmes):
    return {"uk_freeview": {"channels": {"sky": "Sky Sports Main Event", "tnt": "TNT Sports 1"}, "programmes": list(programmes)}}


def link(events, guides, guide_events=None):
    ids = {("uk_freeview", "sky"): (SKY, "registry", "high", ()), ("uk_freeview", "tnt"): (TNT, "registry", "high", ())}
    saved = linking._channel_identity_index
    linking._channel_identity_index = lambda guides, *a, **k: (ids, list(guides.items()))
    try:
        return linking.broadcast_candidates(events, guides, NOW, gaps={}, guide_events=guide_events)
    finally:
        linking._channel_identity_index = saved


def event(sport, home, away, competition="", competition_id=None, start="2027-01-30T19:00:00+00:00", **extra):
    return dict({"id": "%s:%s" % (home, away), "source_id": "a", "sport": sport, "participants": [home, away],
                 "title": "%s v %s" % (home, away), "competition": competition, "competition_id": competition_id,
                 "start_utc": start, "start_precision": "scheduled", "status_normalized": "scheduled"}, **extra)


def titled(row, title, subtitle=""):
    start = linking._dt(row["start_utc"])
    return row["id"] in link([row], guide(programme("sky", start, 3, title, subtitle, True)))


class BoutTests(unittest.TestCase):
    def bout(self, **extra):
        return event("boxing", "Daniel Dubois", "Joseph Parker", "Boxing", start="2027-01-30T12:00:00+00:00",
                     start_precision="date_only", **extra)

    def test_fighters_are_read_from_card_titles(self):
        for title, sport, expected in (
                ("UFC 336 Van vs Kape", "mma", ["Van", "Kape"]), ("UFC Fight Night 262 De Ridder vs Allen", "mma", ["De Ridder", "Allen"]),
                ("PFL Lyon Lapilus vs McKee", "mma", ["Lapilus", "McKee"]), ("Amanda Serrano vs Skye Falzon", "boxing", ["Amanda Serrano", "Skye Falzon"]),
                ("Fury vs Usyk 3", "boxing", ["Fury", "Usyk"]), ("U-Next Boxing 8", "boxing", []), ("Dubois vs TBA", "boxing", []),
                ("Arsenal vs Chelsea", "football", [])):
            self.assertEqual(combat.fighters(title, sport), expected, title)

    def test_a_date_only_bout_finds_its_channel_that_night_and_not_the_repeat(self):
        night = datetime(2027, 1, 30, 19, tzinfo=timezone.utc)
        rows = guide(programme("sky", night - timedelta(hours=5), 1, "Dubois v Parker: Weigh-In", live=True),
                     programme("sky", night, 4, "Live Boxing: Dubois v Parker", live=True),
                     programme("tnt", night + timedelta(hours=12), 3, "Boxing: Dubois v Parker"))
        bout = self.bout()
        status, candidates = link([bout], rows)[bout["id"]]
        self.assertEqual([c["canonical_channel_id"] for c in candidates], [SKY])
        bout["broadcast_status"], bout["broadcast_candidates"] = "guide_listing_match", candidates
        self.assertFalse(combat.time_from_guide(bout))               # the looser check never gives a time
        bout["broadcast_status"] = status
        self.assertTrue(combat.time_from_guide(bout))
        self.assertEqual((bout["start_utc"], bout["start_precision"]), (night.isoformat(), "estimated"))

    def test_other_fights_and_shows_about_the_fight_do_not_link(self):
        for title, subtitle in (("Boxing: Dubois v Joshua", ""), ("Fury v Parker", ""), ("Dubois v Parker: Countdown", ""),
                                ("UFC Fight Flashback", "Dubois v Parker"), ("Boxing", "Dubois v Parker Press Conference"),
                                ("Live Football: Dubois v Parker", ""), ("Caroline Dubois v Joe Parkinson", "")):
            self.assertFalse(titled(self.bout(), title, subtitle), title)

    def test_the_night_after_midnight_belongs_to_the_same_day(self):
        late = datetime(2027, 1, 31, 3, tzinfo=timezone.utc)
        self.assertTrue(link([self.bout()], guide(programme("tnt", late, 3, "UFC", "Joseph Parker vs. Daniel Dubois", True))))

    def test_one_bout_from_two_sources_is_one_event(self):
        a = self.bout()
        b = event("boxing", "Joseph Parker", "Dubois", "Boxing", start="2027-01-30T22:00:00+00:00", id="b", source_id="b")
        merged = linking.merge_events([a, b])
        self.assertEqual([(e["start_utc"][11:16], e["start_precision"]) for e in merged], [("22:00", "scheduled")])
        other = event("boxing", "Joseph Parker", "Fury", "Boxing", start="2027-01-30T22:00:00+00:00", id="c", source_id="b")
        self.assertEqual(len(linking.merge_events([a, other])), 2)

    def test_thesportsdb_midnight_is_an_unknown_time(self):
        raw = json.dumps({"events": [{"idEvent": "1", "strEvent": "UFC 336 Van vs Kape", "strSport": "Fighting", "strLeague": "UFC",
                                      "idLeague": "4443", "dateEvent": "2027-01-30", "strTime": "00:00:00"},
                                     {"idEvent": "2", "strEvent": "Cacace vs Ball", "strSport": "Fighting", "strLeague": "Boxing",
                                      "idLeague": "4445", "dateEvent": "2027-01-30", "strTime": "17:00:00"}]}).encode()
        first, second = providers.thesportsdb_events(raw)
        self.assertEqual((first["start_precision"], first["participants"]), ("date_only", ["Van", "Kape"]))
        self.assertEqual((second["start_precision"], second["sport"], second["participants"]), ("scheduled", "boxing", ["Cacace", "Ball"]))

    def test_boxing_day_is_not_boxing(self):
        self.assertIsNone(linking._guide_sport("boxing day goals", ""))
        self.assertEqual(linking._guide_sport("live boxing dubois v parker", ""), "boxing")


class FootballNameTests(unittest.TestCase):
    def test_guide_spellings_of_one_club(self):
        for home, away, title in (
                ("Bristol Rovers", "Walsall", "EFL: Bristol R v Walsall"), ("Notts County", "Cambridge United", "EFL: Notts v Cambridge U"),
                ("Accrington ST", "Rotherham", "Accrington Stanley v Rotherham United"), ("Plymouth", "Milton Keynes Dons", "Plymouth Argyle v MK Dons"),
                ("Brest", "Marseille", "Stade Brestois 29 v Marseille"), ("1. FC Koeln", "Bayern Munich", "Köln v Bayern"),
                ("Millwall", "Wolverhampton Wanderers", "EFL: FC Millwall - Wolverhampton Wanderers, 25. Spieltag"),
                ("AS Roma", "Frosinone Calcio", "Serie A 26/27: AS Rom - Frosinone Calcio"),
                ("FC Internazionale Milano", "SSC Napoli", "Serie A 26/27: Inter Mailand - SSC Neapel")):
            self.assertTrue(titled(event("football", home, away), title), title)

    def test_a_different_club_never_links(self):
        for home, away, title in (
                ("Dundee", "Celtic", "Dundee United v Celtic"), ("Falkirk", "Dundee Utd", "Falkirk v Dundee"),
                ("Bristol City", "Hull City", "Bristol R v Hull"), ("Notts County", "Everton", "Notts Forest v Everton"),
                ("AC Milan", "US Sassuolo Calcio", "Serie A: Inter Mailand - Sassuolo Calcio"),
                ("Manchester United FC", "Everton FC", "Manchester City - Everton, 20. Spieltag"),
                ("Chelsea FC", "Arsenal FC", "WSL: Chelsea v Arsenal")):
            self.assertFalse(titled(event("football", home, away), title), title)

    def test_published_spellings_reach_both_ways(self):
        for name, wanted in (("Plymouth", "plymouth argyle"), ("QPR", "queens park rangers"), ("Accrington ST", "accrington"),
                             ("Bristol Rovers", "bristol r"), ("Brest", "stade brestois")):
            self.assertIn(wanted, teams.side_names(name, None, "football"))
        self.assertEqual(teams.side_names("Dundee", None, "football"), ["dundee"])

    def test_no_spelling_names_two_clubs(self):
        owners = {}
        for spelling in teams._form_index():
            owners.setdefault(teams.football_club(spelling), set()).add(spelling)
        for a, b in (("Dundee", "Dundee United"), ("Bristol City", "Bristol Rovers"), ("Sheffield United", "Sheffield Wednesday"),
                     ("Inter Milan", "AC Milan"), ("Manchester City", "Manchester United"), ("Real Madrid", "Atletico Madrid"),
                     ("Queens Park Rangers", "Rangers"), ("Notts County", "Nottingham Forest"), ("Sporting CP", "Sporting Braga"),
                     ("Newport County", "Newcastle United"), ("York City", "New York City")):
            self.assertFalse(teams.football_club(a) and teams.football_club(a) == teams.football_club(b), (a, b))

    def merged(self, *pairs, league="football.ligue_1", gap=0):
        rows = [event("football", home, away, "Ligue 1", league, id=str(i), source_id=str(i),
                      start=(NOW + timedelta(minutes=gap * i)).isoformat()) for i, (home, away) in enumerate(pairs)]
        return linking.merge_events(rows)

    def test_one_league_match_from_two_sources_is_one_event(self):
        for a, b in ((("Stade Brestois 29", "Olympique de Marseille"), ("Brest", "Marseille")),
                     (("ES Troyes AC", "Stade Rennais FC 1901"), ("Troyes", "Rennes")),
                     (("FC Internazionale Milano", "US Sassuolo Calcio"), ("Inter Milan", "Sassuolo"))):
            self.assertEqual(len(self.merged(a, b)), 1, (a, b))

    def test_lookalikes_stay_apart(self):
        first, second = ("Brest", "Marseille"), ("Stade Brestois 29", "Monaco")
        self.assertEqual(len(self.merged(first, second)), 2)                                       # two listed opponents
        self.assertEqual(len(self.merged(first, ("Stade Brestois 29", "Olympique Marseille"), gap=60)), 2)   # an hour apart: not sure
        self.assertEqual(len(self.merged(("Brest", "X Town"), ("Stade Brestois 29", "Y Rovers"), gap=60)), 2)
        self.assertEqual(len(self.merged(("Brest", "X Town"), ("Stade Brestois 29", "Y Rovers"), league="football.friendlies")), 2)
        self.assertEqual(len(self.merged(("Brest Women", "X Town"), ("Stade Brestois 29", "Y Rovers"))), 2)

    def test_a_merged_score_stays_with_its_team(self):
        a = event("football", "Stade Brestois 29", "Olympique de Marseille", "Ligue 1", "football.ligue_1", id="0", source_id="football_data")
        b = event("football", "Brest", "Marseille", "Ligue 1", "football.ligue_1", id="1", source_id="thesportsdb",
                  score={"home": 2, "away": 0}, status_normalized="live")
        row, = linking.merge_events([a, b])
        self.assertEqual((row["scores"]["1"]["home"], row["scores"]["1"]["away"]), (2, 0))


class OtherSportsTests(unittest.TestCase):
    def test_nicknames_and_dashes(self):
        for sport, league, home, away, title, expected in (
                ("basketball", "basketball.nba", "Boston Celtics", "Cleveland Cavaliers", "NBA Special Edition - Celtics v Cavaliers", True),
                ("american_football", "american_football.nfl", "Cincinnati Bengals", "Baltimore Ravens", "NFL - Bengals v Ravens", True),
                ("ice_hockey", "ice_hockey.nhl", "Minnesota Wild", "Vegas Golden Knights", "NHL - Wild v Golden Knights", True),
                ("cricket", "cricket.big_bash", "Melbourne Renegades", "Sydney Sixers", "BBL - Renegades v Sixers", True),
                ("cricket", "cricket.big_bash", "Hobart Hurricanes", "Melbourne Stars", "BBL - Post Game Hurricanes v Stars", False),
                ("american_football", "american_football.nfl", "Carolina Panthers", "New York Jets", "NHL - Panthers v Jets", False),
                ("rugby_union", None, "RC Toulonnais", "Montpellier Hérault Rugby", "Top 14: RC Toulon v Montpellier Hérault Rugby", True)):
            self.assertEqual(titled(event(sport, home, away, competition_id=league), title), expected, title)

    def test_guide_only_listings_are_filed_and_named_properly(self):
        sport = lambda title: linking._guide_sport(taxonomy.norm(title), "")
        self.assertEqual(sport("2027 IIHF World Junior Championship"), "ice_hockey")
        self.assertEqual(sport("Fútbol Americano Universitario"), "american_football")
        self.assertEqual(sport("Championship: Derby v Leeds"), "football")
        self.assertEqual(linking._guide_listing("Test Cricket - RSA v ENG 2nd Test Day 5", "", "cricket"),
                         ("South Africa v England", "Test Cricket", ["South Africa", "England"]))
        self.assertEqual(linking._guide_listing("NBA - Bucks v 76ers", "", "basketball"), ("Bucks v 76ers", "NBA", ["Bucks", "76ers"]))
        self.assertEqual(linking._guide_listing("World Cup - Slalom", "", "other")[2], [])

    def test_shows_about_sport_are_not_events(self):
        start, listed = NOW + timedelta(hours=8), []
        link([], guide(programme("sky", start, 2, "NBA Today", live=True), programme("tnt", start, 2, "NFL Total Access", live=True),
                       programme("tnt", start + timedelta(hours=3), 2, "NFL RedZone", live=True)), listed)
        self.assertEqual([e["title"] for e in listed], ["NFL RedZone"])


class JoiningWordTests(unittest.TestCase):
    def test_other_ways_to_join_two_sides(self):
        nfl, ncaa = "american_football.nfl", None
        for sport, league, competition, home, away, title, subtitle, expected in (
                ("american_football", nfl, "NFL", "Detroit Lions", "New York Giants", "Live: NFL Giants @ Lions", "", True),
                ("american_football", nfl, "NFL", "Detroit Lions", "New York Giants", "Live: NFL Football", "New York Giants at Detroit Lions", True),
                ("american_football", nfl, "NFL", "Detroit Lions", "New York Giants", "Next game: Giants at Lions at 01:15", "", False),
                ("football", "football.primeira_liga", "Primeira Liga", "Gil Vicente FC", "FC Arouca", "Liga Portugal Betclic - Gil Vicente x Arouca (Direto)", "", True),
                ("football", "football.primeira_liga", "Primeira Liga", "Gil Vicente FC", "FC Arouca", "Antevis\u00e3o Gil Vicente FC x FC Arouca", "", False),
                ("basketball", ncaa, "NCAA", "Iowa Hawkeyes", "South Dakota Coyotes", "College Basketball", "South Dakota at Iowa", True),
                ("basketball", ncaa, "NCAA", "Iowa Hawkeyes", "South Dakota Coyotes", "College Basketball", "South Dakota State at Iowa", False),
                ("basketball", ncaa, "NCAA", "Iowa Hawkeyes", "South Dakota Coyotes", "College Basketball", "South Dakota at Iowa State", False),
                ("football", None, "Serie A", "Torino FC", "Venezia FC", "Torino - Venezia (Diretta)", "", True)):
            self.assertEqual(titled(event(sport, home, away, competition, league), title, subtitle), expected, title + subtitle)

    def test_a_nordic_guide_names_its_own_country(self):
        from sportsliveinfo.guide import named_country
        for source, name, expected in (
                ("epgshare_no", "V sport Premier League Norway (NO,nb-NO)", ("V sport Premier League", "NO")),
                ("epgshare_no", "TV3 Sport Denmark (DK,DA)", ("TV3 Sport", "DK")),
                ("epgshare_no", "Al Jazeera (English) Qatar (QA,EN)", ("Al Jazeera (English) Qatar (QA,EN)", None)),
                ("epgshare_se", "[VIASPHD] V Sport 1 HD", ("V Sport 1 HD", "SE")),
                ("epgshare_uk", "[TEST] Sky Sports Norway (NO,nb-NO)", ("[TEST] Sky Sports Norway (NO,nb-NO)", "GB"))):
            self.assertEqual(named_country(source, name, "SE" if source == "epgshare_se" else "GB" if source == "epgshare_uk" else "NO"),
                             expected, name)
        self.assertFalse(titled(event("football", "Crystal Palace FC", "Arsenal FC", "Premier League"), "Viaplay Premier League",
                                "Studio f\u00f8r Crystal Palace - Arsenal"))

    def test_a_dash_listing_keeps_the_words_around_the_fixture(self):
        row = event("football", "Bayern Munich", "Borussia Dortmund", "German Bundesliga")
        fixture = "FC Bayern M\u00fcnchen - Borussia Dortmund"
        self.assertTrue(titled(row, "Fu\u00dfball: Bundesliga", fixture + ", 12. Spieltag"))
        for title, subtitle in (("Frauen-Bundesliga: " + fixture, ""), ("Fu\u00dfball: DFB-Pokal der Frauen", fixture + ", Halbfinale"),
                                ("Fu\u00dfball: A-Junioren Bundesliga", fixture), (fixture + ", Relive", ""),
                                (fixture + ", Die Analyse", ""), ("Handball: Bundesliga", fixture), ("Multiplex - " + fixture, "")):
            self.assertFalse(titled(row, title, subtitle), (title, subtitle))
        clasico = event("football", "Real Madrid", "Barcelona", "Spanish La Liga")
        for title in ("Futsal: Barcelona - Real Madrid", "EuroLeague: Real Madrid v Barcelona", "Liga F: Real Madrid - Barcelona"):
            self.assertFalse(titled(clasico, title), title)
        self.assertFalse(titled(event("football", "Arsenal", "Chelsea", "English Premier League"), "PL2 - Arsenal - Chelsea"))

    def test_a_short_club_name_is_not_another_club(self):
        for home, away, listing in (("Oxford United", "Reading", "Oxford City v Reading"),
                                    ("Notts County", "Cambridge United", "Notts v Cambridge City"),
                                    ("York City", "Boston United", "New York City v Boston United")):
            self.assertFalse(titled(event("football", home, away), listing), listing)
        for home, away, listing in (("Oxford United", "Reading", "Oxford v Reading"),
                                    ("West Ham United", "Newcastle United", "West Ham v Newcastle Utd"),
                                    ("Notts County", "Cambridge United", "Notts v Cambridge U")):
            self.assertTrue(titled(event("football", home, away), listing), listing)
        self.assertNotEqual(teams.football_club("Vitoria FC"), teams.football_club("Vitoria SC"))

    def test_whole_fighter_names_and_the_right_meeting(self):
        fury = ["Tyson Fury", "Oleksandr Usyk"]
        self.assertTrue(combat.names_bout("Live Boxing: Fury v Usyk 3", "", fury, "Fury vs Usyk 3"))
        self.assertTrue(combat.names_bout("Live Heavyweight Boxing Tyson Fury v Usyk", "", fury))
        for title in ("Boxing: Tommy Fury v Usyk", "Usyk v Tommy Fury", "Boxing: Fury v Usyk 2", "Fury v Usyk 1", "Boxing: Fury v Usyk - Full Fight"):
            self.assertFalse(combat.names_bout(title, "", fury, "Fury vs Usyk 3"), title)

    def test_the_first_showing_is_the_card_and_not_an_old_fight_or_a_repeat(self):
        row = event("boxing", "Tyson Fury", "Oleksandr Usyk", "Boxing", start="2027-01-30T12:00:00+00:00",
                    start_precision="date_only", title="Fury vs Usyk 3")
        at = lambda day, hour: datetime(2027, 1, day, hour, tzinfo=timezone.utc)
        found = link([row], guide(programme("sky", at(30, 10), 2, "Boxing: Fury v Usyk"),
                                  programme("sky", at(30, 19), 5, "Live Boxing: Fury v Usyk 3")))[row["id"]][1]
        self.assertEqual([c["programme_start_utc"][:13] for c in found], ["2027-01-30T19"])
        # Midnight UTC in a source is a card that starts late the evening before.
        found = link([row], guide(programme("tnt", at(29, 23), 5, "Boxing: Fury v Usyk 3"),
                                  programme("tnt", at(30, 20), 3, "Boxing: Fury v Usyk 3")))[row["id"]][1]
        self.assertEqual([c["programme_start_utc"][:13] for c in found], ["2027-01-29T23"])

    def test_a_bout_without_a_time_is_not_called_unlisted_or_given_a_press_conference(self):
        row = event("boxing", "Daniel Dubois", "Joseph Parker", "Boxing", start="2027-01-30T12:00:00+00:00", start_precision="date_only")
        press = guide(programme("sky", datetime(2027, 1, 30, 13, tzinfo=timezone.utc), 1,
                                "Live Boxing: Dubois v Parker - The Final Press Conference", live=True))
        gaps, listed = {}, []
        ids = {("uk_freeview", "sky"): (SKY, "registry", "high", ())}
        saved, linking._channel_identity_index = linking._channel_identity_index, lambda guides, *a, **k: (ids, list(guides.items()))
        try:
            self.assertEqual(linking.broadcast_candidates([row], press, NOW, gaps=gaps, guide_events=listed), {})
        finally:
            linking._channel_identity_index = saved
        self.assertEqual(gaps, {row["id"]: "time_unconfirmed"})

    def test_an_initial_does_not_join_two_brothers(self):
        rows = [event("boxing", home, "Tony Harrison", "Boxing", source_id=source, id=source)
                for home, source in (("Jermall Charlo", "a"), ("J. Charlo", "b"), ("Jermell Charlo", "c"))]
        self.assertEqual(len(linking.merge_events(rows)), 2)

    def test_a_guide_time_never_reaches_the_public_feed(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "s.sqlite3")
            store.configure({"setup_complete": True, "sports": {"thesportsdb": True}, "epg": {"farleyflex": True},
                             "publication_approvals": ["thesportsdb"]})
            store.save_snapshot("sports:thesportsdb", {"events": [{
                "id": "thesportsdb:1", "source_id": "thesportsdb", "sport": "Fighting", "competition": "UFC",
                "title": "UFC 336 Van vs Kape", "participants": ["Van", "Kape"], "start_utc": "2027-01-30T12:00:00+00:00",
                "start_precision": "date_only", "status_normalized": "scheduled", "broadcasts": [], "broadcast_verified": False}]})
            show = datetime(2027, 1, 31, 3, tzinfo=timezone.utc)
            store.save_snapshot("epg:farleyflex", {"source_id": "farleyflex", "channels": {"t": "TNT Sports 1"},
                                                   "programmes": [programme("t", show, 4, "Live UFC 336: Van v Kape", live=True)]})
            Engine(store)._materialize(now=NOW)

            def rows(private=False):
                files = feed.build_feed(store, now=NOW, private=private)[1]
                return [e for data in files.values() if b"Kape" in data for e in json.loads(data).get("events", [])
                        if "Kape" in str(e.get("title"))]
            self.assertEqual({e["start_utc"] for e in rows(True)}, {show.isoformat()})
            for row in rows():
                self.assertEqual(row["start_precision"], "date_only")
                self.assertFalse(any(link["binds"] for link in row.get("broadcast_links") or []))
            # The approvals changed since the last collection: the public feed is then built from the private events.
            store.configure({"publication_approvals": ["thesportsdb", "football_data"]})
            self.assertEqual([e for e in rows() if e["start_precision"] != "date_only"], [])

    def test_a_founding_year_is_not_an_old_season(self):
        self.assertFalse(linking.names_past_year("Serie A: Como 1907 - US Lecce", "", 2027))
        self.assertTrue(linking.names_past_year("World Cup 1966: England v West Germany", "", 2027))

    def test_a_channel_that_joins_late_is_kept_only_in_a_long_match(self):
        start = NOW + timedelta(hours=8)
        for sport, league, home, away, word, channels in (
                ("american_football", "american_football.nfl", "Detroit Lions", "New York Giants", "NFL", {SKY, TNT}),
                ("football", "football.premier_league", "Aston Villa", "Liverpool", "Premier League", {TNT})):
            row = event(sport, home, away, word, league, start=start.isoformat())
            links = link([row], guide(programme("tnt", start, 3, "%s: %s v %s" % (word, home, away), live=True),
                                      programme("sky", start + timedelta(minutes=70), 2, "%s: %s v %s" % (word, home, away), live=True)), [])
            candidates = links[row["id"]][1]
            self.assertEqual({c["canonical_channel_id"] for c in candidates}, channels)
            row.update(broadcast_candidates=candidates, broadcast_status="single_guide_match")
            for candidate in candidates:
                if candidate["canonical_channel_id"] == SKY:
                    self.assertEqual(candidate["match_confidence"], "guide_listed")
                    self.assertFalse(linking.guide_corroborated(row, candidate))
                    self.assertFalse(linking.link_binds(row, candidate, False))
            from sportsliveinfo import feed
            self.assertEqual([x["canonical_channel_id"] for x in feed._broadcast_links(row)], [TNT])          # public
            self.assertEqual({x["canonical_channel_id"] for x in feed._broadcast_links(row, private=True)}, channels)


if __name__ == "__main__":
    unittest.main()
