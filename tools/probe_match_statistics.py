#!/usr/bin/env python3
"""Ask API-Sports and Highlightly, with the owner's keys, what their free plans give for football statistics.

    python3 tools/probe_match_statistics.py [--source api_sports|highlightly] [--wait MINUTES] [--day YYYY-MM-DD]

Read only, and small: at most MAX_CALLS requests a source. These count against the owner's real daily allowance, not
against the App's own counters. Keys come from the environment (API_SPORTS_KEY, HIGHLIGHTLY_KEY) or are added by the
network proxy; they are never printed. ``--wait`` reads one live match a second time to see whether its statistics move.
Prints counts and names of statistics only, and publishes nothing.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sportsliveinfo" / "src"))

from sportsliveinfo import match_details, providers  # noqa: E402

MAX_CALLS = 7
API_SPORTS_PREMIER_LEAGUE = 39
LIVE = ("1H", "HT", "2H", "ET", "BT", "P", "LIVE")
HIGHLIGHTLY_LIVE = ("first half", "half time", "second half", "extra time", "break time", "penalties")


class Budget(Exception):
    """The probe's own request limit is reached."""


class Client:
    def __init__(self, base, headers, fetch=None, pause=1.0):
        self.base, self.headers, self.pause = base, headers, pause
        self.fetch, self.calls, self.remaining = fetch or providers.fetch, 0, None

    def get(self, path, **query):
        if self.calls >= MAX_CALLS:
            raise Budget("this test's limit of %d requests is reached" % MAX_CALLS)
        if self.calls:
            time.sleep(self.pause)
        self.calls += 1
        seen = {}
        raw = self.fetch(self.base + path + ("?" + urllib.parse.urlencode(query) if query else ""), self.headers,
                         7_000_000, response_headers=seen)
        self.remaining = seen.get("x-ratelimit-requests-remaining", self.remaining)
        return json.loads(raw)


def _failure(exc):
    return "HTTP %d" % exc.status if isinstance(exc, providers.UpstreamHTTPError) else str(exc)[:120] or type(exc).__name__


def _sections(row):
    """What one API-Sports fixture record holds, read the way the App reads it."""
    found = match_details.parse(row)
    return {"events": len(found.get("events") or []), "lineups": len(found.get("lineups") or {}),
            "statistics": {item["name"]: [item["home"], item["away"]] for item in found.get("statistics") or []}}


def _teams(row):
    teams = row.get("teams") or {}
    return " v ".join(str((teams.get(side) or {}).get("name")) for side in ("home", "away"))


def probe_api_sports(client, day, wait=0, sleep=time.sleep):
    out = {}

    def ask(name, **query):
        payload = client.get("/fixtures", **query)
        error = providers.api_sports_error(payload)
        if error:
            out[name] = "refused: " + error
            return []
        return payload.get("response") or []

    board = ask("live board", live="all")
    playing = [row for row in board if ((row.get("fixture") or {}).get("status") or {}).get("short") in LIVE]
    if "live board" not in out:
        out["live board"] = "%d matches in play, %d with goals or cards listed" % (
            len(playing), sum(bool(row.get("events")) for row in playing))
    rows = ask("day list", date=day.isoformat(), timezone="Europe/London")
    if "day list" not in out:
        league = [r for r in rows if (r.get("league") or {}).get("id") == API_SPORTS_PREMIER_LEAGUE]
        out["day list"] = "%d matches, %d Premier League" % (len(rows), len(league))
        for row in league[:1]:
            found = ask("finished Premier League match", id=row["fixture"]["id"])
            if found:
                out["finished Premier League match"] = dict(_sections(found[0]), match=_teams(found[0]))
    # Prefer a match far enough on to have statistics, and one whose board row already lists events (better covered).
    playing.sort(key=lambda r: (not r.get("events"), -(((r.get("fixture") or {}).get("status") or {}).get("elapsed") or 0)))
    if playing:
        number = playing[0]["fixture"]["id"]
        first = ask("one match in play", id=number)
        if first:
            out["one match in play"] = dict(_sections(first[0]), match=_teams(first[0]))
        if len(playing) > 1:
            both = ask("several matches in one request", ids="%d-%d" % (number, playing[1]["fixture"]["id"]))
            out.setdefault("several matches in one request", "%d of 2 returned" % len(both))
        if wait and first:
            sleep(wait * 60)
            again = ask("same match %d min later" % wait, id=number)
            if again:
                later = _sections(again[0])
                out["same match %d min later" % wait] = dict(
                    later, changed=later["statistics"] != out["one match in play"]["statistics"])
    return out


