"""Independent collector lanes with last-good snapshots, quotas and private defaults."""
import base64
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import zlib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

from . import adult_guide, combat, coverage, dictionary, feed, guide_supplement, health, highlights, identity, linking, live_pace, match_details, picture_list, providers, racing, rounds, season_fixtures, season_rounds, selfcheck, spellings, standings, taxonomy, teams, us_stations
from .storage import utcnow
from .guide import analyze_guide

LOGGER = logging.getLogger(__name__)
# Overall wall-clock limit of one collection (audit 15 Nov, O1). Each request and each source also has its own
# deadline (providers.REQUEST_DEADLINE, providers.SOURCE_DEADLINE); this is the last resort that frees the busy lock.
COLLECTION_DEADLINE = 2700.0
COLLECTION_SCOPES = {"both": "Sports and EPG", "sports": "Sports", "epg": "EPG"}
LONDON = ZoneInfo("Europe/London")
# Minimum seconds between calls to one provider (published per-minute limits).
PACING = {"thesportsdb": 2.1, "football_data": 6.5, "highlightly": 1.0, "openboxing": 1.0,
          **{n: 6.1 for n in providers.SPORTS if n.startswith("api_sports")}}
# TheSportsDB: whole-sport day requests cover today only (the free key returns 3 events per request, so later days
# added little); the week ahead comes from per-competition requests (providers.THESPORTSDB_LEAGUES).
# Waits after a per-minute limit (TheSportsDB), and the longest one worth sitting out inside a collection.
RATE_LIMIT_WAITS = (65, 65)
RATE_LIMIT_LONGEST = 120
# TheSportsDB says 30 calls a minute, but at the owner's address it refused after about 10 and then for two minutes
# (22 Dec 2026). After each refusal the calls are spaced wider, for a day.
RATE_LIMIT_PACES = (6.5, 13.0)
RATE_LIMIT_MEMORY = 86_400
HISTORY_DAYS = 1                 # London days before today kept for the history asset (contract §4.5)
SNAPSHOT_RETENTION_DAYS = 3     # source records older than this are dropped (yesterday and the day before stay)
DAY_HORIZON = {**{n: 7 for n in providers.SPORTS if n.startswith("api_sports")},
               "thesportsdb": 1, "highlightly": 7}
HIGHLIGHTLY_DETAIL_DAILY_LIMIT = 8
HIGHLIGHTLY_HIGHLIGHT_DAILY_LIMIT = 8
OPENBOXING_PROFILE_DAILY_LIMIT = 2
SAFE_ERRORS = (ValueError, RuntimeError, TimeoutError, OSError, EOFError,
               json.JSONDecodeError, TypeError, KeyError, OverflowError, ET.ParseError)
HISTORY_KEY = "private_history_trim"
FEED_RETAIN = 10  # published manifests (and the assets they reference) kept for slow/offline TVs
# Light live-status lane (contract sli/1.6 §2). API-Sports "live=all" boards, only while the collected feed has an
# event between its start and expected end, at most every 30 minutes, within a daily budget per product that also
# counts against the product's own daily quota (and always leaves calls for the scheduled refreshes).
LIVE_INTERVAL = timedelta(minutes=30)
# Owner priority (22 Dec 2026): while a Premier League or Champions League match is in play the football board is read this
# often on average. One call returns every live match. The calls these matches still need today (boards, line-ups, full
# time) are kept back from everything else, and the real pace, 5 to 30 minutes, follows from what is left (live_pace.py).
LIVE_PRIORITY_INTERVAL = timedelta(minutes=10)
LIVE_PRIORITY_MAX_HELD = 55
LIVE_PASS_FLOOR = timedelta(minutes=live_pace.BOARD_FLOOR)      # never two passes closer than this
SUPPLIER_MARGIN = 3             # requests left at the supplier that are never used
LIVE_RESERVE = 20               # product calls kept back for the scheduled refreshes


def live_daily_budget(daily_limit):
    """Live calls per product per UTC day, from the plan: the product's configured daily limit minus the reserve for
    the scheduled refreshes and the settle pass (80 - 20 = 60; the API-Sports free plan allows 100 a day)."""
    return max(0, int(daily_limit) - LIVE_RESERVE)


# Explicit default (every API-Sports product here is configured at 80 calls a day). It was 40 until 21 Nov 2026:
# 40 calls at a 15 minute cadence is 10 hours, so it ran out at about 11:13 UTC, before the Saturday afternoon
# kick-offs (CA-09). Live (60) + scheduled refreshes and settle (about 20) stay inside the configured 80 a day.
LIVE_DAILY_BUDGET = live_daily_budget(80)
# Time-of-day reserve: at least this share of the daily live budget is held back until 17:00 UTC, so the morning and
# afternoon cannot spend the evening's polling (the 17:00-23:00 window is when most live sport is on).
LIVE_EVENING_START, LIVE_EVENING_END = 17, 23      # UTC hours, [start, end)
LIVE_EVENING_SHARE = 0.30
# Adaptive back-off: when the usable live budget is below this share of its nominal size, the interval stretches to
# LIVE_BACKOFF_INTERVAL and only core events that are live (or kicked off in the last interval) justify a call.
LIVE_BACKOFF_SHARE = 0.25
LIVE_BACKOFF_INTERVAL = timedelta(minutes=60)
LIVE_BACKOFF_SLACK = timedelta(minutes=1)          # the scheduler tick is not exact
# Re-confirm (re-stamp) an unchanged "live" this often so readers keep trusting it. LIVE_INTERVAL = 30 min gives
# a re-stamp chain of 30 + CDN 5 + TV poll 15 = 50 minutes, inside LIVE_MAX_AGE (70), so LIVE never flickers.
# No extra provider calls (the lane already reads the board every LIVE_INTERVAL); it costs about 2 live commits an
# hour while events are in play, counted against the separate live commit budget (feed.GROWTH_LIVE_COMMITS_PER_DAY_BUDGET).
LIVE_REFRESH = timedelta(minutes=15)  # minimum gap between re-stamps; effective cadence is LIVE_INTERVAL
LIVE_RETAIN = timedelta(hours=36)
LIVE_SLOT_GUARD = 3             # minutes either side of a scheduled refresh when the lane stays quiet
LIVE_UNSUPPORTED_DAYS = 3       # a product that refuses live=all is not asked again for this long
# Football uses fixtures?live=all; the v1 "games" products games?live=all. The MMA API has no live board.
# Pre-publish regression gate: automatic publication is refused when the new feed has more than this share fewer
# events, or fewer guide-corroborated bindings, than the one last published (manual publish overrides). Baselines
# below the minimum are ignored so a tiny feed cannot trip it.
#
# Events are compared as PUBLISHED records per London day (the events:<date> and events_extra:<date> assets), over the
# days both feeds cover. Owner report 23 Nov 2026: the gate used coverage.events, which counts the whole collected
# snapshot including past weekend days that are not published, so every Monday (Saturday leaving the snapshot) it fell
# by about 40% and blocked publishing for hours although the published days were unchanged.
#
# Bindings are compared only for events that have not started yet, in both feeds. Guides drop a programme once it has
# aired, so the links of played events disappear by themselves. The gate used to count them, yesterday's included: on
# 21 Dec 2026 it read 41 -> 19 with no upcoming link lost and refused every publish from the evening until London
# midnight, and the feed history shows the same pattern on 9, 10, 14 and 20 Dec (up to 21 hours without a publish).
PUBLISH_REGRESSION_THRESHOLD = 0.20
PUBLISH_REGRESSION_MIN_BASELINE = 5


# Transient GitHub failures (network, timeouts, HTTP 5xx) are retried inside one publication after these delays
# (seconds), and a publication that still failed for such a reason is retried by the scheduler every
# PUBLISH_RETRY_INTERVAL, at most PUBLISH_RETRY_MAX times in a row. Owner report 25 Nov 2026: one network drop at 04:11
# failed both feeds and nothing tried again until the next status change or scheduled refresh.
GITHUB_RETRY_DELAYS = (5, 20)
# Request timeout grows with the upload: 30 s plus one second per GITHUB_TIMEOUT_BYTES_PER_SECOND of body, at most
# GITHUB_TIMEOUT_MAX. The channel dictionary is about 7 MB (9.3 MB as base64) and is new after each morning refresh;
# with a fixed 30 s timeout a slow uplink failed its upload every time ("URLError while uploading feed files").
GITHUB_TIMEOUT_BASE = 30
GITHUB_TIMEOUT_BYTES_PER_SECOND = 100_000
GITHUB_TIMEOUT_MAX = 300


def github_timeout(body_bytes):
    """Seconds allowed for one GitHub request carrying ``body_bytes`` of body."""
    return min(GITHUB_TIMEOUT_MAX, GITHUB_TIMEOUT_BASE + int(body_bytes or 0) // GITHUB_TIMEOUT_BYTES_PER_SECOND)
GITHUB_RETRY_STATUS = (500, 502, 503, 504)
PUBLISH_RETRY_INTERVAL = timedelta(minutes=10)
PUBLISH_RETRY_MAX = 6
PUBLISH_RETRYABLE = ("Could not reach GitHub", "Feed branch changed during publication", "GitHub HTTP 50")


def publish_retryable(status):
    """True when the last publication failed for a transient reason worth retrying automatically (never a gate refusal)."""
    return (isinstance(status, dict) and status.get("state") == "failed"
            and any(marker in str(status.get("message", "")) for marker in PUBLISH_RETRYABLE))


class PublishRegression(RuntimeError):
    """Automatic publication refused: the new feed lost too much against the published one."""


def published_records_by_day(manifest):
    """{London date: published event records} from the manifest's events:<date> / events_extra:<date> assets."""
    days = {}
    for asset in manifest.get("assets") or []:
        kind = str(asset.get("kind") or "")
        if kind.startswith(("events:", "events_extra:")) and asset.get("date") and isinstance(asset.get("records"), int):
            days[asset["date"]] = days.get(asset["date"], 0) + asset["records"]
    return days


def binding_starts(files):
    """Sorted start of the event behind every guide-corroborated link in the built day assets ({path: bytes})."""
    starts = []
    for path, data in files.items():
        if path.startswith((feed.ROOT + "/assets/events/", feed.ROOT + "/assets/events_extra/")):
            for event in json.loads(data).get("events") or []:
                starts += [str(event.get("start_utc") or "") for link in event.get("broadcast_links") or []
                           if link.get("status") == "guide_corroborated"]
    return sorted(starts)


def upcoming(starts, now):
    """How many of ``starts`` are later than ``now`` (a manifest's generated_at)."""
    def moment(value):
        try:
            return linking._dt(value)
        except (TypeError, ValueError):
            return None
    limit = moment(now)
    return sum(1 for m in map(moment, starts) if m and limit and m > limit)


def publish_stats(manifest, files):
    """What the gate remembers about a published feed."""
    cover = manifest.get("coverage") or {}
    return {"binding_starts": binding_starts(files),
            "events": cover.get("events", 0), "corroborated_bindings": cover.get("guide_corroborated_broadcasts", 0),
            "records_by_day": published_records_by_day(manifest),
            "window_from": (manifest.get("window") or {}).get("from")}


def publish_comparison(previous, manifest, files):
    """Like-for-like before/after figures for the gate, or {} when there is no comparable baseline."""
    if not isinstance(previous, dict):
        return {}
    now = publish_stats(manifest, files)
    out = {}
    before_days = previous.get("records_by_day")
    if isinstance(before_days, dict):
        # Only days that are today or later in BOTH feeds. Owner report 25 Nov 2026: at London midnight "today" (core
        # and extra tiers) becomes the history day (core only), so counting it in both feeds read the dropped extra
        # tier as a loss and refused every live publish from 00:11 to 03:41.
        floor = max(str(previous.get("window_from") or ""), str(now["window_from"] or ""))
        common = sorted(d for d in set(before_days) & set(now["records_by_day"]) if d >= floor)
        if common:
            out["events"] = (sum(int(before_days[d]) for d in common), sum(now["records_by_day"][d] for d in common),
                             "events", " on the days both feeds publish (%s to %s)" % (common[0], common[-1]))
    # Stats stored before 23 Nov 2026 have no per-day figures: no events baseline (the old total is not comparable).
    # Stats stored before 0.3.44 have no start times either: no bindings baseline for that one publish.
    if isinstance(previous.get("binding_starts"), list):
        at = manifest.get("generated_at")
        out["corroborated_bindings"] = (upcoming(previous["binding_starts"], at), upcoming(now["binding_starts"], at),
                                        "guide-corroborated bindings", " for events still to come")
    return out


def publish_regression(previous, manifest, files):
    """Reason string when ``manifest`` regresses against ``previous`` (stored stats), else None."""
    for before, after, label, scope in publish_comparison(previous, manifest, files).values():
        if (isinstance(before, int) and before >= PUBLISH_REGRESSION_MIN_BASELINE
                and after < before * (1 - PUBLISH_REGRESSION_THRESHOLD)):
            return "%s fell from %d to %d (more than %d%%)%s" % (label, before, after,
                                                                  round(PUBLISH_REGRESSION_THRESHOLD * 100), scope)
    return None


LIVE_PRODUCTS = tuple(name for name in providers.SPORTS if name.startswith("api_sports") and name != "api_sports_mma")
# Settle pass: an event that has left the live board is never "finished" by that alone. Once it is past its expected
# end plus the live grace (and at most SETTLE_WINDOW after), one date=<London start day> call per product per hour reads
# the provider's explicit final status (FT/AET/PEN, PST, CANC ...) while unsettled events exist. Its own daily counter
# "settle:<product>" is also counted in the product's quota and obeys the same reserve as the live lane.
SETTLE_DAILY_BUDGET = 4         # settle calls per product per UTC day
SETTLE_INTERVAL = timedelta(hours=1)
SETTLE_WINDOW = timedelta(hours=12)    # how long after the live grace an unsettled event is still looked up
SETTLE_FINAL = ("finished", "postponed", "cancelled")


class _NoGitHubRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a GitHub publishing token through an HTTP redirect."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected GitHub API redirect; refusing to forward publishing credentials")


def _github_open(request, timeout=30):
    """Authenticated GitHub API request without following any redirects."""
    response = urllib.request.build_opener(_NoGitHubRedirect()).open(request, timeout=timeout)
    health.note_github_response(response)   # remembers the token expiry header; never raises
    return response


def _github_failure(step, exc):
    """Actionable, credential-free description of a GitHub API rejection."""
    detail = ""
    try:
        payload = json.loads(exc.read(4000) or b"{}")
        detail = re.sub(r"[^\w .,:;'()/-]", "", str(payload.get("message", "")))[:120].strip()
    except Exception:
        pass
    hint = {
        401: "the token was rejected; check or regenerate it",
        403: "the token cannot write here; edit it to grant Contents: Read and write on the feed repository",
        404: "the token cannot see or write the feed repository; check its repository selection and Contents: Read and write",
        422: "GitHub refused the change",
    }.get(exc.code, "unexpected GitHub response")
    return "GitHub HTTP %d while %s: %s%s" % (exc.code, step, hint, (" (GitHub: %s)" % detail) if detail else "")


class QuotaExhausted(RuntimeError):
    pass


def _sports_failure(exc):
    if isinstance(exc, providers.ProviderRejected):
        return str(exc)
    if isinstance(exc, providers.UpstreamHTTPError):
        return {401: "HTTP 401: check the saved key", 403: "HTTP 403: check key access or plan",
                429: "HTTP 429: provider rate limit"}.get(exc.status, f"Upstream HTTP {exc.status}")
    match = re.fullmatch(r"HTTP ([1-5][0-9]{2}) from upstream", str(exc))
    if match:
        return f"Upstream HTTP {match[1]}"
    if isinstance(exc, providers.DeadlineExceeded):
        return "Upstream too slow (overall request deadline exceeded)"
    if str(exc) == "Upstream network request failed" or isinstance(exc, TimeoutError):
        return "Upstream connection failed or timed out"
    return "Invalid or unsupported provider response"


def _within(plan, today, last_ok, room):
    """The requests of ``plan`` that fit in ``room``: today's first (football before the rest), then the days longest
    unread, which get at most half of what remains."""
    first = sorted((i for i in plan if i["scope"].startswith(today)), key=lambda i: "|football" not in i["scope"])
    first = first[:max(0, room)]
    later = sorted((i for i in plan if not i["scope"].startswith(today)), key=lambda i: last_ok.get(i["scope"], ""))
    return first + (later if len(plan) <= room // 2 else later[:max(0, room - len(first)) // 2])


def _retry_time(exc, now):
    value = getattr(exc, "retry_after", None)
    if value:
        try:
            return now + timedelta(seconds=max(10, int(value)))
        except (ValueError, OverflowError):
            try:
                return max(now + timedelta(seconds=10), parsedate_to_datetime(value).astimezone(timezone.utc))
            except (ValueError, TypeError, OverflowError):
                pass
    return now + timedelta(minutes=30)


def _guide_failure(exc):
    """Translate known failures without storing raw exception text."""
    detail = str(exc)
    http = re.fullmatch(r"HTTP ([1-5][0-9]{2}) from upstream", detail)
    if http:
        return "Upstream returned HTTP " + http[1]
    if detail == "Configured daily call budget exhausted":
        return "Local daily request budget exhausted"
    if isinstance(exc, providers.DeadlineExceeded):
        return "Upstream too slow (overall request deadline exceeded)"
    if detail == "Upstream network request failed" or isinstance(exc, TimeoutError):
        return "Upstream connection failed or timed out"
    if detail in ("Provider response exceeded configured size limit", "XMLTV decompressed past safety limit",
                  "XMLTV channel count exceeded safety limit", "XMLTV programme count exceeded safety limit"):
        return "Guide exceeded an import size or record limit"
    specific = {
        "Cross-origin provider redirect blocked": "Cross-origin provider redirect blocked",
        "Source URL is not on the approved HTTPS provider list":
            "Source URL is not on the approved HTTPS provider list",
        "XMLTV declarations and entities are not allowed":
            "Guide contains a DTD declaration or entity that the importer blocks for safety",
        "Not an XMLTV programme guide": "Download is not an XMLTV guide (wrong root element)",
        "Empty XMLTV input": "Guide download was empty",
    }
    if detail in specific:
        return specific[detail]
    if isinstance(exc, ET.ParseError):
        return "Guide is not well-formed XML (parse error)"
    if isinstance(exc, EOFError):
        return "Guide download was truncated (incomplete gzip)"
    if isinstance(exc, ValueError):
        return "Guide was empty, invalid or blocked by source safety checks"
    return "Guide request or import failed"


_GH_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_GH_REPO = re.compile(r"[A-Za-z0-9._-]{1,100}")
_GH_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,100}")


def parse_github_repository(owner, repository):
    """Accept a repository as a name, "owner/name" or a GitHub link; returns (owner, name).

    Owners naturally paste "https://github.com/owner/name" into the repository field.
    """
    owner, value = str(owner or "").strip(), str(repository or "").strip()
    match = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)", value, re.I)
    if match:
        owner, value = match.group(1), match.group(2)
    elif value.count("/") == 1:
        owner, value = value.split("/")
    value = value.rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    return owner.strip(), value.strip()


