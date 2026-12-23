"""Scorers, cards, line-ups and statistics for Premier League and Champions League matches (private feed only).

Optional feed asset ``match_details`` (``sli.match-details/1``, contract §4.9), keyed by event id. It is never built for
the public feed: public match detail stays blocked by the source registry.

Three ways in:

* ``absorb``: the live board (API-Sports) the live lane already reads carries each match's events, so scorers cost no
  extra call;
* ``fixtures?ids=...`` (API-Sports): line-ups shortly before kick-off, and the whole record once at full time. A plan that
  refuses ``ids`` is asked with ``id``, one match a call; a plan that refuses both is left alone for some days;
* ``/football/matches/<id>`` (Highlightly): statistics during play, at half-time and at full time. A match it does not
  serve gets them from API-Sports instead, at half-time, full time and whenever requests are left over. One match never
  mixes the two during play.

``live_pace`` shares the requests. API-Sports calls count inside the live budget; Highlightly's inside its own daily limit
and the "requests left" figure the supplier sends (its day need not start at midnight).
Nothing here needs the owner. Kill switch: config ``publish_match_details`` (default true).

Anything uncertain is left out: a goal list longer than the score, the side of an own goal the score does not settle, a
substitution whose direction the line-ups do not settle.
"""
import json
import re
import urllib.parse
from collections import namedtuple
from datetime import datetime, timedelta, timezone

from . import linking, live_pace, providers

SCHEMA = "sli.match-details/1"
SOURCE = "api_sports"
PREFIX = "api-sports:"
STORE_KEY = "match_details"
COUNTER = "match_details"
SECOND = "highlightly"
SECOND_PREFIX = "highlightly:football:"
SECOND_COUNTER = "match_statistics"
SECOND_HELD = 60                        # most Highlightly calls a day kept back from the scheduled collections
BATCH = 20                              # API-Sports' limit for ids=
SINGLE_CALLS = 9                        # calls per pass when only id= is allowed (the plan allows ten a minute)
COMPETITIONS = ("football.premier_league", "football.champions_league")
LINEUPS_BEFORE = timedelta(minutes=30)  # API-Sports has them 20 to 40 minutes before kick-off
LINEUP_TRIES = 4
FIRST_LIVE = timedelta(minutes=10)
RETRY = timedelta(minutes=15)
FINAL_RETRY = timedelta(minutes=10)
FINAL_TRIES = 3
EMPTY_AFTER = timedelta(minutes=20)     # statistics still missing this long after kick-off count as not served
EMPTY_TRIES = 2
MIN_SECOND = 1                          # one Highlightly call stays for full time
HALF_BY = timedelta(minutes=80)         # no half-time seen by then: nothing more is kept for it
GONE_AFTER = timedelta(minutes=95)      # off the live board this long after kick-off: full time, to be confirmed
POLL_BEFORE, POLL_AFTER = timedelta(hours=1), timedelta(minutes=30)
POLL_MINUTES = 5                        # how often a TV looks for a new private feed around these matches
FINAL_WINDOW = timedelta(hours=30)
RETAIN = timedelta(days=3)
SINGLE_DAYS, REFUSED_DAYS = 7, 3
MAX_EVENTS, MAX_PLAYERS = 80, 30

_GOALS = {"normal goal": "goal", "own goal": "own_goal", "penalty": "penalty_goal", "missed penalty": "missed_penalty"}
_CARDS = {"yellow card": "yellow_card", "red card": "red_card", "second yellow card": "red_card"}
_SCORING = ("goal", "own_goal", "penalty_goal")
_STATISTICS = {
    "shots on goal": "shots_on_target", "shots off goal": "shots_off_target", "total shots": "shots",
    "blocked shots": "shots_blocked", "ball possession": "possession", "corner kicks": "corners", "fouls": "fouls",
    "offsides": "offsides", "yellow cards": "yellow_cards", "red cards": "red_cards", "goalkeeper saves": "saves",
    "total passes": "passes", "passes accurate": "passes_accurate", "expected_goals": "expected_goals"}


def enabled(conf):
    return conf.get("publish_match_details", True) is True


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _text(value, limit=80):
    return (" ".join(value.split())[:limit] or None) if isinstance(value, str) else None


def _int(value, low=0, high=200):
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _clean(row):
    return {key: value for key, value in row.items() if value not in (None, "", [], {})}


