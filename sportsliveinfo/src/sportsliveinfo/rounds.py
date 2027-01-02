"""Complete competition rounds from TheSportsDB (football first).

The day lane asks ``eventsday.php`` per competition and the free key answers with at most three rows, so a Saturday
with twelve League One matches showed three. ``eventsround.php`` returns the whole round, and ``eventsnextleague.php``
returns the next event with its round number, so about three calls a day give a competition's complete fixtures.

A round is a label, never a date range: a rearranged match keeps its old round number. So every row is judged by its
own date, and when the "next" event belongs to an old round (a midweek catch-up) the current round is looked up from
the coming days as well. Cups are asked only for the round the source itself reports: their codes are not sequential.

Network IO only through ``engine._request`` (same quota, pacing and back-off as every other call); planning is pure.
"""
import json
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import providers

STATE_KEY = "thesportsdb_rounds"
COUNTER = "thesportsdb_rounds"      # own daily counter, inside the source's daily limit
DAILY_BUDGET = 100
HORIZON_DAYS = 28                   # rows further ahead than this are not kept
NEAR_DAYS = 8                       # a competition with a match this close is refreshed every day
NEAR_REFRESH = timedelta(hours=20)
FAR_REFRESH = timedelta(days=3)
DAYS_AHEAD = 5
TIME_RESERVE = 200                  # seconds of a run left for the day-by-day requests that follow
MAX_BYTES = 3_000_000

# TheSportsDB league id -> (label, kind). Order is the owner's priority (22 Dec 2026): Premier League and Champions
# League, then the other UK football, then Europe, then other sports; when the budget runs short the end of the list
# waits, never the start. kind "league" has consecutive rounds, "cup" does not, "days" has no usable rounds at all and is
# read day by day (at most three matches a day, which covers what UK channels show).
COMPETITIONS = {
    "4328": ("Football · Premier League", "league"),
    "4480": ("Football · UEFA Champions League", "cup"),
    "4329": ("Football · EFL Championship", "league"),
    "4396": ("Football · EFL League One", "league"),
    "4397": ("Football · EFL League Two", "league"),
    "4330": ("Football · Scottish Premiership", "league"),
    "4482": ("Football · FA Cup", "cup"),
    "4570": ("Football · EFL Cup (Carabao Cup)", "cup"),
    "4590": ("Football · National League", "league"),
    "4849": ("Football · Women's Super League", "league"),
    "4847": ("Football · EFL Trophy", "cup"),
    "4723": ("Football · Scottish Cup", "cup"),
    "4395": ("Football · Scottish Championship", "league"),
    "4481": ("Football · UEFA Europa League", "cup"),
    "5071": ("Football · UEFA Conference League", "cup"),
    "4335": ("Football · La Liga", "league"),
    "4332": ("Football · Serie A", "league"),
    "4331": ("Football · Bundesliga", "league"),
    "4334": ("Football · Ligue 1", "league"),
    "4344": ("Football · Primeira Liga", "league"),              # these two for their grounds (since 0.3.64)
    "4483": ("Football · Copa del Rey", "cup"),                  # these four for their round and ground (since 0.3.75)
    "4506": ("Football · Coppa Italia", "cup"),
    "4485": ("Football · DFB-Pokal", "cup"),
    "4484": ("Football · Coupe de France", "cup"),
    "4414": ("Rugby union · Premiership Rugby", "league"),
    "4446": ("Rugby union · United Rugby Championship", "league"),
    "4550": ("Rugby union · European Champions Cup", "cup"),
    "4430": ("Rugby union · Top 14", "league"),
    "4415": ("Rugby league · Super League", "league"),
    "5100": ("Cricket · ICC World Test Championship", "days"),
    "4979": ("Cricket · Twenty20 internationals", "days"),
    "4461": ("Cricket · Big Bash League", "days"),
    "4391": ("American football · NFL", "league"),
    "4380": ("Ice hockey · NHL", "league"),
    "4387": ("Basketball · NBA", "days"),
    "4356": ("Football · A-League", "league"),                   # last: it waits when the day's requests run short
}


def _payload_events(data):
    payload = json.loads(data)
    if not isinstance(payload, dict) or "events" not in payload:
        raise ValueError("TheSportsDB events payload missing or invalid")
    rows = payload["events"] or []
    if not isinstance(rows, list):
        raise ValueError("TheSportsDB events payload invalid")
    return [row for row in rows if isinstance(row, dict)]


