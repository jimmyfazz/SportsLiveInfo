"""Season fixtures and results per competition (optional feed asset ``fixtures:<competition_id>``, ``sli.fixtures/1``).

The day assets cover the coming week only, so between European matchdays the Champions League had a table and no
matches. One football-data.org call (``/v4/competitions/<code>/matches``) returns a competition's whole season: every
fixture still to come and every result. A reader gets "next match", "last results" and a club's full list from it.

Also derives ``form`` (last five results) for a league table whose source leaves it out.

Kill switch: config ``publish_fixtures`` (default true). Rights follow events, not tables: in the public feed a document
appears only while ``football_data`` is an approved source, and its scores only while it is approved for scores.
Network IO only in ``collect``; the rest is pure.
"""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import providers

SCHEMA = "sli.fixtures/1"
SOURCE = "football_data"
LONDON = ZoneInfo("Europe/London")
STORE_KEY = "season-fixtures"
COUNTER = "fixtures:football_data"
DAILY_BUDGET = 12           # calls per UTC day (own counter), inside the source's daily limit
RESERVE = 10                # of football_data's daily calls, kept for the fixture lane
RETRY_AFTER = timedelta(hours=2)
SKIP_DAYS = 3
MAX_AGE_DAYS = 7
OVER = timedelta(hours=2, minutes=15)     # a match is over this long after kick-off
RESULT_RETRY = timedelta(hours=4)         # a result the source did not have yet is asked for again after this
RESULT_DAYS = timedelta(days=3)           # an abandoned match is not chased for longer
MAX_BYTES = 6_000_000
MAX_MATCHES = 700
FORM_MATCHES = 5
CLUB_MATCHES = 5            # ids listed in a club's `last` and `next`
LEAGUE_STAGES = (None, "REGULAR_SEASON", "LEAGUE_STAGE")

# competition_id -> (football-data code, label, refresh every N days), in the owner's priority order (22 Dec 2026).
COMPETITIONS = {
    "football.premier_league": ("PL", "Premier League", 1),
    "football.champions_league": ("CL", "UEFA Champions League", 1),
    "football.championship": ("ELC", "EFL Championship", 1),
    "football.la_liga": ("PD", "La Liga", 3),
    "football.serie_a": ("SA", "Serie A", 3),
    "football.bundesliga": ("BL1", "Bundesliga", 3),
    "football.ligue_1": ("FL1", "Ligue 1", 3),
    "football.eredivisie": ("DED", "Eredivisie", 3),
    "football.primeira_liga": ("PPL", "Primeira Liga", 3),
}


def enabled(conf):
    return conf.get("publish_fixtures", True) is True


def url(code):
    return "%s/competitions/%s/matches" % (providers.SPORTS[SOURCE][1].rsplit("/", 1)[0], code)


def _text(value, limit=80):
    return " ".join(str(value or "").split())[:limit] or None


def _team(raw):
    raw = raw if isinstance(raw, dict) else {}
    name = _text(raw.get("name"))
    if not name:
        return None                      # a knockout side not yet known
    number = raw.get("id")
    return {"name": name, "short": _text(raw.get("shortName")) or name,
            "id": "fd:%d" % number if isinstance(number, int) and not isinstance(number, bool) else None}


def decode(data, competition_id, observed_at):
    """One ``sli.fixtures/1`` document from a competition's matches payload."""
    payload = json.loads(data)
    rows = payload.get("matches") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("football-data.org matches payload missing or empty")
    # The event decoder already decides times, precision, status and which scores are safe to carry.
    events = {event["id"]: event for event in providers.football_data_events(data)}
    matches = []
    for raw in rows[:MAX_MATCHES]:
        event = events.get("football-data:%s" % raw.get("id")) if isinstance(raw, dict) else None
        if event is None:
            continue
        row = {"id": event["id"], "start_utc": event["start_utc"].replace("+00:00", "Z"),
               "start_precision": event["start_precision"], "status": event["status_normalized"],
               "matchday": raw.get("matchday") if isinstance(raw.get("matchday"), int) else None,
               "stage": _text(raw.get("stage"), 40), "group": _text(raw.get("group"), 20),
               "home": _team(raw.get("homeTeam")), "away": _team(raw.get("awayTeam"))}
        winner = raw.get("score", {}).get("winner") if isinstance(raw.get("score"), dict) else None
        if row["status"] == "finished" and winner in ("HOME_TEAM", "AWAY_TEAM", "DRAW"):
            row["result"] = {"HOME_TEAM": "home", "AWAY_TEAM": "away", "DRAW": "draw"}[winner]
        if event.get("score"):
            row["score"] = {"home": event["score"]["home"], "away": event["score"]["away"]}
        matches.append({key: value for key, value in row.items() if value is not None})
    if not matches:
        raise ValueError("football-data.org matches payload has no usable match")
    matches.sort(key=lambda m: (m["start_utc"], m["id"]))
    season = next((e.get("season") for e in events.values() if e.get("season")), None)
    return {"schema": SCHEMA, "competition_id": competition_id, "competition": COMPETITIONS[competition_id][1],
            "season": season, "source": SOURCE, "observed_at": observed_at, "matches": matches}