def validate_github_target(owner, repository, branch):
    """One validator for save, test and publish (GitHub owner/repo/ref naming rules)."""
    ok = (isinstance(owner, str) and _GH_OWNER.fullmatch(owner) and not owner.endswith("-")
          and isinstance(repository, str) and _GH_REPO.fullmatch(repository) and repository not in (".", "..")
          and isinstance(branch, str) and _GH_BRANCH.fullmatch(branch) and ".." not in branch
          and not branch.startswith(("-", "/", ".")) and not branch.endswith(("/", ".", ".lock")) and "//" not in branch)
    if not ok:
        owner_ok = isinstance(owner, str) and bool(_GH_OWNER.fullmatch(owner)) and not owner.endswith("-")
        repo_ok = isinstance(repository, str) and bool(_GH_REPO.fullmatch(repository)) and repository not in (".", "..")
        field = "owner" if not owner_ok else "repository name" if not repo_ok else "branch"
        raise ValueError("Invalid GitHub %s: use e.g. owner jimmyfazz, repository LiveSports-EPG-private, "
                         "branch main (a github.com link in the repository field also works)" % field)
    return owner, repository, branch



def live_allowance(now, daily_limit, live_used, total_used, last_call=None, active_core=True):
    """Decide whether the live lane may call one product's board now. Pure; returns ``(ok, reason, detail)``.

    ``live_used`` = live calls today, ``total_used`` = every call the product made today (scheduled, settle, live),
    ``last_call`` = time of the last live call (datetime or None), ``active_core`` = a core event is known live or just
    kicked off. ``detail`` carries the numbers the Scheduler page and the health report show."""
    budget = live_daily_budget(daily_limit)
    # LIVE_RESERVE is what the scheduled refreshes and the settle pass (about 16 + 4 calls) may still need: it is held
    # back only while they have not used it, so their own calls never eat into the live budget twice.
    still_needed = max(0, LIVE_RESERVE - (total_used - live_used))
    room = min(budget - live_used, daily_limit - total_used - still_needed)
    hour = now.hour
    reserve = math.ceil(budget * LIVE_EVENING_SHARE) if hour < LIVE_EVENING_START else 0   # held until 17:00 UTC
    usable = room - reserve
    pool = max(1, budget - reserve)
    detail = {"budget": budget, "room": max(0, room), "evening_reserve": reserve, "usable": max(0, usable),
              "backoff": False}
    if room <= 0:
        return False, "exhausted", detail
    if usable <= 0:
        return False, "evening_reserve", detail
    if usable < LIVE_BACKOFF_SHARE * pool:
        detail["backoff"] = True
        if last_call is not None and now - last_call < LIVE_BACKOFF_INTERVAL - LIVE_BACKOFF_SLACK:
            return False, "backoff_spacing", detail
        if not active_core:
            return False, "backoff_idle", detail
    return True, "ok", detail