# ---- reading one API-Sports match ------------------------------------------------------------------------------------

def _lineups(row, sides):
    out, on_pitch = {}, {}
    for raw in _list(row.get("lineups"))[:2]:
        side = sides.get(_dict(_dict(raw).get("team")).get("id"))
        if not side:
            continue
        lists = {}
        for source, target in (("startXI", "start"), ("substitutes", "bench")):
            rows = []
            for item in _list(raw.get(source))[:MAX_PLAYERS]:
                player = _dict(_dict(item).get("player"))
                name = _text(player.get("name"))
                if not name:
                    continue
                grid = player.get("grid")
                rows.append(_clean({"name": name, "number": _int(player.get("number")), "position": _text(player.get("pos"), 4),
                                    "grid": grid if isinstance(grid, str) and re.fullmatch(r"\d{1,2}:\d{1,2}", grid) else None}))
                if target == "start" and player.get("id"):
                    on_pitch.setdefault(side, set()).add(player["id"])
            lists[target] = rows
        if len(lists["start"]) != 11:
            continue                    # not announced yet, or incomplete
        out[side] = _clean({"formation": _text(raw.get("formation"), 12), "coach": _text(_dict(raw.get("coach")).get("name")),
                            **lists})
    return out, on_pitch


def _timeline(row, sides, on_pitch):
    rows = []
    for raw in _list(row.get("events"))[:MAX_EVENTS]:
        raw = _dict(raw)
        kind, detail = str(raw.get("type") or "").strip().lower(), str(raw.get("detail") or "").strip().lower()
        if "shootout" in str(raw.get("comments") or "").lower():
            continue                    # the shoot-out is a result, not part of the timeline
        kind = (_GOALS.get(detail) if kind == "goal" else _CARDS.get(detail) if kind == "card"
                else "substitution" if kind == "subst" else "var" if kind == "var" else None)
        time, side = _dict(raw.get("time")), sides.get(_dict(raw.get("team")).get("id"))
        minute = _int(time.get("elapsed"))
        if not kind or not side or minute is None:
            continue
        first, second = _dict(raw.get("player")), _dict(raw.get("assist"))
        if kind == "substitution":
            # The source does not state which of the two names goes off; the line-ups do.
            playing = on_pitch.get(side) or set()
            a, b = first.get("id"), second.get("id")
            if not a or not b or (a in playing) == (b in playing):
                continue
            if b in playing:
                first, second, a, b = second, first, b, a
            playing.discard(a)
            playing.add(b)
        rows.append(_clean({"type": kind, "minute": minute, "extra": _int(time.get("extra"), 1), "side": side,
                            "player": _text(first.get("name")), "assist": _text(second.get("name")),
                            "detail": _text(raw.get("detail")) if kind == "var" else None}))
    return _checked_goals(rows, _dict(row.get("goals")))


def _checked_goals(rows, goals):
    """The timeline with own goals credited to the side the score proves, or without its goals when they do not fit."""
    score = {side: _int(goals.get(side)) for side in ("home", "away")}
    if None in score.values():
        return [row for row in rows if row["type"] not in _SCORING]
    other = {"home": "away", "away": "home"}

    def tally(flip):
        out = {"home": 0, "away": 0}
        for row in rows:
            if row["type"] in _SCORING:
                out[other[row["side"]] if flip and row["type"] == "own_goal" else row["side"]] += 1
        return out
    own = [row for row in rows if row["type"] == "own_goal"]
    straight, flipped = tally(False) == score, own and tally(True) == score
    if own and flipped and not straight:
        return [dict(row, side=other[row["side"]]) if row["type"] == "own_goal" else row for row in rows]
    if own and not (straight and not flipped):
        rows = [{k: v for k, v in row.items() if k != "side"} if row["type"] == "own_goal" else row for row in rows]
    known = {side: sum(row.get("side") == side for row in rows if row["type"] in _SCORING) for side in score}
    total = sum(row["type"] in _SCORING for row in rows)
    if total > sum(score.values()) or any(known[side] > score[side] for side in score):
        return [row for row in rows if row["type"] not in _SCORING]      # e.g. a goal since ruled out
    return rows


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if 0 <= value < 10_000 else None
    found = re.fullmatch(r"\s*(\d{1,4}(?:\.\d{1,2})?)\s*%?\s*", str(value))
    number = float(found.group(1)) if found else None
    return int(number) if number is not None and number == int(number) else number


