"""0.3.56: the owner's own picture list. Invented grounds, pictures and circuits only; no network."""
import copy
import io
import json
import logging
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from ingress_test_support import IngressTestClient
from sportsliveinfo import feed, picture_list, venue_art
from sportsliveinfo.engine import Engine
from sportsliveinfo.storage import Store

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
OWNER, REPOSITORY, TOKEN = "example-owner", "Example-Pictures-Zz9", "github_pat_exampleOnly"
SECRETS = (OWNER, REPOSITORY, TOKEN)
PRIVATE_WORDS = ("venue_art", "venue_map", "sli.venue-", "images/quill", "maps/", "picture")


def image(path, number=1, role="primary", variant=None, **changes):
    return dict({"path": path, "role": role, "sha256": "%064x" % number, "bytes": 1000 + number, "width": 1672, "height": 941,
                 "variant_id": variant or path.rsplit("/", 1)[-1][:-4]}, **changes)


def ground(slug, name, *images, aliases=None):
    return {"venue_id": "venue." + slug, "slug": slug, "display_name": name, "sport_group": "Football",
            "aliases": [name] if aliases is None else aliases, "art_status": "available" if images else "missing",
            "images": list(images)}


def plan(slug, names, circuits, number=900):
    return {"map_id": "map." + slug, "names": names, "circuit_ids": circuits, "path": "maps/%s/circuit-map.png" % slug,
            "sha256": "%064x" % number}


def listing(version=1, venues=None, maps=None):
    return {"schema": "sli.venue-art-roster/1", "source": {"version": version},
            "venues": venues if venues is not None else [ground("quill-park", "Quill Park", image("images/quill-park.png"))],
            "maps": maps or []}


def built_in():
    """A small stand-in for the roster built into the app."""
    def row(slug, name, *images):
        return dict(ground(slug, name, *images))
    return venue_art.Catalog({"schema": venue_art.SCHEMA, "source": {}, "venues": [
        row("old-ground", "Old Ground", image("images/old-ground.png", 50)),
        row("bare-field", "Bare Field"),
        row("twin-hall", "Twin Hall", image("images/twin-hall.png", 51),
            image("images/twin-hall-basketball.png", 52, "alternate", sports=["basketball"]))]})


def event(number, venue=None, sport="football", **changes):
    return dict({"id": "ev-%d" % number, "sport": sport, "competition": "Example League", "competition_id": "football.premier_league",
                 "participants": ["Northtown", "Southport"], "title": "Northtown v Southport", "start_utc": "2026-12-26T15:00:00Z",
                 "start_precision": "exact", "status": "NS", "status_normalized": "scheduled", "source_id": "football_data",
                 "sources": ["football_data"], "source_native_ids": {"football_data": str(number)},
                 "broadcast_candidates": []}, **({"venue": venue} if venue else {}), **changes)


class GitHub:
    """Answers like GitHub's contents API, and remembers what was asked."""
    def __init__(self):
        self.body, self.etag, self.error, self.asked = b"", '"1"', None, []

    def serve(self, document):
        self.body, self.etag = json.dumps(document).encode(), '"%d"' % (int(self.etag.strip('"')) + 1)

    def __call__(self, request, timeout=None):
        self.asked.append(request)
        if self.error == "offline":
            raise urllib.error.URLError("no route to %s/%s" % (OWNER, REPOSITORY))
        code = self.error or (304 if request.get_header("If-none-match") == self.etag else 200)
        if code != 200:
            raise urllib.error.HTTPError(request.full_url, code, REPOSITORY, {}, io.BytesIO(b"{}"))
        answer = io.BytesIO(self.body)
        answer.headers = {"ETag": self.etag}
        return answer


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.db"
        self.store = Store(self.path)
        self.github = GitHub()
        self.base = built_in()
        for target, replacement in (("sportsliveinfo.picture_list._open", self.github),
                                    ("sportsliveinfo.venue_art.built_in", lambda: self.base)):
            patcher = patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store.configure({"setup_complete": True, "publication_approvals": ["football_data"],
                              "private_feed": {"owner": "example-owner", "repository": "feed", "enabled": True},
                              "github": {"token": "github_pat_publisher"},
                              "pictures": {"owner": OWNER, "repository": REPOSITORY}})
        self.events(event(1, "Quill Park"))

    def events(self, *rows):
        self.store.save_snapshots({"sports": {"events": list(rows), "generated_at": NOW.isoformat()},
                                   "sports-public": {"events": list(rows), "generated_at": NOW.isoformat()}})

    def read(self, document=None):
        if document is not None:
            self.github.serve(document)
        return picture_list.refresh(self.store, self.store.config(), NOW)

    def feed(self, private=True):
        manifest, files = feed.build_feed(self.store, now=NOW, private=private)
        rows, catalog = {}, None
        for asset in manifest["assets"]:
            body = json.loads(files[asset["path"]])
            if asset["kind"] == "venue_art_catalog":
                catalog = {row["venue_id"]: row for row in body["venues"]}
            elif isinstance(body, dict):
                rows.update({row["id"]: row for row in body.get("events") or [] if isinstance(row, dict) and "id" in row})
        return manifest, files, rows, catalog

    def art(self, number=1):
        return self.feed()[2]["ev-%d" % number].get("venue_art")

    def paths(self, number=1):
        return [row["path"] for row in (self.art(number) or {}).get("image_refs", [])]


