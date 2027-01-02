"""Versioned, data-driven public feed (format sli/1) for read-only B1G clients.

Design rules that let SportsLiveInfo improvements reach the TVs without a B1G
release:
* Everything a reader needs to classify, order, label and match is DATA
  (taxonomy, channel registry, families, guide catalogue, display policy).
* Assets are content-addressed (path contains the SHA-256 prefix); unchanged
  assets keep their path so readers download only what changed.
* Minor versions only ADD optional fields/assets/enum values. Readers ignore
  unknown fields and map unknown enum values to documented fallbacks.
* Time-relative state (live now) is never baked in; readers compute it from
  start/expected end and the time each status was observed (live_state_rule),
  so an old feed never shows a stale "LIVE".
* Events use a field WHITELIST; EPG programme text and EPG-derived candidates
  are never published.
"""
import hashlib
import json
import re
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import __version__, badges, club_channels, coverage, dictionary as channel_dictionary, guide_supplement, highlights, hints, link_report, linking, match_details, metadata, nations, picture_list, providers, result_tables, season_fixtures, season_rounds, spellings, standings, taxonomy, teams, us_stations, venue_art
from .guide import BARE_MARKET_CODES, CHANNEL_FAMILIES, COUNTRY_BY_SOURCE, MARKET_PREFIXES, NAME_MARKS, NAME_PREFIXES, REGIONAL_PARENTS, REGIONAL_RULES, SERVICES, SOURCE_ID_CROSSWALK

FORMAT_MAJOR, FORMAT_MINOR = 1, 6  # 1.1: optional `identity` asset; 1.2: optional `dictionary` asset;
# 1.3: optional event `broadcast_links` (owner decision D8); 1.4: dictionary `regions`, `group_markets`,
# `country_tags` and the 0.3.18 lookup rules (country tag, callsign, transliteration, successor, own-market suffix);
# 1.5: optional `guide_map` asset (what each guide channel is);
# 1.6: event `status_observed_at`, `expected_end_utc` and `tier`; optional `live` and `events_extra:<date>` assets;
# broadcast link status `guide_corroborated` (contract agreed 15 Nov 2026);
# 1.7 (published only while config `score_approvals` is non-empty): optional `score` on events and live rows
# 1.8 (only while config `publish_sports_browse` is true): optional sports_catalog and browse:<date> assets;
# participant_entity_ids / competition_entity_id fields
ROOT = "v1"
# B1G refuses any asset above this size (SliFeedContract.MAX_ASSET_BYTES, sized for 32-bit Fire TV sticks).
# An optional asset over it is not published; a required one fails the build loudly.
MAX_READER_ASSET_BYTES = 8 * 1024 * 1024
# Asset size budget (audit 15 Nov, C10). Deployed TVs refuse an asset over MAX_READER_ASSET_BYTES, so a document that
# could grow past it is published as parts. A notice and a health incident appear at 80% of the cap, long before
# anything is dropped; parts are cut at 75% so a part itself never raises the alert.
ASSET_ALERT_FRACTION = 0.8
PART_TARGET_FRACTION = 0.75


def part_target_bytes():
    return int(MAX_READER_ASSET_BYTES * PART_TARGET_FRACTION)
LONDON = ZoneInfo("Europe/London")