def _statistics(row, sides):
    seen = {}
    for team in _list(row.get("statistics"))[:2]:
        side = sides.get(_dict(_dict(team).get("team")).get("id"))
        for item in _list(_dict(team).get("statistics"))[:40]:
            name = _STATISTICS.get(str(_dict(item).get("type") or "").strip().lower())
            value = _number(_dict(item).get("value"))
            if side and name and value is not None:
                seen.setdefault(name, {})[side] = value
    return [dict(name=name, **seen[name]) for name in _STATISTICS.values() if len(seen.get(name) or {}) == 2]


def parse(row):
    """The sections one API-Sports fixture record carries. A section the record does not mention is absent; one it
    mentions but leaves empty is an empty value."""
    teams = _dict(row.get("teams"))
    home, away = (_dict(teams.get(side)).get("id") for side in ("home", "away"))
    if not home or not away or home == away:
        return {}
    sides = {home: "home", away: "away"}
    lineups, on_pitch = _lineups(row, sides)
    out = {}
    if isinstance(row.get("events"), list):
        out["events"] = _timeline(row, sides, on_pitch)
    if isinstance(row.get("lineups"), list):
        out["lineups"] = lineups
    if isinstance(row.get("statistics"), list):
        out["statistics"] = _statistics(row, sides)
    return out


def decode(data):
    """``providers.api_sports_events`` with each record's ``match_detail`` attached. For the live board and the detail
    call only: these rows never enter the sports snapshot."""
    events = {event["id"]: event for event in providers.api_sports_events(data)}
    for row in _list(json.loads(data).get("response")):
        event = events.get("%s%s" % (PREFIX, _dict(_dict(row).get("fixture")).get("id")))
        if event is not None:
            event["match_detail"] = parse(row)
    return list(events.values())


# ---- collecting ------------------------------------------------------------------------------------------------------

def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _held(store):
    return dict((store._get(STORE_KEY) or {}).get("matches") or {})


def _merge(entry, found, stamp):
    """Update one stored match; True when something a reader shows changed. An empty section never erases line-ups or
    statistics, but it does empty the timeline (a goal can be ruled out)."""
    changed = False
    for section in ("events", "lineups", "statistics"):
        if section not in found or (section != "events" and not found[section]):
            continue
        if section == "events" and entry.get("lineups") and "lineups" not in found:
            # The live board has no line-ups, so it cannot tell who went off: keep the substitutions already known.
            known = [row for row in entry.get("events") or [] if row["type"] == "substitution"]
            found = dict(found, events=sorted(found["events"] + known, key=lambda r: (r["minute"], r.get("extra") or 0)))
        if (entry.get(section) or type(found[section])()) != found[section]:
            entry[section] = found[section]
            changed = True
    if changed:
        entry["observed_at"] = stamp
    return changed


def _save(store, held, now):
    oldest = now - RETAIN
    store._put(STORE_KEY, {"matches": {sid: row for sid, row in held.items() if (_when(row.get("start")) or now) >= oldest}})


Row = namedtuple("Row", "event sid start status raw second direction")


def _rows(store, now):
    """The followed competitions' matches from FINAL_WINDOW ago to the end of the UTC day, latest status included.
    ``sid`` is None when API-Sports does not have the match: it then only counts for the pace of the live board.
    ``second`` is Highlightly's match number and ``direction`` how its home side sits against API-Sports' (1 or -1)."""
    observations = (store._get("live_observations") or {}).get("events") or {}
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for event in ((store.snapshot("sports") or {}).get("data") or {}).get("events") or []:
        start = _when(event.get("start_utc"))
        if (event.get("competition_id") not in COMPETITIONS or start is None
                or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS
                or not now - FINAL_WINDOW <= start < max(midnight, now + LINEUPS_BEFORE + timedelta(minutes=1))):
            continue
        ids = event.get("source_events") or [event.get("id")]
        sid = next((i for i in ids if isinstance(i, str) and re.fullmatch(PREFIX + r"[1-9]\d{0,11}", i)), None)
        seen = [observations[i] for i in ids if isinstance(observations.get(i), dict)] + [event]
        latest = max(seen, key=lambda o: str(o.get("status_observed_at") or ""))
        align = event.get("score_align") or {}
        second = next((i for i in ids if isinstance(i, str) and re.fullmatch(SECOND_PREFIX + r"[1-9]\d{0,15}", i)
                       and sid and align.get(i) and align.get(sid)), None)
        out.append(Row(event, sid, start, latest.get("status_normalized"), str(latest.get("status") or ""),
                       second[len(SECOND_PREFIX):] if second else None, align[second] * align[sid] if second else None))
    return out