class NewPictures(Case):
    def test_a_new_ground_reaches_the_next_private_feed(self):
        self.assertIsNone(self.art())
        self.assertTrue(self.read(listing()))
        self.assertEqual(self.paths(), ["images/quill-park.png"])
        self.assertIn("venue.quill-park", self.feed()[3])

    def test_a_replaced_picture_a_second_view_and_a_first_picture(self):
        self.events(event(1, "Quill Park"), event(2, "Bare Field"), event(3, "Old Ground"))
        self.read(listing())
        self.assertFalse(self.art(2)["art_available"])
        self.read(listing(2, [
            ground("quill-park", "Quill Park", image("images/quill-park.png", 7), image("images/quill-park-night.png", 8, "alternate")),
            ground("bare-field", "Bare Field", image("images/bare-field.png", 9))]))
        self.assertEqual([(row["path"], row["sha256"]) for row in self.art()["image_refs"]],
                         [("images/quill-park.png", "%064x" % 7), ("images/quill-park-night.png", "%064x" % 8)])
        self.assertTrue(self.art(2)["art_available"])
        self.assertEqual(self.paths(3), ["images/old-ground.png"])       # only built in: kept

    def test_the_event_and_the_catalogue_agree_field_by_field(self):
        self.events(event(1, "Quill Park"), event(2, "Old Ground"), event(3, "Twin Hall", "basketball"))
        self.read(listing())
        _, _, rows, catalog = self.feed()
        for row in rows.values():
            known = {item["path"]: item for item in catalog[row["venue_art"]["venue_id"]]["images"]}
            for ref in row["venue_art"]["image_refs"]:
                self.assertEqual(ref, {key: known[ref["path"]][key] for key in ref})
                self.assertEqual(set(ref), {"path", "role", "variant_id", "sha256", "width", "height"})

    def test_a_picture_listed_as_its_own_ground_stays_with_the_real_ground_and_sport(self):
        self.events(event(1, "Twin Hall", "basketball"), event(2, "Twin Hall", "boxing"), event(3, "Bare Field", "cricket"),
                    event(4, "Bare Field"))
        self.read(listing(1, [
            ground("twin-hall", "Twin Hall", image("images/twin-hall.png", 51)),
            ground("twin-hall-basketball", "Twin Hall Basketball", image("images/twin-hall-basketball.png", 60)),
            ground("bare-field-cricket", "Bare Field Cricket", image("images/bare-field-cricket.png", 61))]))
        self.assertEqual([self.paths(1), self.paths(2)], [["images/twin-hall-basketball.png"], ["images/twin-hall.png"]])
        self.assertEqual(self.art(1)["image_refs"][0]["sha256"], "%064x" % 60)
        self.assertEqual([self.paths(3), self.paths(4)], [["images/bare-field-cricket.png"], []])
        self.assertNotIn("venue.twin-hall-basketball", self.feed()[3])

    def test_letters_without_an_accent_form(self):
        self.read(listing(1, [ground("brondby-ground", "Brøndby Ground", image("images/b.png")),
                              ground("lodz-field", "Łódź Field", image("images/l.png", 2))]))
        self.events(event(1, "Brondby Ground"), event(2, "Lodz Field"), event(3, "BRØNDBY GROUND"))
        self.assertEqual([self.paths(n) for n in (1, 2, 3)], [["images/b.png"], ["images/l.png"], ["images/b.png"]])
        self.assertEqual(venue_art.normalize_venue_name("Æ œ ß đ ı ð þ"), "ae oe ss d i d th")