def _highlightly_detail(client, match_id):
    raw = client.get("/football/matches/%s" % match_id)
    detail = providers.highlightly_match_detail(json.dumps(raw), expected_match_id=str(match_id))
    return {"events": len(detail.get("events") or []),
            "statistics": {team["team"]: {v["name"]: v["value"] for v in team["values"]}
                           for team in detail.get("statistics") or []}}


def probe_highlightly(client, day, wait=0, sleep=time.sleep, today=None):
    out, today = {}, today or datetime.now(timezone.utc).date()

    def rows(**query):
        found = client.get("/football/matches", timezone="Europe/London", limit=100, offset=0, **query)
        return [r for r in found.get("data") or [] if isinstance(r, dict)] if isinstance(found, dict) else []

    def state(row):
        return str((row.get("state") or {}).get("description") or "").casefold()

    def name(row):
        return " v ".join(str((row.get(side) or {}).get("name")) for side in ("homeTeam", "awayTeam"))

    # Several countries have a "Premier League"; the country is checked here, not asked for.
    league = [r for r in rows(date=day.isoformat(), leagueName="Premier League")
              if state(r).startswith("finished") and str((r.get("country") or {}).get("name")).casefold() == "england"]
    out["finished Premier League matches"] = len(league)
    if league:
        out["finished Premier League match"] = dict(_highlightly_detail(client, league[0]["id"]), match=name(league[0]))
    playing = [r for r in rows(date=today.isoformat()) if state(r) in HIGHLIGHTLY_LIVE]
    out["matches in play (first 100)"] = len(playing)
    for row in playing[:2]:
        found = dict(_highlightly_detail(client, row["id"]), match=name(row))
        out["one match in play"] = found
        if found["statistics"]:
            if wait:
                sleep(wait * 60)
                later = _highlightly_detail(client, row["id"])
                out["same match %d min later" % wait] = dict(later, changed=later["statistics"] != found["statistics"])
            break
    return out


def clients():
    """{source: Client}. Without a key in the environment the header is left to the network proxy."""
    def header(name, variable):
        return {name: os.environ[variable]} if os.environ.get(variable) else {}
    return {"api_sports": Client(providers.SPORTS["api_sports"][1].rsplit("/", 1)[0],
                                 header("x-apisports-key", "API_SPORTS_KEY"), pause=6.5),        # free plan: 10 a minute
            "highlightly": Client(providers.HIGHLIGHTLY_BASE_URL,
                                  dict(header("x-rapidapi-key", "HIGHLIGHTLY_KEY"),
                                       **{"x-rapidapi-host": providers.HIGHLIGHTLY_RAPIDAPI_HOST}))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", choices=("api_sports", "highlightly"))
    parser.add_argument("--wait", type=int, default=0, help="minutes before reading a live match again")
    parser.add_argument("--day", help="a day with a finished Premier League match (default: yesterday)")
    args = parser.parse_args(argv)
    day = (datetime.fromisoformat(args.day) if args.day else datetime.now(timezone.utc) - timedelta(days=1)).date()
    probes, failed = {"api_sports": probe_api_sports, "highlightly": probe_highlightly}, False
    for name, client in clients().items():
        if args.source not in (None, name):
            continue
        try:
            result = probes[name](client, day, args.wait)
        except (Budget, RuntimeError, ValueError, OSError) as exc:
            result, failed = {"stopped": _failure(exc)}, True
        print(json.dumps({"source": name, "requests": client.calls, "left today": client.remaining, "found": result},
                         indent=1, ensure_ascii=False))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