def _phase(row, now):
    """before, waiting, play, half_time, over (finished, or off the live board late enough), off, or None (unknown)."""
    if row.status in ("postponed", "cancelled"):
        return "off"
    if row.status == "finished":
        return "over"
    if row.status == "live":
        return "half_time" if row.raw.strip().upper() in ("HT", "HALFTIME") else "play"
    if row.raw in ("left the live board", "stale live expired") and now >= row.start + GONE_AFTER:
        return "over"
    if now < row.start:
        return "before"
    return "waiting" if now <= row.start + live_pace.MATCH else None


def _second_on(engine, conf, now):
    """Highlightly may be asked now: switched on, with a key, and neither refused nor out of requests."""
    store = engine.store
    stamp = now.isoformat(timespec="seconds")
    return bool(conf["sports"].get(SECOND) and conf["keys"].get(SECOND) and engine.supplier_room(SECOND, now) > 0
                and (store._get("sports_backoff:" + SECOND) or "") <= stamp
                and (store._get("match_statistics_refused") or "") <= stamp)


def on(engine, conf):
    return bool(enabled(conf) and conf.get("setup_complete") and engine.live_lane_enabled(conf)
                and conf["sports"].get(SOURCE) and (conf.get("private_feed") or {}).get("enabled"))


def _match(row, entry, now, second_on, details=True):
    """``live_pace``'s view of one match."""
    phase, details = _phase(row, now) or "off", details and bool(row.sid)
    second = bool(second_on and row.second and entry.get("empty", 0) < EMPTY_TRIES)
    return live_pace.Match(
        phase=phase, start=row.start, second=second,
        needs_lineups=bool(details and phase in live_pace.ACTIVE and not entry.get("lineups")
                           and entry.get("lineup_tries", 0) < LINEUP_TRIES),
        needs_half=bool(details and phase in live_pace.ACTIVE and not entry.get("half") and now < row.start + HALF_BY),
        needs_final=bool(details and not entry.get("final")),
        needs_stats_final=bool(details and not entry.get("stats_final")))


def pace(engine, conf, now):
    """(live_pace.Pace, [(Row, live_pace.Match)]) for what is left of the UTC day."""
    from .engine import live_allowance
    store, now = engine.store, now.astimezone(timezone.utc)
    details, held = on(engine, conf), _held(store)
    second_on = details and _second_on(engine, conf, now)
    pairs = [(row, _match(row, held.get(row.sid) or {}, now, second_on, details)) for row in _rows(store, now)]
    _, _, _, daily_limit = providers.SPORTS[SOURCE]
    usage = store.usage()
    room = live_allowance(now, daily_limit, usage.get("live:" + SOURCE, 0), usage.get(SOURCE, 0))[2]["room"]
    return live_pace.plan([match for _, match in pairs], now, room,
                          engine.supplier_room(SECOND, now) if second_on else 0), pairs


def held_for_statistics(engine, conf, now):
    """Highlightly calls today's matches still need, kept back from the scheduled collections."""
    if not on(engine, conf) or not conf["sports"].get(SECOND):
        return 0
    now = now.astimezone(timezone.utc)
    held = _held(engine.store)
    # Before the morning collection a match may not have its Highlightly number yet: count every match.
    matches = [_match(row, held.get(row.sid) or {}, now, True)._replace(second=True) for row in _rows(engine.store, now)]
    found = live_pace.plan(matches, now, 0, 0)
    return min(SECOND_HELD, found.owed_second + round(found.match_minutes / live_pace.STATS_FLOOR))