class Names(Case):
    def test_a_name_with_two_owners_gives_neither_and_takes_nothing_away(self):
        self.events(event(1, "The Oval Yard"), event(2, "Old Ground"), event(3, "Quill Park"))
        self.read(listing(1, [
            ground("quill-park", "Quill Park", image("images/q.png"), aliases=["Quill Park", "The Oval Yard", "Old Ground"]),
            ground("reed-park", "Reed Park", image("images/r.png", 2), aliases=["Reed Park", "The Oval Yard"])]))
        self.assertEqual([self.paths(1), self.paths(2), self.paths(3)], [[], ["images/old-ground.png"], ["images/q.png"]])

    def test_a_ground_without_names_uses_its_display_name_only_when_free(self):
        self.events(event(1, "Quill Park"), event(2, "Old Ground"))
        self.read(listing(1, [ground("quill-park", "Quill Park", image("images/q.png"), aliases=[]),
                              ground("other-old", "Old Ground", image("images/o.png", 2), aliases=[])]))
        self.assertEqual([self.paths(1), self.paths(2)], [["images/q.png"], ["images/old-ground.png"]])

    def test_a_shared_name_still_needs_its_rule(self):
        self.events(event(1, "Allianz Stadium", "rugby_union", participants=["Northtown", "Southport"]))
        self.read(listing(1, [ground("quill-park", "Quill Park", image("images/q.png"), aliases=["Allianz Stadium"])]))
        self.assertIsNone(self.art())

    def test_no_likeness(self):
        self.read(listing())
        self.events(event(1, "Quill Park Stadium"), event(2, "Quil Park"), event(3, title="Quill Park Cup"))
        self.assertEqual([self.art(n) for n in (1, 2, 3)], [None, None, None])


class Plans(Case):
    def setUp(self):
        super().setUp()
        self.read(listing(1, [ground("quill-ring", "Quill Ring", image("images/quill-ring.png"))],
                          [plan("quill-ring", ["Quill Ring", "Circuit of Quill"], ["quill"]),
                           plan("reed-short", ["Reed Ring"], ["reed"], 901), plan("reed-long", ["Reed Ring"], ["reed"], 902)]))

    def race(self, number, venue=None, **changes):
        return event(number, venue, "motorsport", participants=[], title="Example Grand Prix",
                     competition_id="motorsport.formula_1", **changes)

    def test_a_plan_by_name_or_circuit(self):
        self.events(self.race(1, "Circuit of Quill"), self.race(2, circuit_id="quill"), self.race(3, "Somewhere"),
                    self.race(4, circuit_id="reed"), self.race(5, "Reed Ring"))
        manifest, _, rows, _ = self.feed()
        expected = {"schema": "sli.venue-map-ref/1", "map_id": "map.quill-ring", "path": "maps/quill-ring/circuit-map.png",
                    "sha256": "%064x" % 900}
        self.assertEqual([rows["ev-%d" % n].get("venue_map") for n in range(1, 6)], [expected, expected, None, None, None])
        self.assertIn("venue_map_private", manifest["capabilities"])
        # The circuit also finds the ground when the event does not name it.
        self.assertEqual(rows["ev-2"]["venue_art"]["venue_id"], "venue.quill-ring")

    def test_a_circuit_and_a_name_that_disagree_give_no_plan(self):
        self.read(listing(2, None, [plan("quill-ring", ["Quill Ring"], ["quill"]), plan("moss", ["Moss Ring"], ["moss"], 903)]))
        self.events(self.race(1, "Moss Ring", circuit_id="quill"))
        self.assertNotIn("venue_map", self.feed()[2]["ev-1"])

    def test_a_football_ground_with_a_circuits_name_gets_no_plan(self):
        self.events(event(1, "Quill Ring"))
        self.assertNotIn("venue_map", self.feed()[2]["ev-1"])

    def test_a_new_plan_arrives_with_a_new_list(self):
        self.events(self.race(1, circuit_id="fern"))
        self.assertNotIn("venue_map", self.feed()[2]["ev-1"])
        self.read(listing(2, None, [plan("fern", ["Fern Ring"], ["fern"])]))
        self.assertEqual(self.feed()[2]["ev-1"]["venue_map"]["map_id"], "map.fern")


