"""Scorers, cards, line-ups and statistics for Premier League and Champions League matches (private feed only).

Optional feed asset ``match_details`` (``sli.match-details/1``, contract §4.9), keyed by event id. It is never built for
the public feed: public match detail stays blocked by the source registry.

Two ways in, both API-Sports football:

* ``absorb``: the live board the live lane already reads may carry each match's events, so scorers cost no extra call;
* ``collect``: ``fixtures?ids=...`` returns events, line-ups and statistics for up to 20 matches in one call. It runs once
  the line-ups are due, about every half hour during play, and once after full time.

The calls count inside the live budget and never touch the ones held for the live scores of these same matches. A plan
that refuses ``ids`` is asked with ``id``, one match a call; a plan that refuses both is left alone for some days.
Nothing here needs the owner. Kill switch: config ``publish_match_details`` (default true).

Anything uncertain is left out: a goal list longer than the score, the side of an own goal the score does not settle, a
substitution whose direction the line-ups do not settle.
"""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import linking, providers

SCHEMA = "sli.match-details/1"
SOURCE = "api_sports"
PREFIX = "api-sports:"
STORE_KEY = "match_details"
COUNTER = "match_details"
DAILY_BUDGET = 20                       # calls per UTC day, inside the live budget
BATCH = 20                              # API-Sports' limit for ids=
SINGLE_CALLS = 2                        # calls per pass when only id= is allowed
COMPETITIONS = ("football.premier_league", "football.champions_league")
LINEUPS_BEFORE = timedelta(minutes=45)  # clubs announce line-ups in the hour before kick-off
FIRST_LIVE = timedelta(minutes=25)
LIVE_EVERY = timedelta(minutes=30)
RETRY = timedelta(minutes=15)
FINAL_RETRY = timedelta(minutes=30)
FINAL_TRIES = 3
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


def _matches(store, now):
    """[(event, API-Sports id, start, latest status)] of the followed competitions around now."""
    observations = (store._get("live_observations") or {}).get("events") or {}
    out = []
    for event in ((store.snapshot("sports") or {}).get("data") or {}).get("events") or []:
        start = _when(event.get("start_utc"))
        if (event.get("competition_id") not in COMPETITIONS or start is None
                or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS
                or not start - LINEUPS_BEFORE <= now <= start + FINAL_WINDOW):
            continue
        ids = event.get("source_events") or [event.get("id")]
        sid = next((i for i in ids if isinstance(i, str) and re.fullmatch(PREFIX + r"[1-9]\d{0,11}", i)), None)
        if not sid:
            continue
        seen = [observations[i] for i in ids if isinstance(observations.get(i), dict)] + [event]
        latest = max(seen, key=lambda o: str(o.get("status_observed_at") or ""))
        out.append((event, sid, start, latest.get("status_normalized")))
    return out


def absorb(store, board, now):
    """Keep the timelines a live board read carried. Returns the number of matches that changed."""
    held, changed = _held(store), 0
    stamp = now.isoformat(timespec="seconds")
    for _, sid, start, _ in _matches(store, now):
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


def _due(entry, start, status, now):
    """Priority of a detail call for one match now (0 first), or None."""
    tried = _when(entry.get("tried"))
    since = now - tried if tried else timedelta(days=99)
    if status in ("postponed", "cancelled"):
        return None
    if status == "finished":
        return 1 if not entry.get("final") and since >= FINAL_RETRY else None
    if now < start:
        return 0 if not entry.get("lineups") and since >= RETRY else None
    if now > start + timedelta(hours=4):
        return None                     # over long ago, but nobody has said it finished
    if not entry.get("lineups") and since >= RETRY:
        return 0
    return 2 if now >= start + FIRST_LIVE and since >= LIVE_EVERY else None


def collect(engine, now=None):
    """One pass. Returns the number of matches whose published detail changed."""
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure, live_allowance, live_daily_budget
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    conf = store.config()
    if not (enabled(conf) and conf.get("setup_complete") and engine.live_lane_enabled(conf) and conf["sports"].get(SOURCE)
            and (conf.get("private_feed") or {}).get("enabled")):
        return 0
    stamp = now.isoformat(timespec="seconds")
    if (store._get("match_details_refused") or "") > stamp:
        return 0
    held, due = _held(store), []
    for _, sid, start, status in _matches(store, now):
        rank = _due(held.get(sid) or {}, start, status, now)
        if rank is not None:
            due.append((rank, abs((start - now).total_seconds()), sid, start))
    if not due:
        return 0
    due.sort()
    _, base, key_name, daily_limit = providers.SPORTS[SOURCE]
    single = (store._get("match_details_single") or "") > stamp
    groups = [[row] for row in due[:SINGLE_CALLS]] if single else [due[:BATCH]]
    calls, changed, notes = 0, 0, []
    for group in groups:
        usage, reserved = store.usage(), engine._live_priority(conf, now)[1]
        room = live_allowance(now, daily_limit, usage.get("live:" + SOURCE, 0), usage.get(SOURCE, 0))[2]["room"]
        if room <= reserved:
            notes.append("%d calls kept for live scores" % reserved)
            break
        numbers = [sid[len(PREFIX):] for _, _, sid, _ in group]
        query = {"id": numbers[0]} if single else {"ids": "-".join(numbers)}
        item = dict(url=base + "?" + urllib.parse.urlencode(query), headers={"x-apisports-key": conf["keys"].get(key_name, "")},
                    scope="detail", decode=decode, max_bytes=7_000_000)
        try:
            engine._check_sport_backoff(SOURCE)
            store.increment(COUNTER, DAILY_BUDGET)
            store.increment("live:" + SOURCE, live_daily_budget(daily_limit))
            for _, _, sid, start in group:
                held[sid] = dict(held.get(sid) or {}, start=start.isoformat(timespec="seconds"), tried=stamp)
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
                for _, _, sid, _ in group:
                    held[sid].pop("tried", None)      # ask again on the next pass, one match a call
            break
        for _, _, sid, _ in group:
            row, entry = rows.get(sid), held[sid]
            if row is None:
                continue
            changed += _merge(entry, row.get("match_detail") or {}, stamp)
            if row.get("status_normalized") == "finished":
                entry["final_tries"] = entry.get("final_tries", 0) + 1
                entry["final"] = bool(entry.get("statistics")) or entry["final_tries"] >= FINAL_TRIES
    _save(store, held, now)
    store.job("match_details", "partial" if notes else "ok", "%d calls; %d of %d due matches changed%s" % (
        calls, changed, len(due), "; " + "; ".join(notes[:3]) if notes else ""))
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
            matches[event["id"]] = dict(detail if direction == 1 else _swapped(detail), source=SOURCE, observed_at=observed)
    return {"schema": SCHEMA, "matches": matches} if matches else None