def form(document, limit=FORM_MATCHES):
    """``{team id: "WDLWW"}``: each club's last results, oldest first, from league matches with a known result."""
    out = {}
    for match in document.get("matches") or []:
        result = match.get("result")
        if match.get("stage") not in LEAGUE_STAGES or not result:
            continue
        for side, other in (("home", "away"), ("away", "home")):
            team = (match.get(side) or {}).get("id")
            if team:
                out.setdefault(team, []).append("D" if result == "draw" else "W" if result == side else "L")
    return {team: "".join(letters[-limit:]) for team, letters in out.items()}


def clubs(document):
    """``{team id: summary}`` for one document, so a reader needs no arithmetic: name, league ``form``, league ``home`` and
    ``away`` records, and the ids of the nearest ``last`` and ``next`` matches. Records and form need published results."""
    letters, out = form(document), {}
    for match in document.get("matches") or []:
        for side, other in (("home", "away"), ("away", "home")):
            team = match.get(side) or {}
            if not team.get("id"):
                continue
            row = out.setdefault(team["id"], {"name": team["name"], "short": team["short"], "last": [], "next": []})
            if match["status"] == "finished":
                row["last"].insert(0, match["id"])            # matches are in start order: newest first
            elif match["status"] not in ("postponed", "cancelled"):
                row["next"].append(match["id"])
            result, score = match.get("result"), match.get("score")
            if not result or not score or match.get("stage") not in LEAGUE_STAGES:
                continue
            record = row.setdefault(side, dict.fromkeys(("played", "won", "drawn", "lost", "for", "against"), 0))
            record["played"] += 1
            record["drawn" if result == "draw" else "won" if result == side else "lost"] += 1
            record["for"] += score[side]
            record["against"] += score[other]
    for team, row in out.items():
        row["last"], row["next"] = row["last"][:CLUB_MATCHES], row["next"][:CLUB_MATCHES]
        if letters.get(team):
            row["form"] = letters[team]
    return out


def season_refs(documents):
    """``{football-data event id: {competition_id, match_id, home, away}}`` over the published documents."""
    return {match["id"]: {"competition_id": doc["competition_id"], "match_id": match["id"],
                          "home": match["home"]["id"], "away": match["away"]["id"]}
            for doc in documents for match in doc["matches"]
            if (match.get("home") or {}).get("id") and (match.get("away") or {}).get("id")}


def season_ref(event, refs):
    """The season entry of a materialised event, with ``home`` as the event's first participant, or None."""
    ids = event.get("source_events") or [event.get("id")]
    sid = next((i for i in ids if i in refs), None)
    direction = 1 if len(ids) == 1 else (event.get("score_align") or {}).get(sid)
    if sid is None or direction is None:
        return None
    ref = refs[sid]
    return ref if direction == 1 else dict(ref, home=ref["away"], away=ref["home"])


def add_form(tables, documents):
    """Copies of the standings documents with ``form`` filled where the source gave none."""
    known = {doc["competition_id"]: form(doc) for doc in documents}
    out = []
    for table in tables:
        letters = known.get(table["competition_id"])
        if letters and table.get("source") == SOURCE:
            table = dict(table, groups=[dict(group, rows=[
                row if row.get("form") or not letters.get(row.get("participant_id"))
                else dict(row, form=letters[row["participant_id"]]) for row in group["rows"]])
                for group in table["groups"]])
        out.append(table)
    return out


def _stored(store):
    data = (store.snapshot(STORE_KEY) or {}).get("data") or {}
    return dict(data.get("competitions") or {}), dict(data.get("tried") or {})


def _age(value, now):
    try:
        return now - datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return timedelta(days=999)