class Failures(Case):
    def broken(self):
        good = listing(9)
        def change(edit):
            document = copy.deepcopy(good)
            edit(document)
            return json.dumps(document).encode()
        first = lambda document: document["venues"][0]["images"][0]  # noqa: E731
        yield "invalid JSON", b"{"
        yield "wrong schema", change(lambda d: d.update(schema="sli.venue-art-roster/2"))
        yield "no version", change(lambda d: d.update(source={}))
        yield "no grounds", change(lambda d: d.update(venues=[]))
        yield "duplicate ID", change(lambda d: d["venues"].append(dict(d["venues"][0], images=[])))
        yield "ID and slug differ", change(lambda d: d["venues"][0].update(venue_id="venue.other"))
        for path in ("/etc/x.png", "images/../../x.png", "..", "images\\x.png", "https://example.org/x.png", "images//x.png", ""):
            yield "path " + path, change(lambda d, path=path: first(d).update(path=path))
        yield "short hash", change(lambda d: first(d).update(sha256="ab"))
        yield "missing width", change(lambda d: first(d).pop("width"))
        yield "text height", change(lambda d: first(d).update(height="941"))
        yield "unsafe plan", change(lambda d: d.update(maps=[dict(plan("x", ["X"], []), path="../x.png")]))
        yield "duplicate plan", change(lambda d: d.update(maps=[plan("x", ["X"], []), plan("x", ["Y"], [])]))
        yield "too large", b" " * (picture_list.MAX_BYTES + 1)

    def test_a_bad_list_is_ignored_as_a_whole(self):
        self.read(listing())
        for name, body in self.broken():
            with self.subTest(name), self.assertLogs("sportsliveinfo.pictures", "WARNING") as logs:
                self.github.body, self.github.etag = body, '"bad"'
                self.assertFalse(self.read())
                self.assertEqual(len(logs.output), 1)
                self.assertNotIn("\n", logs.output[0])
                self.assertEqual(self.paths(), ["images/quill-park.png"])

    def test_no_answer_or_a_refused_sign_in(self):
        self.read(listing())
        for error in ("offline", 401, 403, 404, 500):
            with self.subTest(error), self.assertLogs("sportsliveinfo", "WARNING") as logs:
                self.github.error = error
                self.assertFalse(self.read())
                self.assertEqual(self.paths(), ["images/quill-park.png"])
                shown = " ".join(logs.output) + json.dumps(self.store._get(picture_list.STATUS_KEY)["reason"])
                self.assertFalse([word for word in SECRETS if word in shown])

    def test_the_last_good_copy_survives_a_restart(self):
        self.read(listing())
        self.github.error = "offline"
        self.store = Store(self.path)
        picture_list._merged.update(key=None, catalog=None)
        with self.assertLogs("sportsliveinfo", "WARNING"):
            self.read()
        self.assertEqual(self.paths(), ["images/quill-park.png"])

    def test_without_a_good_copy_the_built_in_list_is_used(self):
        self.github.error = 404
        with self.assertLogs("sportsliveinfo", "WARNING"):
            self.read()
        self.events(event(1, "Old Ground"))
        self.assertEqual(self.paths(), ["images/old-ground.png"])

    def test_an_unchanged_list_is_not_downloaded_again(self):
        self.read(listing())
        before = self.store._get(picture_list.STATE_KEY)["list"]
        self.assertFalse(self.read())
        self.assertEqual(self.github.asked[-1].get_header("If-none-match"), self.github.etag)
        self.assertEqual(self.store._get(picture_list.STATE_KEY)["list"], before)
        self.assertTrue(self.store._get(picture_list.STATUS_KEY)["ok"])

    def test_another_repositorys_copy_is_not_used(self):
        self.read(listing())
        self.store.configure({"pictures": {"repository": "another"}})
        self.assertIsNone(self.art())