EVENT_FIELDS = (
    "id", "sport", "sport_label", "category_id", "category_label", "category_priority", "competition", "competition_id",
    "competition_country", "event_type", "session", "match_type", "day_number", "weight_class", "title", "participants",
    "participants_short", "season", "start_utc", "end_utc", "start_precision", "status_normalized", "round", "stage",
    "venue", "circuit_id",
    "country", "tags", "sources", "fixture_confidence", "corroboration", "start_conflict", "broadcast_verified",
    "status_observed_at", "expected_end_utc", "tier", "participant_crests",
)
# Optional metadata computed centrally (metadata.py, contract 4.3); never copied from the internal record.
EVENT_FIELDS = EVENT_FIELDS + metadata.EVENT_FIELDS
# The minutes in these reader rules come from linking.LIVE_MAX_AGE, so the text can never disagree with
# compatibility.live_max_age_minutes (0.3.32 raised it to 70 while the text still said 45).
_LIVE_MAX_AGE_MINUTES = int(linking.LIVE_MAX_AGE.total_seconds() // 60)
LIVE_STATE_RULE = ("status_normalized == 'live' is trusted only when status_observed_at is at most %d minutes old AND "
                   "start_utc <= now <= expected_end_utc + 30 minutes. Otherwise treat it as unknown and fall back to the "
                   "clock (start..expected_end) shown as 'should be on now', never 'LIVE'." % _LIVE_MAX_AGE_MINUTES)
FEATURED_TAGS = sorted(linking.FEATURED_TAGS)

# 1.7 (optional, capability "scores"): event and live-row `score`. Published only for the sources listed in config
# `score_approvals` (fresh-install default: the football pair; an empty list is the kill switch). With none the feed is
# byte-identical to 1.6 and still says sli/1.6.
FORMAT_MINOR_SCORES = 7
FORMAT_MINOR_BROWSE = 8
SCORE_RULE = ("score.home is the score of participants[0] and score.away the score of participants[1], whatever their "
              "home or away role; a reader that cannot pair a score with exactly two participants ignores it. period is one "
              "of 1H HT 2H ET PEN FT AET Q1-Q4 P1-P3 OT or null; there is no minute. events:<date> rows carry the final "
              "score of a finished event only; the live asset carries the live score (status live, show it only while "
              "LIVE holds, never after live_until_utc) and a final score read after the event. score.source is the "
              "SportsLiveInfo source id and score.observed_at when it was read. A score is absent when uncertain; "
              "absent means unknown, never 0-0. Disabled by omitting compatibility.scores.")


def score_approvals(conf):
    """Source ids whose scores may be published: the owner's ``score_approvals`` limited to eligible sources.
    Empty by default, which turns every score code path off."""
    return frozenset(conf.get("score_approvals") or []) & frozenset(providers.SCORE_ELIGIBLE)


def _source_of_event_id(event_id):
    """API-Sports ids look like ``api-sports-rugby:123``: the source id is the prefix with underscores."""
    return str(event_id).split(":", 1)[0].replace("-", "_")


def published_score(event, candidates, approved, status, *, final_only, min_observed=None):
    """The ``score`` object to publish for ``event`` (feed 1.7), or None.

    ``candidates`` are scores already re-expressed in the event's participants order (``linking._group_scores``) with
    ``source``, ``observed_at`` and the ``status`` they were read with. Only approved sources, only the sports in
    ``providers.SCORE_SPORTS``, only events with exactly two participants, and only a candidate read with the same
    status the event publishes (a live score never rides on a finished event, or the reverse). Final scores of
    different sources that disagree publish nothing."""
    if (not approved or event.get("sport") not in providers.SCORE_SPORTS or status not in ("live", "finished")
            or (final_only and status != "finished") or len(event.get("participants") or []) != 2):
        return None
    pool = []
    for c in candidates or ():
        if (not isinstance(c, dict) or c.get("source") not in approved or c.get("status") != status
                or not isinstance(c.get("home"), int) or not isinstance(c.get("away"), int)):
            continue
        observed = _z(c.get("observed_at"))
        if not observed or (min_observed and observed < min_observed):
            continue
        if providers.SCORE_ELIGIBLE[c["source"]] == "final" and status != "finished":
            continue
        pool.append(dict(c, observed_at=observed))
    if not pool:
        return None
    if len({(c["home"], c["away"]) for c in pool}) > 1 and status == "finished":
        return None
    best = max(pool, key=lambda c: (c["observed_at"], c["source"]))
    periods = {c.get("period") for c in pool if (c["home"], c["away"]) == (best["home"], best["away"])}
    period = best.get("period") if len(periods) == 1 and best.get("period") in providers.SCORE_PERIODS else None
    return {"home": best["home"], "away": best["away"], "period": period, "observed_at": best["observed_at"],
            "source": best["source"]}

# Tiered public "today" (contract sli/1.6 §3). Core: named competitions, internationals, featured nations, PPV, the
# main non-football sports, and football leagues and cups of the UK, Ireland and France. Everything else (mostly
# low-tier football elsewhere) is "extra" and published in the optional events_extra:<date> assets.
CORE_SPORTS = frozenset({"motorsport", "rugby_union", "rugby_league", "rugby", "cricket", "tennis", "golf", "darts",
                         "snooker", "boxing", "mma", "horse_racing"})
CORE_FOOTBALL_COUNTRIES = frozenset({"england", "scotland", "wales", "northern ireland", "ireland", "republic of ireland",
                                     "united kingdom", "great britain", "uk", "france"})
_YOUTH = re.compile(r"\b(?:u ?1[5-9]|u ?2[0-3]|under ?(?:1[5-9]|2[0-3])|youth|reserves?|academy|development|"
                    r"premier league 2|professional development)\b")


# Tennis is core only for the top of the sport (owner decision 20 Nov 2026, CA-17): Grand Slams, ATP/WTA main tour
# (250, 500, 1000, Finals), Davis Cup, Billie Jean King Cup, United Cup and the Olympics. ITF, Challenger, UTR,
# WTA 125, exhibitions and any tour the taxonomy cannot name go to the extra tier.
_TENNIS_CORE_IDS = frozenset({"tennis.australian_open", "tennis.roland_garros", "tennis.wimbledon", "tennis.us_open",
                              "tennis.tour_finals", "tennis.davis_cup", "tennis.bjk_cup", "tennis.united_cup",
                              "tennis.atp_tour", "tennis.wta_tour"})
_TENNIS_MINOR = re.compile(r"\b(?:itf|challenger|utr|futures|wta 125|exhibition|junior|juniors|wheelchair|legends|"
                           r"m\d{2,3}|w\d{2,3})\b")
_TENNIS_OLYMPICS = re.compile(r"\bolympic")


def tennis_tier(event):
    name = taxonomy.norm(event.get("competition"))
    if _TENNIS_MINOR.search(name):
        return "extra"
    if event.get("competition_id") in _TENNIS_CORE_IDS or _TENNIS_OLYMPICS.search(name):
        return "core"
    return "extra"


def tennis_lapsed(event, at):
    """True for a tennis row that is not live and has no final status although it is past expected end + settle grace."""
    if event.get("sport") != "tennis" or event.get("status_normalized") in ("live", "finished", "postponed", "cancelled"):
        return False
    if event.get("start_precision") in UNCONFIRMED_START or not event.get("start_utc"):
        return False
    try:
        return at >= linking.expected_end(event) + LIVE_END_GRACE
    except (TypeError, ValueError):
        return False


def event_tier(event):
    """'core' or 'extra' (contract sli/1.6 §3)."""
    if event.get("general_listing"):
        return "extra"             # "NBA Basketball" beside the NBA's own matches (linking.general_listing)
    if event.get("origin") == "guide_listing":
        return "core"              # private feed: live sport the owner's guides list on a recognised channel
    if event.get("sport") == "tennis":
        return tennis_tier(event)
    if any(linking.channel_market(c["canonical_channel_id"]) == UK_MARKET and linking.is_curated_candidate(c)
           for c in event.get("broadcast_candidates") or [] if c.get("canonical_channel_id")):
        return "core"              # listed on a channel of the owner's own market: always worth showing
    category = event.get("category_id") or ""
    if event.get("sport") == "cricket" and not event.get("competition_id") and category.endswith(".other"):
        return "extra"             # domestic cricket nobody here can watch filled 40% of the core tier (22 Dec 2026)
    # A named taxonomy category (anything but "<sport>.other") covers named competitions, including the NFL, NBA, NHL
    # and MLB top leagues, the national-team categories and boxing PPV.
    if (event.get("competition_id") or (category and not category.endswith(".other"))
            or set(event.get("tags") or ()) & linking.FEATURED_TAGS or event.get("sport") in CORE_SPORTS):
        return "core"
    if (event.get("sport") == "football" and taxonomy.norm(event.get("competition_country")) in CORE_FOOTBALL_COUNTRIES
            and not _YOUTH.search(taxonomy.norm(event.get("competition")))):
        return "core"              # UK, Irish and French leagues and cups not named in the taxonomy (youth excepted)
    return "extra"


# Optional asset kind ``standings:<competition_id>`` (contract §4.6, capability "standings"), on by default (config
# ``publish_standings`` is the kill switch). Additive: no format minor change, readers ignore unknown assets.
STANDINGS_RULE = ("Take a competition's table only from its standings:<competition_id> asset, and only while the manifest "
                  "lists the capability standings and carries rights.standings with enabled true (otherwise show none "
                  "from the feed and drop any cached feed table). Show the table as complete only when table_complete is "
                  "true; teams < expected_teams (or a false table_complete) is a partial table. Do not show a table whose "
                  "observed_at is older than rights.standings.max_age_days. Show the attribution lines. Rows are in "
                  "position order within each group; group.name is null for a single league table (league phase "
                  "included) and the group's name for cup groups. Match rows to events by participant name, or by "
                  "participant_id (fd:<football-data team id>, as:<API-Sports team id>, tsdb:<TheSportsDB team id>). calculated "
                  "true: worked out from results, not taken from a source.")


SEASON_FIXTURES_RULE = ("fixtures:<competition_id> is a competition's whole season: every fixture to come and every result. Use "
                        "it for next match, last results and a club's list; the day assets stay the source for today's "
                        "state, channels and live scores. home or away is absent while a knockout side is not known. score "
                        "is home/away after 90 minutes; result may be present without it (extra time, penalties). Join to "
                        "events by season_ref, to tables by team id. clubs holds each club's form, home and away league "
                        "record and nearest last and next match ids. complete "
                        "false: rounds of this season are still being collected, so a missing match is not a cancelled one; "
                        "clubs is absent until every round played so far is held.")
MATCH_NAMES_RULE = ("To decide whether a guide programme is this event: join its title, subtitle and description; lower-case, "
                    "strip accents, write & as 'and', turn every other character that is not a letter or digit into a space. "
                    "It matches when the programme starts inside slot_hint and ends after start_utc, no match_names.exclude word is present, and at "
                    "least one spelling from each of the two match_names.sides is present as whole words. If two events "
                    "match one programme, link neither. Absent match_names: do not match by name.")
UK_TV_RULE = ("uk_tv.status: on_tv (channels are best first), may_be_on (listed, not confirmed), not_televised (UK 3 pm "
              "blackout), not_listed (UK guides cover the time and none lists it), unknown (too far ahead or no confirmed "
              "start). Only not_televised is a statement that nobody shows it.")


def standings_rights(docs):
    """``rights.standings``: master switch, attribution of every source actually used, and the maximum table age."""
    return {"enabled": True, "max_age_days": standings.MAX_AGE_DAYS,
            "sources": [{"source": src, "text": ATTRIBUTION[src][0], "licence": ATTRIBUTION[src][1]}
                        for src in sorted({d["source"] for d in docs}) if src in ATTRIBUTION]}


LIVE_MAX_AGE = linking.LIVE_MAX_AGE
LIVE_LANE_INTERVAL_MINUTES = 30       # must equal engine.LIVE_INTERVAL (0.3.32: 30 min); published in refresh.live_lane; applies only while events are in play
LIVE_PRIORITY_INTERVAL_MINUTES = 10   # must equal engine.LIVE_PRIORITY_INTERVAL
LIVE_QUIET_SLOT_GUARD_MINUTES = 3     # the lane stays quiet this long either side of a scheduled refresh
LIVE_END_GRACE = linking.LIVE_END_GRACE


def live_until(status, observed_at, start_utc, expected_end_utc):
    """``live_until_utc`` (contract sli/1.6, 0.3.24): the moment after which a reader stops showing this event as LIVE,
    computed here so readers compare one clock time instead of applying the rule themselves. None unless the status
    is live and was observed: min(observed + LIVE_MAX_AGE, expected end + 30 min), never before the start."""
    if status != "live":
        return None
    observed, start, end = _z(observed_at), _z(start_utc), _z(expected_end_utc)
    if not observed or not start or not end:
        return None
    parse = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))
    until = min(parse(observed) + LIVE_MAX_AGE, parse(end) + LIVE_END_GRACE)
    if until <= parse(start):
        return None
    return until.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _z(value):
    """ISO-8601 UTC with a trailing Z, or None."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# Display state (contract §4.5): decided here from the status, the clock and the observation time, so readers do not
# re-implement the clock rules. ``state_until_utc`` says when the published state expires.
DISPLAY_STATES = ("upcoming", "starting_soon", "live", "should_be_on", "finished", "postponed", "cancelled", "tbc")
STARTING_SOON = timedelta(minutes=30)
UNCONFIRMED_START = ("date_only", "time_tbc")
DISPLAY_STATE_RULE = (
    "display_state is computed by SportsLiveInfo (day assets: as of the collection that produced the event; live rows: "
    "as of their build); show it as published while now < state_until_utc (absent: until the status changes). Order: postponed, cancelled, finished (finished_at_utc when known); live while "
    "start_utc <= now < live_until_utc; tbc for date_only/time_tbc events; then the clock: upcoming until start_utc - "
    "30 min, starting_soon until start_utc, should_be_on until expected_end_utc + 30 min, then finished without "
    "finished_at_utc (probably finished). A reader past state_until_utc applies the same order with its own clock.")
HISTORY_RULE = (
    "window.history_from is the Europe/London day before today. The optional asset events:<history_from> (required "
    "false, tier core, same schema) carries that day's events with their last known status, including finished and, "
    "when approved and known, the final score; broadcast_links name the channels the guides listed. It is never in "
    "today. Older days are not published. Readers use it to recognise a replay of an event that already finished.")
TIME_PRECISION_RULE = (
    "start_precision date_only or time_tbc: start_utc is 00:00 Europe/London of that date (23:00Z in summer, 00:00Z in "
    "winter), never a clock time; show the date or 'time TBC', not the clock. expected_end_utc is then only the sport "
    "default after that placeholder and must not be shown.")


def _zdt(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_z(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else None


def london_midnight_utc(value):
    """00:00 Europe/London on the London date of ``value`` (ISO string), as an ISO string with +00:00; None if unparsable.
    Idempotent: the convention for date_only and time_tbc starts (contract §4.5)."""
    moment = _parse_z(value)
    if moment is None:
        return None
    day = moment.astimezone(LONDON).date()
    return datetime.combine(day, datetime.min.time(), LONDON).astimezone(timezone.utc).isoformat(timespec="seconds")


def display_state(row, at):
    """``{display_state, state_until_utc?, finished_at_utc?}`` for a published event row evaluated at ``at`` (aware
    datetime), or None when the row lacks what the rule needs. The one place the rule lives (DISPLAY_STATE_RULE)."""
    status = row.get("status_normalized") or "scheduled"
    start, end = _parse_z(row.get("start_utc")), _parse_z(row.get("expected_end_utc"))
    if status in ("postponed", "cancelled"):
        return {"display_state": status}
    if status == "finished":
        out = {"display_state": "finished"}
        observed = _parse_z(row.get("status_observed_at"))
        if observed:
            out["finished_at_utc"] = _zdt(observed)
        return out
    if start is None:
        return None
    until_live = _parse_z(row.get("live_until_utc"))
    if status == "live" and until_live and start <= at < until_live:
        return {"display_state": "live", "state_until_utc": _zdt(until_live)}
    if row.get("start_precision") in UNCONFIRMED_START:
        out = {"display_state": "tbc"}
        next_day = datetime.combine(start.astimezone(LONDON).date() + timedelta(days=1), datetime.min.time(), LONDON)
        if next_day > at:
            out["state_until_utc"] = _zdt(next_day)
        return out
    if end is None:
        return None
    soon, over = start - STARTING_SOON, end + LIVE_END_GRACE
    if at < soon:
        return {"display_state": "upcoming", "state_until_utc": _zdt(soon)}
    if at < start:
        return {"display_state": "starting_soon", "state_until_utc": _zdt(start)}
    if at < over:
        return {"display_state": "should_be_on", "state_until_utc": _zdt(over)}
    return {"display_state": "finished"}


# B1G SportsPriorityStore groups. New taxonomy sports map to a group here; a
# group B1G has never seen is appended to the user's order by the reader.
B1G_PRIORITY_GROUP = {
    "football": "Football", "tennis": "Tennis", "rugby": "Rugby", "rugby_union": "Rugby", "rugby_league": "Rugby",
    "cricket": "Cricket", "golf": "Golf", "boxing": "Boxing", "basketball": "Basketball", "mma": "MMA",
    "snooker": "Snooker", "darts": "Darts", "american_football": "American football", "ice_hockey": "Ice hockey",
    "baseball": "Baseball", "cycling": "Cycling", "athletics": "Athletics", "motorsport": "Other motorsport",
    "bowling": "Bowling", "esports": "Esports",
    "horse_racing": "Horse racing", "handball": "Handball", "volleyball": "Volleyball",
    "aussie_rules": "Australian rules football", "netball": "Netball", "other": "Other sport",
}
COMPETITION_PRIORITY_GROUP = {"motorsport.f1": "Formula 1", "motorsport.motogp": "Motorbike racing",
                              "motorsport.moto2_moto3": "Motorbike racing", "motorsport.superbikes": "Motorbike racing"}

ATTRIBUTION = {
    "jolpica": ("Formula 1 data from the Jolpica (Ergast-compatible) API", "CC BY-NC-SA 4.0"),
    "openf1": ("Formula 1 session data from OpenF1", "OpenF1 terms"),
    "openligadb": ("Football data © OpenLigaDB contributors", "ODbL 1.0"),
    "football_data": ("Football data provided by the Football-Data.org API", "football-data.org terms"),
    "api_sports": ("Sports data from API-Sports", "API-Sports terms"),
    "thesportsdb": ("Sports data from TheSportsDB", "TheSportsDB terms"),
    "cricketdata": ("Cricket data from CricketData.org", "CricketData.org terms"),
}

LIVE_STATES = [("live", "Live", True), ("live_probable", "Probably live", True), ("upcoming", "Upcoming", False),
               ("probably_finished", "Probably finished", False), ("finished", "Finished", False),
               ("postponed", "Postponed", False), ("cancelled", "Cancelled", False), ("time_tbc", "Time TBC", False),
               ("unknown", "Unknown", False)]
PRECISIONS = [("scheduled", "Confirmed time"), ("provisional", "Provisional time"), ("not_before", "Not before"),
              ("estimated", "Estimated"), ("time_tbc", "Time to be confirmed"), ("date_only", "Date only")]
FALLBACKS = {"sport": "other", "category_id": "<sport>.other", "status_normalized": "unknown",
             "start_precision": "time_tbc", "live_state": "unknown", "family": "ignore"}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _priority_group(sport, competition_id=None):
    return COMPETITION_PRIORITY_GROUP.get(competition_id or "") or B1G_PRIORITY_GROUP.get(sport, "Other sport")


def taxonomy_document():
    sports = [{"id": sid, "label": label, "order": order, "typical_minutes": minutes,
               "b1g_priority_group": _priority_group(sid), "icon_key": metadata.SPORT_ICON_KEYS.get(sid, "other")}
              for sid, (label, minutes, order) in taxonomy.SPORTS.items()]
    competitions = []
    for sport, table in taxonomy.COMPETITIONS.items():
        for entry in table:
            competitions.append({"id": entry["id"], "sport": sport, "label": entry["label"], "priority": entry["priority"],
                                 "countries": [c for c in (entry["countries"] or ()) if c] or None,
                                 "b1g_priority_group": _priority_group(sport, entry["id"])})
            if entry["id"] in metadata.COMPETITION_ICON_KEYS:
                competitions[-1]["icon_key"] = metadata.COMPETITION_ICON_KEYS[entry["id"]]
    national = []
    for sport, table in taxonomy.NATIONAL_CATEGORIES.items():
        seen = set()
        for nation, (cid, label, priority) in table.items():
            if cid not in seen:
                seen.add(cid)
                national.append({"id": cid, "sport": sport, "label": label, "priority": priority,
                                 "b1g_priority_group": _priority_group(sport)})
            next(n for n in national if n["id"] == cid).setdefault("nations", []).append(nation)
    nations = sorted({(slug, label) for slug, label in taxonomy.NATIONS.values()})
    return {
        "schema": "sli.taxonomy/1",
        "sports": sorted(sports, key=lambda s: s["order"]),
        "default_sport_order": metadata.default_sport_order(_priority_group),
        "competitions": competitions,
        "national_categories": national,
        "other_category": {"id_pattern": "<sport>.other", "priority": 90, "label_from": "competition"},
        "tags": {**{"team:" + slug: label for slug, label in nations}, "ppv": "Pay-per-view"},
        "live_states": [{"id": i, "label": l, "is_live": live} for i, l, live in LIVE_STATES],
        "start_precisions": [{"id": i, "label": l} for i, l in PRECISIONS],
        "live_state_rule": LIVE_STATE_RULE + " finished/postponed/cancelled win; otherwise live_probable when "
                           "start_utc <= now < expected_end_utc (older feeds: end_utc or start_utc + "
                           "sport.typical_minutes); date_only -> time_tbc",
    }


def sports_catalog_document(events):
    """Build a browse identity catalogue from events already approved for this feed.

    Exact observed labels are retained. No alias resolution is inferred and no participant country is inferred from
    event or competition country. Provider IDs are crosswalk observations, not canonical IDs.
    """
    participants_index, competitions = {}, {}
    for event in events:
        sport = str(event.get("sport") or "other")
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        stable_ids = event.get("participant_entity_ids") if isinstance(event.get("participant_entity_ids"), list) else []
        provider_ids = event.get("participant_ids") if isinstance(event.get("participant_ids"), list) else []
        for index, name in enumerate(participants):
            entity_id = stable_ids[index] if index < len(stable_ids) else None
            if not entity_id:
                continue
            entity = participants_index.setdefault(entity_id, {"id": entity_id, "sport": sport, "labels": set(),
                "provider_ids": set(), "competition_ids": set(), "identity_basis": "normalized_display_name",
                "participant_type": "unknown", "alias_reviewed": False})
            entity["labels"].add(str(name))
            if index < len(provider_ids) and isinstance(provider_ids[index], str) and not provider_ids[index].startswith("key:"):
                entity["provider_ids"].add(provider_ids[index])
            entity["competition_ids"].add(metadata.competition_entity_id(event))
        competition_id = metadata.competition_entity_id(event)
        competition = competitions.setdefault(competition_id, {"id": competition_id, "sport": sport,
            "labels": set(), "taxonomy_ids": set(), "countries_observed": set(), "seasons": set(),
            "identity_basis": "taxonomy_id" if not str(event.get("competition_id") or "").endswith(".other")
                             else "normalized_display_name", "alias_reviewed": False})
        for value in (event.get("competition"), event.get("category_label")):
            if isinstance(value, str) and value.strip():
                competition["labels"].add(value.strip())
        if not competition["labels"]:
            competition["labels"].add("Other")
        taxonomy_id = event.get("competition_id")
        if isinstance(taxonomy_id, str) and not taxonomy_id.endswith(".other"):
            competition["taxonomy_ids"].add(taxonomy_id)
        country = event.get("competition_country")
        if isinstance(country, str) and country.strip():
            competition["countries_observed"].add(country.strip())
        season = event.get("season")
        if isinstance(season, str) and season.strip():
            competition["seasons"].add(season.strip())

    def freeze(row):
        return {key: (sorted(value) if isinstance(value, set) else value)
                for key, value in sorted(row.items()) if value or not isinstance(value, set)}

    return {"schema": "sli.sports-catalog/1", "identity_policy":
            "IDs are deterministic feed-local browse candidates. Exact labels only; alias_reviewed=false means do not "
            "merge spelling variants automatically. provider_ids are observed crosswalks, not canonical IDs. No team "
            "country is inferred from a fixture or competition.",
            "participants": [freeze(participants_index[key]) for key in sorted(participants_index)],
            "competitions": [freeze(competitions[key]) for key in sorted(competitions)]}


def browse_day_document(day, events, state, reason):
    """All published candidates on a London date, including core and extra tiers, grouped deterministically."""
    groups = {}
    for event in events:
        cid = metadata.competition_entity_id(event)
        key = (str(event.get("sport") or "other"), cid)
        group = groups.setdefault(key, {"sport": key[0], "competition_id": cid,
            "taxonomy_competition_id": event.get("competition_id"),
            "competition_label": event.get("competition") or event.get("category_label") or "Other",
            "category_id": event.get("category_id"), "event_ids": []})
        group["event_ids"].append(event["id"])
    sport_order = {sid: item[2] for sid, item in taxonomy.SPORTS.items()}
    ordered_groups = sorted(groups.values(), key=lambda row: (sport_order.get(row["sport"], 999), row["sport"],
                                                               str(row.get("category_id") or ""), row["competition_id"]))
    ranked = metadata.rank_order(events)
    rank_by_id = {row["id"]: row for row in ranked}
    for group in ordered_groups:
        group["event_ids"].sort(key=lambda eid: (-int(rank_by_id[eid].get("feature_rank") or 0),
                                                  str(rank_by_id[eid].get("start_utc") or ""), eid))
    return {"schema": "sli.browse-day/1", "date": day, "timezone": "Europe/London",
            "coverage": {"state": state, "reason": reason, "published_event_count": len(events),
                         "completeness_rule": "unknown unless upstream collection completeness is explicitly proven; "
                         "empty means no published rows, not proof that no event exists"},
            "ordered_event_ids": [row["id"] for row in ranked], "groups": ordered_groups}


def channels_document(spelled=(), *, private=(), private_rules=()):
    """``spelled``: further service rows worked out from the public channel dictionary (``spellings.service_rows``).
    ``private``, ``private_rules``: service rows and US name rules for the owner's own feed only."""
    services = {}
    for market, table in SERVICES.items():
        for name, cid in table.items():
            row = services.setdefault(cid, {"id": cid, "market": market, "names": []})
            row["names"].append(name)
    crosswalk = []
    for source_id, ids in SOURCE_ID_CROSSWALK.items():
        for channel_id, service_id in ids.items():
            services.setdefault(service_id, {"id": service_id, "market": COUNTRY_BY_SOURCE[source_id],
                                             "names": [channel_id]})
        crosswalk.append({"source_id": source_id, "source_url": providers.EPG[source_id][1], "ids": ids})
    for service_id, (parent, region) in REGIONAL_PARENTS.items():
        row = services.setdefault(service_id, {"id": service_id, "market": "GB", "names": []})
        row.update(parent=parent, region=region)
    services = spellings.merged(services, spelled)
    for row in private:
        services.setdefault(row["id"], dict(row))
    guides = []
    for gid, (label, url) in providers.EPG.items():
        guides.append({"id": gid, "label": label, "url": url, "market": COUNTRY_BY_SOURCE.get(gid),
                       "upstream_family": providers.EPG_FAMILY.get(gid, gid),
                       "url_verified": "verify" not in label.lower(), "automatic_fallback": False,
                       "programme_rights": "not_cleared"})
    return {
        "schema": "sli.channels/1",
        "normalisation": {
            "steps": ["NFKD; drop combining marks; casefold", "replace '&' with ' and '",
                      "strip one leading country/category prefix followed by | : or -", "collapse whitespace",
                      "repeatedly strip trailing quality tokens", "apply synonyms"],
            "country_prefixes": ["uk", "gb", "fr", "france", "ie", "irl", "us", "usa", "ca", "can", "au", "aus", "nz", "hk",
                                 "hkg", "my", "mys", "sg", "ge", "geo", "pt", "pl", "gr", "in", "pk", "ar", "ara", "arabic",
                                 "mena", "int", "sports"],
            "quality_suffixes": ["hd", "fhd", "sd", "uhd", "4k", "hevc", "h265", "h264", "2160p", "1080p", "720p"],
            "synonyms": [["\\bbbc\\s*1\\b", "bbc one"], ["\\bbbc\\s*2\\b", "bbc two"], ["\\bitv\\s*one\\b", "itv 1"],
                         ["\\bitv\\s*([1-4])\\b", "itv $1"], ["\\brte\\s*2\\b", "rte 2"], ["be in sports", "bein sports"]],
            "identity_bearing_never_stripped": ["+1", "+", "sports+", "region names", "numbers", "plus",
                                                "(ie)/(roi) kept as 'roi'", "bracketed markets and cities, e.g. (XX), (CITY)",
                                                "beIN feed letters (G)/(N)/(F)"],
            "provider_annotations_ignored_for_matching": ["trailing *", "(UK)", "(GB)", "(From hh:mm UK)", "(Live Event Only)",
                                                         "(Events Only)", "(X)", "(D)", "(M)", "' - HEVC' / ' - 4K'",
                                                         "50fps/60fps/HDR/VIP/RAW/backup in the trailing run"],
            # Since 0.3.70, before the steps above. ``anywhere`` ignores case, the others do not.
            "name_marks": {"rule": "replace every 'anywhere' match with a space, then remove one 'leading' match and, in that "
                                   "market, one 'leading_by_market' match; keep the name when nothing would be left",
                           "anywhere": list(NAME_MARKS), "leading": list(NAME_PREFIXES),
                           "leading_by_market": {market: list(rules) for market, rules in MARKET_PREFIXES.items()}},
            # Since 0.3.72 (contract 4.0 step 1): the tags of a channel's own name that win over its section's country.
            "name_countries": {"rule": "when 'pattern' finds one of 'markets' at the start of the provider's own name, that is the "
                                       "channel's market, whatever its section; when that market has no channel of its own by that name and "
                                       "the section's market is in 'then_section', use the section's",
                               "pattern": coverage.NAME_COUNTRY_TAG, "markets": dict(coverage.NAME_COUNTRIES),
                               "then_section": {market: list(others) for market, others in coverage.THEN_THE_SECTION.items()}},
        },
        "display_variants": {
            "rule": "never merge or hide a provider channel for display; show base name plus variant tags in this order; "
                    "identical labels within one category are numbered in provider order (' · 2')",
            "tag_order": ["4K", "FHD", "HD", "SD", "HDR", "50fps/60fps", "HEVC", "Ireland", "from hh:mm", "Events only",
                          "VIP", "RAW", "Backup", "Alt", "Alt feed (*)", "Source X/D/M"],
            "separator": " · ",
            "matching_vs_display": "normalised names decide which guide a channel uses (quality copies share one guide); "
                                   "display labels keep every copy distinct",
        },
        "services": sorted(services.values(), key=lambda s: s["id"]),
        # Copied from the dictionary's rules so a reader can name playlist channels from this small file alone.
        "aliases": {market: [{"pattern": pattern, "replacement": target}
                             for pattern, target in list(rules) + (list(private_rules) if market == "US" else [])]
                    for market, rules in channel_dictionary.ALIASES.items()},
        "bare_market_codes": {market: sorted(codes) for market, codes in BARE_MARKET_CODES.items()},
        "regional_services": {
            "rules": [{"pattern": pattern, "service": target} for pattern, target in REGIONAL_RULES],
            "rule_syntax": "java/ecmascript regex, full match on the normalised name; {0} is capture group 1; "
                           "applies to UK-market names only, after the services name table",
            "irish_names_in_uk_guides": ["rte one", "rte 2", "tg4", "virgin media one"],
            "english_regions": "carry network sport and resolve to the network id",
            "nations": "Scotland, Wales and Northern Ireland versions are separate services with parent and region; "
                       "a provider channel is never merged with another region",
            "event_allocation": "a broadcast candidate names the parent (coverage 'network') only when the guides show "
                                "every observed nation carrying the event, or a same-slot shortened title (simulcast); "
                                "nations that showed something else are listed in not_on. Otherwise each carrying "
                                "nation is its own candidate (coverage 'regional', parent_channel_id)",
        },
        "source_crosswalk": crosswalk,
        # One club's own channel, read from its name (contract 4.0d); and which channels only carry single events.
        "club_channels": club_channels.document(),
        "event_channels": {"category_pattern": coverage._EVENT_SECTION.pattern, "name_pattern": coverage._EVENT_NAME.pattern,
                           "pattern_syntax": "java/ecmascript regex, find() ignoring case; either one marks an event channel"},
        "families": [{"id": fid, "label": label, "pattern": pattern, "pattern_syntax": "java/ecmascript regex, find() on normalised name"}
                     for fid, label, pattern in CHANNEL_FAMILIES],
        "matching_rules": {
            "precedence": ["user manual mapping (always wins)", "provider tvg-id exact", "source_crosswalk exact id",
                           "service name in the guide's own market", "generic name index"],
            "market_gate": "a service name match requires the guide market to equal the service market and any explicit country prefix to agree",
            "never_auto_match": ["regional variants", "+1 timeshift", "Sky Sports+", "numbered channels with a different number"],
            "families_are_diagnostic_only": True,
        },
        "guide_catalogue": guides,
    }