def poll_minutes(store, conf, now, usual):
    """How often a TV should look for a new private feed: more often around these matches."""
    if not enabled(conf):
        return usual
    now = now.astimezone(timezone.utc)
    for row in _rows(store, now):
        phase = _phase(row, now)
        if (phase in live_pace.ACTIVE and now >= row.start - POLL_BEFORE
                or phase == "over" and now <= row.start + live_pace.MATCH + POLL_AFTER):
            return min(usual, POLL_MINUTES)
    return usual


def absorb(store, board, now):
    """Keep the timelines a live board read carried. Returns the number of matches that changed."""
    held, changed = _held(store), 0
    stamp = now.isoformat(timespec="seconds")
    for sid, start in ((row.sid, row.start) for row in _rows(store, now) if row.sid):
        events = ((board.get(sid) or {}).get("match_detail") or {}).get("events")
        if events is None:
            continue
        entry = dict(held.get(sid) or {}, start=start.isoformat(timespec="seconds"))
        if _merge(entry, {"events": events}, stamp):
            held[sid] = entry
            changed += 1
    if changed:
        _save(store, held, now)
    return changed


def _since(entry, field, now):
    tried = _when(entry.get(field))
    return now - tried if tried else timedelta(days=99)


def _due_api(row, match, entry, found, now):
    """Priority of an API-Sports read of one match now (0 first), or None. The certain ones come before the rest."""
    if not row.sid:
        return None
    since = _since(entry, "tried", now)
    if match.phase == "over":
        return 0 if not entry.get("final") and since >= FINAL_RETRY else None
    if match.phase not in live_pace.ACTIVE or now < row.start - LINEUPS_BEFORE:
        return None
    if match.needs_lineups and since >= RETRY:
        return 1
    if match.second or match.phase in ("before", "waiting"):
        return None
    if match.phase == "half_time":
        return 2 if match.needs_half else None
    return 3 if (found.spare and now >= row.start + FIRST_LIVE
                 and since >= timedelta(minutes=found.spare - found.board / 2)) else None


def _due_second(row, match, entry, found, now, board_seen):
    """Priority of a Highlightly read of one match now (0 first), or None."""
    if not match.second:
        return None
    since = _since(entry, "stats_tried", now)
    if match.phase == "over":
        return 0 if not entry.get("stats_final") and since >= FINAL_RETRY else None
    if match.phase == "half_time":
        return 1 if match.needs_half else None
    # "waiting" with a working live board means the match has not started.
    if match.phase != "play" and (match.phase != "waiting" or board_seen):
        return None
    # Half a board apart either way, so statistics leave with a board and not in a publication of their own.
    return 2 if (found.stats and now >= row.start + FIRST_LIVE
                 and since >= timedelta(minutes=found.stats - found.board / 2)) else None


def waiting(engine, conf, now, found, pairs):
    """Something is due that should not wait for the next board: line-ups, or a full-time read."""
    if not on(engine, conf):
        return False
    held, stamp = _held(engine.store), now.isoformat(timespec="seconds")
    refused = (engine.store._get("match_details_refused") or "") > stamp
    for row, match in pairs:
        entry = held.get(row.sid) or {}
        if _due_second(row, match, entry, found, now, True) == 0 or (
                not refused and _due_api(row, match, entry, found, now) in (0, 1)):
            return True
    return False


_SECOND_STATISTICS = {
    "shots on target": "shots_on_target", "shots off target": "shots_off_target", "blocked shots": "shots_blocked",
    "possession": "possession", "corners": "corners", "fouls": "fouls", "offsides": "offsides",
    "yellow cards": "yellow_cards", "red cards": "red_cards", "goalkeeper saves": "saves", "total passes": "passes",
    "successful passes": "passes_accurate", "expected goals": "expected_goals"}


