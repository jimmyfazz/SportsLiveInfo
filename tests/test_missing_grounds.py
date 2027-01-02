"""0.3.73: the file of grounds without a picture. Invented grounds and clubs only; no network."""
import re
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ingress_test_support import IngressTestClient
from sportsliveinfo import missing_grounds, picture_list, venue_art
from sportsliveinfo.storage import Store

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def event(number, venue, home="Quill Town", sport="football", priority=15, tier="core", city="Quillham", country="England", **more):
    return dict({"id": "e%d" % number, "title": "%s v Visitors %d" % (home, number), "participants": [home, "Visitors %d" % number],
                 "sport": sport, "venue": venue, "start_utc": "2026-12-%02dT15:00:00Z" % (25 + number % 5), "tier": tier,
                 "status_normalized": "scheduled", "competition": "Quill League", "category_priority": priority,
                 "venue_details": {"city": city, "name": venue}, "competition_country": country}, **more)


def catalog(*venues):
    return venue_art.Catalog({"schema": venue_art.SCHEMA, "source": {}, "venues": [
        {"venue_id": "venue." + slug, "slug": slug, "display_name": name, "aliases": [name],
         "images": [{"path": "images/%s.png" % slug, "role": "primary", "variant_id": slug, "sha256": "0" * 64, "width": 1672,
                     "height": 941, **({"sports": sports} if sports else {})}]} for slug, name, sports in venues]})


HAVE = catalog(("old-ground", "Old Ground", None), ("quillers-field", "Quillers Field", None), ("slate-hall", "Slate Hall", ["boxing"]))


def made(*events, have=HAVE):
    return missing_grounds.text(picture_list.gaps(events, NOW), have, NOW)


def entry(text, name):
    return re.search(r"^\d+\. %s\n((?:   .*\n)+)" % re.escape(name), text, re.M)[1]


def third(text):
    return text.split("PART 3. THE")[1].split("PART 4. DO")[0]


class TheFile(unittest.TestCase):
    def test_it_is_the_whole_instruction(self):
        name, text = made(event(1, "Feather Park"))
        self.assertEqual(name, "missing-grounds-2026-12-24.txt")
        for words in ("ACCURATE, OR NOT AT ALL", "Nothing may be imagined", "at least TWO recent, independent photographs", "Not made",
                      "Never hand over the closest one", "ADD-THESE-LINES.txt", "CHECKED.txt", "upload-pack-01.zip", "1672 x 941"):
            self.assertIn(words, " ".join(text.split()))
        self.assertNotIn("{pack}", text)

    def test_an_entry_gives_the_file_and_both_lines(self):
        found = entry(made(event(1, "Feather Park"))[1], "Feather Park")
        for line in ("Quillham, England", "incoming/images/feather-park.png", "Feather Park = Feather Park", "Quill Town = Feather Park"):
            self.assertIn(line, found)

    def test_every_name_is_found_again_by_this_app_and_the_tvs(self):
        def tv(name):       # the TV app's reading of a name: any sign is a space, accents are dropped
            import unicodedata
            text = unicodedata.normalize("NFD", name)
            return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c)).lower()).strip()
        names = ["Quill's Park", "Al Quill’a Field", "Stade Quill-Plume", "Città – Plume", "QPR Meat Co. Ground", "Plume Oval, Quillham"]
        text = made(*[event(i, name, home="Club %d" % i) for i, name in enumerate(names)])[1]
        for name in names:
            found = entry(text, name)
            picture = re.search(r"images/(.*)\.png", found)[1].replace("-", " ")
            line = re.search(r"names\.txt: +(.*?) = (.*)", found)
            known = [picture] + ([line[2]] if line else [])
            self.assertIn(venue_art.normalize_venue_name(name), map(venue_art.normalize_venue_name, known), name)
            self.assertIn(tv(name), map(tv, known), name)
            if line:
                self.assertEqual(tv(line[1]), picture)
                self.assertNotIn(",", line[2])
        self.assertNotIn("names.txt", entry(text, "Plume Oval, Quillham"))      # a comma would make two names of it

    def test_the_order_is_football_at_home_first(self):
        text = third(made(event(1, "Rink One", "Quill Bears", "ice_hockey", 1, country="USA"), event(2, "Far Field", priority=22, country="Spain"),
                          event(3, "Tiny Field", priority=90, tier="extra"), event(4, "League Field"),
                          event(5, "Small Home", priority=90), event(6, "Shared Oval", "Oval Club", "rugby_union", 5, country="France"),
                          event(7, "Shared Oval", "Oval Town", "football", 25, country="France"))[1])
        self.assertEqual(re.findall(r"^\d+\. (.*)$", text, re.M),
                         ["League Field", "Small Home", "Far Field", "Shared Oval", "Rink One", "Tiny Field"])
        self.assertLess(text.index("From here on"), text.index("Tiny Field"))
        shared = entry(text, "Shared Oval")
        self.assertIn("images/shared-oval.png", shared)
        self.assertIn("review-variants/shared-oval-rugby-union.png", shared)

    def test_what_is_not_drawn(self):
        text = made(event(1, "TBC, TBC"), event(2, "Old Ground"), event(3, "Stadio Comunale"), event(4, "Twin Park", city="Here"),
                    event(5, "Twin Park", city="There"), event(6, "Quiller's Field"), event(7, "Slate Hall"))[1]
        todo = third(text)
        for name in ("TBC", "Old Ground", "Comunale", "Twin Park", "Quiller's Field"):
            self.assertNotIn(name, todo)
        self.assertIn("Stadio Comunale (Quillham): more than one ground", text)
        self.assertIn("Twin Park (Here, There): more than one ground", text)
        self.assertIn("Quillers Field = Quiller's Field", text)
        # A known ground drawn for another sport only needs the view for this one.
        self.assertIn("review-variants/slate-hall-football.png", todo)
        self.assertNotIn("images/slate-hall.png", todo)

    def test_a_picture_added_since_is_left_out(self):
        gaps = picture_list.gaps([event(1, "Feather Park"), event(2, "Plume Park")], NOW)
        text = third(missing_grounds.text(gaps, catalog(("feather-park", "Feather Park", None)), NOW)[1])
        self.assertNotIn("Feather Park", text)
        self.assertIn("Plume Park", text)

    def test_clubs_only(self):
        found = entry(made(event(1, "Feather Park", "Quill Women"), event(2, "Feather Park", "Quill, Town"), event(3, "Feather Park", "Réal Quill"),
                           event(4, "Feather Park", "Real Quill"))[1], "Feather Park")
        self.assertIn("clubs.txt:  Réal Quill = Feather Park", found)

    def test_a_name_cannot_leave_its_line(self):
        text = made(event(1, "Feather\nPark\n9. Other", title="A\n\nPART 9"))[1]
        self.assertNotIn("\n9. Other", text)
        self.assertNotIn("\nPART 9", text)

    def test_a_record_of_the_version_before_still_works(self):
        old = {"total": 1, "grounds": [{"ground": "Feather Park", "sport": "football", "events": 1, "core": True,
                                        "next": "2026-12-26T15:00:00Z", "event": "A v B"}]}
        self.assertIn("images/feather-park.png", missing_grounds.text(old, HAVE, NOW)[1])
        self.assertIn("GROUNDS TO MAKE (0)", missing_grounds.text({}, HAVE, NOW)[1])