def identity_document(store):
    """Published channel identity graph: ids, names and timeshift relations only (never programme data)."""
    snapshot = store.snapshot("channel-identity")
    document = (snapshot or {}).get("data", {}).get("document") if snapshot else None
    if not isinstance(document, dict) or not document.get("channels"):
        return None
    used = sorted({m["source_id"] for c in document["channels"] for m in c["members"]}
                  | {t["source_id"] for t in document.get("timeshifts", [])})
    return dict(document, sources=[{"source_id": s, "source_url": providers.EPG[s][1]}
                                   for s in used if s in providers.EPG])


def guide_map_document(store):
    """Published guide channel map: for every enabled guide, each channel's id, name, the service it is
    (SLI service id or dictionary id, with the method) and its programme count for the next 7 days.
    Ids, names and counts only: never programme text."""
    snapshot = store.snapshot("guide-map")
    data = (snapshot or {}).get("data") or {}
    guides = data.get("guides") or {}
    if not guides:
        return None
    return {"schema": "sli.guide-map/1", "generated_at": data.get("generated_at"),
            "guides": [{"source_id": source_id, "source_url": providers.EPG[source_id][1],
                        "market": COUNTRY_BY_SOURCE.get(source_id), "channels": channels}
                       for source_id, channels in sorted(guides.items()) if source_id in providers.EPG],
            "service_aliases": {str(k): str(v) for k, v in sorted((data.get("service_aliases") or {}).items())},
            "rules": {"service": "SLI service id (registry/identity methods) or iptv-org dictionary id "
                                 "(dictionary methods); absent when the guide channel is not identified",
                      "use": "after B1G identifies a provider channel (user mapping > provider tvg-id > service id > "
                             "dictionary id), take the guide channel with that id or service, preferring the one with "
                             "the most programmes_7d; never a guide channel of another service, region or +1",
                      "service_aliases": "dictionary id -> SLI service id where SportsLiveInfo reports that "
                                         "dictionary channel under a curated service; look up both"}}


def service_spellings(store, conf):
    """The spellings worked out at the last collection; none while the owner has the channel dictionary switched off."""
    if not conf.get("dictionary", {}).get("iptvorg"):
        return []
    rows = ((store.snapshot("guide-map") or {}).get("data") or {}).get("service_names")
    return [row for row in rows if isinstance(row, dict) and row.get("id") and row.get("market") and row.get("names")] \
        if isinstance(rows, list) else []


def dictionary_document(store, conf):
    """Published UK/Europe channel dictionary (public-domain iptv-org database), when the owner enabled it."""
    if not conf.get("dictionary", {}).get("iptvorg"):
        return None
    snapshot = store.snapshot("channel-dictionary")
    document = (snapshot or {}).get("data", {}).get("document") if snapshot else None
    if not isinstance(document, dict) or not document.get("channels"):
        return None
    # Web addresses and launch dates name no channel and were a sixth of an asset near its size limit (0.3.64).
    return dict(document, channels=[{key: value for key, value in channel.items() if key not in ("website", "launched")}
                                    for channel in document["channels"]])


CREST_REF = re.compile(r"^[a-z][a-z-]{1,30}/teams/[1-9][0-9]{0,11}$")
CREST_URL_TEMPLATE = "https://media.api-sports.io/{ref}.png"
CREST_CACHE_DAYS = 30


def crest_settings(conf, approved):
    """(apisports_on, device_lookup_on) for the manifest's ``rights.crests`` master switch.

    API-Sports crest references are published only when an API-Sports source is in the publication approvals AND the
    owner's ``publish_crest_refs`` flag is true (fresh-install default true; false is the kill switch). With no API-Sports
    source in publication approvals (empty by default) nothing is published."""
    flag = conf.get("publish_crest_refs") is True
    apisports = flag and any(src in approved for src in providers.API_SPORTS_CREST_PRODUCT)
    return apisports, conf.get("crest_device_lookup_thesportsdb") is True