def parse_second(data, match_id):
    """(statistics in this module's names with Highlightly's own home and away, "finished" or not) from one match read.
    A side is known by its team id or exact name; anything else is left out."""
    payload = json.loads(data)
    match = next((row for row in (payload if isinstance(payload, list) else [payload])
                  if isinstance(row, dict) and str(row.get("id")) == str(match_id)), None)
    if match is None:
        raise ValueError("Highlightly match detail did not contain the requested match")
    teams = {side: _dict(match.get(side + "Team")) for side in ("home", "away")}

    def side_of(team):
        for field in ("id", "name"):
            hits = [side for side, known in teams.items() if team.get(field) and known.get(field) == team.get(field)]
            if len(hits) == 1:
                return hits[0]
        return None
    seen = {}
    for block in _list(match.get("statistics"))[:2]:
        side = side_of(_dict(_dict(block).get("team")))
        for item in _list(_dict(block).get("statistics"))[:80]:
            name = _SECOND_STATISTICS.get(str(_dict(item).get("displayName") or "").strip().lower())
            value = _number(_dict(item).get("value"))
            if side and name and value is not None:
                seen.setdefault(name, {})[side] = value
    seen = {name: pair for name, pair in seen.items() if len(pair) == 2}
    share = seen.get("possession")
    if share:
        if max(share.values()) <= 1:                       # a fraction here, a percentage at API-Sports
            share = {side: round(value * 100) for side, value in share.items()}
        if abs(sum(share.values()) - 100) <= 2:
            seen["possession"] = {"home": round(share["home"]), "away": 100 - round(share["home"])}
        else:
            del seen["possession"]
    parts = [seen.get(name) for name in ("shots_on_target", "shots_off_target", "shots_blocked")]
    if all(parts):                                          # API-Sports' "Total Shots" is the same sum
        seen["shots"] = {side: sum(part[side] for part in parts) for side in ("home", "away")}
    state = str(_dict(match.get("state")).get("description") or "").strip().casefold()
    return ([dict(name=name, home=seen[name]["home"], away=seen[name]["away"])
             for name in _STATISTICS.values() if name in seen], state.startswith("finished"))


def _collect_second(engine, conf, now, held, stamp):
    """Statistics from Highlightly for the matches due. (calls, changed matches, notes)"""
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure
    store = engine.store
    found, pairs = pace(engine, conf, now)
    last_board = engine._live_last_call(SOURCE)
    backed_off = (store._get("sports_backoff:" + SOURCE) or "") > stamp
    due = []
    for row, match in pairs:
        board_seen = bool(last_board and last_board > row.start and not backed_off)
        rank = _due_second(row, match, held.get(row.sid) or {}, found, now, board_seen)
        if rank is not None:
            due.append((rank, str((held.get(row.sid) or {}).get("stats_tried") or ""), row.start, row.sid, row, match))
    calls, changed, notes = 0, 0, []
    for rank, _, _, sid, row, match in sorted(due, key=lambda item: item[:4]):
        if engine.supplier_room(SECOND, now) <= (0 if rank == 0 else found.owed_second if rank == 2 else MIN_SECOND):
            notes.append("Highlightly calls kept for full time" if rank else "no Highlightly calls left today")
            break
        entry = held[sid] = dict(held.get(sid) or {}, start=row.start.isoformat(timespec="seconds"), stats_tried=stamp)
        if rank == 1:
            entry["half"] = True
        if rank == 0:
            entry["stats_tries"] = entry.get("stats_tries", 0) + 1
        try:
            calls += 1
            statistics, over = parse_second(engine.highlightly_match(row.second, SECOND_COUNTER), row.second)
        except QuotaExhausted as exc:
            calls -= 1
            notes.append(str(exc)[:80])
            break
        except SAFE_ERRORS as exc:
            reason = _sports_failure(exc)
            notes.append("Highlightly: " + reason)
            if getattr(exc, "status", None) == 429 or reason == "Provider quota or rate limit":
                engine._defer_sport(SECOND, exc)
                break
            if getattr(exc, "status", None) in (401, 403):
                store._put("match_statistics_refused", (now + timedelta(hours=6)).isoformat(timespec="seconds"))
                break
            entry["empty"] = entry.get("empty", 0) + 1
            statistics, over = None, False
        if statistics:
            entry["empty"] = 0
            if row.direction == -1:
                statistics = [dict(item, home=item["away"], away=item["home"]) for item in statistics]
            changed += _merge(entry, {"statistics": statistics}, stamp)
            entry["statistics_source"] = SECOND
        elif statistics is not None and now >= row.start + EMPTY_AFTER:
            entry["empty"] = entry.get("empty", 0) + 1
        if rank == 0 and over and statistics:
            entry["stats_final"] = True
        elif rank == 0 and entry["stats_tries"] >= FINAL_TRIES:
            entry["stats_final"] = entry["gave_up"] = True
    return calls, changed, notes


