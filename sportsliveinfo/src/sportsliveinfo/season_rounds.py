"""Whole seasons for the leagues football-data.org's free plan lacks, read from TheSportsDB a few rounds at a time.

On 22 Dec 2026 League One had one match in the feed and League Two, the National League and the Scottish Premiership none,
although the source holds every round of all of them. The scheduled collection asked for everything in one burst and the
source refuses a home address after about ten calls. This lane asks for at most ``CALLS`` rounds every ten minutes between
the collections and keeps what it read, so one refused or interrupted run no longer empties a league.

The FA Cup and the EFL Cup are read the same way from their third round on (since 0.3.67): their round numbers are codes,
not a sequence, and a later round is empty until it is drawn.

The Europa League and the Conference League follow (since 0.3.75): a league phase with matchdays, then knockout rounds. The
source puts the summer's qualifying ties under the same round numbers, and returns at most 50 matches of a round, so the
Conference League's first three matchdays cannot be read; they are left out rather than published in part.

Order of work: the current and the next round of every league, rounds whose results are due, then the rest of the season
nearest first. Rounds near today are added to the normal events at once. The season is published as
``fixtures:<competition_id>`` like the football-data.org ones (contract 4.8). Scores: private feed only.
Kill switch: config ``publish_fixtures``. Network IO only in ``collect``; the rest is pure.
"""
from datetime import datetime, timedelta, timezone
from functools import partial

from . import providers, rounds, season_fixtures, standings

SOURCE = "thesportsdb"
STORE_KEY = "season-rounds"
COUNTER = "season_rounds"
DAILY_BUDGET = 60                    # calls per UTC day (own counter), inside the source's daily limit
KEEP_ROUTINE, KEEP_URGENT = 50, 15   # of the source's daily calls, left for the scheduled collections
CALLS = 4                            # per pass
PASS_EVERY = timedelta(minutes=10)
PASS_SECONDS = 240                   # a slow source ends the pass; the next one goes on
PAUSE = timedelta(minutes=30)        # after a per-minute refusal
RETRY = timedelta(hours=1)           # after any other failure of one league
DAILY = timedelta(hours=20)
ROUTINE = timedelta(days=14)
NEAR = timedelta(days=8)
OVER = timedelta(hours=2, minutes=15)     # a match is over this long after kick-off
LAST_ROUND = 60

# competition_id -> (TheSportsDB league id, label), in the owner's priority order.
COMPETITIONS = {
    "football.league_one": ("4396", "EFL League One"),
    "football.league_two": ("4397", "EFL League Two"),
    "football.scottish_premiership": ("4330", "Scottish Premiership"),
    "football.national_league": ("4590", "National League"),
    "football.wsl": ("4849", "Women's Super League"),
    "football.scottish_championship": ("4395", "Scottish Championship"),
}
BY_LEAGUE = {league: cid for cid, (league, _) in COMPETITIONS.items()}

LEAGUE_STAGE = "LEAGUE_STAGE"         # a league phase inside a cup: these rounds keep their matchday


def _europe(first, last):
    """Matchdays ``first`` to ``last``, then the knockout rounds (codes checked against the whole season 2025-26, 2 Jan 2027)."""
    return (*((number, LEAGUE_STAGE) for number in range(first, last + 1)), (32, "ROUND_OF_32"), (16, "ROUND_OF_16"),
            (125, "QUARTER_FINALS"), (150, "SEMI_FINALS"), (200, "FINAL"))