def _crests_public(event):
    """Valid, index-aligned crest references for an event, or None. A malformed list is dropped whole."""
    crests, names = event.get("participant_crests"), event.get("participants")
    if not isinstance(crests, list) or not isinstance(names, list) or len(crests) != len(names):
        return None
    out = []
    for crest in crests:
        if (isinstance(crest, dict) and crest.get("src") == "apisports" and isinstance(crest.get("ref"), str)
                and CREST_REF.match(crest["ref"])):
            out.append({"src": "apisports", "ref": crest["ref"]})
        else:
            out.append(None)
    return out if any(out) else None


def crest_preview(events):
    """How many collected events carry valid API-Sports crest references: the number a feed would publish once
    ``publish_crest_refs`` and an API-Sports publication approval are both on (Publishing page preview)."""
    return sum(1 for event in events or [] if isinstance(event, dict) and _crests_public(event))


# Link policy (S2). `binds_rule`: "narrow" (default) or "legacy" (kill switch); `own_epg`: a broadcaster's own EPG family
# corroborates its own channels; `rights_prior`: publish rights-holder prior links (off until the owner enables it).
# `clashes`: linking.double_booked over the events of this build.
LinkPolicy = namedtuple("LinkPolicy", "binds_rule own_epg rights_prior hint_tables clashes",
                        defaults=("narrow", True, False, None, frozenset()))


def _override_tables(conf):
    tables = hints.tables_from_config(conf)
    return None if tables is hints.BUILTIN_TABLES else tables      # None = built-in (keeps the policy comparable)


def link_policy(conf):
    """The link policy from the App config. An unknown ``binds_rule`` falls back to the default ("narrow")."""
    conf = conf or {}
    rule = conf.get("binds_rule")
    return LinkPolicy(rule if rule in linking.BINDS_RULES else "narrow", conf.get("own_epg_corroboration") is not False,
                      conf.get("rights_holder_prior") is True, _override_tables(conf))


def _private_venue_details(event):
    """Return explicit venue facts for the owner's private TV feed, preserving source IDs per field."""
    out, sources = {}, {}
    fields = (("venue", "name", 160), ("venue_city", "city", 100), ("venue_country", "country", 80))
    for field, target, limit in fields:
        value = event.get(field)
        if isinstance(value, str) and value.strip():
            out[target] = value.strip()[:limit]
            ids = event.get(field + "_source_ids")
            if not isinstance(ids, list) or not ids:
                source_id = event.get("source_id")
                ids = [source_id] if isinstance(source_id, str) and source_id else []
            sources[target] = sorted({item for item in ids if isinstance(item, str) and item})
    capacity = event.get("venue_capacity")
    if isinstance(capacity, int) and not isinstance(capacity, bool) and 1 <= capacity <= 2_000_000:
        out["capacity"] = capacity
        ids = event.get("venue_capacity_source_ids")
        if not isinstance(ids, list) or not ids:
            source_id = event.get("source_id")
            ids = [source_id] if isinstance(source_id, str) and source_id else []
        sources["capacity"] = sorted({item for item in ids if isinstance(item, str) and item})
    if not out:
        return None
    out["schema"] = "sli.venue-details/1"
    out["source_ids"] = sources
    return out


# Round numbers that are a source's own codes (TheSportsDB's; those three checked against the season 2025-26).
_ROUND_CODES = {125: "QUARTER_FINALS", 150: "SEMI_FINALS", 200: "FINAL"}
# Knockout competitions where such a number is how many teams are left. The English cups have their own names for the rounds.
_TEAMS_LEFT = {"football.efl_trophy", "football.domestic_cups_europe", "football.champions_league", "football.europa_league",
               "football.conference_league"}
# Sports whose matches have no numbered round a viewer knows: there the number is only the source's own order of sessions.
_NO_NUMBERED_ROUND = {"boxing", "mma", "wrestling", "darts", "snooker", "tennis", "golf", "horse_racing", "bowling"}
_LAST_ROUND = 100                    # no league plays this many; baseball's 162 games are never numbered as rounds here


def published_round(event):
    """``(round, stage)`` as a viewer may read them (contract 4.1). A number that is a source's code becomes the stage it stands for,
    and no number at all when SportsLiveInfo cannot say what it means. Words, and a league's matchday, stay as they are."""
    number, stage = str(event.get("round") or "").strip(), event.get("stage") or None
    if not number.isdecimal():
        return event.get("round") or None, stage
    value, competition = int(number), event.get("competition_id")
    named = season_rounds.STAGES.get((competition, value)) if value else None
    if not named and competition in _TEAMS_LEFT and value in (16, 32, 64, 128):
        named = "ROUND_OF_%d" % value
    if not named and "thesportsdb" in (event.get("sources") or [event.get("source_id")]) and event.get("sport") != "baseball":
        named = _ROUND_CODES.get(value)
    if named:
        return None, stage or named
    if not value or value > _LAST_ROUND or event.get("sport") in _NO_NUMBERED_ROUND \
            or (competition in season_rounds.CUPS and value > season_rounds.MATCHDAYS.get(competition, 0)):
        return None, stage
    return event["round"], stage


def _event_public(event, private=False, observed_fallback=None, score_sources=frozenset(), crests=False, at=None,
                  policy=None, browse=False, pictures=None):
    row = {k: event[k] for k in EVENT_FIELDS if k != "participant_crests" and k not in metadata.EVENT_FIELDS
           and k in event and event[k] not in (None, "", [])}
    for field, value in zip(("round", "stage"), published_round(event)):
        row.pop(field, None)
        if value:
            row[field] = value
    contributors = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
    if private:
        venue_details = _private_venue_details(event)
        if venue_details:
            row["venue_details"] = venue_details
        art_ref, map_ref = venue_art.event_references(event, pictures)
        if art_ref:
            row["venue_art"] = art_ref
        if map_ref:
            row["venue_map"] = map_ref
    # Highlightly's structured detail is carried only in the owner's private TV feed, never in the public feed.
    if (private and "highlightly" in contributors and isinstance(event.get("highlightly_detail"), dict)
            and event["highlightly_detail"]):
        row["highlightly_detail"] = event["highlightly_detail"]
    if (private and "highlightly" in contributors and isinstance(event.get("highlightly_highlights"), dict)
            and event["highlightly_highlights"]):
        row["highlightly_highlights"] = event["highlightly_highlights"]
    if private and "highlightly" in contributors:
        # Sport-specific score formats are private reader extensions until a versioned shared contract exists.
        for field in ("highlightly_score_display", "highlightly_period_scores"):
            value = event.get(field)
            if isinstance(value, dict) and value:
                row[field] = value
    if (private and "openboxing" in contributors and isinstance(event.get("boxing_detail"), dict)
            and event["boxing_detail"]):
        row["boxing_detail"] = event["boxing_detail"]
    refs = _crests_public(event) if crests else None
    if refs:
        row["participant_crests"] = refs
    codes = nations.countries(event)
    if codes:
        row["participant_countries"] = codes
    row.setdefault("status_normalized", "scheduled")
    # Contract sli/1.6 §1: when the status was last observed (always present) and the typical end.
    row["status_observed_at"] = _z(event.get("status_observed_at")) or _z(observed_fallback) or "1970-01-01T00:00:00Z"
    if row["status_normalized"] in ("scheduled", "postponed", "cancelled") and str(row.get("start_utc") or "")[:10] > row["status_observed_at"][:10]:
        # Still to come and not today: the day it was last seen is enough. The exact time changed at every collection and
        # made every TV download and read each later day again with nothing new in it.
        row["status_observed_at"] = row["status_observed_at"][:10] + "T00:00:00Z"
    row.pop("expected_end_utc", None)
    ended = event
    if row.get("start_precision") in UNCONFIRMED_START and row.get("start_utc"):
        # §4.5: an unconfirmed time never looks like a clock time: 00:00 Europe/London of the date, no source end.
        midnight = london_midnight_utc(row["start_utc"])
        if midnight:
            row["start_utc"] = midnight
            row.pop("end_utc", None)
            ended = dict(event, start_utc=midnight, end_utc=None)
    if row.get("start_utc"):
        try:
            row["expected_end_utc"] = linking.expected_end(ended).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            pass
    until = live_until(row.get("status_normalized"), row["status_observed_at"], row.get("start_utc"),
                       row.get("expected_end_utc"))
    if until:
        row["live_until_utc"] = until
    row["tier"] = event_tier(event)
    # §4.5: every event names a competition; the catch-all "<sport>.other" when the taxonomy does not know it.
    row.setdefault("competition_id", "%s.other" % (row.get("sport") or "other"))
    # A cached event must not become a "verified broadcaster" merely
    # because an untrusted source sets a boolean. A reviewed, versioned
    # evidence rule must be attached before publishing clickable TV claims.
    row["broadcast_verified"] = (
        bool(event.get("broadcast_verified"))
        and event.get("broadcast_verification_rule") == "approved_v1"
        and bool(event.get("broadcast_evidence"))
    )
    if row["broadcast_verified"]:
        row["broadcasts"] = [{k: b[k] for k in ("canonical_channel_id", "name", "coverage_start_utc", "transmission") if k in b}
                             for b in event.get("broadcasts", []) if isinstance(b, dict)]
    links = _broadcast_links(event, private, policy)
    if links:
        row["broadcast_links"] = links
    else:
        gap = _event_broadcast_gap(event, private, row["status_normalized"])
        if gap:
            row["broadcast_gap"] = gap
    # Where to look in the viewer's own guide. Most useful on an event with no link, so it does not depend on one;
    # a finished event keeps it only with its links (replay matching), as before.
    hint = hints.slot_hint(event) if links or row["status_normalized"] != "finished" else None
    if hint:
        row["slot_hint"] = hint
    if row["status_normalized"] not in ("finished", "postponed", "cancelled"):
        row["uk_tv"] = uk_tv(event, links)
    if private and event.get("origin") == "guide_listing":
        row["origin"] = "guide_listing"     # live sport listed in the guides, no event-source fixture
    row["b1g_priority_group"] = _priority_group(event.get("sport"), event.get("competition_id"))
    row.update(metadata.event_metadata(event, row, crests, browse=browse))
    row["feature_rank"] = metadata.feature_rank(row)
    if score_sources:
        score = published_score(event, list((event.get("scores") or {}).values()), score_sources,
                                row["status_normalized"], final_only=True)
        if score:
            row["score"] = score        # day assets: the final score of a finished event only
    if at is not None:
        row.update(display_state(row, at) or {})
    return row


def _event_broadcast_gap(event, private, status_normalized):
    """S5: the reason an event carries no ``broadcast_links``, published as data so a reader can show
    an honest "no channel information" state instead of silence. Each reason describes the **host's
    guide coverage** of this fixture, not the viewer's own channel line-up — a reader must not word,
    e.g., ``fixture_title_unmatched`` as "not on your channels". The reasons are computed in
    ``linking.broadcast_candidates`` and stored on the event; this only decides what to publish.
    Suppressed once a fixture is finished (the question "why isn't it on?" no longer applies)."""
    if status_normalized == "finished":
        return None
    gap = event.get("broadcast_gap")
    if not gap and not private and event.get("broadcast_status") == "guide_listing_match":
        # A loose guide listing is withheld from the public feed (D8, see _broadcast_links), and
        # linking cleared this event's gap when it found that candidate — so the public row would
        # otherwise have neither a link nor a reason. Name it honestly: a listing exists but is not
        # verified enough to publish a channel.
        return "guide_listed_unverified"
    return gap


UK_MARKET = "gb"             # linking.channel_market code of the owner's market
# Gap reasons that still mean "the guides cover that time and none lists this event".
_GUIDES_READ = frozenset({"fixture_title_unmatched", "no_recognised_guide_slot"})


def uk_tv(event, links):
    """"Is it on UK television?" for one event (contract §4.8): ``{"status", "channels"}``.

    on_tv: a UK channel link binds. may_be_on: a UK channel lists it, not firmly enough to bind. not_televised: a
    Premier League Saturday 3 pm kick-off. not_listed: the guides cover that time and no UK channel lists it. unknown:
    no guide reaches that time yet, or the start is not confirmed. Never says "no" when it only means "not found"."""
    uk = [link for link in links or [] if link.get("status") != "rights_holder_prior"
          and linking.channel_market(link["canonical_channel_id"]) == UK_MARKET]
    bound = [link["canonical_channel_id"] for link in uk if link.get("binds")]
    if bound:
        return {"status": "on_tv", "channels": bound}
    if hints.uk_blackout(event):
        return {"status": "not_televised", "channels": []}
    if uk:
        return {"status": "may_be_on", "channels": [link["canonical_channel_id"] for link in uk]}
    if links or event.get("broadcast_gap") in _GUIDES_READ:
        return {"status": "not_listed", "channels": []}
    return {"status": "unknown", "channels": []}