def _settle(engine, conf, row, sid, stamp):
    """Record an explicit final status and score, read with the match, as the settle pass would. True when new."""
    from . import feed
    from .engine import SETTLE_FINAL
    status = row.get("status_normalized")
    if status not in SETTLE_FINAL:
        return False
    stored = engine.store._get("live_observations") or {}
    observations = dict(stored.get("events") or {})
    previous = observations.get(sid) or {}
    score = row.get("score") if SOURCE in feed.score_approvals(conf) and status == "finished" else None
    if previous.get("status_normalized") == status and (score is None or previous.get("score") == score):
        return False
    observations[sid] = {"status": str(row.get("status") or "")[:20], "status_normalized": status, "status_observed_at": stamp}
    if score:
        observations[sid]["score"] = score
    engine.store._put("live_observations", {"events": observations, "updated_at": stamp})
    return True


def _collect_api(engine, conf, now, held, stamp):
    """Line-ups, the full-time record, and statistics where Highlightly has none. (calls, changed matches, notes)"""
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure, live_allowance, live_daily_budget
    store = engine.store
    if (store._get("match_details_refused") or "") > stamp:
        return 0, 0, ["API-Sports match detail refused earlier"]
    found, pairs = pace(engine, conf, now)
    due = []
    for row, match in pairs:
        rank = _due_api(row, match, held.get(row.sid) or {}, found, now)
        if rank is not None:
            due.append((rank, abs((row.start - now).total_seconds()), row.sid, row, match))
    if not due:
        return 0, 0, []
    due.sort(key=lambda item: item[:3])
    _, base, key_name, daily_limit = providers.SPORTS[SOURCE]
    single = (store._get("match_details_single") or "") > stamp
    groups = [[item] for item in due[:SINGLE_CALLS]] if single else [due[:BATCH]]
    calls, changed, notes = 0, 0, []
    for group in groups:
        usage = store.usage()
        room = live_allowance(now, daily_limit, usage.get("live:" + SOURCE, 0), usage.get(SOURCE, 0))[2]["room"]
        if room <= (0 if group[0][0] <= 1 else found.owed_api):
            notes.append("API-Sports calls kept for line-ups and full time" if room > 0 else "no API-Sports live calls left today")
            break
        numbers = [sid[len(PREFIX):] for _, _, sid, _, _ in group]
        query = {"id": numbers[0]} if single else {"ids": "-".join(numbers)}
        item = dict(url=base + "?" + urllib.parse.urlencode(query), headers={"x-apisports-key": conf["keys"].get(key_name, "")},
                    scope="detail", decode=decode, max_bytes=7_000_000)
        try:
            engine._check_sport_backoff(SOURCE)
            store.increment("live:" + SOURCE, live_daily_budget(daily_limit))
            store.increment(COUNTER, daily_limit)
            before = {}
            for rank, _, sid, row, match in group:
                before[sid] = held.get(sid)
                entry = held[sid] = dict(held.get(sid) or {}, start=row.start.isoformat(timespec="seconds"), tried=stamp)
                if match.needs_lineups:
                    entry["lineup_tries"] = entry.get("lineup_tries", 0) + 1
                if rank == 2:
                    entry["half"] = True
            calls += 1
            rows = {row["id"]: row for row in engine._request(SOURCE, item, daily_limit)}
        except (QuotaExhausted, RuntimeError) as exc:
            notes.append(str(exc)[:80] or "daily budget used")
            break
        except SAFE_ERRORS as exc:
            reason = _sports_failure(exc)
            notes.append(reason)
            if getattr(exc, "status", None) == 429 or reason == "Provider quota or rate limit":
                engine._defer_sport(SOURCE, exc)
            elif isinstance(exc, providers.PlanWindow) or reason in ("Provider plan or season restriction",
                                                                    "Provider rejected the requested scope"):
                key, days = ("match_details_refused", REFUSED_DAYS) if single else ("match_details_single", SINGLE_DAYS)
                store._put(key, (now + timedelta(days=days)).isoformat(timespec="seconds"))
                for sid, entry in before.items():         # ask again on the next pass, one match a call
                    held[sid] = dict(entry or {}, start=held[sid]["start"])
            break
        for _, _, sid, _, match in group:
            row, entry = rows.get(sid), held[sid]
            if row is None:
                continue
            detail = dict(row.get("match_detail") or {})
            statistics = detail.get("statistics")
            over = row.get("status_normalized") == "finished"
            if statistics and (match.second or entry.get("stats_final")):
                # Highlightly serves this match: keep these aside, for full time only.
                if over and not entry.get("stats_final"):
                    entry["spare_statistics"] = statistics
                del detail["statistics"]
            elif statistics:
                entry["statistics_source"] = SOURCE
            merged, settled = _merge(entry, detail, stamp), _settle(engine, conf, row, sid, stamp)
            changed += merged or settled
            if match.phase == "over":
                entry["final_tries"] = entry.get("final_tries", 0) + 1
                entry["final"] = over and (match.second or bool(statistics)) or entry["final_tries"] >= FINAL_TRIES
    return calls, changed, notes


