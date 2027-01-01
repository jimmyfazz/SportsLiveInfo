"""Finds what a collection left out and fetches just that part again, without the owner.

A collection can succeed while something in it is missing: one competition not read, matches without a ground, one guide
that failed. Before 0.3.48 the gap stayed until the next collection, up to eleven hours later. After each collection this
module compares what SportsLiveInfo holds with what it should hold (``findings``), repairs only those parts, rebuilds the
combined data and publishes. A gap gets three attempts a day, spaced out, inside every source's own daily limits.

Home Assistant is told only when main football data (``IMPORTANT``) is still missing after those attempts; the message
goes away by itself once it is back. Everything else is listed on the Scheduler page. Kill switch: config ``self_repair``.
"""
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import linking, providers, rounds, season_fixtures, season_rounds

LOGGER = logging.getLogger("sportsliveinfo")
STORE_KEY = "selfcheck"
EVERY = timedelta(minutes=10)
FIRST_TRY = timedelta(minutes=10)        # after a gap is first seen: per-minute limits have cleared by then
NEXT_TRY = (timedelta(minutes=30), timedelta(minutes=90))
MAX_TRIES = 3                            # per gap and London day
MAX_REPAIRS = 6                          # per pass
SLOT_GUARD = 15                          # minutes before a scheduled collection in which nothing is started
AHEAD = timedelta(days=6)
RESULT_LATE = timedelta(hours=8)         # a match without a result this long after kick-off
LOST = timedelta(days=3)                 # a source or guide without success for longer is not a passing fault
IMPORTANT = {"football.premier_league": "Premier League", "football.champions_league": "Champions League",
             "football.championship": "Championship"}
ROUND_OF = {"football.premier_league": "4328", "football.champions_league": "4480", "football.championship": "4329"}
LONDON = ZoneInfo("Europe/London")


def enabled(conf):
    return bool(conf.get("self_repair", True) is True and conf.get("setup_complete"))