class Engine:
    def __init__(self, store):
        self.store = store
        self._busy = threading.Lock()
        self._scheduler_stop = threading.Event()
        self._last_call = {}
        self._slower = {}               # source -> (seconds between calls, until) after a per-minute refusal
        self._sleep = time.sleep
        self._pace_lock = threading.Lock()
        self._publish_lock = threading.Lock()
        self._tls = threading.local()
        self._publish_start = threading.Lock()
        self._picture_lock = threading.Lock()
        self._publish_thread = None
        self._publish_outcome = None
        self._test_threads = {}
        # A publication cannot survive an app restart; never leave "running" shown forever.
        status = store._get("publish_status")
        if isinstance(status, dict) and status.get("state") == "running":
            store._put("publish_status", dict(status, state="failed", message="Interrupted by an app restart; publish again"))

    def collect(self):
        if not self._busy.acquire(blocking=False):
            return False
        try:
            return self._collect_locked()
        finally:
            self._busy.release()

    def _collect_locked(self, scope="both", *, scheduled=False):
        try:
            return self._collect_run(scope, scheduled=scheduled)
        except Exception as exc:  # never leave the last collector job reading "started"
            LOGGER.exception("Collection failed")
            self.store.job("collector", "failed", "Unexpected %s; last-good retained" % type(exc).__name__)
            return False

    def _collect_run(self, scope, *, scheduled=False):
        conf = self.store.config()
        if not conf["setup_complete"]:
            self.store.job("collector", "skipped", "Setup not completed")
            return False
        label = COLLECTION_SCOPES[scope]
        self.store.job("collector", "started", label)
        sports = [n for n, on in conf["sports"].items() if on and n in providers.SPORTS]
        guides = [n for n, on in conf["epg"].items() if on and n in providers.EPG]
        if scope == "sports":
            guides = []
        elif scope == "epg":
            sports = []
        # Each sports provider is its own lane; EPG guides share one sequential
        # lane so several large XMLTV parses never run at once on the mini PC.
        successes = 0
        deferrals = 0
        pool = ThreadPoolExecutor(max_workers=max(1, min(6, len(sports) + 1)), thread_name_prefix="sli-lane")
        stuck = 0
        guides_refreshed = 0
        try:
            futures = [pool.submit(self._collect_sport, name, conf) for name in sports]
            epg_future = None
            if guides:
                collect_epg = partial(self._collect_epg, scheduled=True) if scheduled else self._collect_epg
                epg_future = pool.submit(lambda: [collect_epg(name) for name in guides])
                futures.append(epg_future)
            overall = providers.Deadline(COLLECTION_DEADLINE)
            for future in futures:
                try:
                    result = future.result(timeout=max(0.05, overall.remaining()))
                    if future is epg_future:
                        guides_refreshed = sum(item is True for item in result)
                        failed_epg = [guides[i] for i, r in enumerate(result) if r is False]
                        if failed_epg:
                            families = sorted({providers.EPG_FAMILY.get(n, "unknown") for n in failed_epg})
                            LOGGER.warning("%d EPG source(s) failed (families: %s): %s",
                                           len(failed_epg), ", ".join(families),
                                           ", ".join(failed_epg[:6]) + ("..." if len(failed_epg) > 6 else ""))
                    results = result if isinstance(result, list) else [result]
                    successes += sum(bool(item) for item in results)
                    deferrals += sum(item is None for item in results)
                except Exception as exc:  # A crashed lane must not mask missing data.
                    if not future.done():     # the wait timed out: the lane is still running
                        stuck += 1
                        continue
                    LOGGER.error("Collector lane failed (%s)", type(exc).__name__)
                    self.store.job("collector", "lane_error", type(exc).__name__)
        finally:
            # A lane past the overall deadline is abandoned (its own request deadlines end it shortly): the busy
            # lock must be freed so the next scheduled run, the live lane and publication can proceed.
            pool.shutdown(wait=not stuck, cancel_futures=True)
        if stuck:
            LOGGER.error("Collection abandoned %d lane(s) still running after %d s", stuck, int(COLLECTION_DEADLINE))
        if scope in ("both", "sports"):
            self._collect_standings(conf)
            self._collect_fixtures(conf)
        if scope in ("both", "epg") and conf.get("dictionary", {}).get("iptvorg"):
            self._refresh_dictionary()
        if guides_refreshed:
            # Only when at least one guide changed; an all-failed run keeps the previous identity graph.
            self._refresh_identity([n for n, on in conf["epg"].items() if on and n in providers.EPG])
        attempted = len(sports) + len(guides)
        if attempted and deferrals == attempted:
            self.store.job("collector", "deferred", f"{label}: all {attempted} sources deferred; last-good retained")
            return False
        if not successes:
            state = "stuck" if stuck else "failed" if attempted else "no_sources"
            self.store.job("collector", state, "%s: %d of %d enabled sources refreshed; last-good retained%s" %
                           (label, successes, attempted, "; %d lane(s) abandoned at the overall deadline" % stuck if stuck else ""))
            return False
        try:
            self._materialize()
        except Exception as exc:
            LOGGER.error("Combined snapshot update failed (%s)", type(exc).__name__)
            self.store.job("collector", "failed", "Combined snapshot update failed; previous dashboard retained")
            return False
        if scope in ("both", "epg"):
            self._refresh_guide_supplement()
        state = "finished" if successes == attempted else "degraded"
        if stuck:
            state = "stuck"
            self.store.job("collector", state, "%s: %d lane(s) still running after %d min were abandoned; %d of %d "
                           "sources refreshed; last-good retained" % (label, stuck, int(COLLECTION_DEADLINE // 60),
                                                                    successes, attempted))
        else:
            self.store.job("collector", state, "%s: %d of %d sources refreshed; older last-good retained as needed" %
                           (label, successes, attempted))
        if scope == "both":
            with self._picture_lock:
                picture_list.refresh(self.store, conf)     # never raises; at most one short request
        github = conf["github"]
        if (scope == "both" and github.get("enabled") and github.get("auto_publish")
                and conf.get("publication_approvals")):
            self._publish_job("automatic")
        return bool(successes)

    def _refresh_guide_supplement(self):
        """The private feed's guide files (contract 4.11). Never fails a collection."""
        conf = self.store.config()
        if not guide_supplement.enabled(conf):
            return
        document = ((self.store.snapshot("channel-dictionary") or {}).get("data") or {}).get("document")
        guide_map = (self.store.snapshot("guide-map") or {}).get("data") or {}
        now = datetime.now(timezone.utc)
        us_stations.refresh(self.store, conf, now, document)
        guide_supplement.refresh(self.store, conf, [n for n, on in conf["epg"].items() if on and n in providers.EPG],
                                 now, document=document, aliases=guide_map.get("service_aliases"),
                                 rows=feed.service_spellings(self.store, conf), adult=adult_guide.reader(self.store, conf, now, document),
                                 stations=us_stations.entries(self.store, conf, now))

    def _collect_standings(self, conf):
        """League tables (optional ``standings`` asset): own budgets and reserves, never fails a collection."""
        try:
            standings.collect(self, conf)
        except Exception as exc:
            LOGGER.error("Standings collection failed (%s)", type(exc).__name__)
            self.store.job("standings", "failed", "Unexpected %s; last-good tables retained" % type(exc).__name__)

    def start_picture_list(self):
        """Read the owner's picture list now, after the settings were saved. False when one is being read already."""
        if not self._picture_lock.acquire(blocking=False):
            return False

        def worker():
            try:
                picture_list.refresh(self.store, self.store.config())
            finally:
                self._picture_lock.release()
        try:
            threading.Thread(target=worker, name="sportsliveinfo-pictures", daemon=True).start()
        except RuntimeError:
            self._picture_lock.release()
            return False
        return True

    def _collect_fixtures(self, conf):
        """Season fixtures (optional ``fixtures`` asset): own budget and reserve, never fails a collection."""
        try:
            season_fixtures.collect(self, conf)
        except Exception as exc:
            LOGGER.error("Season fixtures collection failed (%s)", type(exc).__name__)
            self.store.job("fixtures", "failed", "Unexpected %s; last-good fixtures retained" % type(exc).__name__)

    # ---- request planning -------------------------------------------------
    @staticmethod
    def _full_discovery_recent(previous, today):
        """Whether a full multi-day discovery already ran this London day (and within 20 h). Timed from the last FULL
        discovery, not from the last snapshot write, which every today-only run also updates."""
        try:
            last = datetime.fromisoformat(previous["data"]["full_discovery_at"])
            return (datetime.now(timezone.utc) - last < timedelta(hours=20)
                    and last.astimezone(LONDON).date() == today)
        except (ValueError, TypeError, KeyError):
            return False

    def _days(self, name, previous, today):
        # Full multi-day discovery once per London day (and at most every 20 h); other runs refresh today only.
        recent = self._full_discovery_recent(previous, today)
        days = [today] if recent else [today + timedelta(days=i) for i in range(DAY_HORIZON.get(name, 1))]
        if not recent and name.startswith("api_sports") and DAY_HORIZON.get(name, 1) > 1:
            # Yesterday's last known status for the feed's history asset (contract §4.5): one more request per
            # product, in the first full discovery of each London day only; the learned plan window drops it when
            # the plan does not cover it, and the product's quota reserve applies as for every other day.
            days.insert(0, today - timedelta(days=HISTORY_DAYS))
        window = self._plan_window(name)
        if window:
            first, last = window
            days = [day for day in days if first <= (day - today).days <= last] or [today]
        return days

    PLAN_WINDOW_RELEARN = timedelta(days=3)

    def _plan_window(self, name):
        """Day offsets (from today) the source's plan allows, as learned from its own refusal, or None.

        Forgotten after PLAN_WINDOW_RELEARN so an upgraded plan is noticed by the next full discovery."""
        stored = self.store._get("plan_window:" + name)
        try:
            learned = datetime.fromisoformat(stored["learned_at"])
            if datetime.now(timezone.utc) - learned > self.PLAN_WINDOW_RELEARN:
                return None
            return int(stored["first"]), int(stored["last"])
        except (TypeError, KeyError, ValueError):
            return None

    def _learn_plan_window(self, name, exc, today):
        first, last = (exc.first - today).days, (exc.last - today).days
        self.store._put("plan_window:" + name, {"first": first, "last": last,
                                                 "learned_at": datetime.now(timezone.utc).isoformat()})
        return first, last

    def _plan(self, name, conf, today, previous=None):
        """Return request dicts: url, headers, max_bytes, decode, scope."""
        _, base, key_name, _ = providers.SPORTS[name]
        key = conf["keys"].get(key_name, "") if key_name else ""
        options = conf.get("options", {})
        plan = []
        if name == "jolpica":
            plan.append(dict(url=base, scope=f"season:{today.year}", decode=providers.f1_events, max_bytes=3_000_000))
            if today.month >= 10:
                root = base.rsplit("/", 1)[0]
                plan.append(dict(url="%s/%d.json" % (root, today.year + 1), scope=f"season:{today.year + 1}",
                                 decode=providers.f1_events, max_bytes=3_000_000))
        elif name == "openf1":
            plan.append(dict(url=base + "?" + urllib.parse.urlencode({"year": today.year}), scope="year:%d" % today.year,
                             decode=providers.openf1_events, max_bytes=3_000_000))
        elif name == "openligadb":
            season = today.year if today.month >= 7 else today.year - 1
            leagues = [l for l in options.get("openligadb_leagues", providers.OPENLIGADB_DEFAULT_LEAGUES) if l in providers.OPENLIGADB_LEAGUES]
            for league in leagues:
                plan.append(dict(url="%s/%s/%d" % (base, league, season), scope="league:" + league,
                                 decode=partial(providers.openligadb_events, league=league), max_bytes=7_000_000))
        elif name == "football_data":
            query = urllib.parse.urlencode({"dateFrom": (today - timedelta(days=HISTORY_DAYS)).isoformat(),
                                            "dateTo": (today + timedelta(days=7)).isoformat()})
            plan.append(dict(url=base + "?" + query, headers={"X-Auth-Token": key}, scope="range",
                             decode=providers.football_data_events, max_bytes=5_000_000))
        elif name.startswith("api_sports"):
            sport = providers.API_SPORTS_SPORT[name]
            if name == "api_sports":
                decode = providers.api_sports_events
            elif name == "api_sports_mma":
                decode = partial(providers.api_sports_mma_events, source_id=name)
            else:
                decode = partial(providers.api_sports_games_events, source_id=name, sport=sport)
            for day in self._days(name, previous, today):
                query = urllib.parse.urlencode({"date": day.isoformat(), "timezone": "Europe/London"})
                plan.append(dict(url=base + "?" + query, headers={"x-apisports-key": key}, scope=day.isoformat(),
                                 decode=decode, max_bytes=7_000_000))
        elif name == "highlightly":
            selected = [s for s in options.get("highlightly_sports", providers.HIGHLIGHTLY_DEFAULT_SPORTS)
                        if s in providers.HIGHLIGHTLY_IMPLEMENTED_SPORTS][:4]
            leagues = [l for l in options.get("highlightly_leagues", providers.HIGHLIGHTLY_DEFAULT_LEAGUES)
                       if isinstance(l, str) and l.strip()][:4]
            for day in self._days(name, previous, today):
                for sport_prefix in selected:
                    # Whole seasons and rounds of these come from other sources; today's lists give the match numbers.
                    sport_leagues = [league for league in leagues if day == today
                                     or league not in providers.HIGHLIGHTLY_DEFAULT_LEAGUES] \
                        if sport_prefix == "football" else [None]
                    for league in sport_leagues:
                        params = {"date": day.isoformat(), "timezone": "Europe/London", "limit": 100, "offset": 0}
                        if league:
                            params["leagueName"] = league
                        url = f"{base}/{sport_prefix}/matches?{urllib.parse.urlencode(params)}"
                        scope = "%s|%s%s" % (day.isoformat(), sport_prefix,
                                              ":" + league if league else "")
                        plan.append(dict(url=url, headers={"x-rapidapi-key": key,
                                                          "x-rapidapi-host": providers.HIGHLIGHTLY_RAPIDAPI_HOST}, scope=scope,
                                         decode=partial(providers.highlightly_events, sport_prefix=sport_prefix),
                                         max_bytes=5_000_000))
        elif name == "thesportsdb":
            chosen = [s for s in options.get("thesportsdb_sports", providers.THESPORTSDB_DEFAULT_SPORTS) if s in providers.THESPORTSDB_SPORTS]
            leagues = [l for l in options.get("thesportsdb_leagues", providers.THESPORTSDB_DEFAULT_LEAGUES)
                       if l in providers.THESPORTSDB_LEAGUES]
            chosen = [s for s in chosen if s not in rounds.covered_sports(options)]
            for day in self._days(name, previous, today):
                for sport in chosen:
                    query = urllib.parse.urlencode({"d": day.isoformat(), "s": sport})
                    plan.append(dict(url=base + "?" + query, scope="%s|%s" % (day.isoformat(), sport),
                                     decode=providers.thesportsdb_events, max_bytes=3_000_000))
            # The week ahead per competition, once per full discovery (other runs: today only, like the sports).
            recent = self._full_discovery_recent(previous, today)
            league_days = [today] if recent else [today + timedelta(days=i) for i in range(providers.THESPORTSDB_LEAGUE_DAYS)]
            # A competition read as complete rounds (rounds.py) needs no day-by-day requests, which stop at three rows.
            leagues = [l for l in leagues if l not in rounds.selected(options)]
            for day in league_days:
                for league in leagues:
                    query = urllib.parse.urlencode({"d": day.isoformat(), "l": league})
                    plan.append(dict(url=base + "?" + query, scope="%s|league:%s" % (day.isoformat(), league),
                                     decode=providers.thesportsdb_events, max_bytes=3_000_000))
        elif name == "bha_racing":
            for year in sorted({today.year, (today + timedelta(days=7)).year}):
                plan.append(dict(url=f"{base}?year={year}", scope=f"season:{year}",
                                 decode=partial(providers.bha_racing_events, year=year), max_bytes=500_000))
        elif name == "openboxing":
            plan.append(dict(url=base, scope="scheduled_bouts", decode=providers.openboxing_events,
                             max_bytes=1_000_000))
        elif name == "pandascore":
            query = urllib.parse.urlencode({"per_page": 100, "sort": "begin_at"})
            plan.append(dict(url=base + "?" + query, scope="upcoming",
                             headers={"Authorization": "Bearer " + key},
                             decode=providers.pandascore_events, max_bytes=3_000_000))
        elif name == "tennis_api":
            headers = {"X-RapidAPI-Key": key, "X-RapidAPI-Host": providers.TENNIS_API_HOST}
            for scope in ("upcoming/atp", "upcoming/wta", "live"):
                plan.append(dict(url=f"{base}/{scope}", headers=headers, scope=scope,
                                 decode=partial(providers.tennis_api_events, live=scope == "live"),
                                 max_bytes=3_000_000))
        elif name == "cricketdata":
            for offset in (0, 25):
                # Provider requires the key as a query parameter; URLs are never logged.
                query = urllib.parse.urlencode({"apikey": key, "offset": offset})
                plan.append(dict(url=base + "?" + query, scope="list", decode=providers.cricketdata_events, max_bytes=3_000_000))
        for item in plan:
            item.setdefault("headers", {})
        return plan

    def _slower_gap(self, name):
        gap, until = self._slower.get(name, (0, 0))
        return gap if time.monotonic() < until else 0

    def _slow_down(self, name):
        gap = next((g for g in RATE_LIMIT_PACES if g > self._slower_gap(name)), RATE_LIMIT_PACES[-1])
        self._slower[name] = (gap, time.monotonic() + RATE_LIMIT_MEMORY)

    def _pace(self, name):
        # Protect rate pacing across parallel provider lanes, including those
        # using the same API-Sports key under different product endpoints.
        family = providers.SPORT_FAMILY.get(name, name)
        gap = max(PACING.get(name) or 0, self._slower_gap(name))
        with self._pace_lock:  # reserve a slot, then sleep without blocking other lanes
            now = time.monotonic()
            slot = max(now, self._last_call.get(family, 0) + gap)
            self._last_call[family] = slot
        if slot > now:
            time.sleep(slot - now)

    def _request(self, name, item, limit):
        self._check_sport_backoff(name)
        deadline = providers.current_deadline()
        if deadline is not None:
            deadline.check()             # a run that is out of time must not use up the daily budget
        try:
            self.store.increment(name, limit)
        except RuntimeError as exc:
            raise QuotaExhausted(str(exc)) from None
        self._pace(name)
        raw = self._fetch_sport(name, item, item["url"])
        if name == "highlightly":
            # Follow explicit pagination and reserve every page against the same hard daily cap. Reject an
            # incomplete/inconsistent scope so the engine retains last-good rather than treating one page as a
            # complete schedule.
            payload = json.loads(raw)
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError("Invalid Highlightly matches envelope")
            paging = payload.get("pagination") if isinstance(payload.get("pagination"), dict) else {}
            try:
                total = int(paging.get("totalCount", len(payload["data"])))
                page_limit = int(paging.get("limit", len(payload["data"]) or 100))
                offset = int(paging.get("offset", 0))
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Invalid Highlightly pagination") from exc
            if total < 0 or page_limit < 1 or page_limit > 100 or offset != 0:
                raise ValueError("Unsupported Highlightly pagination")
            if len(payload["data"]) > page_limit or len(payload["data"]) < min(total, page_limit):
                raise ValueError("Incomplete Highlightly first page")
            records = list(payload["data"])
            pages = (total + page_limit - 1) // page_limit
            if pages > 8:
                raise ValueError("Highlightly response exceeds the bounded page limit")
            for page_offset in range(page_limit, total, page_limit):
                try:
                    self.store.increment(name, limit)
                except RuntimeError as exc:
                    raise QuotaExhausted(str(exc)) from None
                self._pace(name)
                split = urllib.parse.urlsplit(item["url"])
                query = dict(urllib.parse.parse_qsl(split.query, keep_blank_values=True))
                query["offset"] = str(page_offset)
                next_url = urllib.parse.urlunsplit((split.scheme, split.netloc, split.path,
                                                    urllib.parse.urlencode(query), ""))
                more = json.loads(self._fetch_sport(name, item, next_url))
                if (not isinstance(more, dict) or not isinstance(more.get("data"), list)
                        or not isinstance(more.get("pagination"), dict)):
                    raise ValueError("Invalid Highlightly page")
                next_paging = more["pagination"]
                if (int(next_paging.get("totalCount", -1)) != total
                        or int(next_paging.get("limit", -1)) != page_limit
                        or int(next_paging.get("offset", -1)) != page_offset
                        or len(more["data"]) > page_limit):
                    raise ValueError("Conflicting Highlightly pagination")
                records.extend(more["data"])
            payload["data"] = records
            raw = json.dumps(payload).encode()
        # API-Sports responses can advertise multiple pages. Collect them
        # completely (within quota), or reject the scope and retain last-good;
        # never pass an incomplete free-plan page off as a full schedule.
        if name.startswith("api_sports"):
            payload = json.loads(raw)
            error = providers.api_sports_error(payload)
            if error:
                window = providers.api_sports_plan_window(payload)
                if window:
                    raise providers.PlanWindow(error, *window)
                raise providers.ProviderRejected(error)
            paging = payload.get("paging", {}) if isinstance(payload, dict) else {}
            if isinstance(paging, dict):
                current, total = int(paging.get("current") or 1), int(paging.get("total") or 1)
                if total > 20 or current != 1 or total < 1:
                    raise ValueError("Unsupported or excessive provider pagination")
                if total > 1:
                    records = payload.get("response")
                    if not isinstance(records, list):
                        raise ValueError("Incomplete provider response")
                    records = list(records)
                    for page in range(2, total + 1):
                        self._check_sport_backoff(name)
                        try:
                            self.store.increment(name, limit)
                        except RuntimeError as exc:
                            raise QuotaExhausted(str(exc)) from None
                        self._pace(name)
                        separator = "&" if "?" in item["url"] else "?"
                        page_url = item["url"] + separator + urllib.parse.urlencode({"page": page})
                        more = json.loads(self._fetch_sport(name, item, page_url))
                        error = providers.api_sports_error(more)
                        if error:
                            raise providers.ProviderRejected(error)
                        if (not isinstance(more, dict)
                                or not isinstance(more.get("response"), list)
                                or int((more.get("paging") or {}).get("current") or 0) != page
                                or int((more.get("paging") or {}).get("total") or 0) != total):
                            raise ValueError("Incomplete or conflicting provider page")
                        records.extend(more["response"])
                    payload["response"] = records
                    payload["paging"] = {"current": total, "total": total}
                    raw = json.dumps(payload).encode()
        return item["decode"](raw)

    def _patient_request(self, name, item, limit):
        """``_request`` that waits out a short per-minute limit instead of abandoning the whole run (0.3.47).

        TheSportsDB's free key is limited per minute and per home address, which TVs in the same home may share. A 429
        there clears within a minute or two; giving up lost every full round until the next scheduled collection.
        """
        for wait in RATE_LIMIT_WAITS:
            try:
                return self._request(name, item, limit)
            except providers.UpstreamHTTPError as exc:
                if exc.status != 429:
                    raise
                asked = (_retry_time(exc, datetime.now(timezone.utc)) - datetime.now(timezone.utc)).total_seconds()
                if exc.retry_after and asked > RATE_LIMIT_LONGEST:
                    raise
                pause = max(wait, asked) if exc.retry_after else wait
                self._slow_down(name)
                deadline = providers.current_deadline()
                if deadline is not None and deadline.remaining() <= pause:
                    raise                # no time left in this run: the rest is asked next time
                LOGGER.info("%s: per-minute limit reached; continuing in %d s", name, pause)
                self._sleep(pause)
        return self._request(name, item, limit)

    def _check_sport_backoff(self, name):
        retry = self.store._get("sports_backoff:" + name) or ""
        if retry > datetime.now(timezone.utc).isoformat():
            raise QuotaExhausted(f"Provider quota or throttling; retry after {retry}")

    def _defer_sport(self, name, exc):
        retry = _retry_time(exc, datetime.now(timezone.utc))
        self.store._put("sports_backoff:" + name, retry.isoformat())

    def _fetch_sport(self, name, item, url):
        if not name.startswith("api_sports") and name != "highlightly":
            return providers.fetch(url, item["headers"], max_bytes=item["max_bytes"])
        headers = {}
        raw = providers.fetch(url, item["headers"], max_bytes=item["max_bytes"], response_headers=headers)
        left, reset = headers.get("x-ratelimit-requests-remaining", ""), headers.get("x-ratelimit-requests-reset", "")
        reset = min(int(reset), 86_400) if reset.isdecimal() else None
        if name == "highlightly" and left.isdecimal():
            # Without a stated end of its day the count is trusted for two hours only.
            until = datetime.now(timezone.utc) + timedelta(seconds=7200 if reset is None else reset)
            self.store._put("supplier_left:" + name, {"left": int(left), "until": until.isoformat(timespec="seconds")})
        if left == "0":
            retry = headers.get("Retry-After") or (str(reset) if name == "highlightly" and reset is not None else None)
            self._defer_sport(name, providers.UpstreamHTTPError(429, retry))
        return raw

    def _collect_sport(self, name, conf):
        with providers.deadline_scope(providers.SOURCE_DEADLINE):
            result = self._collect_sport_run(name, conf)
        self._log_job(name)
        return result

    def _log_job(self, name):
        """Repeat a source's own result (already free of keys and addresses) in the App log."""
        row = next(iter(self.store.recent_jobs(1, provider=name)), None)
        if row:
            LOGGER.info("%s: %s - %s", name, row["state"], row["details"])

    def _collect_sport_run(self, name, conf):
        _, _, key_name, daily_limit = providers.SPORTS[name]
        if key_name and not conf["keys"].get(key_name):
            self.store.job(name, "needs_key", "Add a provider API key in Sources")
            return False
        today = datetime.now(LONDON).date()
        previous = self.store.snapshot("sports:" + name)
        plan = self._plan(name, conf, today, previous)
        now = datetime.now(timezone.utc)
        previous_data = (previous or {}).get("data", {})
        last_ok = previous_data.get("scope_success_at", {})
        provider_key = "sports_backoff:" + name
        backoff = self.store._get(provider_key) or ""
        if backoff > now.isoformat():
            self.store.job(name, "deferred", f"Provider quota or throttling; retry after {backoff}")
            return None

        extra, read, notes = [], 0, []
        if name == "thesportsdb":
            # Complete rounds first (Premier League at the top of the list): the day-by-day requests below would
            # otherwise use up the source's allowance, as they did on 22 Dec 2026.
            extra, read, notes = rounds.collect(self, conf, now, daily_limit)
            extra_observed = utcnow()
            # What the steady lower-league lane may still ask for today is not spent on the day-by-day requests.
            daily_limit = max(1, daily_limit - season_rounds.reserve(self.store, conf))
            plan = rounds.trim_days(self, plan, now, daily_limit)
        if name == "highlightly":
            # Today's Premier League and Champions League statistics come first; the lists get what they leave.
            daily_limit = max(1, daily_limit - match_details.held_for_statistics(self, conf, now))
            plan = _within(plan, today.isoformat(), last_ok, daily_limit - self.store.usage().get(name, 0))
            if not plan:
                self.store.job(name, "unchanged", "Requests kept for today's match statistics")
                return True
        planned = {item["scope"] for item in plan}
        cached = set()
        for scope in planned:
            stamp = last_ok.get(scope, "")
            if name in ("openboxing", "bha_racing"):
                interval = timedelta(hours=12)
            elif name == "jolpica":
                interval = timedelta(days=3) if scope == f"season:{today.year + 1}" else timedelta(hours=12)
            elif name.startswith(("api_sports", "thesportsdb")) and scope.split("|")[0] != today.isoformat():
                interval = timedelta(hours=20)
            elif name == "highlightly" and scope.split("|")[0] != today.isoformat():
                interval = timedelta(hours=20)
            elif name == "highlightly" and "|football" in scope:
                interval = timedelta(hours=20)
            else:
                continue
            if stamp >= (now - interval).isoformat():
                cached.add(scope)
        scopes, failed, errors = {}, set(), {}
        outside = set()     # dates the provider plan does not cover: not failures, not requested again
        window = None
        deferred = False
        for item in plan:
            scope = item["scope"]
            if scope in failed or scope in cached:
                continue
            if window and not window[0] <= (date.fromisoformat(scope.split("|")[0]) - today).days <= window[1]:
                outside.add(scope)
                continue
            try:
                request = self._patient_request if name == "thesportsdb" else self._request
                rows = request(name, item, daily_limit)
                observed = utcnow()      # contract sli/1.6 §1: when this status was read from the source
                stamped = []
                for row in rows:
                    item_row = dict(row, fetch_scope=scope, status_observed_at=observed)
                    if name == "cricketdata" and item_row.get("cricket_scorecard"):
                        item_row["cricket_scorecard_observed_at"] = observed
                    stamped.append(item_row)
                scopes.setdefault(scope, []).extend(stamped)
            except QuotaExhausted as exc:
                errors[scope] = (str(exc) if str(exc).startswith("Provider quota")
                                 else "Local daily request budget exhausted")
                scopes.pop(scope, None)
                deferred = True
                break
            except providers.PlanWindow as exc:
                window = self._learn_plan_window(name, exc, today)
                outside.add(scope)
            except SAFE_ERRORS as exc:
                errors[scope] = _sports_failure(exc)
                failed.add(scope)
                scopes.pop(scope, None)
                if providers.out_of_time():
                    deferred = True
                    break
                if (getattr(exc, "status", None) == 429 or errors[scope] == "Provider quota or rate limit"):
                    self._defer_sport(name, exc)
                    deferred = True
                    break
                if getattr(exc, "status", None) == 401 or errors[scope] == "Provider rejected the API key":
                    break
        succeeded = set(scopes)
        missing = planned - succeeded - cached - outside
        for scope in missing:
            errors.setdefault(scope, "Deferred by request budget" if deferred else "Skipped after provider rejection")
        detail = "; ".join(f"{scope}: {errors[scope]}" for scope in sorted(errors)[:3])
        if len(errors) > 3:
            detail += f"; +{len(errors) - 3} more"
        if not succeeded and not extra:
            if not missing and cached:
                self.store.job(name, "unchanged", "Using recently collected schedule")
                return True
            state = "deferred" if deferred and not failed else "failed"
            self.store.job(name, state, detail or "No request scopes configured")
            return None if state == "deferred" else False
        cutoff = datetime.now(timezone.utc) - timedelta(days=SNAPSHOT_RETENTION_DAYS)
        # A 200 OK with a partial free-plan response does NOT prove all other
        # fixtures in that competition/day have disappeared. Keep unexpired
        # old IDs, then allow new records for the same IDs to supersede them.
        # This avoids deleting events when a source omits a competition/page.
        by_id = {}
        for event in (previous["data"]["events"] if previous else []):
            if name == "bha_racing" and event.get("fetch_scope") in succeeded:
                continue
            try:
                if datetime.fromisoformat(event["start_utc"]) < cutoff:
                    continue
                by_id[event["id"]] = event
            except (KeyError, ValueError, TypeError):
                continue
        # Apply the live board after upcoming scopes so reported play wins.
        if name == "tennis_api":
            for event_id, event in list(by_id.items()):
                if event.get("status_normalized") == "live" and "live" in succeeded:
                    # A match leaving the board is no longer confirmed live.
                    by_id[event_id] = dict(event, status_normalized="unknown", live_status_unconfirmed=True)
        for scope in sorted(succeeded, key=lambda scope: scope == "live"):
            for event in scopes[scope]:
                if name == "tennis_api" and event["status_normalized"] == "live":
                    event["live_observed_at"] = utcnow()
                if name == "highlightly":
                    previous_event = by_id.get(event["id"])
                    if previous_event:
                        for field in ("highlightly_detail", "highlightly_detail_checked_at",
                                      "highlightly_highlights", "highlightly_highlights_checked_at"):
                            if field in previous_event and field not in event:
                                event[field] = previous_event[field]
                if name == "openboxing":
                    previous_event = by_id.get(event["id"])
                    old_detail = previous_event.get("boxing_detail") if isinstance(previous_event, dict) else None
                    new_detail = event.get("boxing_detail")
                    if isinstance(old_detail, dict) and isinstance(new_detail, dict) and old_detail.get("profiles"):
                        new_detail["profiles"] = old_detail["profiles"]
                    old_checks = previous_event.get("boxing_profile_checks") if isinstance(previous_event, dict) else None
                    if isinstance(old_checks, dict) and old_checks:
                        event["boxing_profile_checks"] = old_checks
                by_id[event["id"]] = event
        round_note = ""
        if name == "thesportsdb":
            for event in extra:
                by_id[event["id"]] = dict(event, fetch_scope="round", status_observed_at=extra_observed)
            if read or notes:
                round_note = "; %d competitions read as full rounds (%d fixtures)" % (read, len(extra))
                round_note += "; rounds: " + "; ".join(notes[:2]) if notes else ""
        events = list(by_id.values())
        openboxing_profile_counts = (self._collect_openboxing_profiles(events, daily_limit, now)
                                     if name == "openboxing" else (0, 0))
        highlightly_detail_counts = (self._collect_highlightly_details(events, daily_limit, now)
                                     if name == "highlightly" else (0, 0))
        highlightly_highlight_counts = (self._collect_highlightly_highlights(events, daily_limit, now)
                                        if name == "highlightly" else (0, 0))
        full_horizon = len({i["scope"].split("|")[0] for i in plan}) > 1 or not name.startswith(("api_sports", "thesportsdb"))
        previous_full = previous_data.get("full_discovery_at")
        stamp = now.isoformat()
        scope_success = {scope: last_ok[scope] for scope in planned if scope in last_ok}
        if name == "highlightly":          # days left out of this run keep their place in the order
            scope_success = {scope: seen for scope, seen in last_ok.items() if scope >= today.isoformat()}
        scope_success.update({scope: stamp for scope in succeeded})
        result_cap = {"thesportsdb": 3, "pandascore": 100}.get(name)
        possible_truncation = bool(
            (result_cap and any(len(rows) >= result_cap for rows in scopes.values()))
            or (name == "highlightly" and any(row.get("highlightly_coverage_limited")
                                               for rows in scopes.values() for row in rows))
        )
        self.store.save_snapshot("sports:" + name, {"events": events, "source_id": name, "complete": "unknown",
                                                    "observed_at": utcnow(), "scopes_ok": sorted(succeeded),
                                                    "scopes_failed": sorted(missing), "scope_errors": errors,
                                                    "scope_success_at": scope_success,
                                                    "full_discovery_at": utcnow() if full_horizon and not missing else previous_full})
        state = "partial" if missing or possible_truncation else ("ok" if events else "no_events_reported")
        summary = f"{len(events)} event records; {len(succeeded)}/{len(planned)} request scopes refreshed"
        summary += round_note
        if cached:
            summary += f"; {len(cached)} reused"
        if outside:
            summary += f"; {len(outside)} outside the provider plan's dates (not requested again for 3 days)"
        if possible_truncation:
            summary += ("; Highlightly's plan response warns that results may be hidden" if name == "highlightly"
                        else f"; results reached the {result_cap}-row limit and may be incomplete")
        if name == "highlightly" and any(highlightly_detail_counts):
            summary += "; match detail %d refreshed%s" % (
                highlightly_detail_counts[0],
                "; %d unavailable/deferred" % highlightly_detail_counts[1] if highlightly_detail_counts[1] else "")
        if name == "highlightly" and any(highlightly_highlight_counts):
            summary += "; eligible-sport highlights %d refreshed%s" % (
                highlightly_highlight_counts[0],
                "; %d unavailable/deferred" % highlightly_highlight_counts[1]
                if highlightly_highlight_counts[1] else "")
        if name == "openboxing" and any(openboxing_profile_counts):
            summary += "; boxer histories %d refreshed%s" % (
                openboxing_profile_counts[0],
                "; %d unavailable/deferred" % openboxing_profile_counts[1]
                if openboxing_profile_counts[1] else "")
        if detail:
            summary += "; " + detail
        self.store.job(name, state, summary)
        return True

    def _collect_highlightly_details(self, events, daily_limit, now):
        """Fetch a fair, cache-first sample of Highlightly match detail within the shared daily quota.

        Football detail is fully mapped. Cricket, rugby and basketball detail currently contributes only its common
        documented venue object; other sport-specific detail fields wait for fixture-backed parsers. Up to two
        matches per selected sport are served first, then unused slots are filled by the highest-priority remaining
        events. This remains scheduled cached detail, not live polling.
        """
        key = self.store.config().get("keys", {}).get("highlightly")
        if not key:
            return 0, 0
        options = self.store.config().get("options", {})
        selected_sports = set(options.get("highlightly_sports", providers.HIGHLIGHTLY_DEFAULT_SPORTS))
        selected_leagues = {name.casefold() for name in options.get("highlightly_leagues", providers.HIGHLIGHTLY_DEFAULT_LEAGUES)
                            if isinstance(name, str)}
        now = now or datetime.now(timezone.utc)
        candidates = []
        for event in events or []:
            match_id = event.get("highlightly_match_id")
            prefix = event.get("highlightly_sport_prefix")
            if (event.get("source_id") != "highlightly" or not isinstance(match_id, str)
                    or prefix not in selected_sports or prefix not in providers.HIGHLIGHTLY_IMPLEMENTED_SPORTS
                    or (prefix == "football" and str(event.get("competition") or "").casefold() not in selected_leagues)
                    or not re.fullmatch(r"[1-9][0-9]{0,15}", match_id)):
                continue
            status = event.get("status_normalized")
            ttl = (timedelta(minutes=30) if status == "live" else
                   timedelta(days=7) if status == "finished" else timedelta(hours=12))
            checked = event.get("highlightly_detail_checked_at")
            try:
                if checked and now - datetime.fromisoformat(checked.replace("Z", "+00:00")) < ttl:
                    continue
            except (TypeError, ValueError):
                pass
            try:
                start = datetime.fromisoformat(str(event.get("start_utc")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            delta = (start - now).total_seconds()
            priority = (0 if status == "live" or -6 * 3600 <= delta <= 48 * 3600 else
                        1 if status == "finished" and delta >= -72 * 3600 else 2)
            candidates.append((priority, abs(delta), prefix, match_id, event))
        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        usage = self.store.usage()
        detail_used = usage.get("highlightly_detail", 0)
        detail_budget = min(HIGHLIGHTLY_DETAIL_DAILY_LIMIT - detail_used,
                            daily_limit - usage.get("highlightly", 0))
        if detail_budget <= 0:
            return 0, 0
        # Give each configured sport a first share so a high-volume football day cannot starve cricket, rugby or
        # basketball venue records. Any empty/unused share is filled from the global priority order below.
        selected_order = [prefix for prefix in ("football", "cricket", "rugby", "basketball")
                          if prefix in selected_sports]
        first_share = max(1, detail_budget // max(1, len(selected_order)))
        chosen, chosen_ids = [], set()
        for prefix in selected_order:
            rows = [row for row in candidates if row[2] == prefix]
            for row in rows[:first_share]:
                if len(chosen) >= detail_budget:
                    break
                chosen.append(row)
                chosen_ids.add((row[2], row[3]))
        for row in candidates:
            if len(chosen) >= detail_budget:
                break
            key = (row[2], row[3])
            if key not in chosen_ids:
                chosen.append(row)
                chosen_ids.add(key)
        chosen.sort(key=lambda item: (item[0], item[1], selected_order.index(item[2]) if item[2] in selected_order else 99,
                                      item[3]))
        refreshed = unavailable = 0
        for _, _, prefix, match_id, event in chosen:
            if detail_used >= HIGHLIGHTLY_DETAIL_DAILY_LIMIT or usage.get("highlightly", 0) >= daily_limit:
                break
            item = {"url": "%s/%s/matches/%s" % (providers.HIGHLIGHTLY_BASE_URL, prefix, match_id),
                    "headers": {"x-rapidapi-key": key, "x-rapidapi-host": providers.HIGHLIGHTLY_RAPIDAPI_HOST},
                    "scope": "detail:%s:%s" % (prefix, match_id), "max_bytes": 1_000_000}
            try:
                self._check_sport_backoff("highlightly")
                self.store.increment("highlightly", daily_limit)
                self.store.increment("highlightly_detail", HIGHLIGHTLY_DETAIL_DAILY_LIMIT)
                usage["highlightly"] = usage.get("highlightly", 0) + 1
                detail_used += 1
                self._pace("highlightly")
                raw = self._fetch_sport("highlightly", item, item["url"])
                detail = (providers.highlightly_match_detail(raw, expected_match_id=match_id) if prefix == "football"
                          else providers.highlightly_match_venue(raw, expected_match_id=match_id))
                available = any(field in detail for field in ("venue", "referee", "statistics", "events", "shots", "top_players"))
                detail["source"] = "Highlightly"
                detail["match_id"] = match_id
                detail["sport_prefix"] = prefix
                detail["available"] = available
                detail["observed_at"] = utcnow()
                event["highlightly_detail"] = detail
                venue = detail.get("venue") or {}
                if not event.get("venue") and isinstance(venue.get("name"), str):
                    event["venue"] = venue["name"]
                for source_field, target_field in (("city", "venue_city"), ("country", "venue_country"),
                                                   ("capacity", "venue_capacity")):
                    if event.get(target_field) in (None, "") and venue.get(source_field) not in (None, ""):
                        event[target_field] = venue[source_field]
                        event[target_field + "_source_ids"] = ["highlightly"]
                refreshed += 1
            except SAFE_ERRORS as exc:
                unavailable += 1
                if getattr(exc, "status", None) == 429 or _sports_failure(exc) == "Provider quota or rate limit":
                    self._defer_sport("highlightly", exc)
                    break
            finally:
                # An empty or failed lookup is also cached, so uncovered matches do not get retried every run.
                event["highlightly_detail_checked_at"] = utcnow()
        return refreshed, unavailable

    def _collect_highlightly_highlights(self, events, daily_limit, now):
        """Collect a tiny private clip cache from leagues documented as covered on the free tier.

        Football is restricted to the English Championship; cricket and rugby are documented as fully covered.
        Other sport prefixes are deliberately excluded until their free-tier league allowlists are mapped. The
        result is first-party app data on the owner's private feed; public feed publication remains fail-closed.
        """
        key = self.store.config().get("keys", {}).get("highlightly")
        if not key:
            return 0, 0
        options = self.store.config().get("options", {})
        selected_sports = set(options.get("highlightly_sports", providers.HIGHLIGHTLY_DEFAULT_SPORTS))
        selected_leagues = {name.casefold() for name in options.get("highlightly_leagues", providers.HIGHLIGHTLY_DEFAULT_LEAGUES)
                            if isinstance(name, str)}
        now = now or datetime.now(timezone.utc)
        candidates = []
        for event in events or []:
            match_id = event.get("highlightly_match_id")
            competition = event.get("competition")
            sport_prefix = event.get("highlightly_sport_prefix")
            free_coverage = (sport_prefix in {"cricket", "rugby"}
                             or (sport_prefix == "football" and isinstance(competition, str)
                                 and competition.casefold() == "championship"))
            if (event.get("source_id") != "highlightly" or not isinstance(competition, str)
                    or event.get("highlightly_sport_prefix") not in selected_sports
                    or (sport_prefix == "football" and competition.casefold() not in selected_leagues)
                    or not free_coverage
                    or event.get("status_normalized") not in {"live", "finished"}
                    or not isinstance(match_id, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", match_id)):
                continue
            checked = event.get("highlightly_highlights_checked_at")
            ttl = timedelta(minutes=30) if event.get("status_normalized") == "live" else timedelta(hours=12)
            try:
                if checked and now - datetime.fromisoformat(checked.replace("Z", "+00:00")) < ttl:
                    continue
            except (TypeError, ValueError):
                pass
            try:
                start = datetime.fromisoformat(str(event.get("start_utc")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                start = now
            candidates.append((0 if event.get("status_normalized") == "live" else 1,
                               abs((start - now).total_seconds()), match_id, event))
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        usage = self.store.usage()
        used = usage.get("highlightly_highlight", 0)
        refreshed = unavailable = 0
        for _, _, match_id, event in candidates:
            if used >= HIGHLIGHTLY_HIGHLIGHT_DAILY_LIMIT or usage.get("highlightly", 0) >= daily_limit:
                break
            query = urllib.parse.urlencode({"matchId": match_id, "limit": 10, "offset": 0})
            item = {"url": "%s/%s/highlights?%s" % (providers.HIGHLIGHTLY_BASE_URL, sport_prefix, query),
                    "headers": {"x-rapidapi-key": key, "x-rapidapi-host": providers.HIGHLIGHTLY_RAPIDAPI_HOST},
                    "scope": "highlights:" + match_id, "max_bytes": 1_000_000}
            try:
                self._check_sport_backoff("highlightly")
                self.store.increment("highlightly", daily_limit)
                self.store.increment("highlightly_highlight", HIGHLIGHTLY_HIGHLIGHT_DAILY_LIMIT)
                usage["highlightly"] = usage.get("highlightly", 0) + 1
                used += 1
                self._pace("highlightly")
                raw = self._fetch_sport("highlightly", item, item["url"])
                result = providers.highlightly_match_highlights(raw, expected_match_id=match_id)
                clips = result["clips"]
                event["highlightly_highlights"] = {"source": "Highlightly", "match_id": match_id,
                                                    "sport": sport_prefix,
                                                    "available": bool(clips), "observed_at": utcnow(),
                                                    "coverage_limited": result["coverage_limited"],
                                                    "unverified_excluded": result["unverified_excluded"],
                                                    "clips": clips}
                refreshed += 1
            except SAFE_ERRORS as exc:
                unavailable += 1
                if getattr(exc, "status", None) == 429 or _sports_failure(exc) == "Provider quota or rate limit":
                    self._defer_sport("highlightly", exc)
                    break
            finally:
                event["highlightly_highlights_checked_at"] = utcnow()
        return refreshed, unavailable

    def _collect_openboxing_profiles(self, events, daily_limit, now):
        """Refresh a tiny cached sample of world-title histories for scheduled bouts.

        Heavyweight title bouts rank first, followed by other upcoming world-title bouts. Two profile calls/day share
        Open Boxing's existing four-call ceiling with the scheduled-bouts request. This is not a full professional
        record: Open Boxing documents champion profiles as world-title bouts/reigns only.
        """
        now = now or datetime.now(timezone.utc)
        profiles_by_id = {}
        profile_checks = {}
        eligible_by_id = {}
        for event in events or []:
            if event.get("source_id") != "openboxing":
                continue
            detail = event.get("boxing_detail") if isinstance(event.get("boxing_detail"), dict) else {}
            boxers = detail.get("boxers") if isinstance(detail.get("boxers"), list) else []
            cached = detail.get("profiles") if isinstance(detail.get("profiles"), list) else []
            checks = event.get("boxing_profile_checks") if isinstance(event.get("boxing_profile_checks"), dict) else {}
            for champion_id, stamp in checks.items():
                if isinstance(champion_id, str) and isinstance(stamp, str):
                    profile_checks[champion_id] = stamp
            for profile in cached:
                if isinstance(profile, dict) and isinstance(profile.get("champion_id"), str):
                    profiles_by_id[profile["champion_id"]] = profile
            weight = str(event.get("weight_class") or "").casefold()
            priority = 0 if weight == "heavyweight" else 1
            try:
                start = datetime.fromisoformat(str(event.get("start_utc")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                start = now
            for boxer in boxers:
                champion_id = boxer.get("champion_id") if isinstance(boxer, dict) else None
                if not isinstance(champion_id, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", champion_id):
                    continue
                eligible_by_id.setdefault(champion_id, (priority, abs((start - now).total_seconds()), boxer))

        candidates = []
        ttl = timedelta(days=7)
        for champion_id, order in eligible_by_id.items():
            cached = profiles_by_id.get(champion_id)
            try:
                cache_stamp = profile_checks.get(champion_id) or (cached.get("checked_at") if cached else None)
                cache_ttl = ttl if cached and cached.get("available") is True else timedelta(hours=24)
                if cache_stamp and now - datetime.fromisoformat(cache_stamp.replace("Z", "+00:00")) < cache_ttl:
                    continue
            except (TypeError, ValueError, AttributeError):
                pass
            candidates.append((*order[:2], champion_id, order[2]))
        candidates.sort(key=lambda row: (row[0], row[1], row[2]))
        usage = self.store.usage()
        used = usage.get("openboxing_profile", 0)
        refreshed = unavailable = 0
        for _, _, champion_id, _ in candidates:
            if used >= OPENBOXING_PROFILE_DAILY_LIMIT or usage.get("openboxing", 0) >= daily_limit:
                break
            item = {"url": "%s/champions/%s/index.json" % (providers.OPENBOXING_API_BASE_URL, champion_id),
                    "headers": {}, "scope": "champion:" + champion_id, "max_bytes": 1_500_000}
            try:
                self._check_sport_backoff("openboxing")
                self.store.increment("openboxing", daily_limit)
                self.store.increment("openboxing_profile", OPENBOXING_PROFILE_DAILY_LIMIT)
                usage["openboxing"] = usage.get("openboxing", 0) + 1
                used += 1
                self._pace("openboxing")
                raw = self._fetch_sport("openboxing", item, item["url"])
                profile = providers.openboxing_champion_profile(raw, expected_champion_id=champion_id)
                profile["checked_at"] = utcnow()
                profiles_by_id[champion_id] = profile
                profile_checks[champion_id] = profile["checked_at"]
                refreshed += 1
            except SAFE_ERRORS as exc:
                unavailable += 1
                old_profile = profiles_by_id.get(champion_id)
                if not isinstance(old_profile, dict) or old_profile.get("available") is not True:
                    profiles_by_id[champion_id] = {"source": "Open Boxing", "champion_id": champion_id,
                                                   "record_scope": "world_title_bouts_only", "request_succeeded": False,
                                                   "available": False,
                                                   "recent_bouts": [], "reigns": [], "record": {},
                                                   "checked_at": utcnow()}
                profile_checks[champion_id] = utcnow()
                if getattr(exc, "status", None) == 429 or _sports_failure(exc) == "Provider quota or rate limit":
                    self._defer_sport("openboxing", exc)
                    break

        for event in events or []:
            if event.get("source_id") != "openboxing":
                continue
            detail = event.get("boxing_detail") if isinstance(event.get("boxing_detail"), dict) else {}
            boxers = detail.get("boxers") if isinstance(detail.get("boxers"), list) else []
            profiles = []
            for boxer in boxers:
                champion_id = boxer.get("champion_id") if isinstance(boxer, dict) else None
                if isinstance(champion_id, str) and champion_id in profiles_by_id:
                    profiles.append(profiles_by_id[champion_id])
            if profiles:
                detail["profiles"] = profiles
                detail["profile_history_scope"] = "world_title_bouts_only"
            checks = event.get("boxing_profile_checks")
            checks = checks if isinstance(checks, dict) else {}
            event["boxing_profile_checks"] = checks | {
                boxer.get("champion_id"): profile_checks[boxer["champion_id"]]
                for boxer in boxers if isinstance(boxer, dict)
                and isinstance(boxer.get("champion_id"), str)
                and boxer["champion_id"] in profile_checks}
        return refreshed, unavailable

    def _reserve_epg(self, name, *, scheduled=False):
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        daily_limit = providers.EPG_DAILY_REQUEST_LIMIT
        limit = daily_limit
        if not scheduled:
            slots = set(self.store.config()["schedule"])
            local_day = now.astimezone(LONDON).date()
            for day in (local_day, local_day + timedelta(days=1)):
                for slot in slots:
                    instant = datetime.combine(day, datetime.strptime(slot, "%H:%M").time(), LONDON)
                    if now.replace(second=0, microsecond=0) <= instant < midnight:
                        limit -= 1
        provider = "epg:" + name
        if limit > 0:
            try:
                self.store.increment(provider, limit)
                return
            except RuntimeError as exc:
                if str(exc) != "Configured daily call budget exhausted":
                    raise
        if limit < daily_limit and self.store.usage().get(provider, 0) < daily_limit:
            raise QuotaExhausted("Remaining guide requests reserved for scheduled refreshes")
        raise QuotaExhausted("Local daily guide request budget exhausted; resets at 00:00 UTC")

    def _refresh_dictionary(self):
        """Public-domain channel dictionary: at most daily, conditional requests, last good kept on failure."""
        try:
            switches = self.store.config().get("dictionary", {})
            regions = [key for key in dictionary.REGIONS if switches.get(key)]
            status = dictionary.refresh(self.store, regions=regions, also=(adult_guide.DIRECTORY, adult_guide.directory)
                                        if guide_supplement.adult_enabled(self.store.config()) else None)
            if status != "fresh":
                meta = (self.store.snapshot("channel-dictionary") or {}).get("data", {}).get("meta", {})
                scope = " + ".join(["UK and Europe"] + [dictionary.REGIONS[k][0] for k in meta.get("regions", [])])
                self.store.job("dictionary", "ok", "Channel dictionary %s (%s channels, %s feeds for %s)" % (
                    status, meta.get("channels", "?"), meta.get("feeds", "?"), scope))
        except Exception as exc:
            LOGGER.warning("Channel dictionary refresh failed (%s)", type(exc).__name__)
            self.store.job("dictionary", "failed", "Channel dictionary not refreshed (%s); previous version kept"
                           % (_guide_failure(exc) if isinstance(exc, (ValueError, RuntimeError, TimeoutError)) else type(exc).__name__))

    def _refresh_identity(self, names):
        """Link channels across stored guides by schedule (private); never breaks a collection."""
        try:
            document, report = identity.build_from_store(self.store, names)
            self.store.save_snapshot("channel-identity", {"document": document, "report": report})
            stats = report["stats"]
            self.store.job("identity", "ok", "%d services linked across %d guides (%d guide channels); "
                           "%d timeshifts; %d pairs for owner review" % (
                               stats["clusters"], stats["guides"], stats["linked_channels"],
                               stats["timeshifts"], stats["suggestions"]))
        except Exception as exc:
            LOGGER.exception("Channel identity refresh failed")
            self.store.job("identity", "failed", "Channel identity not refreshed (%s); previous result kept"
                           % type(exc).__name__)

    def _collect_epg(self, name, *, scheduled=False):
        with providers.deadline_scope(providers.SOURCE_DEADLINE):
            return self._collect_epg_run(name, scheduled=scheduled)

    def _collect_epg_run(self, name, *, scheduled=False):
        _, url = providers.EPG[name]
        max_bytes, max_programmes = providers.EPG_LIMITS.get(name, providers.DEFAULT_EPG_LIMIT)
        try:
            self._reserve_epg(name, scheduled=scheduled)
            cached = self.store.read_snapshots(products=("epg-quality:" + name,),
                                               timestamps_only=("epg:" + name,))
            guide_snapshot = cached.get("epg:" + name)
            quality_snapshot = cached.get("epg-quality:" + name)
            quality_data = quality_snapshot["data"] if quality_snapshot else {}
            validators = quality_data.get("http_validators", {})
            # Revalidate only when the saved guide still covers upcoming programmes.
            headers = {}
            if guide_snapshot and quality_snapshot and guide_snapshot["updated_at"] == quality_snapshot["updated_at"]:
                fresh_until = quality_data.get("http_revalidate_until", "")
                if fresh_until > utcnow() and validators.get("url") == url:
                    headers = {key: validators[field] for key, field in
                               (("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified"))
                               if validators.get(field)}
            response_headers = {}
            raw = providers.fetch(url, headers, max_bytes=max_bytes, response_headers=response_headers)
            if raw is None:
                self.store.job(name, "unchanged", "Guide unchanged upstream; retained the saved programmes")
                return True
            parsed = providers.decode_xmltv(raw, name, max_programmes=max_programmes,
                                            describe=guide_supplement.text_window(self.store.config(), name, datetime.now(timezone.utc)))
            if not parsed["programmes"]:
                self.store.job(name, "empty", "Guide contains no valid programme rows; retaining old data")
                return False
            # Enrichment/coverage report is local only and non-destructive;
            # no guessed EPG ID is ever exposed as an IPTV playable stream.
            now = datetime.now(timezone.utc)
            next_day = now + timedelta(days=1)
            upcoming_until = max(
                (datetime.fromisoformat(p["end_utc"]) for p in parsed["programmes"]
                 if datetime.fromisoformat(p["start_utc"]) < next_day), default=now)
            # A guide with no programme in the next 24h is not a successful forward update.
            if upcoming_until <= now:
                self.store.job(name, "stale", "No guide programmes cover the next 24h; retaining last-good")
                return False
            # HTTP 200 does not imply a complete guide. Protect against a
            # partial/truncated-but-parseable upstream rebuild.
            previous = self.store.snapshot("epg:" + name)
            if previous:
                until = now + timedelta(days=1)
                def forward_count(rows):
                    count = 0
                    for programme in rows:
                        try:
                            if (datetime.fromisoformat(programme["end_utc"]) > now
                                    and datetime.fromisoformat(programme["start_utc"]) < until):
                                count += 1
                        except (KeyError, ValueError, TypeError, OverflowError):
                            # Ignore corrupt/legacy old entries; never crash
                            # the entire guide refresh during an upgrade.
                            continue
                    return count
                before = forward_count(previous["data"].get("programmes", []))
                after = forward_count(parsed["programmes"])
                if before >= 30 and after * 4 < before:
                    self.store.job(name, "coverage_collapse",
                                   "New guide lost over 75% of forward programme records; keeping last-good")
                    return False
            quality = analyze_guide(parsed, now)
            if response_headers:
                quality["http_validators"] = {"url": url, **response_headers}
                # Force a complete validation after 24 hours even if a publisher keeps stale validators.
                quality["http_revalidate_until"] = min(next_day, upcoming_until).isoformat(timespec="seconds")
            self.store.save_snapshots({"epg:" + name: parsed, "epg-quality:" + name: quality})
            self.store.job(name, "ok", "%d channels; %d programmes; %d invalid; %d with 24h guide; %d recognised services" % (
                len(parsed["channels"]), len(parsed["programmes"]), parsed["invalid_programmes"],
                quality["full_coverage_channels"]["24h"], len(quality["matched_canonical_channels"])))
            return True
        except QuotaExhausted as exc:
            self.store.job(name, "deferred", str(exc))
            return None
        except (ValueError, RuntimeError, TimeoutError, OSError, EOFError, json.JSONDecodeError, ET.ParseError, zlib.error) as exc:
            reason = _guide_failure(exc)
            self.store.job(name, "failed", reason)
            LOGGER.debug("EPG source %s failed: %s", name, reason)
            return False

    @staticmethod
    def _measure_source_contribution(events, sports, guides):
        sports_by_id = {row["id"]: row for row in sports}
        guides_by_id = {row["id"]: row for row in guides}
        for row in sports:
            row.update(window_fixtures=0, exclusive_fixtures=0)
        for row in guides:
            row.update(window_matches=0, exclusive_matches=0)
        for event in events:
            contributors = event["sources"]
            for name in contributors:
                if name in sports_by_id:
                    sports_by_id[name]["window_fixtures"] += 1
                    sports_by_id[name]["exclusive_fixtures"] += int(len(contributors) == 1)
            for candidate in event["broadcast_candidates"]:
                guide_ids = candidate["epg_sources"]
                for name in guide_ids:
                    guides_by_id[name]["window_matches"] += 1
                    guides_by_id[name]["exclusive_matches"] += int(len(guide_ids) == 1)

    # ---- materialisation --------------------------------------------------
    # Fields that decide which guide programmes match an event: a public (approved-only) merged event equal on all of
    # these to the full-merge event holding its primary record reuses that event's broadcast candidates.
    _MATCH_FIELDS = ("sport", "start_utc", "start_precision", "status_normalized", "participants", "participants_short",
                     "competition", "competition_id", "session", "title", "event_type", "category_id", "end_utc")

    def _apply_live_observations(self, raw):
        """Fold the live-status lane's observations into source records whose own status is older."""
        observations = (self.store._get("live_observations") or {}).get("events") or {}
        if not observations:
            return raw
        out = []
        for event in raw:
            seen = observations.get(event.get("id"))
            if (isinstance(seen, dict) and str(seen.get("status_observed_at") or "")
                    > str(event.get("status_observed_at") or "")):
                event = dict(event, status=seen.get("status", event.get("status")),
                             status_normalized=seen.get("status_normalized"),
                             status_observed_at=seen["status_observed_at"])
                event.pop("live_status_unconfirmed", None)
                # A newer observation replaces the record's score (sli/1.7); one without a score clears it, so a
                # score never outlives the status it was read with. Both stay internal unless scores are enabled.
                if isinstance(seen.get("score"), dict):
                    event["score"] = seen["score"]
                else:
                    event.pop("score", None)
            out.append(event)
        return out

    def _materialize(self, now=None):
        now = now or datetime.now(timezone.utc)
        conf = self.store.config()
        raw, sources = [], []
        for name, enabled in conf["sports"].items():
            if not enabled:
                continue
            entry = self.store.snapshot("sports:" + name)
            if entry:
                sources.append({"id": name, "last_success": entry["updated_at"], "events": len(entry["data"]["events"])})
                # Records saved before 0.3.23 carry no observation time: the snapshot's own time is the latest it can be.
                fallback = entry["data"].get("observed_at") or entry["updated_at"]
                raw.extend(e if e.get("status_observed_at") else dict(e, status_observed_at=fallback)
                           for e in entry["data"]["events"])
        raw = self._apply_live_observations(raw)
        classified = linking.without_doubtful([taxonomy.classify(e) for e in raw])
        # The owner's own ground names help the private feed only.
        merged = linking.merge_events(classified, picture_list.current(self.store, conf))
        # Audit 15 Nov (C1): the public feed is a merge of approved-source records only, so an unapproved source that
        # corroborates an approved fixture can no longer remove it. The private feed keeps the full merge.
        approved = sorted(set(conf.get("publication_approvals") or []))
        merged_public = linking.merge_events([e for e in classified if e.get("source_id") in approved]) if approved else []
        # Badges: a source that knows a fixture a week ahead gives no team id, the one that has the id sees it only the day
        # before. References read earlier (id paths, never images) are remembered per club and filled in.
        memory = teams.remember_crests(self.store._get(teams.CREST_KEY), merged, now)
        self.store._put(teams.CREST_KEY, memory)
        logos = teams.remember_logos(self.store._get(teams.LOGO_KEY), merged)
        self.store._put(teams.LOGO_KEY, logos)
        for rows in ([merged_public] if "api_sports" in approved else []) + [merged]:
            teams.recall_crests(memory, rows)
            teams.recall_logos(logos, rows)
        # A rolling window prevents stale earlier-season races appearing on a TV's 'today' rail.
        london_today = now.astimezone(LONDON).date()

        def in_window(rows):
            kept = []
            for event in rows:
                try:
                    local_day = datetime.fromisoformat(event["start_utc"].replace("Z", "+00:00")).astimezone(LONDON).date()
                    # Yesterday stays for the feed's history asset only (today's rail is built from today's date).
                    if london_today - timedelta(days=HISTORY_DAYS) <= local_day <= london_today + timedelta(days=7):
                        kept.append(event)
                except (ValueError, KeyError, TypeError):
                    continue
            return kept
        eligible, eligible_public = in_window(merged), in_window(merged_public)
        holder = {sid: event for event in eligible for sid in event.get("source_events") or [event["id"]]}
        reuse, copies = {}, []
        for event in eligible_public:
            full = holder.get(event["id"])
            if full is not None and all(full.get(f) == event.get(f) for f in self._MATCH_FIELDS):
                reuse[event["id"]] = full["id"]
            else:
                copies.append(dict(event, id="public:" + event["id"], _public_copy=True))
        guides = []
        # Guides are always read: besides matching events, live sport they list is kept (see below).
        guide_sources = self._guide_sources(conf, guides, True, now)
        gaps = {}
        dictionary_snapshot = self.store.snapshot("channel-dictionary") or {}
        identity_snapshot = self.store.snapshot("channel-identity") or {}
        dictionary_document = (dictionary_snapshot.get("data") or {}).get("document")
        identity_document = (identity_snapshot.get("data") or {}).get("document")
        guide_listed, guide_map, service_aliases = [], {}, {}
        # One pass over the guides serves both merges; public copies only when their matching fields differ.
        links = linking.broadcast_candidates(eligible + copies, guide_sources, now, gaps=gaps,
                                             dictionary_document=dictionary_document,
                                             identity_document=identity_document,
                                             guide_events=guide_listed, guide_map=guide_map,
                                             service_aliases=service_aliases)
        for event in eligible:
            status, candidates = links.get(event["id"], ("none", []))
            event["broadcast_status"] = status
            event["broadcast_candidates"] = candidates
            if event["id"] in gaps:
                event["broadcast_gap"] = gaps[event["id"]]
            combat.time_from_guide(event)             # after ``reuse``: the public copy keeps its date only
            racing.time_from_guide(event)
        for event in eligible_public:
            key = reuse.get(event["id"]) or "public:" + event["id"]
            status, candidates = links.get(key, ("none", []))
            event["broadcast_status"] = status
            event["broadcast_candidates"] = [dict(c, epg_sources=list(c.get("epg_sources") or [])) for c in candidates
                                             if status == "guide_listing_match" or c.get("match_confidence") != "guide_listed"]
            if key in gaps:
                event["broadcast_gap"] = gaps[key]
        eligible = [event for event in eligible if not linking.replaced_by_sessions(event, guide_listed)]
        held = {taxonomy.classify(event).get("competition_id") for event in eligible if len(event.get("participants") or []) == 2}
        # Live sport listed in the guides that no event source has: private, never published.
        for event in guide_listed:
            try:
                local_day = datetime.fromisoformat(event["start_utc"]).astimezone(LONDON).date()
            except (ValueError, KeyError, TypeError):
                continue
            if london_today <= local_day <= london_today + timedelta(days=7):
                event = taxonomy.classify(event)
                teams.recall_crests(memory, [event])      # since 0.3.67: a match only the guides know has badges too
                if linking.general_listing(event, held):
                    event["general_listing"] = True
                eligible.append(event)
        self._measure_source_contribution(eligible, sources, guides)
        today = linking.build_today(eligible, now, use_saved_candidates=True)
        generated_at = now.isoformat(timespec="seconds")
        self.store.save_snapshots({
            "sports": {"schema_version": "0.3", "events": eligible, "sources": sources,
                       "generated_at": generated_at, "broadcast_status": "not_verified"},
            "sports-public": {"schema_version": "0.3", "events": eligible_public, "approved": approved,
                              "generated_at": generated_at},
            "today": today,
            "epg": {"schema_version": "0.3", "generated_at": generated_at, "sources": guides,
                    "note": "Private source-specific schedules; publication rights not cleared"},
            "guide-map": {"generated_at": generated_at, "guides": guide_map,
                          "service_aliases": dict(sorted(service_aliases.items())),
                          "service_names": self._service_names(dictionary_document, service_aliases, links)},
        })
        # Observations folded into this snapshot are no longer "since the last full feed"; keep only newer ones.
        self._prune_live_observations(now)

    def _service_names(self, dictionary_document, service_aliases, links):
        """Spellings a TV can find a linked channel by (spellings.py). A channel once linked keeps its row, so that the
        published file does not change with every day's matches."""
        before = ((self.store.snapshot("guide-map") or {}).get("data") or {}).get("service_names") or []
        linked = {str(c.get("canonical_channel_id") or "") for _status, found in links.values() for c in found}
        try:
            return spellings.service_rows(dictionary_document, service_aliases,
                                          linked | {str(row["id"]) for row in before})
        except (KeyError, TypeError, ValueError, AttributeError):
            return before                                     # a damaged dictionary must not stop a collection

    def _guide_sources(self, conf, summaries, include_programmes, now=None):
        """Coverage summaries for every enabled guide (appended to ``summaries``) and, when asked, a
        ``linking.GuideStream`` that loads one saved guide at a time as slim records (audit 15 Nov, C4)."""
        now = now or datetime.now(timezone.utc)
        names = []
        for name, enabled in conf["epg"].items():
            if not enabled:
                continue
            snapshots = self.store.read_snapshots(
                products=("epg-quality:" + name,), timestamps_only=("epg:" + name,))
            entry = snapshots.get("epg:" + name)
            if not entry:
                continue
            quality = snapshots.get("epg-quality:" + name)
            summary = quality["data"] if quality else {}
            if (quality is None or quality["updated_at"] != entry["updated_at"]
                    or "channels" not in summary or "valid_programmes" not in summary):
                entry = self.store.snapshot("epg:" + name)
                payload = entry["data"]
                channels, programmes = len(payload["channels"]), len(payload["programmes"])
                del payload
            else:
                channels, programmes = summary["channels"], summary["valid_programmes"]
            summaries.append({"id": name, "channels": channels, "programmes": programmes,
                "last_success": entry["updated_at"], "country": summary.get("country", "unknown"),
                "covered_24h": summary.get("full_coverage_channels", {}).get("24h", 0),
                "horizon_hours": summary.get("horizon_hours"),
                "unmatched": summary.get("unmatched_canonical_channels", 0),
                "recognised_services": len(summary.get("matched_canonical_channels", [])),
                "public_redistribution": False})
            names.append(name)
        if not include_programmes:
            return None
        return linking.GuideStream(names, lambda n: (self.store.snapshot("epg:" + n) or {}).get("data") or {}, now)

    def test_source(self, kind, name):
        """Probe the configured connection and reserve quota for each request.

        Never accept a user-supplied URL or echo credential-bearing errors.
        Test results do not replace last-good data or enable publication.
        """
        conf = self.store.config()
        if kind == "sports" and name in providers.SPORTS:
            _, _, key_name, limit = providers.SPORTS[name]
            if key_name and not conf["keys"].get(key_name):
                raise ValueError("Save this provider API key before testing")
            plan = self._plan(name, conf, datetime.now(LONDON).date())
            if not plan:
                raise ValueError("Select at least one provider option before testing")
            items = plan if name == "tennis_api" else plan[:1]
            outcomes = []
            successes = 0
            for item in items:
                try:
                    self._check_sport_backoff(name)
                    self.store.increment(name, limit)
                    self._pace(name)
                    raw = self._fetch_sport(name, item, item["url"])
                    if name.startswith("api_sports"):
                        error = providers.api_sports_error(json.loads(raw))
                        if error:
                            raise providers.ProviderRejected(error)
                    rows = item["decode"](raw)
                    successes += 1
                    result = f"successful ({len(rows)} events)"
                except QuotaExhausted as exc:
                    result = str(exc)
                except SAFE_ERRORS as exc:
                    result = ("local request budget exhausted" if str(exc) == "Configured daily call budget exhausted"
                              else _sports_failure(exc))
                    if getattr(exc, "status", None) == 429 or result == "Provider quota or rate limit":
                        self._defer_sport(name, exc)
                outcomes.append(f'{item["scope"]}: {result}')
            status = "test_ok" if successes == len(items) else "test_partial" if successes else "test_failed"
            detail = "; ".join(outcomes)
            self.store.job(name, status, detail)
            if len(items) == 1 and successes:
                return "%s connection successful (%d events returned; coverage not guaranteed)" % (name, len(rows))
            return f"{name} connection test: {detail}"
        if kind == "epg" and name in providers.EPG:
            _, url = providers.EPG[name]
            max_bytes, max_programmes = providers.EPG_LIMITS.get(name, providers.DEFAULT_EPG_LIMIT)
            try:
                self._reserve_epg(name)
                with providers.deadline_scope(providers.SOURCE_DEADLINE):
                    guide = providers.decode_xmltv(providers.fetch(url, max_bytes=max_bytes), name,
                                                   max_programmes=max_programmes)
                if not guide["programmes"]:
                    raise ValueError("Empty EPG programme list")
                now = datetime.now(timezone.utc)
                until = now + timedelta(days=1)
                if not any(datetime.fromisoformat(row["end_utc"]) > now
                           and datetime.fromisoformat(row["start_utc"]) < until for row in guide["programmes"]):
                    self.store.job(name, "test_failed", "No guide programmes cover the next 24 hours")
                    return "%s EPG test unsuccessful; no programmes in the next 24 hours" % name
                self.store.job(name, "test_ok", "EPG parsed, %d programme records (no stored changes)" % len(guide["programmes"]))
                return "%s EPG connection successful (%d programmes)" % (name, len(guide["programmes"]))
            except QuotaExhausted as exc:
                self.store.job(name, "test_deferred", str(exc))
                return f"{name} EPG test deferred: {exc}"
            except (ValueError, RuntimeError, TimeoutError, OSError, EOFError, ET.ParseError, zlib.error) as exc:
                self.store.job(name, "test_failed", _guide_failure(exc))
                return "%s EPG test unsuccessful; see Diagnostics" % name
        raise ValueError("Unknown provider")

    def start_collection(self, scope="both", *, scheduled=False):
        if scope not in COLLECTION_SCOPES:
            raise ValueError("Unknown refresh scope")
        # Reserve the job slot before threading: multiple UI presses must not
        # incorrectly report that additional refreshes have been scheduled.
        if not self._busy.acquire(blocking=False):
            return False
        def worker():
            try:
                self._collect_locked(scope, scheduled=scheduled)
            finally:
                self._busy.release()
        thread = threading.Thread(target=worker, name="sportsliveinfo-collect", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            self._busy.release()
            raise
        return True

    def run_scheduler(self):
        """Run from a daemon thread. DST-aware and no catch-up request storm."""
        failures = 0
        while not self._scheduler_stop.wait(10):
            try:
                self._scheduler_tick()
                failures = 0
                health.tick(self.store)   # stall alerting; swallows its own errors
            except Exception as exc:  # a locked/full database must not kill scheduling for good
                failures += 1
                LOGGER.exception("Scheduler tick failed")
                if failures in (1, 10, 100):
                    try:
                        self.store.job("scheduler", "error", "%s (repeat %d); scheduler still running" % (type(exc).__name__, failures))
                    except Exception:
                        pass

    def _scheduler_tick(self):
        self.store._put("scheduler_heartbeat", utcnow())
        conf = self.store.config()
        if not conf["setup_complete"]:
            return
        local = datetime.now(LONDON)
        key = local.strftime("%Y-%m-%d %H:%M")
        if local.strftime("%H:%M") in conf.get("schedule", []):
            if self.store.claim_scheduler_slot(key):
                if not self.start_collection(scheduled=True):
                    # Worker already running: allow a retry within this minute.
                    self.store.release_scheduler_slot(key)
        self._live_tick(conf, local)
        self._publish_retry_tick(conf)
        self._selfcheck_tick(conf, local)
        self._highlights_tick(conf, local)
        self._season_rounds_tick(conf, local)

    @staticmethod
    def _minutes_to_slot(conf, local):
        """(minutes until the next scheduled collection, minutes since the last one)."""
        minute = local.hour * 60 + local.minute
        slots = [int(s[:2]) * 60 + int(s[3:]) for s in conf.get("schedule", [])] or [minute + 720]
        return min((s - minute) % 1440 for s in slots), min((minute - s) % 1440 for s in slots)

    def _in_background(self, name, work):
        """Run ``work`` on its own thread while nothing else collects. False when something else is running."""
        if not self._busy.acquire(blocking=False):
            return False

        def worker():
            try:
                publish = work()
            except Exception:
                LOGGER.exception("%s failed", name)
                publish = None
            finally:
                self._busy.release()
            if publish:
                publish()
        try:
            threading.Thread(target=worker, name="sportsliveinfo-" + name, daemon=True).start()
        except RuntimeError:
            self._busy.release()
            return False
        return True

    def _selfcheck_tick(self, conf, local):
        """Look for gaps the last collection left and repair them (selfcheck.py)."""
        now = datetime.now(timezone.utc)
        ahead, since = self._minutes_to_slot(conf, local)
        if selfcheck.enabled(conf) and ahead > selfcheck.SLOT_GUARD and since > LIVE_SLOT_GUARD and selfcheck.due(self.store, now):
            self._in_background("selfcheck", lambda: self._publish_repair if selfcheck.run(self) else None)

    def _publish_repair(self):
        conf = self.store.config()
        github = conf["github"]
        if github.get("enabled") and github.get("auto_publish") and conf.get("publication_approvals"):
            self._publish_job("repair")

    def _highlights_tick(self, conf, local):
        """Read the official highlights channels that are due (highlights.py); private feed only."""
        ahead, since = self._minutes_to_slot(conf, local)
        if (highlights.active(conf) and min(ahead, since) > LIVE_SLOT_GUARD
                and highlights.due(self.store, datetime.now(timezone.utc))):
            self._in_background("highlights", lambda: self._publish_highlights if highlights.collect(self) else None)

    def _season_rounds_tick(self, conf, local):
        """Read a few rounds of the lower leagues (season_rounds.py), clear of the scheduled collections."""
        ahead, since = self._minutes_to_slot(conf, local)
        if (season_rounds.active(conf) and ahead > selfcheck.SLOT_GUARD and since > LIVE_SLOT_GUARD
                and season_rounds.due(self.store, datetime.now(timezone.utc))):
            self._in_background("season_rounds", lambda: self._publish_repair if season_rounds.collect(self) else None)

    def _publish_highlights(self):
        """Only the private feed carries highlights, so only it is published."""
        if not self.store.config()["github"].get("auto_publish"):
            return
        try:
            self.publish_private()
        except (ValueError, RuntimeError, OSError) as exc:
            LOGGER.warning("Private feed publication failed (highlights): %s", str(exc)[:300])
            self.store.job("private_publisher", "failed", str(exc)[:300])

    def _publish_retry_tick(self, conf):
        """Retry a publication that failed for a transient GitHub reason (see PUBLISH_RETRYABLE)."""
        status = self.store._get("publish_status") or {}
        retry = self.store._get("publish_retry") or {}
        if not publish_retryable(status):
            if retry:
                self.store._put("publish_retry", {})
            return
        github = conf["github"]
        if not (github.get("enabled") and github.get("auto_publish") and conf.get("publication_approvals")):
            return
        count = retry.get("count", 0)
        if status.get("trigger") != "retry" and str(retry.get("last", "")) < str(status.get("at", "")):
            count = 0                      # a new failure from a normal publication starts a new series
        if count >= PUBLISH_RETRY_MAX:
            return
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(status["at"]) < PUBLISH_RETRY_INTERVAL:
                return
        except (KeyError, TypeError, ValueError):
            return
        if not self._busy.acquire(blocking=False):
            return
        self.store._put("publish_retry", {"count": count + 1, "last": utcnow()})

        def worker():
            try:
                self._publish_job("retry")
            finally:
                self._busy.release()
        try:
            threading.Thread(target=worker, name="sportsliveinfo-publish-retry", daemon=True).start()
        except RuntimeError:
            self._busy.release()

    # ---- live-status lane -------------------------------------------------
    @staticmethod
    def live_lane_enabled(conf):
        """Switchable (config ``live_status``, default on) and only with an API-Sports key and product enabled."""
        return bool(conf.get("live_status", True) and conf["keys"].get("api_sports")
                    and any(conf["sports"].get(name) for name in LIVE_PRODUCTS))

    def _live_pass_due(self, conf, now):
        """The lane should run now: its normal interval has passed, a priority match's board is due at the pace the
        remaining calls allow, or a line-up or full-time read should not wait. Never within LIVE_PASS_FLOOR."""
        try:
            gap = now - datetime.fromisoformat((self.store._get("live_lane") or {})["last_run"])
        except (KeyError, TypeError, ValueError):
            return True
        if gap < LIVE_PASS_FLOOR or gap >= LIVE_INTERVAL:
            return gap >= LIVE_INTERVAL
        pace, matches = match_details.pace(self, conf, now)
        board = self._live_last_call("api_sports")           # a pass for line-ups does not put the next board off
        return bool(pace.playing and conf["sports"].get("api_sports")
                    and (board is None or now - board >= timedelta(minutes=pace.board))
                    or match_details.waiting(self, conf, now, pace, matches))

    def _live_pass(self, now=None):
        """Live boards, then final results, then match details. The number of changes worth publishing."""
        self._tls.live_tick = True
        when, changed = () if now is None else (now,), 0
        try:
            changed = self.live_lane(*when)
        except Exception:
            LOGGER.exception("Live status lane failed")
            self.store.job("live_status", "failed", "Unexpected error; previous statuses kept")
        try:
            changed += self.settle_pass(*when)
        except Exception:
            LOGGER.exception("Settle pass failed")
        try:
            changed += match_details.collect(self, *when)
        except Exception:
            LOGGER.exception("Match detail pass failed")
        self._tls.live_tick = False
        return changed

    def _live_tick(self, conf, local):
        if not self.live_lane_enabled(conf) or not self._live_pass_due(conf, datetime.now(timezone.utc)):
            return
        minute = local.hour * 60 + local.minute
        for slot in conf.get("schedule", []):
            gap = abs(minute - (int(slot[:2]) * 60 + int(slot[3:])))
            if min(gap, 1440 - gap) <= LIVE_SLOT_GUARD:
                return                     # leave the scheduled refresh its slot
        if not self._busy.acquire(blocking=False):
            return

        def worker():
            try:
                changed = self._live_pass()
            finally:
                self._busy.release()
            if changed:
                self._publish_live()
        try:
            threading.Thread(target=worker, name="sportsliveinfo-live", daemon=True).start()
        except RuntimeError:
            self._busy.release()

    def _publish_live(self):
        """Publish after a status change, under the same conditions as automatic publication after a collection.
        Content addressing means only the small live asset and the manifests are new files."""
        conf = self.store.config()
        github = conf["github"]
        if github.get("enabled") and github.get("auto_publish") and conf.get("publication_approvals"):
            self._publish_job("live")

    def _live_priority(self, conf, now):
        """(a priority match is in play now, football live calls priority matches still need today)."""
        if not conf["sports"].get("api_sports"):
            return False, 0
        pace, _ = match_details.pace(self, conf, now)
        boards = math.ceil(timedelta(minutes=pace.board_minutes) / LIVE_PRIORITY_INTERVAL)
        return pace.playing, min(LIVE_PRIORITY_MAX_HELD, boards + pace.owed_api)

    def supplier_room(self, name, now):
        """Requests a supplier still allows today: this app's own daily limit, and the count the supplier last sent when
        its day has not ended since. RapidAPI's day starts when the subscription did, not at midnight."""
        room = providers.SPORTS[name][3] - self.store.usage().get(name, 0)
        seen = self.store._get("supplier_left:" + name) or {}
        if str(seen.get("until") or "") > now.isoformat(timespec="seconds"):
            room = min(room, seen.get("left", 0) - SUPPLIER_MARGIN)
        return max(0, room)

    def highlightly_match(self, match_id, counter):
        """One football match from Highlightly, counted against its daily limit and ``counter``. Raw answer."""
        name = "highlightly"
        limit = providers.SPORTS[name][3]
        self._check_sport_backoff(name)
        try:
            self.store.increment(name, limit)
        except RuntimeError as exc:
            raise QuotaExhausted(str(exc)) from None
        self.store.increment(counter, limit)
        self._pace(name)
        item = {"headers": {"x-rapidapi-key": self.store.config()["keys"].get(name, ""),
                            "x-rapidapi-host": providers.HIGHLIGHTLY_RAPIDAPI_HOST}, "max_bytes": 1_000_000}
        return self._fetch_sport(name, item, "%s/football/matches/%s" % (providers.HIGHLIGHTLY_BASE_URL, match_id))

    def _live_candidates(self, conf, now, observations):
        """{product: [(event, [source event ids])]} for collected events between start and expected end.

        Each event dict carries ``_live_tier`` ('core' or 'extra', the tier the feed publishes) and ``_live_active``
        (its latest known status is live, or it kicked off within the last LIVE_INTERVAL)."""
        snapshot = self.store.snapshot("sports")
        events = ((snapshot or {}).get("data") or {}).get("events") or []
        found = {}
        products = [name for name in LIVE_PRODUCTS if conf["sports"].get(name)]
        for event in events:
            if (event.get("origin") == "guide_listing"
                    or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS):
                continue
            try:
                start, end = datetime.fromisoformat(event["start_utc"].replace("Z", "+00:00")), linking.expected_end(event)
            except (KeyError, TypeError, ValueError):
                continue
            if not start <= now <= end + linking.LIVE_END_GRACE:
                continue
            ids = event.get("source_events") or [event.get("id")]
            seen = [observations[sid] for sid in ids if isinstance(observations.get(sid), dict)] + [event]
            latest = max(seen, key=lambda o: str(o.get("status_observed_at") or ""))
            if latest.get("status_normalized") in ("finished", "postponed", "cancelled"):
                continue
            tagged = None
            for name in products:
                prefix = name.replace("_", "-") + ":"
                mine = [sid for sid in ids if isinstance(sid, str) and sid.startswith(prefix)]
                if mine:
                    if tagged is None:
                        classified = event if "category_id" in event else taxonomy.classify(event)
                        tagged = dict(event, _live_tier=feed.event_tier(classified),
                                      _live_active=(latest.get("status_normalized") == "live"
                                                    or now - start <= LIVE_INTERVAL))
                    found.setdefault(name, []).append((tagged, mine))
        return found

    def _live_last_call(self, name):
        try:
            return datetime.fromisoformat(self.store._get("live_last_call:" + name))
        except (TypeError, ValueError):
            return None

    def _record_live_counters(self, now, counters):
        """Per-product live counters for today (UTC) for the Scheduler page and the health report: calls used and the
        limit, the last live call, core and extra candidates, and whether the budget ran out while core events were in
        play. Replaced when the UTC day changes."""
        day = now.date().isoformat()
        state = self.store._get("live_budget") or {}
        products = dict(state.get("products") or {}) if state.get("day") == day else {}
        for name, row in counters.items():
            products[name] = row
        if counters or state.get("day") != day:
            self.store._put("live_budget", {"day": day, "updated_at": now.isoformat(timespec="seconds"),
                                            "products": products})

    def live_lane(self, now=None):
        """One pass of the live-status lane; returns the number of status observations that changed.

        Never touches the day assets: observations go to ``live_observations`` (keyed by source event id), which
        the feed publishes as the small ``live`` asset and the next materialisation folds into the events."""
        now = now or datetime.now(timezone.utc)
        conf = self.store.config()
        stamp = now.isoformat(timespec="seconds")
        if not conf["setup_complete"] or not self.live_lane_enabled(conf):
            return 0
        stored = self.store._get("live_observations") or {}
        observations = dict(stored.get("events") or {})
        candidates = self._live_candidates(conf, now, observations)
        calls, changed, notes, info, counters = 0, 0, [], [], {}
        priority, held = self._live_priority(conf, now)
        board_every = timedelta(minutes=match_details.pace(self, conf, now)[0].board)
        score_sources = feed.score_approvals(conf)      # empty (kill switch): scores are neither read nor stored
        for name, rows in sorted(candidates.items()):
            _, base, key_name, daily_limit = providers.SPORTS[name]
            unsupported = self.store._get("live_unsupported:" + name) or ""
            if unsupported > stamp:
                notes.append("%s: live board refused earlier; retry after %s" % (name, unsupported[:16]))
                continue
            window = self._plan_window(name)
            if window and not window[0] <= 0 <= window[1]:
                notes.append("%s: today is outside the provider plan's dates" % name)
                continue
            core = [row for row in rows if row[0]["_live_tier"] == "core"]
            tiers = {"core": len(core), "extra": len(rows) - len(core)}
            usage = self.store.usage()
            last_call = self._live_last_call(name)
            ok, reason, detail = live_allowance(now, daily_limit, usage.get("live:" + name, 0), usage.get(name, 0),
                                                last_call, any(row[0]["_live_active"] for row in core))
            counters[name] = dict(detail, used=usage.get("live:" + name, 0), total_used=usage.get(name, 0),
                                  limit=detail["budget"], core=tiers["core"], extra=tiers["extra"],
                                  last_call=last_call.isoformat(timespec="seconds") if last_call else None,
                                  exhausted=reason == "exhausted" and bool(core), reason=reason)
            # The faster cadence is for football only. A scheduled pass may also run early, for a line-up or a full-time
            # read; then every board keeps its own interval.
            early = getattr(self._tls, "live_tick", False)
            every = board_every if priority and name == "api_sports" else LIVE_INTERVAL
            if (last_call and now - last_call < every - LIVE_BACKOFF_SLACK
                    and (early or priority and name != "api_sports")):
                info.append("%s: next read at its normal interval" % name)
                continue
            if (priority and name == "api_sports" and not ok
                    and (str(reason).startswith("backoff") or reason == "evening_reserve")):
                ok = True                      # the pace already leaves the evening's matches their calls
            if (not priority and name == "api_sports" and ok and core
                    and detail["budget"] - usage.get("live:" + name, 0) <= held):
                notes.append("%s: %d live calls kept for today's Premier League and Champions League matches" % (name, held))
                continue
            if not core:
                # Extra-tier events never trigger a board read (CA-09); they ride along when core events cause one.
                info.append("%s: only extra-tier events in play (%d); no live call" % (name, tiers["extra"]))
                continue
            if not ok:
                notes.append({"exhausted": "%s: daily live budget (%d) used" % (name, detail["budget"]),
                              "evening_reserve": "%s: live calls kept for the evening (from %02d:00 UTC)" % (name, LIVE_EVENING_START),
                              "backoff_spacing": "%s: live budget low, polling every %d minutes" % (
                                  name, LIVE_BACKOFF_INTERVAL.total_seconds() // 60),
                              "backoff_idle": "%s: live budget low, no core event live" % name}[reason])
                continue
            if name == "api_sports":
                decode = match_details.decode      # the same events, plus any goals and cards the board carries
            else:
                decode = partial(providers.api_sports_games_events, source_id=name, sport=providers.API_SPORTS_SPORT[name])
            item = dict(url=base + "?" + urllib.parse.urlencode({"live": "all"}),
                        headers={"x-apisports-key": conf["keys"].get(key_name, "")}, scope="live", decode=decode,
                        max_bytes=7_000_000)
            try:
                self._check_sport_backoff(name)
                try:
                    self.store.increment("live:" + name, detail["budget"])
                except RuntimeError:
                    notes.append("%s: daily live budget (%d) used" % (name, detail["budget"]))
                    counters[name].update(exhausted=True, reason="exhausted")
                    continue
                self.store._put("live_last_call:" + name, stamp)
                counters[name].update(used=counters[name]["used"] + 1, last_call=stamp)
                board = {row["id"]: row for row in self._request(name, item, daily_limit)}
                calls += 1
                if name == match_details.SOURCE and match_details.enabled(conf):
                    changed += match_details.absorb(self.store, board, now)
            except QuotaExhausted as exc:
                notes.append("%s: %s" % (name, str(exc)[:80]))
                continue
            except providers.PlanWindow as exc:
                self._learn_plan_window(name, exc, now.astimezone(LONDON).date())
                notes.append("%s: today is outside the provider plan's dates" % name)
                continue
            except SAFE_ERRORS as exc:
                reason = _sports_failure(exc)
                if getattr(exc, "status", None) == 429 or reason == "Provider quota or rate limit":
                    self._defer_sport(name, exc)
                elif reason in ("Provider plan or season restriction", "Provider rejected the requested scope"):
                    self.store._put("live_unsupported:" + name,
                                    (now + timedelta(days=LIVE_UNSUPPORTED_DAYS)).isoformat(timespec="seconds"))
                notes.append("%s: %s" % (name, reason))
                continue
            for event, ids in rows:
                for sid in ids:
                    previous = observations.get(sid)
                    score = None
                    if sid in board:
                        status, raw = board[sid]["status_normalized"], str(board[sid].get("status") or "")[:20]
                        if name in score_sources:
                            score = board[sid].get("score")
                    else:
                        before = (previous or event).get("status_normalized")
                        if before != "live":
                            continue           # not on the board and not known live: nothing new to say
                        status, raw = "unknown", "left the live board"   # finished? abandoned? not claimed
                    if previous and previous.get("status_normalized") == status:
                        try:
                            # A changed score is news at once (it republishes the live asset); otherwise an unchanged
                            # status is only re-confirmed every LIVE_REFRESH.
                            if (previous.get("score") == score
                                    and now - datetime.fromisoformat(previous["status_observed_at"]) < LIVE_REFRESH):
                                continue       # unchanged and recently confirmed: no new asset
                        except (KeyError, TypeError, ValueError):
                            pass
                    elif not previous and status == event.get("status_normalized") and status != "live":
                        continue
                    observations[sid] = {"status": raw, "status_normalized": status, "status_observed_at": stamp}
                    if score:
                        observations[sid]["score"] = score
                    changed += 1
        # A stored "live" nobody re-confirmed within LIVE_MAX_AGE becomes "unknown" (no API call), so the lane
        # republishes and a published "live" cannot outlive its evidence (readers already ignore it after LIVE_MAX_AGE).
        for sid, obs in observations.items():
            try:
                stale = (obs.get("status_normalized") == "live"
                         and now - datetime.fromisoformat(obs["status_observed_at"]) > feed.LIVE_MAX_AGE)
            except (KeyError, TypeError, ValueError, AttributeError):
                stale = False
            if stale:
                observations[sid] = {"status": "stale live expired", "status_normalized": "unknown",
                                     "status_observed_at": stamp}
                changed += 1
        cutoff = (now - LIVE_RETAIN).isoformat()
        observations = {k: v for k, v in observations.items() if str(v.get("status_observed_at", "")) >= cutoff}
        if changed or observations != (stored.get("events") or {}):
            self.store._put("live_observations", {"events": observations, "updated_at": stamp})
        in_play = sum(len(rows) for rows in candidates.values())
        summary = "%d events in play; %d live calls; %d status changes" % (in_play, calls, changed)
        if notes or info:
            summary += "; " + "; ".join((notes + info)[:3])
        self._record_live_counters(now, counters)
        self.store._put("live_lane", {"last_run": stamp, "in_play": in_play, "calls": calls, "changed": changed,
                                      "summary": summary[:300]})
        if candidates or notes:
            self.store.job("live_status", "ok" if not notes else "partial", summary)
        return changed

    def _settle_candidates(self, conf, now, observations):
        """{product: {london_day: [(event, [source event ids])]}} for events past expected end + grace (and within
        SETTLE_WINDOW of that) whose latest known status is not final."""
        snapshot = self.store.snapshot("sports")
        events = ((snapshot or {}).get("data") or {}).get("events") or []
        found = {}
        products = [name for name in LIVE_PRODUCTS if conf["sports"].get(name)]
        for event in events:
            if (event.get("origin") == "guide_listing"
                    or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS):
                continue
            try:
                start = datetime.fromisoformat(event["start_utc"])
                due = linking.expected_end(event) + linking.LIVE_END_GRACE
            except (KeyError, TypeError, ValueError):
                continue
            if not due < now <= due + SETTLE_WINDOW:
                continue
            ids = event.get("source_events") or [event.get("id")]
            seen = [observations[sid] for sid in ids if isinstance(observations.get(sid), dict)] + [event]
            latest = max(seen, key=lambda o: str(o.get("status_observed_at") or ""))
            if latest.get("status_normalized") in SETTLE_FINAL:
                continue
            day = start.astimezone(LONDON).date()
            for name in products:
                prefix = name.replace("_", "-") + ":"
                mine = [sid for sid in ids if isinstance(sid, str) and sid.startswith(prefix)]
                if mine:
                    found.setdefault(name, {}).setdefault(day, []).append((event, mine))
        return found

    def settle_pass(self, now=None):
        """Read the provider's explicit final status for events that ended and are still not final; returns the number
        of observations written.

        At most one ``date=`` call per product per SETTLE_INTERVAL (oldest unsettled London day first), at most
        SETTLE_DAILY_BUDGET a day (counter ``settle:<product>``), never into the product's reserve. Only an explicit
        finished/postponed/cancelled status is stored: absence from the response, or any other status, says nothing."""
        now = now or datetime.now(timezone.utc)
        conf = self.store.config()
        stamp = now.isoformat(timespec="seconds")
        if not conf["setup_complete"] or not self.live_lane_enabled(conf):
            return 0
        stored = self.store._get("live_observations") or {}
        observations = dict(stored.get("events") or {})
        candidates = self._settle_candidates(conf, now, observations)
        if not candidates:
            return 0
        today = now.astimezone(LONDON).date()
        calls, changed, notes = 0, 0, []
        score_sources = feed.score_approvals(conf)
        for name, days in sorted(candidates.items()):
            _, base, key_name, daily_limit = providers.SPORTS[name]
            last = self.store._get("settle_last:" + name) or ""
            try:
                if now - datetime.fromisoformat(last) < SETTLE_INTERVAL:
                    continue
            except (TypeError, ValueError):
                pass
            day = min(days)
            window = self._plan_window(name)
            if window and not window[0] <= (day - today).days <= window[1]:
                notes.append("%s: %s is outside the provider plan's dates" % (name, day))
                continue
            # The live lane is capped by its own budget (daily_limit - LIVE_RESERVE), which leaves this pass its calls, so
            # only the product's hard daily limit stops it (it used to stop at daily_limit - LIVE_RESERVE, which the
            # larger live budget would now reach every evening).
            if self.store.usage().get(name, 0) >= daily_limit:
                notes.append("%s: remaining calls kept for scheduled refreshes" % name)
                continue
            if name == "api_sports":
                decode = providers.api_sports_events
            else:
                decode = partial(providers.api_sports_games_events, source_id=name, sport=providers.API_SPORTS_SPORT[name])
            query = urllib.parse.urlencode({"date": day.isoformat(), "timezone": "Europe/London"})
            item = dict(url=base + "?" + query, headers={"x-apisports-key": conf["keys"].get(key_name, "")},
                        scope="settle:" + day.isoformat(), decode=decode, max_bytes=7_000_000)
            try:
                self._check_sport_backoff(name)
                try:
                    self.store.increment("settle:" + name, SETTLE_DAILY_BUDGET)
                except RuntimeError:
                    notes.append("%s: daily settle budget (%d) used" % (name, SETTLE_DAILY_BUDGET))
                    continue
                self.store._put("settle_last:" + name, stamp)
                board = {row["id"]: row for row in self._request(name, item, daily_limit)}
                calls += 1
            except QuotaExhausted as exc:
                notes.append("%s: %s" % (name, str(exc)[:80]))
                continue
            except providers.PlanWindow as exc:
                self._learn_plan_window(name, exc, today)
                notes.append("%s: %s is outside the provider plan's dates" % (name, day))
                continue
            except SAFE_ERRORS as exc:
                reason = _sports_failure(exc)
                if getattr(exc, "status", None) == 429 or reason == "Provider quota or rate limit":
                    self._defer_sport(name, exc)
                notes.append("%s: %s" % (name, reason))
                continue
            for _, ids in days[day]:
                for sid in ids:
                    row = board.get(sid)
                    status = (row or {}).get("status_normalized")
                    if status not in SETTLE_FINAL:
                        continue               # still in progress, or not listed: never claimed finished
                    previous = observations.get(sid)
                    score = row.get("score") if name in score_sources and status == "finished" else None
                    if previous and previous.get("status_normalized") == status and (
                            score is None or previous.get("score") == score):
                        continue
                    observations[sid] = {"status": str(row.get("status") or "")[:20], "status_normalized": status,
                                         "status_observed_at": stamp}
                    if score:
                        observations[sid]["score"] = score     # the final score, read with the final status
                    changed += 1
        if changed:
            self.store._put("live_observations", {"events": observations, "updated_at": stamp})
        unsettled = sum(len(rows) for days in candidates.values() for rows in days.values())
        summary = "%d unsettled events; %d settle calls; %d settled" % (unsettled, calls, changed)
        if notes:
            summary += "; " + "; ".join(notes[:3])
        self.store._put("settle_lane", {"last_run": stamp, "unsettled": unsettled, "calls": calls, "changed": changed,
                                        "summary": summary[:300]})
        return changed

    def _prune_live_observations(self, now):
        stored = self.store._get("live_observations")
        if not stored:
            return
        cutoff = (now - LIVE_RETAIN).isoformat()
        kept = {k: v for k, v in (stored.get("events") or {}).items() if str(v.get("status_observed_at", "")) >= cutoff}
        if kept != stored.get("events"):
            self.store._put("live_observations", dict(stored, events=kept))

    def preview_feed(self, out_dir=None):
        """Build the full sli/1 feed locally (no upload) for inspection and B1G testing."""
        if not self._publish_lock.acquire(timeout=60):
            raise RuntimeError("A feed preview or publication is already running")
        try:
            return self._preview_feed(out_dir)
        except OSError as exc:
            raise RuntimeError("Could not write the feed preview (%s)" % type(exc).__name__) from None
        finally:
            self._publish_lock.release()

    def _preview_feed(self, out_dir=None):
        state = self.store._get("feed_state") or {}
        manifest, files = feed.build_feed(self.store, previous_revision=state.get("last_revision"))
        out = Path(out_dir or os.environ.get("SLI_DATA_DIR", "/data")) / "feed-preview"
        staging = out.with_name("feed-preview.tmp")
        shutil.rmtree(staging, ignore_errors=True)
        for path, data in (list(files.items())
                           + [("v1/manifest.json", feed._json(manifest)),
                              ("v1/head.json", feed._json(feed.head_document(manifest)))]):
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        shutil.rmtree(out, ignore_errors=True)
        staging.rename(out)
        summary = {"revision": manifest["revision"], "generated_at": manifest["generated_at"],
                   "assets": len(manifest["assets"]), "bytes": sum(a["bytes"] for a in manifest["assets"]),
                   "coverage": manifest["coverage"], "notices": manifest["notices"]}
        self.store._put("feed_preview", summary)
        self.store.job("publisher", "preview", "Feed %s built locally: %d assets" % (manifest["revision"], len(manifest["assets"])))
        return manifest

    def _private_target(self, conf=None):
        """(owner, repository, branch, token) of the private feed; the token is the saved GitHub token."""
        conf = conf or self.store.config()
        target, public = conf.get("private_feed") or {}, conf["github"]
        owner, repository, branch = (target.get(k, "") for k in ("owner", "repository", "branch"))
        if (owner.casefold(), repository.casefold()) == (public.get("owner", "").casefold(),
                                                         public.get("repository", "").casefold()):
            raise ValueError("The private feed needs its own repository, not the public feed repository")
        return owner, repository, branch, public.get("token", "")

    def test_github_destination(self, private=False):
        """Read-only check that the saved fine-grained token reaches its target.

        A GET does not prove Contents:write. This intentionally never commits,
        modifies repository settings, or attempts to publish unlicensed data.
        The private feed target must be a private repository; the public one public.
        """
        if private:
            owner, repository, branch, token = self._private_target()
        else:
            target = self.store.config()["github"]
            owner, repository, branch, token = (target.get(k, "") for k in
                                                ("owner", "repository", "branch", "token"))
        if not token:
            raise ValueError("Save your GitHub token first, then run Test Connection")
        try:
            validate_github_target(owner, repository, branch)
        except ValueError:
            raise ValueError("Save a valid GitHub owner, repository and branch first") from None
        url = "https://api.github.com/repos/%s/%s" % (owner, repository)
        headers = {"Authorization": "Bearer " + token,
                   "Accept": "application/vnd.github+json",
                   "User-Agent": "SportsLiveInfo/0.3"}
        try:
            req = urllib.request.Request(url, headers=headers)
            with _github_open(req, timeout=12) as response:
                info = json.loads(response.read(64_000))
            if info.get("full_name", "").casefold() != (owner + "/" + repository).casefold():
                raise ValueError("GitHub returned a different repository")
            if private and info.get("private") is not True:
                raise ValueError("The private feed destination must be a PRIVATE repository; make it private on GitHub first")
            if not private and info.get("private") is not False:
                raise ValueError("The feed destination must be a public repository")
            perms = info.get("permissions")
            if isinstance(perms, dict) and perms.get("push") is False:
                raise ValueError("Token appears to lack repository write permission; select Contents: Read and write")
            ref = urllib.request.Request(
                url + "/git/ref/heads/" + urllib.parse.quote(branch, safe=""),
                headers=headers)
            with _github_open(ref, timeout=12) as response:
                branch_info = json.loads(response.read(64_000))
            if branch_info.get("ref") != "refs/heads/" + branch:
                raise ValueError("GitHub did not confirm the requested feed branch")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise ValueError("GitHub rejected the saved token (401); check or regenerate it") from None
            if exc.code == 403:
                raise ValueError("GitHub denied access (403); check token repository selection, permissions or expiry") from None
            if exc.code == 404:
                raise ValueError("Feed repository or branch was not found (404); check owner, repository and branch") from None
            raise ValueError("GitHub connection returned HTTP %d" % exc.code) from None
        except (TimeoutError, urllib.error.URLError, OSError):
            raise ValueError("Could not reach GitHub; check internet access and try again") from None
        except (TypeError, KeyError, AttributeError, json.JSONDecodeError):
            raise ValueError("GitHub returned an unexpected response") from None
        # Write probe: an unreferenced blob proves Contents:write without adding
        # a commit or a file to any branch (GitHub garbage-collects it). Read-only
        # tokens previously passed this test and then failed only at publication.
        try:
            probe = urllib.request.Request(
                url + "/git/blobs", method="POST",
                data=json.dumps({"content": "SportsLiveInfo write-access check", "encoding": "utf-8"}).encode(),
                headers=dict(headers, **{"Content-Type": "application/json"}))
            with _github_open(probe, timeout=12) as response:
                if not json.loads(response.read(64_000)).get("sha"):
                    raise ValueError("GitHub returned an unexpected response to the write check")
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                raise ValueError("The token can read %s/%s but cannot write to it (HTTP %d). On GitHub edit the token: "
                                 "Repository access must include %s, and Repository permissions > Contents must be "
                                 "Read and write. Then save the new token here." % (owner, repository, exc.code, repository)) from None
            if exc.code == 401:
                raise ValueError("GitHub rejected the saved token (401); check or regenerate it") from None
            raise ValueError("GitHub write check returned HTTP %d" % exc.code) from None
        except (TimeoutError, urllib.error.URLError, OSError):
            raise ValueError("Could not reach GitHub for the write check; try again") from None
        except (TypeError, AttributeError, json.JSONDecodeError):
            raise ValueError("GitHub returned an unexpected response to the write check") from None
        if private:
            return ("GitHub token authenticated, private feed repository confirmed private, branch readable and "
                    "write access confirmed (no commit or file was created).")
        return ("GitHub token authenticated, public feed branch readable and write access confirmed "
                "(no commit or file was created). Publishing still requires approved sources.")

    # ---- Owner channel-list coverage (local only; nothing here is ever published) ----------
    def import_lineup(self, text):
        """Store the owner's channel list (M3U or text) locally; stream URLs are discarded while reading."""
        entries = coverage.parse_lineup(text)
        if not entries:
            raise ValueError("No channels found in that file (expected an M3U playlist or one channel per line)")
        self.store.save_snapshot(coverage.LINEUP_PRODUCT, {"entries": entries, "imported_at": utcnow()})
        LOGGER.info("Channel list imported locally (%d entries)", len(entries))
        self.start_coverage(survey=False)
        return len(entries)

    def delete_lineup(self):
        self.store.save_snapshots({coverage.LINEUP_PRODUCT: {"entries": []}, coverage.REPORT_PRODUCT: {},
                                   coverage.TV_EXPORT_PRODUCT: {"rows": []}, coverage.COMPARISON_PRODUCT: {}})

    def import_tv_export(self, text):
        """Store B1G's per-channel export (local CSV from the TV) and compare it with SportsLiveInfo's result."""
        rows = coverage.parse_tv_export(text)
        if not rows:
            raise ValueError("That B1G export has no channels")
        self.store.save_snapshot(coverage.TV_EXPORT_PRODUCT, {"rows": rows, "imported_at": utcnow()})
        LOGGER.info("B1G channel export imported locally (%d rows)", len(rows))
        self.start_coverage(survey=False)
        return len(rows)

    def delete_tv_export(self):
        self.store.save_snapshots({coverage.TV_EXPORT_PRODUCT: {"rows": []}, coverage.COMPARISON_PRODUCT: {}})

    def start_coverage(self, survey=False):
        """Rebuild the coverage report (and first survey every guide when asked) in the background."""
        with self._publish_start:
            thread = self._test_threads.get("coverage")
            if thread is not None and thread.is_alive():
                return False
            self.store._put("coverage:status", {"state": "running", "at": utcnow(),
                                                "message": "Surveying guides" if survey else "Building report"})
            thread = threading.Thread(target=self._coverage_job, args=(survey,), name="sportsliveinfo-coverage",
                                      daemon=True)
            self._test_threads["coverage"] = thread
            thread.start()
        return True

    def _coverage_job(self, survey):
        try:
            surveyed = self._survey_guides() if survey else None
            self._build_coverage()
            message = "Report ready" + ("; %d guides surveyed" % surveyed if surveyed is not None else "")
            self.store._put("coverage:status", {"state": "done", "at": utcnow(), "message": message})
        except Exception as exc:
            LOGGER.exception("Coverage job failed")
            self.store._put("coverage:status", {"state": "failed", "at": utcnow(),
                                                "message": "Failed (%s); see the App log" % type(exc).__name__})

    def _survey_guides(self):
        """Download every catalogue guide not enabled (at most once a day each) and keep a compact
        channel index: ids, names, programme counts. Programmes themselves are not kept."""
        enabled = {n for n, on in self.store.config()["epg"].items() if on}
        done = 0
        for name, (_label, url) in providers.EPG.items():
            if name in enabled:
                continue
            previous = self.store.snapshot(coverage.SURVEY_PREFIX + name)
            if previous and previous.get("updated_at", "") > (datetime.now(timezone.utc) - timedelta(hours=20)).isoformat():
                continue
            self.store._put("coverage:status", {"state": "running", "at": utcnow(),
                                                "message": "Surveying guides: %s (%d done)" % (name, done)})
            max_bytes, max_programmes = providers.EPG_LIMITS.get(name, providers.DEFAULT_EPG_LIMIT)
            try:
                self._reserve_epg(name)
                with providers.deadline_scope(providers.SOURCE_DEADLINE):
                    guide = providers.decode_xmltv(providers.fetch(url, max_bytes=max_bytes), name,
                                                   max_programmes=max_programmes)
                index = coverage.guide_index(name, guide)
                index["status"] = "ok"
                del guide
            except QuotaExhausted as exc:
                index = {"source_id": name, "status": "deferred", "reason": str(exc)[:200], "channels": {},
                         "programmes": {}}
            except Exception as exc:   # one unreachable guide never stops the survey
                reason = (_guide_failure(exc) if isinstance(exc, (ValueError, RuntimeError, TimeoutError))
                          else type(exc).__name__)
                index = {"source_id": name, "status": "failed", "reason": reason[:200], "channels": {},
                         "programmes": {}}
            self.store.save_snapshot(coverage.SURVEY_PREFIX + name, index)
            done += 1
        return done

    def _build_coverage(self):
        lineup = (self.store.snapshot(coverage.LINEUP_PRODUCT) or {}).get("data") or {}
        if not lineup.get("entries"):
            self.store.save_snapshot(coverage.REPORT_PRODUCT, {})
            return
        config = self.store.config()
        enabled_indexes, surveyed_indexes = [], []
        for name in providers.EPG:
            if config["epg"].get(name):
                snapshot = self.store.snapshot("epg:" + name)
                if snapshot and snapshot.get("data"):
                    enabled_indexes.append(coverage.guide_index(name, snapshot["data"]))
            else:
                snapshot = self.store.snapshot(coverage.SURVEY_PREFIX + name)
                if snapshot and (snapshot.get("data") or {}).get("status") == "ok":
                    surveyed_indexes.append(snapshot["data"])
        dictionary_snapshot = self.store.snapshot("channel-dictionary")
        document = ((dictionary_snapshot or {}).get("data") or {}).get("document")
        report = coverage.build_report(lineup["entries"], dictionary_document=document,
                                       enabled_indexes=enabled_indexes, surveyed_indexes=surveyed_indexes,
                                       now=datetime.now(timezone.utc))
        report["built_at"] = utcnow()
        report["dictionary"] = bool(document)
        self.store.save_snapshot(coverage.REPORT_PRODUCT, report)
        tv_export = (self.store.snapshot(coverage.TV_EXPORT_PRODUCT) or {}).get("data") or {}
        if tv_export.get("rows"):
            # The TV sees the published dictionary and guide map, so compare against exactly those.
            published = feed.dictionary_document(self.store, config)
            resolver = dictionary.Resolver(published) if published else None
            comparison = coverage.compare_tv_export(lineup["entries"], tv_export["rows"], resolver=resolver,
                                                    guide_map=feed.guide_map_document(self.store),
                                                    now=datetime.now(timezone.utc))
            comparison["built_at"] = utcnow()
            self.store.save_snapshot(coverage.COMPARISON_PRODUCT, comparison)

    def start_connection_test(self, private=False, pictures=False):
        """Run the GitHub connection test in the background; False if one for this target is running.

        The test makes up to three GitHub requests. Inside the Ingress request, a slow
        network or Home Assistant remote access could drop the connection before the
        answer arrived, so the result was never seen. The page and App log show it instead.
        """
        target = "pictures" if pictures else "private" if private else "public"
        with self._publish_start:
            thread = self._test_threads.get(target)
            if thread is not None and thread.is_alive():
                return False
            self._set_test_status(target, "running", "Connection test in progress")
            thread = threading.Thread(target=self._connection_test_job, args=(private, pictures),
                                      name="sportsliveinfo-test-" + target, daemon=True)
            self._test_threads[target] = thread
            thread.start()
        return True

    def _set_test_status(self, target, state, message):
        self.store._put("connection_test:" + target, {"state": state, "message": str(message)[:300], "at": utcnow()})

    def _connection_test_job(self, private, pictures=False):
        target = "pictures" if pictures else "private" if private else "public"
        label = "pictures" if pictures else target + " feed"
        try:
            message = picture_list.test_connection(self.store.config()) if pictures else self.test_github_destination(private=private)
            state = "succeeded"
            LOGGER.info("GitHub connection test (%s) succeeded: %s", label, message)
        except (ValueError, RuntimeError, OSError) as exc:
            message, state = str(exc)[:300], "failed"
            LOGGER.warning("GitHub connection test (%s) failed: %s", label, message)
        except Exception as exc:
            LOGGER.exception("GitHub connection test (%s) failed", label)
            message, state = "Unexpected %s; see the App log" % type(exc).__name__, "failed"
        self._set_test_status(target, state, message)

    def start_publish(self):
        """Start a manual publication in the background; False if one is already running.

        Publishing takes tens of seconds (feed build plus a dozen GitHub API
        calls). Running it inside the Ingress request left the browser waiting
        with no feedback, invited repeated clicks, and lost the failure reason
        when the browser gave up before the redirect.
        """
        with self._publish_start:
            if self._publish_thread is not None and self._publish_thread.is_alive():
                return False
            self._set_publish_status("running", "Publication in progress", "manual")
            thread = threading.Thread(target=self._publish_job, args=("manual",),
                                      name="sportsliveinfo-publish", daemon=True)
            self._publish_thread = thread
            try:
                thread.start()
            except RuntimeError:
                self._publish_thread = None
                self._set_publish_status("failed", "Could not start the publisher thread", "manual")
                raise
        return True

    def publishing_active(self):
        thread = self._publish_thread
        return thread is not None and thread.is_alive()

    def _set_publish_status(self, state, message, trigger):
        self.store._put("publish_status", {"state": state, "message": str(message)[:300],
                                           "trigger": trigger, "at": utcnow()})

    def _publish_job(self, trigger):
        """Run one publication and always record its outcome (Diagnostics, Publishing page, App log)."""
        LOGGER.info("Feed publication started (%s)", trigger)
        self._tls.trigger = trigger          # lets the growth ledger tell live-lane commits from the others
        self._set_publish_status("running", "Publication in progress", trigger)
        conf = self.store.config()
        private_note = ""
        if (conf.get("private_feed") or {}).get("enabled"):
            # The private feed never blocks or changes the public one, and vice versa.
            try:
                private_revision = self.publish_private()
                private_note = "; private feed %s %s" % (
                    private_revision, "unchanged" if self._private_outcome == "unchanged" else "committed")
                LOGGER.info("Private feed publication finished (%s): %s", trigger, private_revision)
            except (ValueError, RuntimeError, OSError) as exc:
                private_note = "; private feed failed: %s" % str(exc)[:200]
                LOGGER.warning("Private feed publication failed (%s): %s", trigger, str(exc)[:300])
                self.store.job("private_publisher", "failed", str(exc)[:300])
            if not conf["github"].get("enabled"):
                state = "failed" if "failed" in private_note else "succeeded"
                self._set_publish_status(state, private_note.lstrip("; ").capitalize(), trigger)
                return None
        try:
            revision = self.publish() if trigger == "manual" else self.publish(allow_regression=False)
        except PublishRegression as exc:
            message = "Automatic publish refused: %s; the previous feed stays live. Publish manually to override" % exc
            _failed_srcs = (getattr(exc, "details", None) or {}).get("failed_epg_sources")
            if _failed_srcs:
                message += " (failed EPG: %s)" % ", ".join(_failed_srcs[:6])
            LOGGER.warning("Feed publication refused (%s): %s", trigger, message)
            self.store.job("publisher", "blocked", message)
            gate = {"blocked_at": utcnow(), "reason": str(exc)[:200], "trigger": trigger}
            gate.update(getattr(exc, "details", None) or {})
            self.store._put("publish_gate", gate)
            self._set_publish_status("failed", message + private_note, trigger)
            return None
        except (ValueError, RuntimeError, OSError) as exc:
            message = str(exc)[:300]
            LOGGER.warning("Feed publication failed (%s): %s", trigger, message)
            self.store.job("publisher", "failed", message)
            self._set_publish_status("failed", message + private_note, trigger)
            return None
        except Exception as exc:
            LOGGER.exception("Feed publication failed (%s)", trigger)
            message = "Unexpected %s; see the App log" % type(exc).__name__
            self.store.job("publisher", "failed", message)
            self._set_publish_status("failed", message, trigger)
            return None
        if self._publish_outcome == "unchanged":
            message = "Feed %s is already live and unchanged; nothing to commit" % revision
        else:
            message = "Feed %s committed to GitHub" % revision
        LOGGER.info("Feed publication finished (%s): %s", trigger, message)
        self._set_publish_status("failed" if "failed" in private_note else "succeeded", message + private_note, trigger)
        return revision

    def publish(self, allow_regression=True):
        """Publish the sli/1 feed in ONE atomic commit; EPG programme text is never copied.

        ``allow_regression=False`` (automatic publication) refuses a feed that lost more than
        ``PUBLISH_REGRESSION_THRESHOLD`` of its events or corroborated bindings against the published one.

        Disabled by default. Events appear only for sources whose public
        redistribution licence has been explicitly approved.
        """
        if not self._publish_lock.acquire(timeout=120):
            raise RuntimeError("Another feed publication is already running")
        try:
            return self._publish() if allow_regression else self._publish(False)
        finally:
            self._publish_lock.release()

    def publish_private(self):
        """Publish the owner's private personal-use feed (all events + guide-listed live sport)."""
        if not self._publish_lock.acquire(timeout=120):
            raise RuntimeError("Another feed publication is already running")
        try:
            return self._publish_private()
        finally:
            self._publish_lock.release()

    def _publish_private(self):
        conf = self.store.config()
        self._private_outcome = None
        if not conf["setup_complete"]:
            raise ValueError("Finish first-run setup (Sources page) before publishing")
        if not (conf.get("private_feed") or {}).get("enabled"):
            raise ValueError("Tick Enable private feed and save its settings first")
        if not self.store.snapshot("sports"):
            raise ValueError("No valid sports snapshot yet")
        owner, repository, branch, token = self._private_target(conf)
        if not owner or not repository or not branch or not token:
            raise ValueError("Private feed repository or GitHub token incomplete")
        validate_github_target(owner, repository, branch)
        state = self.store._get("private_feed_state") or {"revisions": []}
        report = {}
        manifest, files = feed.build_feed(self.store, previous_revision=state.get("last_revision"), private=True,
                                          report=report)
        self.store._put(picture_list.GAPS_KEY, dict(report.get("picture_gaps") or {}, at=utcnow()))
        def commit(manifest, files):
            return self._commit_feed(owner, repository, branch, token, manifest, files, state,
                                     "private_feed_state", "private_publisher", "SportsLiveInfo private feed", private=True)
        try:
            outcome, revision = commit(manifest, files)
        except RuntimeError as exc:
            # The guide files are by far the largest upload. When one fails, the matches must still reach the TVs.
            if "uploading feed files" not in str(exc) or guide_supplement.KIND not in manifest["capabilities"]:
                raise
            self.store.job("private_publisher", "retry", "Guide files not uploaded; publishing the feed without them")
            outcome, revision = commit(*feed.build_feed(self.store, previous_revision=state.get("last_revision"), private=True,
                                                        guides=False))
        self._private_outcome = outcome
        return revision

    def _publish(self, allow_regression=True):
        conf = self.store.config()
        target = conf["github"]
        self._publish_outcome = None
        if not conf["setup_complete"]:
            raise ValueError("Finish first-run setup (Sources page) before publishing")
        if not target.get("enabled"):
            raise ValueError("Tick Enable publishing and save the GitHub settings first")
        # No approval is supplied by default; the app cannot invent redistribution rights.
        if not conf.get("publication_approvals"):
            raise ValueError("No sport source has an approved public redistribution licence")
        if not self.store.snapshot("sports"):
            raise ValueError("No valid sports snapshot yet")
        owner, repository, branch, token = (target.get(n, "") for n in ("owner", "repository", "branch", "token"))
        if not owner or not repository or not branch or not token:
            raise ValueError("GitHub destination/token incomplete")
        validate_github_target(owner, repository, branch)
        state = self.store._get("feed_state") or {"revisions": []}
        manifest, files = feed.build_feed(self.store, previous_revision=state.get("last_revision"))
        if not allow_regression and manifest["revision"] != state.get("last_revision"):
            reason = publish_regression(state.get("stats"), manifest, files)
            if reason:
                compared = publish_comparison(state.get("stats"), manifest, files)
                events = compared.get("events", (None, None, "", ""))
                bindings = compared.get("corroborated_bindings", (None, None, "", ""))
                failure = PublishRegression(reason)
                _failed_epg = []
                for _r in self.store.recent_jobs(60):
                    if _r["state"] in ("failed", "coverage_collapse") and _r["provider"] in providers.EPG:
                        _failed_epg.append(_r["provider"])
                    elif _r["provider"] == "collector" and _r["state"] not in ("deferred",):
                        break
                failure.details = {"events_before": events[0], "events_after": events[1],
                                   "bindings_before": bindings[0], "bindings_after": bindings[1],
                                   "failed_epg_sources": _failed_epg[:10]}
                raise failure
        outcome, revision = self._commit_feed(owner, repository, branch, token, manifest, files, state,
                                              "feed_state", "publisher", "SportsLiveInfo feed", private=False)
        self._publish_outcome = outcome
        return revision

    def _commit_feed(self, owner, repository, branch, token, manifest, files, state, state_key, job, label, private):
        """One atomic commit with revision retention; returns (outcome, revision)."""
        revision = manifest["revision"]
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(state.get("published_at") or "")
        except (TypeError, ValueError):
            age = timedelta(days=999)
        # Republish an unchanged revision only to renew the manifest's expiry
        # (48 h) before TVs would wrongly treat a static-but-healthy feed as stale.
        if revision == state.get("last_revision") and age < timedelta(hours=24):
            self.store.job(job, "unchanged", "Feed revision %s already published" % revision)
            return "unchanged", revision
        state["revisions"] = [h for h in state["revisions"] if h["revision"] != revision]
        live_before = {p for h in state["revisions"] for p in h["assets"]}
        uploads = {p: d for p, d in files.items() if p not in live_before}
        manifest_bytes = feed._json(manifest)
        uploads["%s/manifests/%s.json" % (feed.ROOT, revision)] = manifest_bytes
        uploads["%s/manifest.json" % feed.ROOT] = manifest_bytes
        # v1/head.json: a tiny always-current pointer (revision/format/generated_at) so readers can
        # poll/ETag one small file and refetch the manifest only when either changes (generated_at also
        # moves when an unchanged revision is republished to renew its expiry). Kept out
        # of `files`/`required` on purpose — those are deduped against live_before and tracked for
        # retention/deletion, which would stop head.json from updating; as a plain upload it is
        # rewritten on every real commit. Not a manifest-listed asset.
        uploads["%s/head.json" % feed.ROOT] = feed._json(feed.head_document(manifest))
        history = state["revisions"] + [{"revision": revision, "assets": sorted(files)}]
        keep, drop = history[-FEED_RETAIN:], history[:-FEED_RETAIN]
        live_after = {p for h in keep for p in h["assets"]}
        deletions = sorted({p for h in drop for p in h["assets"]} - live_after)
        kept_ids = {h["revision"] for h in keep}
        deletions += ["%s/manifests/%s.json" % (feed.ROOT, h["revision"]) for h in drop if h["revision"] not in kept_ids]
        commit = self._github_commit(owner, repository, branch, token, uploads, deletions,
                                     "%s %s (%d events)" % (label, revision, manifest["coverage"]["events"]),
                                     required=files, private=private)
        self.store._put(state_key, {"last_revision": revision, "revisions": keep, "published_at": utcnow(),
                                    "stats": publish_stats(manifest, files)})
        if not private:
            try:    # C10: one ledger entry per history commit; the health report alerts when the budget is exceeded
                now = datetime.now(timezone.utc)
                ledger = feed.growth_record((self.store._get("feed_growth") or {}).get("ledger"), utcnow(),
                                            sum(len(d) for d in uploads.values()), len(uploads),
                                            live=getattr(self._tls, "trigger", None) == "live")
                self.store._put("feed_growth", {"ledger": ledger, "report": feed.growth_report(ledger, now)})
            except Exception:
                LOGGER.warning("Feed growth ledger not updated")
        self.store.job(job, "submitted", "Feed %s committed atomically (%d new files, %d removed); verify the static endpoint" % (
            revision, len(uploads), len(deletions)))
        if private:
            self._trim_private_history(owner, repository, branch, token, commit)
        return "committed", revision

    def _trim_private_history(self, owner, repository, branch, token, commit):
        """Once a day, drop the old copies from the PRIVATE feed's history (owner's request, 1 January 2027): every file ever sent
        stays in a repository's history, and the guide files would add hundreds of MB a month. What the TVs read is untouched.
        Never the public feed, never the picture repository, and never a reason for a publication to fail."""
        try:
            conf = self.store.config()
            if conf.get("trim_private_history", True) is not True or not isinstance(commit, str) or not commit:
                return
            here = (owner + "/" + repository).casefold()
            others = [conf.get(key) or {} for key in ("github", "pictures")]
            if here in {("%s/%s" % (o.get("owner") or owner, o.get("repository"))).casefold() for o in others if o.get("repository")}:
                return
            last = (self.store._get(HISTORY_KEY) or {}).get("at") or ""
            if last > (datetime.now(timezone.utc) - timedelta(hours=23)).isoformat():
                return
            self.store._put(HISTORY_KEY, {"at": utcnow()})            # also after a refusal: one try a day
            result = self._github_trim(owner, repository, branch, token, commit)
            self.store.job("private_history", "ok" if result == "trimmed" else "skipped", {
                "trimmed": "Old copies removed from the private feed's history; GitHub frees the space in its own time",
                "nothing": "The private feed's history has no old copies",
                "moved": "The private feed changed meanwhile; its history is left alone until tomorrow"}[result])
        except Exception as exc:
            LOGGER.warning("Private feed history not trimmed (%s)", type(exc).__name__)
            self.store.job("private_history", "failed", (str(exc) if isinstance(exc, RuntimeError) else
                           "Unexpected %s" % type(exc).__name__) + "; the feed itself is published")

    @staticmethod
    def _github_trim(owner, repository, branch, token, expected):
        """Replace the branch's history by one commit with exactly the files it has now. Only while ``expected``, the commit just
        made here, is still the newest one: anything somebody else added in between stays as it is."""
        api = Engine._github_api(owner, repository, token)
        info = api("GET", "", step="checking the repository")
        if (not isinstance(info, dict) or info.get("private") is not True
                or str(info.get("full_name", "")).casefold() != (owner + "/" + repository).casefold()):
            raise RuntimeError("The private feed repository could not be confirmed as private; its history is unchanged")
        ref = urllib.parse.quote(branch, safe="")
        newest = lambda: api("GET", "/git/ref/heads/" + ref, step="reading the feed branch")["object"]["sha"]
        try:
            if newest() != expected:
                return "moved"
            current = api("GET", "/git/commits/" + expected, step="reading the latest commit")
            if not current["parents"]:
                return "nothing"
            alone = api("POST", "/git/commits", {"message": str(current["message"]) + "\n\nOlder copies removed from the history.",
                                                 "tree": current["tree"]["sha"], "parents": []}, step="creating the commit")
            if alone["tree"]["sha"] != current["tree"]["sha"]:
                raise RuntimeError("GitHub returned an unexpected repository response")
            if newest() != expected:
                return "moved"
            api("PATCH", "/git/refs/heads/" + ref, {"sha": alone["sha"], "force": True}, step="moving the feed branch")
        except (KeyError, TypeError):
            raise RuntimeError("GitHub returned an unexpected repository response") from None
        return "trimmed"

    @staticmethod
    def _github_api(owner, repository, token):
        """A caller for one repository's GitHub API, with retries: ``api(method, path, body=None, step="request")``."""
        base = "https://api.github.com/repos/%s/%s" % (owner, repository)

        def api(method, path, body=None, step="request"):
            req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                                                  "User-Agent": "SportsLiveInfo/0.3", "Content-Type": "application/json"})
            timeout = github_timeout(len(req.data or b""))
            for attempt, delay in enumerate(tuple(GITHUB_RETRY_DELAYS) + (None,)):
                try:
                    with _github_open(req, timeout=timeout) as res:
                        return json.loads(res.read(20_000_000))
                except urllib.error.HTTPError as exc:
                    if method == "PATCH" and exc.code in (409, 422):
                        raise RuntimeError("Feed branch changed during publication; publish again") from None
                    if exc.code not in GITHUB_RETRY_STATUS or delay is None:
                        raise RuntimeError(_github_failure(step, exc)) from None
                except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                    if delay is None:
                        reason = re.sub(r"[^\w .,:;()/-]", "", str(getattr(exc, "reason", "") or exc))[:80].strip()
                        raise RuntimeError("Could not reach GitHub while %s (%s%s, %d attempts); publish again" % (
                            step, type(exc).__name__, ": " + reason if reason else "", attempt + 1)) from None
                LOGGER.info("GitHub request while %s failed; retrying in %ss", step, delay)
                time.sleep(delay)
        return api

    @staticmethod
    def _github_commit(owner, repository, branch, token, uploads, deletions, message, required=None, private=None):
        """Single commit via the Git Data API: readers never see a manifest without its assets.

        The remote tree is the source of truth: any referenced asset missing
        remotely (reset repo, restored HA backup) is uploaded, and only paths that
        actually exist are deleted, so a stale local ledger cannot break publishing.
        """
        api = Engine._github_api(owner, repository, token)
        # Re-check the destination on every publish, not only in the connection test: a private feed (every collected
        # event and guide-derived listings) must never land in a repository that was made public or mistyped since.
        if private is not None:
            info = api("GET", "", step="checking the repository")
            if not isinstance(info, dict) or str(info.get("full_name", "")).casefold() != (owner + "/" + repository).casefold():
                raise RuntimeError("GitHub returned a different repository; nothing was published")
            if private and info.get("private") is not True:
                raise RuntimeError("The private feed repository is not private on GitHub; nothing was published")
            if not private and info.get("private") is not False:
                raise RuntimeError("The public feed repository is not public on GitHub; nothing was published")
        quoted = urllib.parse.quote(branch, safe="")
        try:
            head = api("GET", "/git/ref/heads/" + quoted, step="reading the feed branch")["object"]["sha"]
            base_tree = api("GET", "/git/commits/" + head, step="reading the latest commit")["tree"]["sha"]
            remote = api("GET", "/git/trees/%s?recursive=1" % base_tree, step="reading the repository files")
            existing = None if remote.get("truncated") else {e["path"] for e in remote.get("tree", []) if e.get("type") == "blob"}
        except (KeyError, TypeError):
            raise RuntimeError("GitHub returned an unexpected repository response") from None
        uploads = dict(uploads)
        if existing is not None:
            for path, data in (required or {}).items():
                if path not in existing:
                    uploads.setdefault(path, data)
            deletions = [path for path in deletions if path in existing and path not in uploads]
        tree = [{"path": path, "mode": "100644", "type": "blob",
                 "sha": api("POST", "/git/blobs", {"content": base64.b64encode(data).decode(), "encoding": "base64"},
                            step="uploading feed files")["sha"]}
                for path, data in sorted(uploads.items())]
        tree += [{"path": path, "mode": "100644", "type": "blob", "sha": None} for path in deletions]
        new_tree = api("POST", "/git/trees", {"base_tree": base_tree, "tree": tree}, step="building the commit tree")["sha"]
        commit = api("POST", "/git/commits", {"message": message, "tree": new_tree, "parents": [head]},
                     step="creating the commit")["sha"]
        api("PATCH", "/git/refs/heads/" + quoted, {"sha": commit, "force": False}, step="moving the feed branch")
        return commit