def _adopt_spare(held, second_on, stamp):
    """Full-time statistics from API-Sports, once a match's own supplier has not delivered them. Matches changed."""
    changed = 0
    for entry in held.values():
        if "spare_statistics" not in entry:
            continue
        if entry.get("gave_up") or entry.get("empty", 0) >= EMPTY_TRIES or not (second_on or entry.get("stats_final")):
            changed += _merge(entry, {"statistics": entry.pop("spare_statistics")}, stamp)
            entry.update(statistics_source=SOURCE, stats_final=True)
        elif entry.get("stats_final"):
            del entry["spare_statistics"]
    return changed


def collect(engine, now=None):
    """One pass. Returns the number of matches whose published detail changed."""
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    conf = store.config()
    if not on(engine, conf):
        return 0
    stamp = now.isoformat(timespec="seconds")
    held = _held(store)
    second_calls, changed, notes = _collect_second(engine, conf, now, held, stamp) if _second_on(engine, conf, now) else (0, 0, [])
    calls, found, more = _collect_api(engine, conf, now, held, stamp)
    changed += found + _adopt_spare(held, _second_on(engine, conf, now), stamp)
    if not (calls or second_calls or changed):
        return 0
    _save(store, held, now)
    _, pairs = pace(engine, conf, now)
    playing = [row for row, match in pairs if match.phase in ("play", "half_time")]
    notes += more
    store.job("match_details", "partial" if notes else "ok",
              "%d API-Sports and %d Highlightly calls; %d matches changed; statistics held for %d of %d in play%s" % (
                  calls, second_calls, changed, sum(bool((held.get(row.sid) or {}).get("statistics")) for row in playing),
                  len(playing), "; " + "; ".join(notes[:3]) if notes else ""))
    engine._log_job("match_details")
    return changed


# ---- publishing ------------------------------------------------------------------------------------------------------

def _swapped(detail):
    other = {"home": "away", "away": "home"}
    out = dict(detail)
    if detail.get("events"):
        out["events"] = [dict(row, side=other[row["side"]]) if row.get("side") else row for row in detail["events"]]
    if detail.get("lineups"):
        out["lineups"] = {other[side]: value for side, value in detail["lineups"].items()}
    if detail.get("statistics"):
        out["statistics"] = [dict(row, home=row["away"], away=row["home"]) for row in detail["statistics"]]
    return out


def document(store, conf, events, scores=()):
    """The private feed's ``match_details`` asset for the published ``events`` (materialised records), or None.
    ``home`` is always the event's first participant. Without score approval for the source, only the line-ups."""
    if not enabled(conf):
        return None
    held, matches = _held(store), {}
    for event in events:
        ids = event.get("source_events") or [event.get("id")]
        sid = next((i for i in ids if i in held), None)
        direction = 1 if len(ids) == 1 else (event.get("score_align") or {}).get(sid)
        if sid is None or direction is None:
            continue
        detail = _clean({key: held[sid].get(key) for key in
                         (("events", "lineups", "statistics") if SOURCE in scores else ("lineups",))})
        if detail and held[sid].get("observed_at"):
            observed = _when(held[sid]["observed_at"]).strftime("%Y-%m-%dT%H:%M:%SZ")
            if detail.get("statistics") and held[sid].get("statistics_source", SOURCE) != SOURCE:
                detail["statistics_source"] = held[sid]["statistics_source"]
            matches[event["id"]] = dict(detail if direction == 1 else _swapped(detail), source=SOURCE, observed_at=observed)
    return {"schema": SCHEMA, "matches": matches} if matches else None
