"""A country tag in a channel's own name (contract 4.0 step 1), and rounds a viewer can read (contract 4.5). Names are invented."""
import re
import unittest

from sportsliveinfo import coverage, dictionary, feed

DOCUMENT = {"channels": [
    {"id": "LakeTV.se", "name": "Lake TV", "country": "SE"}, {"id": "LakeTV.dk", "name": "Lake TV", "country": "DK"},
    {"id": "FjordTV.se", "name": "Fjord TV", "country": "SE"},
    {"id": "HillDoku.de", "name": "Hill Doku", "country": "DE"}, {"id": "HillTV.de", "name": "Hill TV", "country": "DE"},
    {"id": "HillTV.at", "name": "Hill TV", "country": "AT"},
    {"id": "RiverBangla.in", "name": "River Bangla", "country": "IN"}, {"id": "DeltaNews.in", "name": "Delta News", "country": "IN"},
    {"id": "DeltaNews.bd", "name": "Delta News", "country": "BD"},
    {"id": "StepFilm.ru", "name": "Step Film", "country": "RU"}, {"id": "StepNews.ua", "name": "Step News", "country": "UA"}]}


class CountryTagTests(unittest.TestCase):
    def setUp(self):
        self.resolver = dictionary.Resolver(DOCUMENT)

    def found(self, category, name):
        row = coverage.reconcile_channel({"category": category, "name": name}, resolver=self.resolver)
        return row["market"], row["identity"]

    def test_the_tag_wins_over_the_section(self):
        for name in ("DK | Lake TV HD", "|DK| Lake TV", "DK: Lake TV"):
            self.assertEqual(self.found("INT | Scandinavia", name), ("DK", "LakeTV.dk"), name)
        self.assertEqual(self.found("INT | Scandinavia", "Lake TV"), ("SE", "LakeTV.se"))
        self.assertEqual(self.found("INT | Germany", "AT: Hill TV"), ("AT", "HillTV.at"))
        self.assertEqual(self.found("INT | Russia", "UKR | Step News"), ("UA", "StepNews.ua"))

    def test_a_channel_the_tagged_country_has_not(self):
        # Where a neighbour's channel is the same one, the section still answers; elsewhere nothing does.
        self.assertEqual(self.found("IN | Bangla", "BD | River Bangla"), ("IN", "RiverBangla.in"))
        self.assertEqual(self.found("IN | Bangla", "BD | Delta News"), ("BD", "DeltaNews.bd"))
        self.assertEqual(self.found("INT | Germany", "AT: Hill Doku"), ("DE", "HillDoku.de"))
        self.assertEqual(self.found("INT | Scandinavia", "DK | Fjord TV"), ("DK", "FjordTV.se"))    # Denmark's list has Sweden's too
        self.assertEqual(self.found("INT | Russia", "UKR | Step Film"), ("UA", ""))

    def test_tags_that_can_mean_something_else(self):
        for category, name, market in (("AR | Concerts", "CH| Hill TV", "MENA"), ("INT | Germany", "AR: Hill TV", "DE"),
                                       ("UK | Kids", "NO - Lake TV", "GB"), ("UK | Kids", "No: Lake TV", "GB"),
                                       ("UK | Kids", "NORTH | Lake TV", "GB")):
            self.assertEqual(coverage.market_of(category, name), market, name)

    def test_it_is_published_as_a_rule(self):
        rule = feed.channels_document()["normalisation"]["name_countries"]
        tag = re.compile(rule["pattern"])
        for name in ("DK | Lake TV", "|NO| Lake TV", "UKR: Step News", "CH| Hill TV", "Lake TV"):
            said = tag.match(name)
            self.assertEqual(rule["markets"].get(said.group(1)) if said else None, coverage.tagged_market(name), name)
        self.assertEqual(rule["then_section"], {"AT": ["DE"], "BD": ["GB", "IN"]})


class RoundTests(unittest.TestCase):
    def said(self, round_, competition="football.other", sport="football", sources=("thesportsdb",), **more):
        return feed.published_round(dict({"round": round_, "competition_id": competition, "sport": sport, "sources": list(sources)}, **more))

    def test_cup_rounds_become_stages(self):
        for code, stage in (("64", "THIRD_ROUND"), ("32", "FOURTH_ROUND"), ("125", "QUARTER_FINALS"), ("200", "FINAL")):
            self.assertEqual(self.said(code, "football.fa_cup"), (None, stage))
        self.assertEqual(self.said("16", "football.efl_cup"), (None, "FOURTH_ROUND"))
        self.assertEqual(self.said("7", "football.europa_league"), ("7", None))           # a matchday stays one
        self.assertEqual(self.said("32", "football.europa_league"), (None, "ROUND_OF_32"))
        self.assertEqual(self.said("9", "football.europa_league"), (None, None))
        self.assertEqual(self.said("0", "football.efl_cup"), (None, None))               # the source's "no round"
        self.assertEqual(self.said("7", "football.fa_cup"), (None, None))
        self.assertEqual(self.said("32", "football.efl_trophy"), (None, "ROUND_OF_32"))
        self.assertEqual(self.said("2", "football.efl_trophy"), ("2", None))
        self.assertEqual(self.said("150", "basketball.cup", "basketball"), (None, "SEMI_FINALS"))
        self.assertEqual(self.said("16", "football.champions_league", stage="LAST_16"), (None, "LAST_16"))

    def test_matchdays_and_words_stay(self):
        for round_, competition, sport in (("32", "football.premier_league", "football"), ("0 - Qualifying", "football.other", "football"),
                                           ("Quarter-finals", "football.other", "football"), ("37", "ice_hockey.other", "ice_hockey"),
                                           ("16", "rugby_union.premiership", "rugby_union"), ("4", "motorsport.formula_1", "motorsport")):
            self.assertEqual(self.said(round_, competition, sport), (round_, None))
        self.assertEqual(self.said("18", "football.premier_league", stage="REGULAR_SEASON"), ("18", "REGULAR_SEASON"))

    def test_numbers_nobody_can_read_are_left_out(self):
        for round_, sport in (("80", "darts"), ("17", "snooker"), ("133", "boxing"), ("0", "basketball"), ("0", "mma"), ("500", "football")):
            self.assertEqual(self.said(round_, sport + ".other", sport), (None, None), round_)
        self.assertEqual(self.said("125", sport="volleyball", sources=["api_sports_volleyball"]), (None, None))     # not that source's code
        self.assertEqual(self.said(None), (None, None))

    def test_in_the_feed(self):
        event = {"id": "x:1", "title": "Lake v Hill", "sport": "football", "competition_id": "football.fa_cup", "round": "64",
                 "sources": ["thesportsdb"], "start_utc": "2027-01-09T15:00:00+00:00", "participants": ["Lake", "Hill"]}
        row = feed._event_public(event)
        self.assertEqual((row.get("round"), row["stage"], event["round"]), (None, "THIRD_ROUND", "64"))
        self.assertNotIn("stage", feed._event_public(dict(event, sport="darts", competition_id="darts.other", round="80")))


if __name__ == "__main__":
    unittest.main()