def unsettled(document, now, after=OVER):
    """Matches of the last days that are over but have no result in this document."""
    out = []
    for match in (document or {}).get("matches") or []:
        age = _age(match.get("start_utc"), now)
        if after <= age <= RESULT_DAYS and match.get("status") not in ("finished", "postponed", "cancelled"):
            out.append(match)
    return out


def behind(document, now):
    """True when reading this competition again should bring results: a match ended after it was read, or the source had
    no result yet and some hours have passed. Before 0.3.67 a league read every three days missed results for as long."""
    read = _age((document or {}).get("observed_at"), now)
    return any(read > _age(match["start_utc"], now) - OVER or read >= RESULT_RETRY for match in unsettled(document, now))


def collect(engine, conf, now=None):
    """Refresh the due competitions within the budget. Returns a summary, or None when there was nothing to do."""
    from .engine import QuotaExhausted, SAFE_ERRORS, _sports_failure      # engine imports this module
    if not enabled(conf) or not (conf.get("sports", {}).get(SOURCE) and conf.get("keys", {}).get(SOURCE)):
        return None
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    held, tried = _stored(store)
    stamp, daily_limit = now.strftime("%Y-%m-%dT%H:%M:%SZ"), providers.SPORTS[SOURCE][3]
    calls, notes = 0, []
    for cid, (code, label, days) in COMPETITIONS.items():
        read = (held.get(cid) or {}).get("observed_at")
        try:
            read_day = datetime.fromisoformat(str(read).replace("Z", "+00:00")).astimezone(LONDON).date()
            fresh = (now.astimezone(LONDON).date() - read_day).days < days and not behind(held.get(cid), now)
        except (TypeError, ValueError):
            fresh = False
        if (fresh or _age(tried.get(cid), now) < RETRY_AFTER
                or (store._get("fixtures_skip:" + cid) or "") > now.isoformat(timespec="seconds")):
            continue
        try:
            engine._check_sport_backoff(SOURCE)
            if store.usage().get(SOURCE, 0) >= daily_limit - RESERVE:
                raise QuotaExhausted("remaining calls kept for scheduled refreshes")
            store.increment(COUNTER, DAILY_BUDGET)
            store.increment(SOURCE, daily_limit)
        except (QuotaExhausted, RuntimeError) as exc:
            notes.append(str(exc)[:80] or "daily budget used")
            break
        tried[cid] = now.isoformat(timespec="seconds")
        calls += 1
        try:
            engine._pace(SOURCE)
            raw = providers.fetch(url(code), {"X-Auth-Token": conf["keys"][SOURCE]}, max_bytes=MAX_BYTES)
            held[cid] = decode(raw, cid, stamp)
        except SAFE_ERRORS as exc:
            reason, status = _sports_failure(exc), getattr(exc, "status", None)
            notes.append("%s: %s" % (label, reason))
            if status == 429:
                engine._defer_sport(SOURCE, exc)
                break
            if status == 401:
                break
            if status in (403, 404):
                store._put("fixtures_skip:" + cid, (now + timedelta(days=SKIP_DAYS)).isoformat(timespec="seconds"))
    if not calls and not notes:
        return None
    store.save_snapshot(STORE_KEY, {"competitions": held, "tried": tried})
    summary = "%d calls; %d of %d competitions held, %d matches" % (
        calls, len(held), len(COMPETITIONS), sum(len(doc["matches"]) for doc in held.values()))
    store.job("fixtures", "partial" if notes else "ok", summary + ("; " + "; ".join(notes[:3]) if notes else ""))
    engine._log_job("fixtures")
    return summary


def documents(store, conf, now=None, *, public, approved=(), scores=()):
    """Documents to publish, in COMPETITIONS order: enabled, observed within MAX_AGE_DAYS and allowed for this feed."""
    if not enabled(conf) or (public and SOURCE not in approved):
        return []
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    held, _ = _stored(store)
    out = []
    for cid in COMPETITIONS:
        doc = held.get(cid)
        if (not isinstance(doc, dict) or doc.get("schema") != SCHEMA or doc.get("source") != SOURCE
                or _age(doc.get("observed_at"), now) > timedelta(days=MAX_AGE_DAYS)):
            continue
        if SOURCE not in scores:         # same kill switch as every other score; a result letter is a score too
            doc = dict(doc, matches=[{k: v for k, v in m.items() if k not in ("score", "result")}
                                     for m in doc["matches"]])
        out.append(dict(doc, clubs=clubs(doc)))
    return out