class Racecourses(unittest.TestCase):
    HAVE = catalog(("quillham-racecourse", "Quillham Racecourse", None))

    def reference(self, venue, sport):
        return venue_art.event_references({"venue": venue, "sport": sport, "participants": []}, self.HAVE)[0]

    def test_a_town_means_its_course_for_racing_only(self):
        self.assertEqual(self.reference("Quillham", "horse_racing")["venue_id"], "venue.quillham-racecourse")
        for sport in ("football", "rugby_union", "cricket"):
            self.assertIsNone(self.reference("Quillham", sport))
        self.assertIsNone(self.reference("Plumeham", "horse_racing"))
        self.assertIsNone(self.reference("", "horse_racing"))

    def test_the_file_asks_for_it_under_that_name(self):
        racing = event(1, "Quillham", "", "horse_racing", participants=["Quillham (Afternoon Jump)"])
        found = entry(made(racing)[1], "Quillham")
        self.assertIn("images/quillham-racecourse.png", found)
        self.assertIn("Quillham Racecourse = Quillham Racecourse", found)
        self.assertNotIn("clubs.txt", found)


class ThePage(unittest.TestCase):
    def test_the_file_and_the_copy_on_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "db.sqlite3")
            try:
                store.configure({"pictures": {"owner": "example-owner", "repository": "Example-Pictures-Zz9", "token": "github_pat_exampleOnly"}})
                with closing(IngressTestClient(store, "csrf", memory=True)) as client:
                    def read(path):
                        with closing(client.open(client.base + path)) as answer:
                            return answer.read().decode(), answer.headers
                    self.assertNotIn("missing-grounds.txt", read("?page=publishing")[0])
                    store._put(picture_list.GAPS_KEY, dict(picture_list.gaps(
                        [event(i, "Ground %s <b>" % chr(65 + i // 26) + chr(65 + i % 26), home="Club %d" % i) for i in range(70)], NOW), at=NOW.isoformat()))
                    text, headers = read("missing-grounds.txt")
                    self.assertRegex(headers["Content-Disposition"], r'^attachment; filename="missing-grounds-\d{4}-\d\d-\d\d\.txt"$')
                    self.assertTrue(headers["Content-Type"].startswith("text/plain"))
                    self.assertIn("GROUNDS TO MAKE (70)", text)
                    page = read("?page=publishing")[0]
                    for words in ("70 grounds in upcoming events have no picture", "The first 60 are shown", 'href="missing-grounds.txt"', "&lt;b&gt;"):
                        self.assertIn(words, page)
                    self.assertNotIn("<b>A", page)
                    for private in ("example-owner", "Example-Pictures-Zz9", "github_pat_exampleOnly"):
                        self.assertNotIn(private, text)
            finally:
                getattr(store, "close", lambda: None)()


if __name__ == "__main__":
    unittest.main()