class Privacy(Case):
    def test_nothing_public_and_no_name_or_token_anywhere(self):
        self.store.configure({"pictures": {"token": TOKEN}})
        self.events(event(1, "Quill Park"), event(2, sport="motorsport", participants=[], circuit_id="quill"))
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("sportsliveinfo").debug("start")
            self.read(listing(1, None, [plan("quill", ["Quill Park"], ["quill"])]))
            private, public = self.feed(), self.feed(private=False)
        shown = " ".join(logs.output) + json.dumps(self.store.recent_jobs(50))
        for text in (shown, *(json.dumps(built[0]) + b"".join(built[1].values()).decode() for built in (private, public))):
            self.assertFalse([word for word in SECRETS if word.casefold() in text.casefold()])
        text = (json.dumps(public[0]) + b"".join(public[1].values()).decode()).casefold()
        self.assertFalse([word for word in PRIVATE_WORDS if word in text])
        self.assertIn("venue_map", private[2]["ev-2"])

    def test_which_sign_in_is_used_and_only_the_list_is_read(self):
        self.read(listing())
        self.assertEqual(self.github.asked[-1].get_header("Authorization"), "Bearer github_pat_publisher")
        self.store.configure({"pictures": {"token": TOKEN}})
        self.read()
        self.assertEqual(self.github.asked[-1].get_header("Authorization"), "Bearer " + TOKEN)
        for request in self.github.asked:
            self.assertEqual((request.get_method(), request.full_url.split("/contents/")[1]), ("GET", "sli-venues.json?ref=main"))

    def test_no_setting_is_as_before(self):
        before = self.feed()[:2]
        self.store.configure({"pictures": {"owner": "", "repository": ""}})
        self.assertFalse(self.read(listing()))
        self.assertEqual(self.github.asked, [])
        self.assertEqual(self.feed()[:2], before)
        self.assertEqual(before[0].get("capabilities").count("venue_map_private"), 0)

    def test_not_read_while_the_private_feed_is_off(self):
        self.store.configure({"private_feed": {"enabled": False}})
        self.assertFalse(self.read(listing()))
        self.assertEqual(self.github.asked, [])


class ConnectionTest(Case):
    """The test button of the picture repository: read-only, and it never says the repository's name."""
    def answer(self, *replies):
        """GitHub's answers in order: a dict or bytes, or an HTTP error number."""
        asked, left = [], list(replies)

        def reply(request, timeout):
            asked.append(request)
            found = left.pop(0)
            if isinstance(found, int):
                raise urllib.error.HTTPError(request.full_url, found, "no", {}, io.BytesIO(b""))
            body = io.BytesIO(found if isinstance(found, bytes) else json.dumps(found).encode())
            body.headers = {}
            return body
        with patch("sportsliveinfo.picture_list._open", reply):
            try:
                text = picture_list.test_connection(self.store.config())
            except ValueError as exc:
                text = "failed: %s" % exc
        for secret in SECRETS[:2] + ("github_pat",):
            self.assertNotIn(secret, text)
        return text, asked

    def test_passes_and_stores_nothing(self):
        text, asked = self.answer({"private": True}, listing(7))
        self.assertIn("confirmed private", text)
        self.assertIn("with the GitHub token above: version 7, 1 grounds, 1 pictures", text)
        self.assertEqual([request.get_method() for request in asked], ["GET", "GET"])
        self.assertEqual({request.get_header("Authorization") for request in asked}, {"Bearer github_pat_publisher"})
        self.assertIsNone(self.store._get(picture_list.STATE_KEY))

    def test_says_what_is_wrong(self):
        for replies, expected in (((401,), "wrong or expired"), ((404,), "may not read it"), (({"private": False},), "not private"),
                                  (({"private": True}, 404), "the list was not found"), (({"private": True}, b"{"), "not valid JSON"),
                                  ((b"<html>",), "unexpected answer"), (({"private": True}, {"schema": "x"}), "expected format")):
            text, _ = self.answer(*replies)
            self.assertTrue(text.startswith("failed: ") and expected in text, (replies, text))
        self.store.configure({"pictures": {"owner": "", "repository": ""}})
        self.assertIn("no picture repository", self.answer()[0])

    def test_the_button(self):
        engine = Engine(self.store)
        with patch("sportsliveinfo.picture_list.test_connection", return_value="All good"), self.assertLogs("sportsliveinfo", "INFO") as logs:
            self.assertTrue(engine.start_connection_test(pictures=True))
            engine._test_threads["pictures"].join(5)
        self.assertEqual(self.store._get("connection_test:pictures")["state"], "succeeded")
        self.assertTrue(any("connection test (pictures) succeeded" in line for line in logs.output))
        with closing(IngressTestClient(self.store, "csrf", memory=True)) as client:
            page = CollectionAndPage.page(client)
            self.assertIn("Test picture repository", page)
            self.assertIn("All good", page)