def _broadcast_links(event, private=False, policy=None):
    """Owner decision D8: publish guide-listed event->channel links as canonical ids and confidence only.

    No guide channel names, programme titles or programme times are published,
    and a link never makes an event "verified": the guide shows a channel
    listing the event, not that a provider stream carries it.
    """
    # Audit 15 Nov (P1): links found only by the looser guide-listing matcher (team words stripped, ±3 h) can name the
    # wrong match ("Man City v Liverpool" 14:30 → "Manchester United v Liverpool" 17:30). Until that matcher is as
    # strict as the main one they stay in the owner's private feed and are never published publicly.
    policy = policy or LinkPolicy()
    if not private and event.get("broadcast_status") == "guide_listing_match":
        return []
    blackout = hints.uk_blackout(event)
    links = []
    # Published best first (linking.candidate_rank); readers keep this order and use `binds`, so ranking and binding
    # are decided here and improve without a reader update.
    for candidate in linking.rank_candidates(event.get("broadcast_candidates") or [], event, policy.own_epg):
        if not candidate.get("canonical_channel_id") or not private and candidate.get("match_confidence") == "guide_listed":
            continue
        link = {"canonical_channel_id": str(candidate["canonical_channel_id"]),
                "status": "guide_listed_unverified",
                "coverage": candidate.get("coverage") or "network",
                "confidence": "high" if candidate.get("match_confidence") == "high" else "medium",
                "guides": len(candidate.get("epg_sources") or [])}
        rule = linking.corroboration_rule(event, candidate, policy.own_epg)
        if rule:
            # Contract sli/1.6 §4: strict match, same slot, curated channel, two independent guide families (or, since
            # S2, the broadcaster's own EPG for its own channel). Still not "verified": broadcast_verified is
            # reserved for provider or official evidence.
            link["status"] = "guide_corroborated"
            link["verification"] = rule
        if candidate.get("parent_channel_id"):
            link["parent_channel_id"] = str(candidate["parent_channel_id"])
        if candidate.get("not_on"):
            link["not_on"] = [str(x) for x in candidate["not_on"]]
        if private:   # the owner's private feed may carry the guide's channel name and programme times
            for field in ("channel_name", "programme_start_utc", "programme_end_utc"):
                if candidate.get(field):
                    link[field] = str(candidate[field])[:120]
        # May this link name the channel that shows the event ("on now", Sports Today)? Weaker links are "may be on".
        # Contract §4.3: corroborated, or high confidence AND a curated channel of the owner's or the event's home market.
        link["home_market"] = linking.home_market_link(event, candidate)
        link["binds"] = (event.get("start_precision") not in UNCONFIRMED_START
                         and linking.link_binds(event, candidate, rule is not None, policy.binds_rule))
        if blackout and link["canonical_channel_id"].startswith(hints.IRISH_FEED_CHANNELS):
            link["binds"] = False       # the Irish service of a channel with a UK id (hints.uk_blackout)
            link["home_market"] = False
            if linking.confirmed_in(event, candidate, policy.clashes):
                link["confirmed_in"] = "IE"
        else:
            country = linking.confirmed_in(event, candidate, policy.clashes)
            if country:
                link["confirmed_in"] = country
        link["rank"] = len(links) + 1
        links.append(link)
    if policy.rights_prior and not any(link["binds"] for link in links):
        # A prior, never evidence: suggested only when nothing binds, never binds, ranked after every real link.
        home = linking.event_home_markets(event)
        for channel in hints.rights_holder_prior(event, policy.hint_tables):
            if any(link["canonical_channel_id"] == channel for link in links):
                continue
            links.append({"canonical_channel_id": channel, "status": "rights_holder_prior", "coverage": "network",
                          "confidence": "medium", "guides": 0, "home_market": linking.channel_market(channel) in home,
                          "binds": False, "rank": len(links) + 1})
    return links


def live_document(store, events, now=None):
    """The optional ``live`` asset (contract sli/1.6 §2), or None.

    Built from the live-status lane's observations (``live_observations``, keyed by source event id). An event is
    listed when an observation newer than its published status either changes the status or confirms play in
    progress (so a reader keeps trusting "live" for LIVE_MAX_AGE). Rows whose ``live_until_utc`` is not after ``now``
    are dropped: a build never lists an expired "live". Ids, statuses and times; since 1.7 also the score, only for sources in ``score_approvals``."""
    observations = ((store._get("live_observations") or {}).get("events") or {})
    if not observations:
        return None
    score_sources = score_approvals(store.config())
    rows = []
    for event in events:
        seen = [observations[sid] for sid in event.get("source_events") or [event.get("id")]
                if isinstance(observations.get(sid), dict)]
        if not seen:
            continue
        latest = max(seen, key=lambda o: str(o.get("status_observed_at") or ""))
        observed, published = _z(latest.get("status_observed_at")), _z(event.get("status_observed_at"))
        status = latest.get("status_normalized")
        if not observed or status not in linking.STATUS_PROGRESS or (published and observed <= published):
            continue
        score = None
        if score_sources:
            ids = event.get("source_events") or [event.get("id")]
            align = event.get("score_align") or {}
            candidates = []
            for sid in ids:
                obs = observations.get(sid)
                direction = 1 if len(ids) <= 1 else align.get(sid)
                raw = obs.get("score") if isinstance(obs, dict) else None
                if (direction is None or not isinstance(raw, dict) or not isinstance(raw.get("home"), int)
                        or not isinstance(raw.get("away"), int)):
                    continue
                home, away = (raw["home"], raw["away"]) if direction == 1 else (raw["away"], raw["home"])
                candidates.append({"home": home, "away": away, "period": raw.get("period"),
                                   "source": _source_of_event_id(sid), "observed_at": obs.get("status_observed_at"),
                                   "status": obs.get("status_normalized")})
            # Only a score read with the newest status observation: an older score is not confirmed by it.
            score = published_score(event, candidates, score_sources, status, final_only=False, min_observed=observed)
        known = published_score(event, list((event.get("scores") or {}).values()), score_sources,
                                event.get("status_normalized"), final_only=True) if score_sources else None
        news = bool(score) and (score["home"], score["away"]) != ((known["home"], known["away"]) if known else None)
        if status != event.get("status_normalized") or status == "live" or news:
            row = {"id": event["id"], "status_normalized": status, "status_observed_at": observed}
            if score:
                row["score"] = score
            try:
                end = linking.expected_end(event).isoformat(timespec="seconds") \
                    if event.get("start_utc") and event.get("start_precision") != "date_only" else None
            except (TypeError, ValueError):
                end = None
            until = live_until(status, observed, event.get("start_utc"), end)
            if until:
                row["live_until_utc"] = until
                if now is not None and datetime.fromisoformat(until.replace("Z", "+00:00")) <= now:
                    continue
            # §4.5: the same display rule, over this row's status and the event's times.
            precision = event.get("start_precision")
            start = event.get("start_utc")
            if precision in UNCONFIRMED_START and start:
                start = london_midnight_utc(start)
            if precision in UNCONFIRMED_START and start:
                end = linking.expected_end(dict(event, start_utc=start, end_utc=None)).isoformat(timespec="seconds")
            row.update(display_state(dict(row, start_utc=start, start_precision=precision, expected_end_utc=end),
                                     now or _parse_z(observed)) or {})
            rows.append(row)
    if not rows:
        return None
    rows.sort(key=lambda r: r["id"])
    # generated_at is the newest observation, not the build time, so an unchanged lane keeps the same bytes.
    return {"schema": "sli.live/1", "generated_at": max(r["status_observed_at"] for r in rows), "events": rows}


def _chunk_rows(rows, budget, size_of):
    """Greedy split of ``rows`` into consecutive chunks of at most ``budget`` bytes (a single huge row stays alone)."""
    chunks, current, used = [], [], 0
    for row in rows:
        size = size_of(row)
        if current and used + size > budget:
            chunks.append(current)
            current, used = [], 0
        current.append(row)
        used += size
    if current or not chunks:
        chunks.append(current)
    return chunks


def _row_size(row):
    return len(_json(row)) + 1


def _dictionary_group(country):
    """Part a channel belongs to, by its home country: an opted-in world region, else UK/Europe."""
    for key in sorted(channel_dictionary.REGIONS):
        if country in channel_dictionary.REGIONS[key][1].split():
            return key
    return None


def dictionary_parts(document):
    """``[(kind, part_document, part_info)]`` for a dictionary too big for one reader asset (contract §2.3).

    Channels are grouped by home country: ``dictionary:uk-eu`` (UK, Europe and anything outside the opted-in
    regions) then ``dictionary:world-<region>`` per opted-in region; a group over the part target is cut into
    ``-2``, ``-3`` ... Every part is a complete ``sli.dictionary/1`` document (same rules, aliases and tables) whose
    ``channels`` are one slice, so readers concatenate the channels of all parts."""
    channels = document.get("channels") or []
    groups = {}
    for channel in channels:
        groups.setdefault(_dictionary_group(channel.get("country")), []).append(channel)
    order = [None] + sorted(k for k in groups if k is not None)
    base = {k: v for k, v in document.items() if k != "channels"}
    overhead = len(_json(dict(base, channels=[], part={"id": "world-" + "x" * 40, "index": 99, "of": 99, "merge": ""}))) + 400
    planned = []
    for key in order:
        rows = groups.get(key) or []
        if not rows and key is None:
            continue
        name = "uk-eu" if key is None else "world-" + key
        total = overhead + sum(_row_size(r) for r in rows)
        pieces = ([rows] if total <= MAX_READER_ASSET_BYTES and key is None else
                  _chunk_rows(rows, part_target_bytes() - overhead, _row_size))
        for number, piece in enumerate(pieces, 1):
            planned.append((name if number == 1 else "%s-%d" % (name, number), key, piece))
    out = []
    for index, (name, key, piece) in enumerate(planned, 1):
        part = dict(base, channels=piece, regions=[key] if key else [],
                    scope=base.get("scope", "") + " [part %s]" % name,
                    part={"id": name, "index": index, "of": len(planned),
                          "merge": "Concatenate the channels of every dictionary part (kind dictionary or "
                                   "dictionary:*); all other fields are identical in every part."})
        out.append(("dictionary:" + name, part, part["part"]))
    return out


def guide_map_parts(document):
    """``[(kind, part_document, part_info)]`` for a guide map over the part target: guides are never split, so a
    reader unions ``guides`` and ``service_aliases`` across parts (``guide_map:1`` ...)."""
    guides = document.get("guides") or []
    base = {k: v for k, v in document.items() if k != "guides"}
    overhead = len(_json(dict(base, guides=[], part={"id": "1", "index": 99, "of": 99, "merge": ""}))) + 400
    chunks = _chunk_rows(guides, part_target_bytes() - overhead, _row_size)
    out = []
    for index, piece in enumerate(chunks, 1):
        part = dict(base, guides=piece,
                    part={"id": str(index), "index": index, "of": len(chunks),
                          "merge": "Union the guides and service_aliases of every guide_map part (kind guide_map "
                                   "or guide_map:*)."})
        out.append(("guide_map:%d" % index, part, part["part"]))
    return out


# ---- feed repository growth budget (audit 15 Nov, C10) -------------------------------------------------------------
# Every published revision is a git commit whose new files stay in the repository's history forever (the working tree
# keeps FEED_RETAIN revisions, history keeps everything). The ledger records one entry per commit; the report projects
# a year of history growth and raises an alert (health incident, see health.py) when either budget is exceeded, so the
# owner squashes the history (docs/OPERATIONS_HARDENING.md section 5) before the repository gets slow to clone.
GROWTH_WINDOW_DAYS = 7
GROWTH_COMMITS_PER_DAY_BUDGET = 8.0
# Live-lane commits (a status change or the 15-minute re-stamp while play is in progress, owner decision 20 Nov 2026)
# are counted in a separate budget: about 4 an hour for the hours a day events are in play, far above 8 a day. They
# carry only the small live asset and the manifests, so the bytes budget still counts them. 7-day average.
GROWTH_LIVE_COMMITS_PER_DAY_BUDGET = 60.0
GROWTH_BYTES_PER_YEAR_BUDGET = 1_000_000_000      # about 1 GB of new blobs a year
GROWTH_LEDGER_MAX = 800


def growth_record(ledger, at, new_bytes, files, live=False):
    """Ledger with one more commit appended (newest last, bounded); ``live`` marks a live-lane commit."""
    rows = [r for r in (ledger or []) if isinstance(r, dict)]
    row = {"at": at, "bytes": int(new_bytes), "files": int(files)}
    if live:
        row["kind"] = "live"
    rows.append(row)
    return rows[-GROWTH_LEDGER_MAX:]


def growth_report(ledger, now):
    """Commits and new bytes over the last ``GROWTH_WINDOW_DAYS``, the projected bytes per year, and whether either
    budget is exceeded. Pure. A ledger shorter than a day is not projected (too little evidence)."""
    stamps = []
    for row in ledger or []:
        try:
            at = datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            stamps.append((at, int(row.get("bytes", 0)), row.get("kind") == "live"))
        except (KeyError, ValueError, TypeError):
            continue
    cutoff = now - timedelta(days=GROWTH_WINDOW_DAYS)
    recent = [(at, size, live) for at, size, live in stamps if at >= cutoff]
    regular = [r for r in recent if not r[2]]
    live_commits = len(recent) - len(regular)
    report = {"window_days": GROWTH_WINDOW_DAYS, "commits": len(recent), "live_commits": live_commits,
              "bytes": sum(size for _, size, _ in recent),
              "budget": {"commits_per_day": GROWTH_COMMITS_PER_DAY_BUDGET,
                         "live_commits_per_day": GROWTH_LIVE_COMMITS_PER_DAY_BUDGET,
                         "bytes_per_year": GROWTH_BYTES_PER_YEAR_BUDGET},
              "per_day": None, "live_per_day": None, "projected_bytes_per_year": None, "over_budget": [], "at": now.isoformat(timespec="seconds")}
    if not recent:
        return report
    span = now - min(at for at, _, _ in recent)
    if span < timedelta(days=1):
        return report
    span_days = min(span.total_seconds() / 86400, float(GROWTH_WINDOW_DAYS))
    report["per_day"] = round(len(regular) / span_days, 2)
    report["live_per_day"] = round(live_commits / span_days, 2)
    report["projected_bytes_per_year"] = int(report["bytes"] / span_days * 365)
    if report["per_day"] > GROWTH_COMMITS_PER_DAY_BUDGET:
        report["over_budget"].append("commits_per_day")
    if report["live_per_day"] > GROWTH_LIVE_COMMITS_PER_DAY_BUDGET:
        report["over_budget"].append("live_commits_per_day")
    if report["projected_bytes_per_year"] > GROWTH_BYTES_PER_YEAR_BUDGET:
        report["over_budget"].append("bytes_per_year")
    return report