def decode_pointer(data):
    """``[(round number or None, season, event date), ...]`` in payload order; None when the source gives no usable
    round (it writes 0 for some cups)."""
    out = []
    for row in _payload_events(data):
        number, season = str(row.get("intRound") or ""), str(row.get("strSeason") or "")
        try:
            day = date.fromisoformat(str(row.get("dateEvent") or ""))
        except ValueError:
            continue
        usable = re.fullmatch(r"[1-9][0-9]{0,3}", number) and re.fullmatch(r"[0-9]{4}(?:-[0-9]{4})?", season)
        out.append((int(number) if usable else None, season, day))
    return out


def _url(endpoint, **query):
    base = providers.SPORTS["thesportsdb"][1].rsplit("/", 1)[0]
    return "%s/%s?%s" % (base, endpoint, urllib.parse.urlencode(query))


def _day(event):
    return datetime.fromisoformat(event["start_utc"].replace("Z", "+00:00")).astimezone(timezone.utc).date()


def keep(events, today):
    """Rows inside [yesterday, today + HORIZON_DAYS] by their own date, whatever their round says."""
    out = []
    for event in events:
        try:
            if today - timedelta(days=1) <= _day(event) <= today + timedelta(days=HORIZON_DAYS):
                out.append(event)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def is_catch_up(events, today):
    """True when most of a round has been played: the "next" event is then a rearranged match, not the current round."""
    if len(events) < 4:
        return False
    ahead = sum(1 for event in events if _day(event) >= today)
    return ahead * 2 < len(events)


def due(entry, now):
    """Whether a competition should be read again. ``entry`` is its stored state."""
    try:
        return now >= datetime.fromisoformat(entry["due_at"])
    except (KeyError, TypeError, ValueError):
        return True


# Whole-sport day requests return three matches from anywhere in the world (22 Dec 2026: three Highland League matches
# for "Soccer"). They add nothing to a sport whose main competitions are read as complete rounds.
SPORT_OF = {"football": "Soccer", "rugby union": "Rugby", "rugby league": "Rugby", "cricket": "Cricket",
            "american football": "American Football", "ice hockey": "Ice Hockey", "basketball": "Basketball"}
NEXT_KEY = "thesportsdb_next"
NEXT_REFRESH = timedelta(hours=20)


def covered_sports(options):
    """TheSportsDB sport names that complete rounds already cover."""
    return {SPORT_OF[COMPETITIONS[league][0].split(" ·")[0].lower()] for league in selected(options)}


def trim_days(engine, plan, now, limit):
    """The day-by-day plan without days before a competition's next event. One request per competition and day replaces
    up to seven that would come back empty; when that request fails the days are asked for as before."""
    from .engine import QuotaExhausted, SAFE_ERRORS                    # engine imports this module
    store, today = engine.store, now.date()
    known = dict(store._get(NEXT_KEY) or {})
    leagues = list(dict.fromkeys(item["scope"].split("|league:")[1] for item in plan if "|league:" in item["scope"]))
    for league in leagues:
        entry = known.get(league) or {}
        if entry.get("at", "") > (now - NEXT_REFRESH).isoformat() and (entry.get("next") or "9999") >= today.isoformat():
            continue
        known.pop(league, None)
        try:
            pointers = engine._patient_request("thesportsdb", {"url": _url("eventsnextleague.php", id=league), "headers": {},
                                                              "decode": decode_pointer, "max_bytes": MAX_BYTES}, limit)
        except QuotaExhausted:
            break
        except SAFE_ERRORS as exc:
            if providers.out_of_time() or getattr(exc, "status", None) == 429:
                break
            continue
        known[league] = {"at": now.isoformat(), "next": min((day.isoformat() for _, _, day in pointers), default=None)}
    store._put(NEXT_KEY, known)

    def wanted(item):
        day, _, league = item["scope"].partition("|league:")
        entry = known.get(league)
        # From the day before: an event under way is no longer the "next" one.
        return (not league or entry is None or bool(entry["next"])
                and date.fromisoformat(day) >= date.fromisoformat(entry["next"]) - timedelta(days=1))
    return [item for item in plan if wanted(item)]


def selected(options):
    chosen = options.get("thesportsdb_rounds", list(COMPETITIONS))
    return [league for league in COMPETITIONS if league in chosen]


