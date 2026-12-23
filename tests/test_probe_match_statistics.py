"""tools/probe_match_statistics.py: reads what a plan allows, within its own small limit. Synthetic answers, no network."""
import importlib.util
import json
import unittest
import urllib.parse
from datetime import date
from pathlib import Path

try:
    from test_match_details import AWAY, GOAL, HOME, STATISTICS, fixture
except ImportError:
    from tests.test_match_details import AWAY, GOAL, HOME, STATISTICS, fixture

SPEC = importlib.util.spec_from_file_location(
    "probe_match_statistics", Path(__file__).resolve().parents[1] / "tools" / "probe_match_statistics.py")
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
DAY = date(2026, 12, 22)


class ProbeTests(unittest.TestCase):
    def client(self, answer):
        self.asked = []

        def fetch(url, headers, max_bytes, response_headers):
            parts = urllib.parse.urlsplit(url)
            query = dict(urllib.parse.parse_qsl(parts.query))
            self.asked.append((parts.path, query))
            response_headers["x-ratelimit-requests-remaining"] = "42"
            return json.dumps(answer(parts.path, query)).encode()
        return probe.Client("https://example.invalid", {}, fetch=fetch, pause=0)

    def test_api_sports_reports_a_refused_batch_and_moving_statistics(self):
        moved = json.loads(json.dumps(STATISTICS))
        moved[0]["statistics"][0]["value"] = 6
        reads = iter((STATISTICS, moved))

        def answer(path, query):
            if "ids" in query:
                return {"errors": {"plan": "Free plans do not have access to this parameter."}, "response": []}
            if query.get("live"):
                rows = [fixture(1, events=[GOAL]), fixture(2)]
            elif "date" in query:
                rows = [fixture(9, short="FT")]
            elif query["id"] == "9":
                rows = [fixture(9, short="FT", events=[GOAL], statistics=STATISTICS)]
            else:
                rows = [fixture(1, events=[GOAL], statistics=next(reads))]
            return {"errors": [], "response": rows}
        client, slept = self.client(answer), []
        found = probe.probe_api_sports(client, DAY, wait=2, sleep=slept.append)
        self.assertEqual(found["several matches in one request"], "refused: Provider plan or season restriction")
        self.assertEqual(found["finished Premier League match"]["statistics"]["possession"], [55, 45])
        self.assertEqual(found["one match in play"]["statistics"]["shots_on_target"], [5, 2])
        self.assertIs(found["same match 2 min later"]["changed"], True)
        self.assertEqual(slept, [120])
        self.assertEqual((client.calls, client.remaining), (6, "42"))

    def test_api_sports_refusing_everything_is_reported_not_raised(self):
        found = probe.probe_api_sports(self.client(lambda path, query: {"errors": {"plan": "no"}, "response": []}), DAY)
        self.assertEqual(set(found), {"live board", "day list"})
        self.assertEqual(len(self.asked), 2)

    def test_highlightly_finished_and_live(self):
        team = lambda name, shots: {"team": {"name": name}, "statistics": [{"displayName": "Shots", "value": shots}]}  # noqa: E731

        def row(number, state):
            return {"id": number, "homeTeam": HOME, "awayTeam": AWAY, "state": {"description": state},
                    "country": {"name": "Egypt" if number == 4 else "England"}}

        def answer(path, query):
            if path.endswith("/matches"):
                return {"data": [row(4, "Finished"), row(5, "Finished")] if "leagueName" in query else [row(6, "First half"), row(7, "Not started")]}
            return [dict(row(int(path.rsplit("/", 1)[1]), ""), statistics=[team("Northtown", 4), team("Southport", 3)])]
        client = self.client(answer)
        found = probe.probe_highlightly(client, DAY, wait=1, sleep=lambda s: None, today=DAY)
        self.assertEqual(found["finished Premier League match"]["statistics"], {"Northtown": {"Shots": 4}, "Southport": {"Shots": 3}})
        self.assertEqual(found["matches in play (first 100)"], 1)
        self.assertIs(found["same match 1 min later"]["changed"], False)
        self.assertEqual(client.calls, 5)

    def test_it_never_passes_its_own_request_limit(self):
        client = self.client(lambda path, query: {})
        for _ in range(probe.MAX_CALLS):
            client.get("/x")
        with self.assertRaises(probe.Budget):
            client.get("/x")
        self.assertEqual(len(self.asked), probe.MAX_CALLS)


if __name__ == "__main__":
    unittest.main()