# competition_id -> (TheSportsDB league id, label, ((round code, stage), ...)) in playing order. Codes checked against the
# 2025-26 season on 1 Jan 2027. Earlier rounds are left out: the free key returns at most 50 matches of a round. Code 0 is
# the source's "no round"; only two-legged ties are taken from it, which in the EFL Cup are the semi-finals.
CUPS = {
    "football.fa_cup": ("4482", "FA Cup", ((64, "THIRD_ROUND"), (32, "FOURTH_ROUND"), (16, "FIFTH_ROUND"),
                                            (125, "QUARTER_FINALS"), (150, "SEMI_FINALS"), (200, "FINAL"))),
    "football.efl_cup": ("4570", "EFL Cup", ((32, "THIRD_ROUND"), (16, "FOURTH_ROUND"), (125, "QUARTER_FINALS"),
                                             (0, "SEMI_FINALS"), (150, "SEMI_FINALS"), (200, "FINAL"))),
    "football.europa_league": ("4481", "UEFA Europa League", _europe(1, 8)),
    "football.conference_league": ("5071", "UEFA Conference League", _europe(4, 6)),
}
STAGES = {(cid, number): stage for cid, (_, _, stages) in CUPS.items() for number, stage in stages if stage != LEAGUE_STAGE}
MATCHDAYS = {"football.europa_league": 8, "football.conference_league": 6}      # numbers that are a matchday, not a code
DRAWN = timedelta(days=2)            # how often an undrawn round is asked for
UNDRAWN = 2                          # rounds after the last drawn one that are asked for


def active(conf):
    return bool(season_fixtures.enabled(conf) and (conf.get("sports") or {}).get(SOURCE))


def _held(store):
    return dict((store.snapshot(STORE_KEY) or {}).get("data") or {})


def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _older(value, age, now):
    moment = _when(value)
    return moment is None or now - moment >= age


# ---- which round next ------------------------------------------------------------------------------------------------

def need(entry, now):
    """0: this round should be read now (never read, results due, or close). 1: a routine look for moved dates. None: no."""
    if not entry:
        return 0
    read, routine = _when(entry.get("read")) or now - timedelta(days=999), None
    if not entry.get("matches"):
        return 1 if now - read >= ROUTINE else None
    for match in entry["matches"]:
        if match["status"] in ("finished", "cancelled"):
            continue
        start = _when(match["start_utc"])
        over = start + OVER
        if match["status"] == "postponed" or now - over >= timedelta(days=1):
            wait = timedelta(days=3)
        elif over <= now:
            wait = timedelta(0) if read < over else timedelta(hours=3)
        elif start - now <= NEAR:
            wait = DAILY
        else:
            if now - read >= ROUTINE:
                routine = 1
            continue
        if now - read >= wait:
            return 0
    return routine