class CollectionAndPage(Case):
    def test_a_collection_reads_the_list_before_it_publishes(self):
        engine, order = Engine(self.store), []
        self.store.configure({"sports": {name: name == "football_data" for name in self.store.config()["sports"]},
                              "epg": {name: False for name in self.store.config()["epg"]},
                              "github": {"owner": "example-owner", "repository": "public", "enabled": True, "auto_publish": True}})
        with patch.object(picture_list, "refresh", lambda *a: order.append("list")), \
                patch.object(engine, "_publish_job", lambda *a: order.append("publish")), \
                patch.object(engine, "_collect_standings"), patch.object(engine, "_collect_fixtures"), \
                patch.object(engine, "_collect_sport", return_value=True), patch.object(engine, "_materialize"):
            engine._collect_locked()
        self.assertEqual(order, ["list", "publish"])

    @staticmethod
    def post(client, **fields):
        data = urllib.parse.urlencode(dict(fields, action="pictures", csrf="csrf")).encode()
        with closing(client.open(urllib.request.Request(client.base, data=data, headers={
                "Content-Type": "application/x-www-form-urlencoded"}))) as response:
            return response.read().decode()

    @staticmethod
    def page(client):
        with closing(client.open(client.base + "?page=publishing")) as response:
            return response.read().decode()

    def test_the_page_saves_the_setting_and_hides_the_token(self):
        self.store.configure({"pictures": {"owner": "", "repository": ""}})
        with closing(IngressTestClient(self.store, "csrf", memory=True)) as client, \
                patch.object(client.server.engine, "start_picture_list") as start:
            self.post(client, repository="https://github.com/%s/%s" % (OWNER, REPOSITORY), token=TOKEN)
            start.assert_called_once()
            self.assertEqual(self.store.config()["pictures"], {"owner": OWNER, "repository": REPOSITORY, "token": TOKEN})
            self.post(client, repository="no owner", token="")
            self.assertEqual(self.store.config()["pictures"]["repository"], REPOSITORY)
            self.read(listing(12, None, [plan("quill", ["Quill"], ["quill"])]))
            self.events(event(1, "Quill Park"), event(2, "Unknown Meadow"))
            report = {}
            feed.build_feed(self.store, now=NOW, private=True, report=report)
            self.store._put(picture_list.GAPS_KEY, dict(report["picture_gaps"], at=NOW.isoformat()))
            page = self.page(client)
            self.assertNotIn(TOKEN, page)
            for text in ("list version 12", "4 grounds, 4 pictures, 1 track plans", "Unknown Meadow", "its own token"):
                self.assertIn(text, page)
            self.assertNotIn("<td>Quill Park", page)
            self.post(client, repository=OWNER + "/" + REPOSITORY, token="", remove="on")
            self.assertEqual(self.store.config()["pictures"]["token"], "")


if __name__ == "__main__":
    unittest.main()
