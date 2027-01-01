"""Old copies are removed from the private feed's history once a day, and nothing else is ever touched."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sportsliveinfo import feed, server, storage
from sportsliveinfo.engine import HISTORY_KEY, Engine


class GitHub:
    """One invented repository's answers; ``calls`` holds what was asked of it."""

    def __init__(self, **changes):
        self.private, self.name, self.parents, self.newest, self.tree, self.calls = True, "o/r", [{"sha": "old"}], ["new", "new"], "tree", []
        self.__dict__.update(changes)

    def __call__(self, owner, repository, token):
        def api(method, path, body=None, step="request"):
            self.calls.append((method, path, body))
            if path == "":
                return {"private": self.private, "full_name": self.name}
            if method == "GET" and "/git/ref/" in path:
                return {"object": {"sha": self.newest.pop(0)}}
            if method == "GET":
                return {"message": "feed", "parents": self.parents, "tree": {"sha": "tree"}}
            return {"sha": "alone", "tree": {"sha": self.tree}}
        return api

    def written(self):
        return [call[:2] for call in self.calls if call[0] != "GET"]


def trim(github, repository="r"):
    with patch.object(Engine, "_github_api", staticmethod(github)):
        return Engine._github_trim("o", repository, "main", "t", "new")


class TrimTests(unittest.TestCase):
    def test_one_commit_with_the_same_files(self):
        github = GitHub()
        self.assertEqual(trim(github), "trimmed")
        self.assertEqual(github.written(), [("POST", "/git/commits"), ("PATCH", "/git/refs/heads/main")])
        made, moved = [call[2] for call in github.calls if call[0] != "GET"]
        self.assertEqual((made["tree"], made["parents"], moved), ("tree", [], {"sha": "alone", "force": True}))

    def test_nothing_is_written_when_anything_is_different(self):
        for changes, result in (({"parents": []}, "nothing"), ({"newest": ["somebody"]}, "moved")):
            github = GitHub(**changes)
            self.assertEqual((trim(github), github.written()), (result, []))
        for changes in ({"private": False}, {"private": None}, {"name": "o/other"}):
            github = GitHub(**changes)
            with self.assertRaises(RuntimeError):
                trim(github)
            self.assertEqual(github.written(), [])

    def test_the_branch_stays_when_it_moves_meanwhile_or_the_files_differ(self):
        github = GitHub(newest=["new", "somebody"])
        self.assertEqual(trim(github), "moved")
        self.assertNotIn("PATCH", [call[0] for call in github.calls])
        github = GitHub(tree="another")
        with self.assertRaises(RuntimeError):
            trim(github)
        self.assertNotIn("PATCH", [call[0] for call in github.calls])


class DailyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name) / "sli.db")
        self.engine, self.done = Engine(self.store), []

    def run_once(self, repository="r", result="trimmed", commit="new"):
        def work(*values):
            self.done.append(values)
            if isinstance(result, Exception):
                raise result
            return result
        with patch.object(Engine, "_github_trim", staticmethod(work)):
            self.engine._trim_private_history("o", repository, "main", "t", commit)
        return len(self.done)

    def test_once_a_day(self):
        self.assertEqual([self.run_once(), self.run_once()], [1, 1])
        self.store._put(HISTORY_KEY, {"at": (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()})
        self.assertEqual(self.run_once(), 2)

    def test_never_the_public_feed_or_the_picture_repository(self):
        self.store.configure({"github": {"owner": "o", "repository": "Public"}, "pictures": {"repository": "pictures"}})
        self.assertEqual([self.run_once("public"), self.run_once("Pictures"), self.run_once("r")], [0, 0, 1])

    def test_switched_off_or_without_a_new_commit(self):
        self.assertEqual(self.run_once(commit=None), 0)
        self.store.configure({"trim_private_history": False})
        self.assertEqual(self.run_once(), 0)

    def test_a_failure_is_only_reported(self):
        with self.assertLogs("sportsliveinfo", "WARNING"):
            self.run_once(result=RuntimeError("GitHub refused"))
        job = self.store.recent_jobs(1, provider="private_history")[0]
        self.assertEqual((job["state"], job["details"]), ("failed", "GitHub refused; the feed itself is published"))

    def test_only_after_the_private_feed(self):
        seen = []
        for private in (False, True):
            manifest, files = feed.build_feed(self.store, private=private)
            with patch.object(Engine, "_github_commit", return_value="new"), \
                    patch.object(self.engine, "_trim_private_history", lambda *values: seen.append((private, values[-1]))):
                self.engine._commit_feed("o", "r", "main", "t", manifest, files, {"revisions": []}, "state_%s" % private,
                                         "job", "Feed", private)
        self.assertEqual(seen, [(True, "new")])

    def test_the_switch_is_on_the_settings_page(self):
        self.assertIn('name="trim_private_history"', Path(server.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