def _middle(entry):
    """Kick-off of a round's middle match: rearranged matches do not move it."""
    starts = sorted(_when(match["start_utc"]) for match in entry["matches"])
    return starts[len(starts) // 2]


def settle(league, now):
    """Move ``current`` to the round really being played. The source's next match may be a rearranged one, whose round was
    mostly played weeks ago or is weeks ahead."""
    have, current = league["rounds"], league["current"]
    for _ in range(LAST_ROUND):
        here, before, after = (have.get(str(n)) for n in (current, current - 1, current + 1))
        if not here or not here["matches"]:
            break
        if _middle(here) < now - timedelta(days=1):
            if after and not after["matches"]:
                break                                                     # the last round
            current += 1
        elif (_middle(here) > now + timedelta(days=7) and current > 1
              and not (before and (not before["matches"] or _middle(before) < now - timedelta(days=1)))):
            current -= 1
        else:
            break
    league["current"] = current


def _unread(league):
    """Rounds of a season not read yet, nearest to the current one first, up to the first round the source has empty."""
    have, current = league["rounds"], league["current"]
    empty = [int(n) for n, entry in have.items() if not entry["matches"] and int(n) > current]
    last = min(empty, default=LAST_ROUND + 1) - 1
    return sorted((n for n in range(1, last + 1) if str(n) not in have), key=lambda n: (abs(n - current), -n))


def _cup_season(now):
    start = standings.season_start_year(now)
    return "%d-%d" % (start, start + 1)


def _cup_due(cup, cid, now):
    """``[(urgent, round code)]`` of one cup: results and close matches first, then the next rounds to be drawn."""
    if not _older(cup.get("failed_at"), RETRY, now):
        return []
    have = (cup.get("rounds") or {}) if cup.get("season") == _cup_season(now) else {}
    out, undrawn = [], 0
    for number, _ in CUPS[cid][2]:
        entry = have.get(str(number))
        if entry and entry["matches"]:
            level = need(entry, now)
            if level is not None:
                out.append((level == 0, number))
            continue
        if not entry or _older(entry["read"], DRAWN, now):
            out.append((False, number))
        undrawn += 1
        if undrawn >= UNDRAWN:
            break
    return sorted(out, key=lambda row: not row[0])


def plan(held, now):
    """``[(urgent, competition_id, round or None)]`` in the order to ask; None asks which round is current."""
    first, results, cups, rest, routine = [], [], [], [], []
    for order, cid in enumerate(COMPETITIONS):
        league = held.get(cid) or {}
        if not _older(league.get("failed_at"), RETRY, now):
            continue
        if _older(league.get("pointer_at"), DAILY, now):
            first.append((True, cid, None))
            if not league.get("current"):
                continue
        if not league.get("current"):
            continue
        current, have = league["current"], league["rounds"]
        due = {int(n): need(entry, now) for n, entry in have.items()}
        first += [(True, cid, n) for n in (current, current + 1) if due.get(n, 0) == 0]
        results += [(True, cid, n) for n, level in sorted(due.items()) if level == 0 and n not in (current, current + 1)]
        rest += [(abs(n - current), order, cid, n) for n in _unread(league) if n not in (current, current + 1)]
        routine += [(False, cid, n) for n, level in sorted(due.items()) if level == 1]
    for cid in CUPS:
        for urgent, number in _cup_due(held.get(cid) or {}, cid, now):
            (results if urgent else cups).append((urgent, cid, number))
    return first + results + cups + [(False, cid, n) for _, _, cid, n in sorted(rest)] + routine


def fresh(store, league_id, now):
    """Whether this lane holds a league's current and next round, so the scheduled collection need not ask again."""
    league = _held(store).get(BY_LEAGUE.get(league_id)) or {}
    if not league.get("current") or _older(league.get("pointer_at"), DAILY + timedelta(hours=6), now):
        return False
    pair = [league["rounds"].get(str(n)) for n in (league["current"], league["current"] + 1)]
    return bool(pair[0] and pair[0]["matches"] and pair[1]) and all(need(entry, now) != 0 for entry in pair)


# ---- reading ---------------------------------------------------------------------------------------------------------

def _team(row, side):
    name = " ".join(str(row.get("str%sTeam" % side) or "").split())[:80]
    number = str(row.get("id%sTeam" % side) or "")
    return {"name": name, "short": name, "id": "tsdb:" + number if number.isdigit() else None} if name else None


def decode_round(league_id, number, data):
    """(season matches, normalised events) of one round; rows of another league or round are ignored."""
    raw = {"thesportsdb:%s" % row.get("idEvent"): row for row in rounds._payload_events(data)
           if str(row.get("idLeague")) == league_id and str(row.get("intRound")) == str(number)}
    events = [event for event in providers.thesportsdb_events(data) if event["id"] in raw]
    matches = []
    for event in events:
        row = raw[event["id"]]
        match = {"id": event["id"], "start_utc": event["start_utc"].replace("+00:00", "Z"),
                 "start_precision": event["start_precision"], "status": event["status_normalized"], "matchday": number,
                 "home": _team(row, "Home"), "away": _team(row, "Away")}
        if not match["home"] or not match["away"]:
            continue
        score = [str(row.get("int%sScore" % side)) for side in ("Home", "Away")]
        if match["status"] == "finished" and all(value.isdigit() for value in score):
            home, away = map(int, score)
            match["score"] = {"home": home, "away": away}
            match["result"] = "home" if home > away else "away" if away > home else "draw"
        matches.append(match)
    return matches, events


def decode_cup(league_id, number, stage, now, data):
    """As ``decode_round``, for a cup: a stage instead of a matchday. The source's score of a match that went on after 90
    minutes includes extra time, so only the winner is kept, and after penalties not even that (the source has none)."""
    matches, events = decode_round(league_id, number, data)
    if stage == LEAGUE_STAGE:
        autumn = "%d-09-01" % standings.season_start_year(now)
        matches = [match for match in matches if match["start_utc"] >= autumn]           # the rest are qualifying ties
    status = {"thesportsdb:%s" % row.get("idEvent"): str(row.get("strStatus") or "").upper() for row in rounds._payload_events(data)}
    if not number:
        pairs = [(match["home"]["id"], match["away"]["id"]) for match in matches]
        matches = [match for match, (home, away) in zip(matches, pairs) if (away, home) in pairs]
    for match in matches:
        if stage != LEAGUE_STAGE:
            match.pop("matchday")
        match["stage"] = stage
        if status.get(match["id"]) in ("AET", "AP", "PEN"):
            match.pop("score", None)
            if match.get("result") == "draw" or status[match["id"]] != "AET":
                match.pop("result", None)
    return matches, events


def _near(events, now):
    """What a viewer sees of these events: used to decide whether a pass is worth publishing."""
    return {event["id"]: (event["start_utc"], event.get("status_normalized"), event.get("venue"))
            for event in events if now - timedelta(days=1) <= _when(event["start_utc"]) <= now + NEAR}


def due(store, now):
    return _older(store._get(STORE_KEY + "_at"), PASS_EVERY, now) and (store._get(STORE_KEY + "_pause") or "") <= now.isoformat()


def reserve(store, conf):
    """Calls of today's allowance this lane has not used yet; the day-by-day requests leave them alone."""
    return max(0, DAILY_BUDGET - store.usage().get(COUNTER, 0)) if active(conf) else 0


def _say_limit(store, now, notes):
    """Say once a day that the lane stopped at SportsLiveInfo's own limit; silence looked like a fault on 22 Dec 2026."""
    if store._get(STORE_KEY + "_limited") != now.date().isoformat():
        store._put(STORE_KEY + "_limited", now.date().isoformat())
        notes.append("today's request allowance is used; the rest is read tomorrow")


def _read(engine, held, now, stamp, limit):
    """The requests of one pass, into ``held``. Returns (events near today by id, calls, notes)."""
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure      # engine imports this module
    store, found, calls, notes = engine.store, {}, 0, []
    for _ in range(CALLS):
        queue = plan(held, now)
        if not queue:
            break
        urgent, cid, number = queue[0]
        league_id, label = (CUPS.get(cid) or COMPETITIONS[cid])[:2]
        league = held[cid] = dict(held.get(cid) or {"rounds": {}})
        if cid in CUPS and league.get("season") != _cup_season(now):
            league.update(season=_cup_season(now), rounds={})            # last season's rounds are not this season's
        try:
            if store.usage().get(SOURCE, 0) >= limit - (KEEP_URGENT if urgent else KEEP_ROUTINE):
                _say_limit(store, now, notes)                             # the rest of the day belongs to the collections
                break
            try:
                store.increment(COUNTER, DAILY_BUDGET)
            except RuntimeError:
                _say_limit(store, now, notes)
                break
            calls += 1
            if number is None:
                address, decode = rounds._url("eventsnextleague.php", id=league_id), rounds.decode_pointer
            else:
                address = rounds._url("eventsround.php", id=league_id, r=number, s=league["season"])
                decode = (partial(decode_cup, league_id, number, dict(CUPS[cid][2])[number], now) if cid in CUPS
                          else partial(decode_round, league_id, number))
            answer = engine._request(SOURCE, {"url": address, "headers": {}, "decode": decode,
                                              "max_bytes": rounds.MAX_BYTES}, limit)
        except QuotaExhausted as exc:
            notes.append(str(exc)[:80])
            break
        except SAFE_ERRORS as exc:
            notes.append("%s: %s" % (label, _sports_failure(exc)))
            if getattr(exc, "status", None) == 429:
                engine._slow_down(SOURCE)
                store._put(STORE_KEY + "_pause", (now + PAUSE).isoformat())
                break
            league["failed_at"] = stamp
            continue
        league.pop("failed_at", None)
        if number is None:
            league["pointer_at"] = stamp
            current = next((row for row in answer if row[0]), None)
            if current and current[1] != league.get("season"):
                league.update(season=current[1], rounds={})               # a new season starts empty
            if current:
                league["current"] = current[0]
                settle(league, now)
            continue
        matches, events = answer
        before = league["rounds"].get(str(number))
        if not matches and before and before["matches"]:
            notes.append("%s round %d: empty answer, last-good kept" % (label, number))
            league["rounds"] = dict(league["rounds"], **{str(number): dict(before, read=stamp)})
            continue
        league["rounds"] = dict(league["rounds"], **{str(number): {"read": stamp, "matches": matches}})
        if cid not in CUPS:
            settle(league, now)
        found.update((event["id"], event) for event in rounds.keep(events, now.date()))
    return found, calls, notes


def collect(engine, now=None):
    """One pass of at most ``CALLS`` requests. True when upcoming matches changed and nothing urgent is left to read."""
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if not active(store.config()):
        return False
    stamp, limit = now.isoformat(timespec="seconds"), providers.SPORTS[SOURCE][3]
    store._put(STORE_KEY + "_at", stamp)
    held = _held(store)
    with providers.deadline_scope(PASS_SECONDS):
        found, calls, notes = _read(engine, held, now, stamp, limit)
    if not calls and not notes:
        return False
    saved = ((store.snapshot("sports:" + SOURCE) or {}).get("data") or {}).get("events") or []
    if found and rounds.merge(store, found.values()):
        old = _near([event for event in saved if event["id"] in found], now)
        if _near(found.values(), now) != old:
            held["changed"] = True
        engine._materialize()
    ready = bool(held.get("changed")) and not any(urgent for urgent, _, _ in plan(held, now))
    if ready:
        held["changed"] = False
    store.save_snapshot(STORE_KEY, held)
    have = [held.get(cid) or {} for cid in (*COMPETITIONS, *CUPS)]
    store.job(COUNTER, "partial" if notes else "ok", "%d calls; %d of %d leagues, %d rounds held, %d matches%s" % (
        calls, sum(bool(league.get("rounds")) for league in have), len(have), sum(len(league.get("rounds") or {}) for league in have),
        sum(len(entry["matches"]) for league in have for entry in (league.get("rounds") or {}).values()),
        "; " + "; ".join(notes[:2]) if notes else ""))
    engine._log_job(COUNTER)
    return ready


def checked(store):
    """{competition_id: when this league was last looked at}: with no match due, nothing newer could have been read."""
    return {cid: league["pointer_at"] for cid, league in _held(store).items()
            if cid in COMPETITIONS and isinstance(league, dict) and league.get("pointer_at")}


# ---- publishing ------------------------------------------------------------------------------------------------------

def documents(store, conf, now=None, *, public, approved=()):
    """Season documents to publish. ``complete`` is false until every round was read; club form and records appear only
    once every round played so far is known, because a gap would make them wrong."""
    if not active(conf) or (public and SOURCE not in approved):
        return []
    now, held, out = (now or datetime.now(timezone.utc)).astimezone(timezone.utc), _held(store), []
    for cid, (_, label, *cup) in [*COMPETITIONS.items(), *CUPS.items()]:
        league = held.get(cid) or {}
        have = league.get("rounds") or {}
        if cup:
            read = max((entry["read"] for entry in have.values()), default=None)
            if league.get("season") != _cup_season(now) or not any(entry["matches"] for entry in have.values()):
                continue
        else:
            read = league.get("pointer_at") if (have.get(str(league.get("current"))) or {}).get("matches") else None
        if _older(read, timedelta(days=season_fixtures.MAX_AGE_DAYS), now):
            continue
        by_id = {}
        for entry in sorted(have.values(), key=lambda entry: entry["read"]):
            by_id.update((match["id"], match) for match in entry["matches"])
        hidden = ("score", "result") if public else ()
        matches = [{key: value for key, value in match.items() if key not in hidden}
                   for match in sorted(by_id.values(), key=lambda match: (match["start_utc"], match["id"]))]
        doc = {"schema": season_fixtures.SCHEMA, "competition_id": cid, "competition": label, "season": providers._season_label(league["season"]),
               "source": SOURCE, "observed_at": max(entry["read"] for entry in have.values()).replace("+00:00", "Z"),
               "complete": not cup and not _unread(league), "matches": matches}
        if not cup and all(str(number) in have for number in range(1, league["current"])):
            doc["clubs"] = season_fixtures.clubs(doc)
        out.append(doc)
    return out