def asset_budget(assets, skipped=()):
    """Size report against the reader cap: every asset at or over ``ASSET_ALERT_FRACTION`` of it, and what was
    skipped. Pure; used for the manifest notices and the health incident."""
    near = [{"kind": a["kind"], "bytes": a["bytes"], "percent": round(100.0 * a["bytes"] / MAX_READER_ASSET_BYTES, 1)}
            for a in assets if a["bytes"] >= ASSET_ALERT_FRACTION * MAX_READER_ASSET_BYTES]
    return {"limit_bytes": MAX_READER_ASSET_BYTES, "alert_percent": int(ASSET_ALERT_FRACTION * 100),
            "near_limit": sorted(near, key=lambda r: -r["bytes"]), "skipped": sorted(skipped)}


def published_window_coverage(window, by_day, extra_by_day, history_rows, assets, live_doc=None):
    """Count exactly the event rows whose day assets made it into this manifest, plus detail-field presence.

    ``coverage.events`` predates the tiered window and continues to count the selected snapshot for compatibility.
    These additive summaries are derived from successful event assets, so operators/readers can distinguish collected
    rows from published rows. A missing field count means only that the published rows do not carry that field; it does
    not prove that an upstream source has no such detail.
    """
    included = {asset.get("kind") for asset in assets}
    published = []
    daily = []
    for day in window:
        core = list(by_day.get(day, [])) if "events:" + day in included else []
        extra = list(extra_by_day.get(day, [])) if "events_extra:" + day in included else []
        published.extend(core)
        published.extend(extra)
        daily.append({"date": day, "core": len(core), "extra": len(extra), "total": len(core) + len(extra)})

    event_ids_by_sport = {}
    fields_by_sport = {}
    source_rows = {}
    multi_source_rows = 0
    for event in published:
        sport = str(event.get("sport") or "other")
        event_ids_by_sport.setdefault(sport, set()).add(event.get("id"))
        sources = sorted({value for value in event.get("sources", [])
                          if isinstance(value, str) and value.strip()}) if isinstance(event.get("sources"), list) else []
        if len(sources) > 1:
            multi_source_rows += 1
        for source in sources:
            source_coverage = source_rows.setdefault(source, {"published_event_rows": 0, "by_sport": {}})
            source_coverage["published_event_rows"] += 1
            source_coverage["by_sport"][sport] = source_coverage["by_sport"].get(sport, 0) + 1
        fields = fields_by_sport.setdefault(sport, {
            "event_rows": 0, "competitions": set(), "participants": 0, "participant_ids": 0,
            "participant_crests": 0, "competition_logo": 0, "score": 0, "venue": 0,
            "round_or_stage": 0, "season": 0, "circuit_id": 0, "broadcast_links": 0, "ppv": 0, "session": 0,
        })
        fields["event_rows"] += 1
        if event.get("competition_id"):
            fields["competitions"].add(event["competition_id"])
        participants = event.get("participants")
        if isinstance(participants, list) and participants:
            fields["participants"] += 1
        participant_ids = event.get("participant_ids")
        if isinstance(participant_ids, list) and any(isinstance(value, str) and value for value in participant_ids):
            fields["participant_ids"] += 1
        crests = event.get("participant_crests")
        if isinstance(crests, list) and any(isinstance(value, dict) for value in crests):
            fields["participant_crests"] += 1
        if isinstance(event.get("competition_logo"), dict):
            fields["competition_logo"] += 1
        if isinstance(event.get("score"), dict):
            fields["score"] += 1
        if isinstance(event.get("venue"), str) and event["venue"].strip():
            fields["venue"] += 1
        if any(isinstance(event.get(key), str) and event[key].strip() for key in ("round", "stage")):
            fields["round_or_stage"] += 1
        if isinstance(event.get("season"), str) and event["season"].strip():
            fields["season"] += 1
        if isinstance(event.get("circuit_id"), str) and event["circuit_id"].strip():
            fields["circuit_id"] += 1
        links = event.get("broadcast_links")
        if isinstance(links, list) and links:
            fields["broadcast_links"] += 1
        if event.get("ppv") is True:
            fields["ppv"] += 1
        if any(isinstance(event.get(key), str) and event[key].strip() for key in ("session", "session_label")):
            fields["session"] += 1

    if "live" in included and isinstance(live_doc, dict):
        live_rows = live_doc.get("events") if isinstance(live_doc.get("events"), list) else []
    else:
        live_rows = []
    sports = {}
    for sport in sorted(fields_by_sport):
        fields = fields_by_sport[sport]
        sports[sport] = {
            "event_rows": fields["event_rows"],
            "competition_count": len(fields["competitions"]),
            "field_rows": {key: value for key, value in fields.items()
                           if key not in ("event_rows", "competitions")},
            "live_rows": sum(1 for row in live_rows if row.get("id") in event_ids_by_sport.get(sport, set())),
            "live_score_rows": sum(1 for row in live_rows
                                    if row.get("id") in event_ids_by_sport.get(sport, set())
                                    and isinstance(row.get("score"), dict)),
        }
    history_asset_present = any(asset.get("kind", "").startswith("events:") and asset.get("history") is True
                                for asset in assets)
    core_total = sum(row["core"] for row in daily)
    extra_total = sum(row["extra"] for row in daily)
    return {
        "total_rows": core_total + extra_total,
        "core_rows": core_total,
        "extra_rows": extra_total,
        "history_rows": len(history_rows) if history_asset_present else 0,
        "by_day": daily,
        "details_by_sport": sports,
        "source_rows": source_rows,
        "multi_source_rows": multi_source_rows,
    }


def head_document(manifest):
    """Tiny always-current pointer published at ``v1/head.json`` so a reader can cheaply poll (or
    ETag) one small file and refetch ``v1/manifest.json`` only when ``revision`` or ``generated_at``
    changes, instead of pulling the whole manifest each poll. ``revision`` alone is not enough: an
    unchanged revision is republished every 24 h to renew the manifest's 48 h ``expires_at``. Additive and out-of-band: it is not a manifest-listed
    asset, carries no data rows, and needs no format-minor change (readers that don't know it just
    keep polling the manifest)."""
    return {"feed": "sportsliveinfo", "format": manifest.get("format"), "revision": manifest.get("revision"),
            "generated_at": manifest.get("generated_at"), "manifest": "%s/manifest.json" % ROOT}