def _when(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _last_collection(store):
    row = next((r for r in store.recent_jobs(5, provider="collector") if r["state"] != "started"), None)
    return _when(row["time"]) if row else None


def findings(store, conf, now):
    """``[{code, label, important, repair: (kind, target)}]``: what is missing now and what would fetch it."""
    collected = _last_collection(store)
    if collected is None:
        return []
    out, sports, guides = [], conf.get("sports") or {}, conf.get("epg") or {}

    def add(code, label, repair, important=False):
        out.append({"code": code, "label": label, "repair": repair, "important": important})

    unread = set()
    if sports.get("thesportsdb"):
        state = store._get(rounds.STATE_KEY) or {}
        for league in rounds.selected(conf.get("options") or {}):
            entry = state.get(league) or {}
            if (entry.get("failed_at") or rounds.due(entry, collected)) and not season_rounds.fresh(store, league, now):
                unread.add(league)
                add("round:" + league, "%s fixtures not read" % rounds.COMPETITIONS[league][0].split(" · ")[-1], ("rounds", league))

    events = [e for e in ((store.snapshot("sports") or {}).get("data") or {}).get("events") or []
              if e.get("origin") != "guide_listing"]
    held, _ = season_fixtures._stored(store)
    fixtures_on = (season_fixtures.enabled(conf) and sports.get(season_fixtures.SOURCE)
                   and (conf.get("keys") or {}).get(season_fixtures.SOURCE))
    known = {i for e in events for i in e.get("source_events") or [e.get("id")]}
    for cid, name in IMPORTANT.items():
        if fixtures_on:
            coming = [m["id"] for m in (held.get(cid) or {}).get("matches") or []
                      if m.get("status") == "scheduled" and now <= (_when(m.get("start_utc")) or now - AHEAD) <= now + AHEAD]
            missing = sum(1 for i in coming if i not in known)
            if missing:
                add("missing:" + cid, "%d of %d %s matches missing" % (missing, len(coming), name),
                    ("sport", season_fixtures.SOURCE), True)
        league = ROUND_OF[cid]
        if sports.get("thesportsdb") and league not in unread and league in rounds.selected(conf.get("options") or {}):
            near = [e for e in events if e.get("competition_id") == cid
                    and e.get("start_precision") not in linking.UNCONFIRMED_START_PRECISIONS
                    and now <= (_when(e.get("start_utc")) or now - AHEAD) <= now + AHEAD]
            bare = sum(1 for e in near if not e.get("venue"))
            if bare:
                add("venue:" + cid, "%d of %d %s matches without a ground" % (bare, len(near), name), ("rounds", league))

    if fixtures_on:
        for cid, (_, label, days) in season_fixtures.COMPETITIONS.items():
            skipped = (store._get("fixtures_skip:" + cid) or "") > now.isoformat(timespec="seconds")
            if not skipped and season_fixtures._age((held.get(cid) or {}).get("observed_at"), now) > timedelta(days=days + 1):
                add("season:" + cid, "%s season fixtures out of date" % label, ("season", cid), cid in IMPORTANT)

            late = [] if skipped else season_fixtures.unsettled(held.get(cid), now, RESULT_LATE)
            if late:
                add("results:" + cid, "%d %s result%s missing" % (len(late), label, "" if len(late) == 1 else "s"), ("season", cid),
                    cid in IMPORTANT)

    latest = {}
    for row in store.recent_jobs(400):
        # "deferred": a retry that was put off by a source's daily limit. It read nothing, so the failure before it stands.
        if not row["state"].startswith("test_") and row["state"] != "deferred":
            latest.setdefault(row["provider"], row)
    for name, on in sports.items():
        row = latest.get(name)
        if not on or name not in providers.SPORTS or not row or "budget" in row["details"].lower():
            continue
        lost = (row["state"] == "partial" and not name.startswith("api_sports")
                and ((store.snapshot("sports:" + name) or {}).get("data") or {}).get("scopes_failed"))
        saved = store.read_snapshots(products=(), timestamps_only=("sports:" + name,)).get("sports:" + name)
        last = _when(saved["updated_at"]) if saved else None
        if (row["state"] == "failed" or lost) and last and now - last <= LOST:
            add("sport:" + name, "%s not fully read" % providers.SPORTS[name][0], ("sport", name))
    for name, on in guides.items():
        row = latest.get(name)
        if on and name in providers.EPG and row and row["state"] == "failed":
            saved = store.read_snapshots(products=(), timestamps_only=("epg:" + name,)).get("epg:" + name)
            last = _when(saved["updated_at"]) if saved else None
            if last and now - last <= LOST:
                add("guide:" + name, "TV guide %s not read" % name, ("guide", name))
    return out


def _ready(gap, now):
    if gap["tries"] >= MAX_TRIES:
        return False
    if not gap["tries"]:
        return now - _when(gap["since"]) >= FIRST_TRY
    return now - _when(gap["last_try"]) >= NEXT_TRY[min(gap["tries"], len(NEXT_TRY)) - 1]


def _update(state, found, now):
    """Gaps after a check: new ones added, closed ones moved to ``repaired`` when a repair had been tried."""
    stamp, day = now.isoformat(timespec="seconds"), now.astimezone(LONDON).date().isoformat()
    old, gaps, repaired = state.get("gaps") or {}, {}, list(state.get("repaired") or [])
    for item in found:
        gap = dict(old.get(item["code"]) or {"since": stamp, "tries": 0, "day": day})
        if gap["day"] != day:
            gap.update(day=day, gave_up=gap.get("gave_up") or gap["tries"] >= MAX_TRIES, tries=0)
        gap.update(label=item["label"], important=item["important"], repair=list(item["repair"]))
        gaps[item["code"]] = gap
    closed = [gap["label"] for code, gap in old.items() if code not in gaps and (gap["tries"] or gap.get("gave_up"))]
    repaired = [{"label": label, "at": stamp} for label in closed] + repaired
    return {"gaps": gaps, "checked": stamp, "repaired": repaired[:10]}, closed


def _repair(engine, conf, targets, now):
    """Fetch the missing parts. Each kind keeps its own budgets, pacing and last-good rules."""
    kinds = {kind for kind, _ in targets}
    for kind, name in sorted(targets):
        if kind == "sport":
            engine._collect_sport(name, conf)
        elif kind == "guide":
            engine._collect_epg(name)
    if "rounds" in kinds:
        with providers.deadline_scope(providers.SOURCE_DEADLINE):
            rounds.repair(engine, conf, now, [name for kind, name in targets if kind == "rounds"])
    if "season" in kinds:
        season_fixtures.collect(engine, conf)


def due(store, now):
    last = _when((store._get(STORE_KEY) or {}).get("checked"))
    return last is None or now - last >= EVERY


def run(engine, now=None):
    """One check and, when a gap is ready, one repair. Returns True when something was repaired (publish then)."""
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    conf = store.config()
    if not enabled(conf):
        return False
    state, closed = _update(store._get(STORE_KEY) or {}, findings(store, conf, now), now)
    ready = [code for code, gap in state["gaps"].items() if _ready(gap, now)]
    ready.sort(key=lambda code: not state["gaps"][code]["important"])
    # Every unread competition is one repair: the collector reads all that are due.
    others = [code for code in ready if state["gaps"][code]["repair"][0] != "rounds"][:MAX_REPAIRS]
    chosen = [code for code in ready if state["gaps"][code]["repair"][0] == "rounds"] + others
    for code in chosen:
        state["gaps"][code].update(tries=state["gaps"][code]["tries"] + 1, last_try=now.isoformat(timespec="seconds"))
    store._put(STORE_KEY, state)             # before the work: a restart must not repeat an attempt for ever
    if not chosen:
        return False
    LOGGER.info("Self-check: fetching again: %s", "; ".join(state["gaps"][code]["label"] for code in chosen)[:300])
    _repair(engine, conf, {tuple(state["gaps"][code]["repair"]) for code in chosen}, now)
    engine._materialize()
    before = {code: state["gaps"][code]["label"] for code in chosen}
    after = datetime.now(timezone.utc) if now > datetime.now(timezone.utc) - timedelta(hours=1) else now
    state, closed = _update(state, findings(store, conf, after), after)
    store._put(STORE_KEY, state)
    left = [state["gaps"][code]["label"] for code in chosen if code in state["gaps"]]
    store.job("selfcheck", "partial" if left else "ok", ("%d repaired%s" % (len(closed), ": " + "; ".join(closed[:4]) if closed else "")
                                                          + ("; still missing: " + "; ".join(left[:4]) if left else ""))[:400])
    engine._log_job("selfcheck")
    return bool(closed) or any(before[code] != state["gaps"][code]["label"] for code in chosen if code in state["gaps"])


def summary(store):
    """One line for the Scheduler page: what is missing now."""
    gaps = ((store._get(STORE_KEY) or {}).get("gaps") or {}).values()
    return "; ".join(sorted(gap["label"] for gap in gaps)[:8]) or "nothing"


def unresolved(store):
    """Labels of main football gaps that all of a day's attempts left open (for the Home Assistant message)."""
    return [gap["label"] for gap in ((store._get(STORE_KEY) or {}).get("gaps") or {}).values()
            if gap.get("important") and (gap["tries"] >= MAX_TRIES or gap.get("gave_up"))]