def collect(engine, conf, now, daily_limit):
    """Read the due competitions. Returns (events, competitions read, notes); never raises for one competition."""
    from . import season_rounds                                        # imports this module
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure   # engine imports this module
    store, today = engine.store, now.date()
    state = dict(store._get(STATE_KEY) or {})
    found, read, notes = {}, 0, []

    def call(url, decode):
        try:
            store.increment(COUNTER, DAILY_BUDGET)
        except RuntimeError:
            raise QuotaExhausted("round budget used") from None
        return engine._patient_request("thesportsdb", {"url": url, "headers": {}, "decode": decode, "max_bytes": MAX_BYTES},
                                       daily_limit)

    def round_events(league, number, season):
        return call(_url("eventsround.php", id=league, r=number, s=season), providers.thesportsdb_events)

    for league in selected(conf.get("options", {})):
        if not due(state.get(league) or {}, now) or season_rounds.fresh(store, league, now):
            continue
        label, kind = COMPETITIONS[league]
        deadline = providers.current_deadline()
        if deadline is not None and deadline.remaining() < TIME_RESERVE:
            notes.append("out of time; the rest is read next time")
            break
        try:
            rows, current = [], None
            if kind == "days":
                pointers = []
                for offset in range(DAYS_AHEAD):
                    rows += call(_url("eventsday.php", d=(today + timedelta(days=offset)).isoformat(), l=league),
                                 providers.thesportsdb_events)
            else:
                pointers = call(_url("eventsnextleague.php", id=league), decode_pointer)
            if pointers and pointers[0][0] is None:
                # No round to ask for: take that day's rows (at most three; enough for a cup tie or two).
                rows = call(_url("eventsday.php", d=pointers[0][2].isoformat(), l=league), providers.thesportsdb_events)
            elif pointers:
                current, season, _ = pointers[0]
                rows = round_events(league, current, season)
                if kind == "league" and is_catch_up(rows, today):
                    # Find the current round from the coming weekend (at most three rows, enough for the number).
                    saturday = today + timedelta(days=(5 - today.weekday()) % 7)
                    ahead = call(_url("eventsday.php", d=saturday.isoformat(), l=league), decode_pointer)
                    if ahead and ahead[0][0] not in (None, current):
                        current, season, _ = ahead[0]
                        rows += round_events(league, current, season)
                if kind == "league":
                    rows += round_events(league, current + 1, season)
        except QuotaExhausted as exc:
            notes.append(str(exc))
            break
        except SAFE_ERRORS as exc:
            if providers.out_of_time():
                notes.append("out of time; the rest is read next time")
                break
            notes.append("%s: %s" % (label, _sports_failure(exc)))
            if getattr(exc, "status", None) == 429:
                engine._defer_sport("thesportsdb", exc)
                break
            state[league] = dict(state.get(league) or {}, failed_at=now.isoformat(timespec="seconds"), due_at=(now + timedelta(hours=2)).isoformat(timespec="seconds"))
            continue
        rows = keep(rows, today)
        near = any(_day(event) <= today + timedelta(days=NEAR_DAYS) for event in rows)
        state[league] = {"round": current, "events": len(rows), "read_at": now.isoformat(timespec="seconds"),
                         "due_at": (now + (NEAR_REFRESH if near else FAR_REFRESH)).isoformat(timespec="seconds")}
        for event in rows:
            found[event["id"]] = event
        read += 1
    store._put(STATE_KEY, state)
    return list(found.values()), read, notes


__all__ = ["COMPETITIONS", "collect", "decode_pointer", "due", "is_catch_up", "keep", "selected"]


def merge(store, events):
    """Add round rows to the source's saved events. False when the source has no saved data yet."""
    saved = store.snapshot("sports:thesportsdb")
    if not saved:
        return False
    by_id = {event["id"]: event for event in saved["data"]["events"]}
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    by_id.update({event["id"]: dict(event, fetch_scope="round", status_observed_at=observed) for event in events})
    store.save_snapshot("sports:thesportsdb", dict(saved["data"], events=list(by_id.values())))
    return True


def repair(engine, conf, now, leagues):
    """Read these competitions now (and any other that is due) and add their fixtures to the saved source data."""
    store = engine.store
    state = dict(store._get(STATE_KEY) or {})
    for league in leagues:
        state[league] = dict(state.get(league) or {}, due_at=now.isoformat(timespec="seconds"))
    store._put(STATE_KEY, state)
    if not store.snapshot("sports:thesportsdb"):
        return 0
    events, read, notes = collect(engine, conf, now, providers.SPORTS["thesportsdb"][3])
    if events:
        merge(store, events)
    if notes:
        store.job("selfcheck", "partial", "Fixture rounds: " + "; ".join(notes[:2]))
    return read