def build_feed(store, now=None, previous_revision=None, private=False, report=None, guides=True):
    """Return (manifest_dict, {path: bytes}) without any network IO.

    ``private=True`` builds the owner's personal-use feed for a private repository:
    every collected event (no publication approval needed) and guide-listed live sport.
    ``guides=False`` leaves the optional guide files out (when their upload failed).
    ``report`` (a dict) receives what the App's own page shows about this build; it is never published.
    """
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    conf = store.config()
    approved = set(conf.get("publication_approvals", []))
    enabled_sports = [name for name in providers.SPORTS if conf["sports"].get(name)]
    enabled_guides = [name for name in providers.EPG if conf["epg"].get(name)]
    snapshots = store.read_snapshots(
        products=("sports", *(() if private else ("sports-public",)), *("epg-quality:" + name for name in enabled_guides)),
        timestamps_only=(*("sports:" + name for name in enabled_sports),
                         *("epg:" + name for name in enabled_guides)),
    )
    snap = snapshots.get("sports")
    all_events = snap["data"]["events"] if snap else []
    observed_fallback = ((snap or {}).get("data") or {}).get("generated_at") or (snap or {}).get("updated_at")

    # Audit 15 Nov (C1): the public feed is built from a merge of approved-source events only (engine
    # materialisation, snapshot "sports-public"), so an unapproved source corroborating an approved fixture can no
    # longer remove it. Every published record must still come from approved sources only: a fused fixture whose
    # contributors are not all approved is never published (field-level lineage is not tracked).
    def licensed(event):
        origin = event.get("source_id")
        contributors = event.get("sources") or [origin]
        if private:
            return True                   # personal use in the owner's private repository
        # Highlightly is collected for the owner's own SLI product and private TV feed. The public feed is a
        # separate distribution surface, so keep Highlightly rows out of it until the provider clarifies public
        # redistribution rights in writing.
        if (("highlightly" in contributors or origin == "highlightly")
                and not conf.get("highlightly_feed_delivery_approved")):
            return False
        if ("openboxing" in contributors or origin == "openboxing") \
                and not conf.get("openboxing_feed_delivery_approved"):
            return False
        # WWE is back in local SLI collection/display by owner decision (3 Dec 2026), but the
        # provider-derived event facts have not passed the separate public-redistribution review.
        # Keep the public feed fail-closed even if TheSportsDB is approved for other sports.
        if (taxonomy.sport_id(event.get("sport")) == "wrestling"
                or str(event.get("category_id") or "").startswith("wrestling.")
                or providers.is_wwe_event(event.get("sport"), event.get("competition"), event.get("title"))):
            return False
        if not private and event.get("start_basis") == "broadcast_start":
            return False                  # a bout's time read from a guide; its public copy returns at the next collection
        if event.get("origin") == "guide_listing":
            return False                  # derived from guide programme text: never published
        return (isinstance(origin, str) and origin in approved
                and isinstance(contributors, list) and bool(contributors)
                and all(isinstance(src, str) and src in approved for src in contributors))
    public = snapshots.get("sports-public")
    public_data = (public or {}).get("data") or {}
    if not private and public and sorted(public_data.get("approved") or []) == sorted(approved):
        selected = public_data.get("events") or []
    else:
        # Private feed, or approvals changed since the last collection: the full merge, fail-closed.
        selected = all_events
    selected = [e if "category_id" in e else taxonomy.classify(e) for e in selected
                if licensed(e) and not providers.is_not_carried(e.get("sport"), e.get("competition"), e.get("title"))]
    # Legacy/unclassified snapshot rows still need category fields the schema requires.
    score_sources = score_approvals(conf)
    browse_enabled = conf.get("publish_sports_browse") is True
    if private:
        approved = {src for e in all_events for src in (e.get("sources") or [e.get("source_id")])
                    if isinstance(src, str) and src != "guide_listing"}
    # An approval also holds while API-Sports is down: remembered references then still serve the owner's own TVs.
    crests_apisports, crests_device = crest_settings(conf, approved | set(conf.get("publication_approvals") or []))
    policy = link_policy(conf)
    # Day assets state the display state as of the collection that produced the events (not the build time), so a live
    # republish leaves them byte-identical and uploads only the small `live` asset; readers past a row's
    # state_until_utc apply the same rule (§4.5), and live rows are evaluated at the build time.
    state_at = _parse_z(observed_fallback) or now
    # CA-17: a tennis row nobody has settled (no evidence it finished) is dropped once it is past its expected end plus
    # the settle grace, evaluated at the collection time like the display state. It is never published as finished.
    selected = [e for e in selected if not tennis_lapsed(e, state_at)]
    policy = policy._replace(clashes=linking.double_booked(selected, hints.irish_service))
    # One catalogue for the whole build, so an event's picture and the catalogue published with it always agree.
    pictures = picture_list.current(store, conf) if private else None
    events = [_event_public(e, private, observed_fallback, score_sources, crests_apisports, at=state_at, policy=policy,
                            browse=browse_enabled, pictures=pictures)
              for e in selected]
    if private and report is not None:
        report["picture_gaps"] = picture_list.gaps(events, now)
    # How guides write each side, checked for ambiguity across everything published in the same slot (contract §4.8).
    names = teams.match_names([e for e in events if e["status_normalized"] not in ("finished", "postponed", "cancelled")])
    for event in events:
        if event["id"] in names:
            event["match_names"] = names[event["id"]]
    fixture_docs = season_fixtures.documents(store, conf, now, public=not private, approved=approved, scores=score_sources)
    fixture_docs += season_rounds.documents(store, conf, now, public=not private, approved=approved)
    dressing = badges.Badges(store, crests_apisports)
    fixture_docs = [dressing.season(doc) for doc in fixture_docs]
    refs = season_fixtures.season_refs(fixture_docs)
    for source, event in zip(selected, events):
        ref = season_fixtures.season_ref(source, refs) if refs else None
        if ref:
            event["season_ref"] = ref
    omitted = sorted({src for e in all_events if e.get("origin") != "guide_listing"
                      for src in (e.get("sources") or [e.get("source_id")])
                      if isinstance(src, str) and src not in approved})
    by_day, extra_by_day = {}, {}
    for event in events:
        day = datetime.fromisoformat(event["start_utc"].replace("Z", "+00:00")).astimezone(LONDON).date().isoformat()
        (by_day if event["tier"] == "core" else extra_by_day).setdefault(day, []).append(event)
    today = now.astimezone(LONDON).date()
    window = [(today + timedelta(days=i)).isoformat() for i in range(8)]
    history_day = (today - timedelta(days=1)).isoformat()

    assets, files, skipped = [], {}, []

    def add(kind, obj, schema, required, **extra):
        data = obj if isinstance(obj, bytes) else _json(obj)
        if len(data) > MAX_READER_ASSET_BYTES:
            if required:
                raise ValueError("required feed asset %s exceeds the reader limit" % kind.split(":")[0])
            skipped.append(kind)
            return                     # e.g. a dictionary with every world region switched on
        digest = hashlib.sha256(data).hexdigest()
        path = "%s/assets/%s/%s.json" % (ROOT, kind.split(":")[0], digest[:24])
        files[path] = data
        assets.append(dict({"kind": kind, "path": path, "sha256": digest, "bytes": len(data), "schema": schema,
                            "content_type": "application/json", "required": required}, **extra))

    if private:
        roster = venue_art.catalog_document(pictures)
        add("venue_art_catalog", roster, venue_art.SCHEMA, False, records=len(roster["venues"]))
        for market, data, records in guide_supplement.assets(store, conf, now) if guides else ():
            add("%s:%s" % (guide_supplement.KIND, market), data, guide_supplement.SCHEMA, False, market=market, records=records)

    add("taxonomy", taxonomy_document(), "sli.taxonomy/1", True)
    add("channels", channels_document(
        service_spellings(store, conf), private=guide_supplement.short_name_rows() + us_stations.service_rows(store, conf),
        private_rules=us_stations.RULES if us_stations.enabled(conf) else ()) if private and guides and guide_supplement.enabled(conf)
        else channels_document(service_spellings(store, conf)), "sli.channels/1", True)
    add("channel_hints", hints.channel_hints_document(policy.hint_tables), hints.SCHEMA, False)
    identity_doc = identity_document(store)
    if identity_doc:
        add("identity", identity_doc, "sli.identity/1", False)
    dictionary_doc = dictionary_document(store, conf)
    dictionary_split = False
    if dictionary_doc:
        if len(_json(dictionary_doc)) <= MAX_READER_ASSET_BYTES:
            add("dictionary", dictionary_doc, "sli.dictionary/1", False)
        else:
            # Over the cap (world regions on): publish regional parts instead of silently dropping the dictionary.
            dictionary_split = True
            parts = dictionary_parts(dictionary_doc)
            for kind, part_doc, info in parts:
                add(kind, part_doc, "sli.dictionary/1", False, part=info)
            single_uk_eu = (parts and parts[0][0] == "dictionary:uk-eu"
                            and not any(kind.startswith("dictionary:uk-eu-") for kind, _, _ in parts))
            if single_uk_eu:
                # Existing readers know only the single "dictionary" kind: give them the UK/Europe part (same bytes,
                # same file, so no extra storage) so they keep what they had before regions were switched on.
                first = next((a for a in assets if a["kind"] == "dictionary:uk-eu"), None)
                if first:
                    assets.append(dict(first, kind="dictionary", part=dict(first["part"], legacy_alias=True)))
    guide_map_doc = guide_map_document(store)
    guide_map_split = False
    if guide_map_doc:
        if len(_json(guide_map_doc)) <= MAX_READER_ASSET_BYTES:
            add("guide_map", guide_map_doc, "sli.guide-map/1", False)
        else:
            guide_map_split = True
            for kind, part_doc, info in guide_map_parts(guide_map_doc):
                add(kind, part_doc, "sli.guide-map/1", False, part=info)
    # §4.5 history: yesterday's core events with their last known status; never part of today.
    history_rows = sorted(by_day.get(history_day, []), key=lambda e: (e["start_utc"], e["id"]))
    add("events:" + history_day, {"schema": "sli.events-day/1", "date": history_day, "timezone": "Europe/London",
                                  "events": history_rows}, "sli.events-day/1", False, date=history_day,
        records=len(history_rows), history=True)
    for day in window:
        rows = sorted(by_day.get(day, []), key=lambda e: (e["start_utc"], e["id"]))
        add("events:" + day, {"schema": "sli.events-day/1", "date": day, "timezone": "Europe/London", "events": rows},
            "sli.events-day/1", day == window[0], date=day, records=len(rows))
    for day in window:
        rows = sorted(extra_by_day.get(day, []), key=lambda e: (e["start_utc"], e["id"]))
        if rows:      # contract sli/1.6 §3: the long tail, same schema as events:<date>
            add("events_extra:" + day, {"schema": "sli.events-day/1", "date": day, "timezone": "Europe/London",
                                        "events": rows}, "sli.events-day/1", False, date=day, records=len(rows))
    if browse_enabled:
        listed_kinds = {asset["kind"] for asset in assets}
        published_window_events = []
        browse_docs = []
        for day in window:
            core_kind, extra_kind = "events:" + day, "events_extra:" + day
            core_rows = list(by_day.get(day, [])) if core_kind in listed_kinds else []
            extra_rows = list(extra_by_day.get(day, [])) if extra_kind in listed_kinds else []
            published_window_events.extend(core_rows)
            published_window_events.extend(extra_rows)
            if not snap:
                state, reason = "unavailable", "no sports collection snapshot is available"
            elif now - state_at > timedelta(hours=30):
                state, reason = "stale", "sports collection is older than the published 30-hour freshness window"
            elif (by_day.get(day) and core_kind not in listed_kinds) or \
                    (extra_by_day.get(day) and extra_kind not in listed_kinds):
                state, reason = "partial", "one or more event tier assets for this date were not published"
            else:
                state, reason = "unknown", "upstream completeness is not proven by the available source contracts"
            browse_docs.append((day, browse_day_document(day, core_rows + extra_rows, state, reason)))
        if published_window_events:
            add("sports_catalog", sports_catalog_document(published_window_events), "sli.sports-catalog/1", False,
                records=len(published_window_events))
        for day, browse_doc in browse_docs:
            add("browse:" + day, browse_doc, "sli.browse-day/1", False, date=day,
                records=browse_doc["coverage"]["published_event_count"])
    todays = by_day.get(window[0], [])
    groups = {}
    for event in todays:
        groups.setdefault(event["sport"], {}).setdefault(event["category_id"], []).append(event)
    featured_tags = FEATURED_TAGS
    # Contract 4.3 (metadata): SportsLiveInfo ranks, readers follow. Best first by feature_rank; the featured row is
    # the top metadata.FEATURED_COUNT of today's core events.
    ordered_today = metadata.rank_order(todays)
    extra_today = metadata.rank_order(extra_by_day.get(window[0], []))
    today_doc = {
        "schema": "sli.today/1", "date": window[0],
        "featured_event_ids": [e["id"] for e in ordered_today[:metadata.FEATURED_COUNT]],
        "ordered_event_ids": [e["id"] for e in ordered_today],
        "today_extra_ids": [e["id"] for e in extra_today],
        "today_extra_summary": {"count": len(extra_today), "by_sport": dict(sorted(
            {sport: sum(e["sport"] == sport for e in extra_today) for sport in {e["sport"] for e in extra_today}}.items()))},
        "groups": [{"sport": sport, "categories": [
            {"id": cid, "event_ids": [e["id"] for e in sorted(rows, key=lambda e: e["start_utc"])]}
            for cid, rows in sorted(cats.items(), key=lambda kv: (kv[1][0].get("category_priority", 90), kv[0]))]}
            for sport, cats in sorted(groups.items(), key=lambda kv: taxonomy.sport_order(kv[0]))],
    }
    add("today", today_doc, "sli.today/1", True, date=window[0], records=len(todays))
    published_ids = {e["id"] for e in events}
    live_doc = live_document(store, [dict(e, status_observed_at=e.get("status_observed_at") or observed_fallback)
                                     for e in selected if e.get("id") in published_ids], now=now)
    if live_doc:
        add("live", live_doc, "sli.live/1", False, records=len(live_doc["events"]))
    # Contract 4.9: match detail is for the owner's own TVs; the public feed never carries it.
    videos = highlights.document(store, conf, [e for e in selected if e.get("id") in published_ids]) if private else None
    if videos:
        videos["matches"] = [dressing.highlight(row) for row in videos["matches"]]
        add("highlights", videos, highlights.SCHEMA, False, records=len(videos["matches"]) + len(videos["latest"]))
    details = match_details.document(store, conf, [e for e in selected if e.get("id") in published_ids],
                                     score_sources) if private else None
    if details:
        add("match_details", details, match_details.SCHEMA, False, records=len(details["matches"]))
    for doc in fixture_docs:
        add("fixtures:" + doc["competition_id"], doc, season_fixtures.SCHEMA, False,
            competition_id=doc["competition_id"], records=len(doc["matches"]))
    # A results letter is a score: the form is derived only while football_data's scores may be published.
    standings_docs = season_fixtures.add_form(standings.documents(store, conf, now),
                                              fixture_docs if season_fixtures.SOURCE in score_sources else [])
    # Leagues no source has a table for: worked out from the results this feed may carry (result_tables.py).
    if standings.enabled(conf):
        standings_docs = result_tables.fill(standings_docs, fixture_docs, now, season_rounds.checked(store))
    for doc in standings_docs:
        add("standings:" + doc["competition_id"], doc, "sli.standings/1", False, competition_id=doc["competition_id"],
            records=doc["teams"])
    standings_docs = [d for d in standings_docs if any(a["kind"] == "standings:" + d["competition_id"] for a in assets)]
    add("health", health_document(store, conf, snapshots, selected, private, asset_budget(assets, skipped), crests_apisports), "sli.health/1", False)

    schedule = sorted(conf.get("schedule", []))
    # Revision = data assets + meaningful manifest settings. The health asset is
    # excluded because its timestamps change on every collection and would force
    # a new GitHub commit each refresh with no data change.
    minor = FORMAT_MINOR_BROWSE if browse_enabled else (FORMAT_MINOR_SCORES if score_sources else FORMAT_MINOR)
    stable = {"assets": [a["sha256"] for a in assets if a["kind"] != "health"], "approved": sorted(approved),
              "schedule": schedule, "version": __version__, "format": [FORMAT_MAJOR, minor]}
    revision = hashlib.sha256(_json(stable)).hexdigest()[:20]
    interval = _interval_minutes(schedule)
    by_sport = {}
    for event in events:
        by_sport[event["sport"]] = by_sport.get(event["sport"], 0) + 1
    published_coverage = published_window_coverage(window, by_day, extra_by_day, history_rows, assets, live_doc)
    published_coverage["standings_competitions"] = sorted(d["competition_id"] for d in standings_docs)
    published_coverage["standings_tables"] = [
        {key: doc[key] for key in ("competition_id", "season", "source", "observed_at", "teams",
                                    "expected_teams", "table_complete", "matchday") if key in doc}
        | {"group_count": len(doc.get("groups", []))}
        for doc in sorted(standings_docs, key=lambda item: item["competition_id"])
    ]
    corroborated_links = sum(link.get("status") == "guide_corroborated"
                             for e in events for link in e.get("broadcast_links") or [])
    core = sum(e["tier"] == "core" for e in events)
    notices = [] if events else ["No rights-approved sporting events in this revision; registry assets remain valid."]
    notices += ["Optional asset %s exceeded the %d MiB reader limit and was not published." % (kind, MAX_READER_ASSET_BYTES >> 20)
                for kind in skipped]
    budget = asset_budget(assets, skipped)
    notices += ["Asset %s is %.0f%% of the %d MiB reader limit (alert at %d%%)." % (
        row["kind"], row["percent"], MAX_READER_ASSET_BYTES >> 20, budget["alert_percent"])
        for row in budget["near_limit"]]
    if dictionary_split:
        notices.append("The channel dictionary exceeded the %d MiB reader limit and is published as regional parts "
                       "(dictionary:uk-eu, dictionary:world-<region>); merge the channels of every part." % (MAX_READER_ASSET_BYTES >> 20))
    if guide_map_split:
        notices.append("The guide map exceeded the %d MiB reader limit and is published as parts (guide_map:<n>); "
                       "union the guides of every part." % (MAX_READER_ASSET_BYTES >> 20))
    try:        # read by the health report (sli_health asset and /healthz incidents); never blocks a build
        store._put("asset_budget", dict(budget, at=now.isoformat(timespec="seconds"), private=bool(private)))
    except Exception:
        pass
    manifest = {
        "feed": "sportsliveinfo", "format": "sli/%d.%d" % (FORMAT_MAJOR, minor),
        "format_major": FORMAT_MAJOR, "format_minor": minor,
        "compatibility": {"reader_major": FORMAT_MAJOR, "min_reader_minor": 0, "unknown_fields": "ignore",
                          "unknown_assets": "ignore", "unknown_enum_fallback": FALLBACKS,
                          "on_major_mismatch": "keep last good feed; show 'update B1G to read the newer SportsLiveInfo feed'",
                          "live_state_rule": LIVE_STATE_RULE,
                          "live_overlay_rule": "overlay the optional 'live' asset on the day assets by event id when its "
                                               "status_observed_at is newer; a feed older than %d minutes never makes "
                                               "anything 'LIVE'" % _LIVE_MAX_AGE_MINUTES,
                          "tier_rule": "events:<date> and today carry tier 'core'; the optional events_extra:<date> "
                                       "assets (same schema) carry tier 'extra'",
                          # 0.3.24: decisions made here, so readers follow them without an update.
                          "link_order": "best_first",
                          "link_rule": "broadcast_links are published best first (rank 1 = best); keep that order. A "
                                       "link with binds=true may name the channel showing the event; binds=false is "
                                       "'may be on' only. binds is true for a guide-corroborated link, or a "
                                       "high-confidence curated channel of the owner's or the event's home market "
                                       "(home_market=true); a status you do not know is guide_listed_unverified",
                          "binds_rule": policy.binds_rule,
                          "live_until_rule": "when an event (or its live-asset row) has live_until_utc, show LIVE only "
                                             "while start_utc <= now < live_until_utc; without it apply live_state_rule",
                          "display_state_rule": DISPLAY_STATE_RULE,
                          "history_rule": HISTORY_RULE,
                          "time_precision_rule": TIME_PRECISION_RULE,
                          "published_window_coverage_rule": "coverage.published_window counts event rows in successfully "
                              "listed events:<date> and events_extra:<date> assets for window.from..window.to. It excludes "
                              "the separately counted history asset, today ID indexes, live overlays and unlisted/omitted "
                              "assets. Legacy coverage.events, coverage.by_sport and coverage.tiers keep their selected-snapshot scope.",
                          "event_detail_coverage_rule": "coverage.published_window.details_by_sport counts only non-empty "
                              "fields present in published day rows; it does not imply that an upstream has no data when "
                              "a count is zero. live_rows and live_score_rows count newer optional live-asset rows by event id.",
                          "event_source_coverage_rule": "coverage.published_window.source_rows counts each contributing source's appearances in published rows; merged rows appear once under each source and these counts are non-additive. It does not assign merged fields to individual sources.",
                          "standings_coverage_rule": "coverage.published_window.standings_tables summarizes only listed standings assets; table_complete and observed_at retain the source document's meaning. It contains no copied standings rows.",
                          "starting_soon_minutes": int(STARTING_SOON.total_seconds() // 60),
                          "live_max_age_minutes": int(LIVE_MAX_AGE.total_seconds() // 60),
                          "live_end_grace_minutes": int(LIVE_END_GRACE.total_seconds() // 60)},
        "revision": revision, "previous_revision": previous_revision,
        "generated_at": now.isoformat(timespec="seconds"),
        "publisher": {"app": "SportsLiveInfo", "version": __version__},
        "timezone_reference": "Europe/London",
        "window": {"from": window[0], "to": window[-1], "history_from": history_day},
        "refresh": {"schedule_europe_london": schedule, "expected_interval_minutes": interval,
                    "reader_poll_minutes": 30, "stale_after_hours": 30,
                    "live_stale_after_minutes": int(LIVE_MAX_AGE.total_seconds() // 60),
                    "live_lane": live_lane_refresh(store, conf),
                    **collected_at_refresh(snap),
                    "expires_at": (now + timedelta(hours=48)).isoformat(timespec="seconds")},
        "capabilities": ["taxonomy", "channel_registry", "channel_families", "guide_catalogue", "events_by_day",
                         "today", "source_health", "fixture_corroboration", "status_observed_at", "event_tiers",
                         "event_history", "display_state", "published_window_coverage", "event_detail_coverage",
                         "event_source_coverage", "standings_summary"]
                        + (["channel_identity"] if identity_doc else [])
                        + ["channel_hints"]
                        + (["sports_catalog"] if any(a["kind"] == "sports_catalog" for a in assets) else [])
                        + (["day_browse"] if any(a["kind"].startswith("browse:") for a in assets) else [])
                        + (["channel_dictionary"] if dictionary_doc else [])
                        + (["channel_dictionary_parts"] if dictionary_split else [])
                        + (["guide_map_parts"] if guide_map_split else [])
                        + (["guide_map"] if guide_map_doc else [])
                        + (["live_status"] if live_doc else [])
                        + (["verified_broadcasts"] if any(e["broadcast_verified"] for e in events) else [])
                        + (["broadcast_links"] if any(e.get("broadcast_links") for e in events) else [])
                        + (["guide_corroborated_broadcasts"] if corroborated_links else [])
                        + (["scores"] if score_sources else [])
                        + (["standings"] if standings_docs else [])
                        + (["season_fixtures"] if any(a["kind"].startswith("fixtures:") for a in assets) else [])
                        + ["match_names", "uk_tv"]
                        + (["team_crests"] if crests_apisports else [])
                        + ["participant_countries"]
                        + ["taxonomy_icons", "participant_metadata", "feature_rank"]
                        + (["competition_logos"] if any(e.get("competition_logo") for e in events) else [])
                        + (["ppv_flag"] if any(e.get("ppv") for e in events) else [])
                        + (["f1_weekends"] if any(e.get("weekend_id") for e in events) else []),
        "assets": assets,
        "coverage": {"events": len(events), "today": len(todays), "by_sport": dict(sorted(by_sport.items())),
                     "published_window": published_coverage,
                     "tiers": {"core": core, "extra": len(events) - core},
                     "today_extra": len(extra_by_day.get(window[0], [])),
                     "corroborated": sum(e.get("fixture_confidence") == "corroborated" for e in events),
                     "verified_broadcasts": sum(e["broadcast_verified"] for e in events),
                     "guide_corroborated_broadcasts": corroborated_links,
                     "sports_known": len(taxonomy.SPORTS), "competitions_known": sum(len(t) for t in taxonomy.COMPETITIONS.values()),
                     "services_known": len({cid for t in SERVICES.values() for cid in t.values()}),
                     "families_known": len(CHANNEL_FAMILIES)},
        "rights": {"events": {"approved_sources": sorted(approved), "omitted_unapproved_sources": omitted},
                   "epg_programmes": "not_published",
                   # Master kill switch for team crests (additive). SLI publishes references only, never images.
                   "crests": {"sources": {"apisports": {
                                  "enabled": crests_apisports, "url_template": CREST_URL_TEMPLATE,
                                  "attribution": "Team crests © their owners, via API-Sports (media.api-sports.io); "
                                                 "identification only",
                                  "cache_days": CREST_CACHE_DAYS}},
                              "device_lookup": {"thesportsdb": {
                                  "enabled": crests_device,
                                  "attribution": "Team badges from TheSportsDB, looked up on the device"}},
                              "monogram_only": not (crests_apisports or crests_device)},
                   "broadcast_candidates": "channel_links_published_unverified",
                   "attribution": [{"source": s, "text": ATTRIBUTION[s][0], "licence": ATTRIBUTION[s][1]}
                                   for s in sorted({providers.SPORT_FAMILY.get(a, a) for a in approved}) if s in ATTRIBUTION]
                                  + ([{"source": "iptv_org_database", "text": "Channel dictionary from the iptv-org database",
                                       "licence": "Unlicense (public domain)"}] if dictionary_doc else [])},
        "display_policy": {"sports_today_body_cards": 10, "ppv_pinned_extra_card": True, "featured_tags": featured_tags,
                           "user_settings_override": True,
                           # Contract 4.3 (metadata), additive: what to feature and the default sport order.
                           "featured_competition_ids": list(metadata.FEATURED_COMPETITION_IDS),
                           "featured_event_count": metadata.FEATURED_COUNT,
                           "sport_order": metadata.default_sport_order(_priority_group),
                           "ranking": {"field": "feature_rank", "rule": metadata.RANK_RULE}},
        "notices": notices,
    }
    if any(a["kind"].startswith("fixtures:") for a in assets):
        manifest["compatibility"]["season_fixtures"] = {"enabled": True, "max_age_days": season_fixtures.MAX_AGE_DAYS,
                                                        "rule": SEASON_FIXTURES_RULE}
    manifest["compatibility"]["match_names"] = {"rule": MATCH_NAMES_RULE}
    manifest["compatibility"]["uk_tv"] = {"rule": UK_TV_RULE}
    if standings_docs:
        # Kill switch: publish_standings false (or no table inside the age limit) and these are absent: readers show none.
        manifest["compatibility"]["standings"] = {"enabled": True, "rule": STANDINGS_RULE}
        manifest["rights"]["standings"] = standings_rights(standings_docs)
        known = {row["source"] for row in manifest["rights"]["attribution"]}
        manifest["rights"]["attribution"] += [{"source": row["source"], "text": row["text"], "licence": row["licence"]}
                                              for row in manifest["rights"]["standings"]["sources"]
                                              if row["source"] not in known]
    if score_sources:
        # Kill switch: remove a source from score_approvals and the next feed says enabled=false by omission.
        manifest["compatibility"]["scores"] = {"enabled": True, "rule": SCORE_RULE}
        manifest["rights"]["scores"] = {"approved_sources": sorted(score_sources)}
    if private:
        manifest["visibility"] = "private"
        # Around Premier League and Champions League matches the owner's TVs look for news more often (contract 4.9).
        manifest["refresh"]["reader_poll_minutes"] = match_details.poll_minutes(
            store, conf, now, manifest["refresh"]["reader_poll_minutes"])
        manifest["rights"]["events"]["scope"] = "personal_use_private_repository"
        manifest["rights"]["guide_listed_events"] = "included_private"
        manifest["rights"]["broadcast_candidates"] = "channel_links_with_guide_names_and_times_private"
        if any(e.get("origin") == "guide_listing" for e in events):
            manifest["capabilities"].append("guide_listed_events")
        if any(a["kind"] == "highlights" for a in assets):
            manifest["capabilities"].append("highlights_private")
        if any(a["kind"] == "match_details" for a in assets):
            manifest["capabilities"].append("match_details_private")
        if any(isinstance(e.get("venue_details"), dict) for e in events):
            manifest["capabilities"].append("venue_details_private")
        if any(isinstance(e.get("venue_art"), dict) for e in events):
            manifest["capabilities"].append("venue_art_private")
        if any(isinstance(e.get("venue_map"), dict) for e in events):
            manifest["capabilities"].append("venue_map_private")
        if any(a.get("kind") == "venue_art_catalog" for a in assets):
            manifest["capabilities"].append("venue_art_catalog_private")
            manifest["venue_art"] = {"schema": venue_art.REF_SCHEMA, "catalog_kind": "venue_art_catalog",
                                      "asset_paths_relative_to": "KIPTV-bundled venue-art archive",
                                      "rotation": "reader_cycles_ordered_refs",
                                      "unknown_art_fallback": "reader_gradient"}
        if any(a["kind"].startswith(guide_supplement.KIND + ":") for a in assets):
            manifest["capabilities"].append(guide_supplement.KIND)
            manifest["rights"][guide_supplement.KIND] = "owner_decision_private_family_use_not_a_licence"
        manifest["notices"] = ["Private personal-use feed: never copy it to a public location."] + manifest["notices"]
    return manifest, files


COLLECTED_AT_EXPECTED = ("collected_at is when the sports collection behind the day assets last completed; generated_at "
                         "is only when this manifest was built (a live-lane publish renews it). A collected_at older "
                         "than the expected_interval_minutes plus a grace means the collection has stalled even though "
                         "the feed looks fresh: show 'collection stale'. Absent: unknown, fall back to generated_at.")


def collected_at_refresh(snap):
    """Optional ``refresh.collected_at`` / ``collected_at_expected``: the last full collection, which only
    ``Engine._materialize`` sets (``sports`` snapshot ``generated_at``); the live lane never touches it."""
    stamp = _z(((snap or {}).get("data") or {}).get("generated_at"))
    if not stamp:
        return {}
    return {"collected_at": stamp, "collected_at_expected": COLLECTED_AT_EXPECTED}


def live_lane_refresh(store, conf):
    """``refresh.live_lane`` (contract §4.2): the 15 minute cadence applies only while events are in play."""
    products = [n for n in providers.SPORTS if n.startswith("api_sports") and n != "api_sports_mma"]
    enabled = bool(conf.get("live_status", True) and conf["keys"].get("api_sports")
                   and any(conf["sports"].get(n) for n in products))
    row = {"enabled": enabled, "interval_minutes": LIVE_LANE_INTERVAL_MINUTES,
           "priority_interval_minutes": LIVE_PRIORITY_INTERVAL_MINUTES,
           "priority_competitions": ["football.premier_league", "football.champions_league"],
           "active_only_while_events_in_play": True, "quiet_slots_guard_minutes": LIVE_QUIET_SLOT_GUARD_MINUTES}
    try:
        last = store._get("live_lane") or {}
        stamp = _z(last.get("last_run"))
    except Exception:
        stamp = None
    if stamp:
        row["last_run_utc"] = stamp
    return row


def _interval_minutes(schedule):
    minutes = sorted(int(t[:2]) * 60 + int(t[3:]) for t in schedule if len(t) == 5)
    if len(minutes) < 2:
        return 1440
    gaps = [b - a for a, b in zip(minutes, minutes[1:])] + [minutes[0] + 1440 - minutes[-1]]
    return max(gaps)


def health_document(store, conf, snapshots, events=None, private=False, budget=None, crests=True):
    jobs = store.recent_jobs(300)
    latest = {}
    for job in jobs:
        if not job["state"].startswith("test_"):
            latest.setdefault(job["provider"], job)
    rows = []
    for kind, registry, enabled in (("sports", providers.SPORTS, conf["sports"]), ("epg", providers.EPG, conf["epg"])):
        for name in registry:
            if not enabled.get(name):
                continue
            snap = snapshots.get(kind + ":" + name)
            job = latest.get(name, {})
            rows.append({"id": name, "kind": kind, "label": registry[name][0], "state": job.get("state", "unknown"),
                         "last_attempt": job.get("time"), "last_success": snap["updated_at"] if snap else None,
                         "upstream_family": providers.SPORT_FAMILY.get(name) if kind == "sports" else providers.EPG_FAMILY.get(name)})
    guides = []
    for name, on in conf["epg"].items():
        quality = snapshots.get("epg-quality:" + name) if on else None
        if quality:
            q = quality["data"]
            guides.append({"id": name, "market": q.get("country"), "channels": q.get("channels", 0),
                           "full_24h": q.get("full_coverage_channels", {}).get("24h", 0),
                           "recognised_services": q.get("matched_canonical_channels", []),
                           "families": {k: {"channels": v["channels"], "full_24h": v["full_24h"]} for k, v in q.get("families", {}).items()},
                           "analysed_at": q.get("analysed_at")})
    document = {"schema": "sli.health/1", "sources": rows, "guides": guides,
                "note": "Measured on the SportsLiveInfo host; no programme text, URLs with credentials or error payloads."}
    collected = collected_at_refresh(snapshots.get("sports")).get("collected_at")
    if collected:
        document["collected_at"] = collected       # same value as the manifest's refresh.collected_at
    if events is not None:
        # S2 (optional): why events have no channel link, and what the narrow binds rule changes. Counts and ids only.
        policy = link_policy(conf)
        document["link_coverage"] = link_report.link_coverage(events, private=private, tier_of=event_tier)
        document["badges"] = badges.coverage(events, crests)
        document["binds_dry_run"] = dict(link_report.dry_run_binds(events, private=private, own_epg=policy.own_epg),
                                         active_rule=policy.binds_rule)
    if budget and (budget["near_limit"] or budget["skipped"]):
        document["asset_budget"] = budget      # only when an asset is at 80% of the reader cap or was skipped
    return document
