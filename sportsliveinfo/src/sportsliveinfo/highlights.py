"""Free official highlights videos, matched to fixtures (private feed only).

Optional feed asset ``highlights`` (``sli.highlights/1``, contract §4.10). It holds links, never video: a reader plays
them in the normal YouTube player.

The UK rights holders post free highlights on their own YouTube channels: Sky Sports (Premier League, EFL, Scottish
Premiership, WSL, cricket, boxing), TNT Sports (Premier League, UEFA competitions, rugby). Each channel has a public
listing of its newest 15 videos (Atom, no key, no account). A video is attached to a match only when

* its title says it is highlights and names both sides in one fixture ("Chelsea 0-2 Aston Villa"),
* it was posted after that match can have ended and within a few days of it,
* the score in the title is the score SportsLiveInfo has, when both are known, and
* exactly one fixture fits.

``oembed`` (YouTube's public lookup) then says whether the video still exists and may be played inside an app. A video
supplied by TheSportsDB is a second choice: kept only when that lookup shows a competition's own account (``OFFICIAL``)
and a title with both sides. TheSportsDB also links to re-uploads by unofficial accounts, which are refused.

Nothing here needs the owner. Kill switch: config ``publish_highlights`` (default true).
"""
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections import namedtuple
from datetime import datetime, timedelta, timezone

from . import linking, providers, season_fixtures, taxonomy, teams

SCHEMA = "sli.highlights/1"
STORE_KEY = "highlights"
COUNTER = "highlights"
DAILY_BUDGET = 700                       # listing and lookup requests per UTC day
RETAIN = timedelta(days=14)              # matches with a video
REMEMBER = timedelta(days=5)             # fixtures still waiting for one
WINDOW = timedelta(days=4)               # a video belongs to a match at most this long after its start
URGENT = timedelta(hours=8)              # after the expected end: a channel posts most of its videos in these hours
WAITING = timedelta(hours=40)
PASS_EVERY = timedelta(minutes=5)
EVERY_URGENT, EVERY_WAITING, EVERY_IDLE = timedelta(minutes=10), timedelta(hours=1), timedelta(hours=6)
RECHECK = timedelta(days=3)
MAX_LOOKUPS = 40                         # oembed calls per pass
MAX_VIDEOS, MAX_CRICKET_VIDEOS = 3, 6
LATEST_PER_CHANNEL, LATEST_DAYS = 3, 10
LISTING = "https://www.youtube.com/feeds/videos.xml?"
OEMBED = "https://www.youtube.com/oembed?format=json&url="

# uk: its videos were seen to be available in the United Kingdom (22 Dec 2026). expects: competitions it normally covers;
# they decide only how often the listing is read, never what a video is matched to. latest: sport label for newest
# highlights that belong to no single two-sided match (a darts session, a golf round, a Grand Prix).
Channel = namedtuple("Channel", "id name sports uk expects latest")
CHANNELS = (
    Channel("UCNAf1k0yIjyGu3k9BwAg3lg", "Sky Sports Premier League", ("football",), True, ("football.premier_league",), None),
    Channel("UCZ7wY7MRDSygp63HIEfdQZA", "Sky Sports Football", ("football",), True,
            ("football.championship", "football.league_one", "football.league_two", "football.scottish_premiership",
             "football.efl_cup", "football.la_liga", "football.bundesliga"), None),
    Channel("UC4i_9WvfPRTuRWEaWyfKuFw", "TNT Sports Football", ("football",), True,
            ("football.premier_league", "football.champions_league", "football.europa_league",
             "football.conference_league", "football.serie_a", "football.fa_cup"), None),
    Channel("UCJFWye1FV1dyHrq2g6XpBFA", "Sky Sports WSL", ("football",), True, ("football.wsl",), None),
    Channel("UCakRszbIjjGYtFrDPeg5Ieg", "SPFL", ("football",), False, ("football.scottish_premiership",), None),
    Channel("UCBzDz6beXDfMtfxQdEutD_w", "ITV Sport", ("football", "rugby_union"), False,
            ("football.efl_cup", "rugby_union.six_nations"), None),
    Channel("UClhp9g6TPiqCTOlcw0ROfNg", "TNT Sports", ("rugby_union", "cricket"), True, ("rugby_union.premiership",), None),
    Channel("UCkd4takjjF1EGD1TKIK2QiA", "Sky Sports Cricket", ("cricket",), True, ("cricket.test_championship",), None),
    Channel("UC_JQGBtA7P0RwkRxd7xpJcA", "Sky Sports Boxing", ("boxing",), True, (), "boxing"),
    Channel("UCB_qr75-ydFVKSF9Dmo6izg", "FORMULA 1", ("motorsport",), False, (), "motorsport"),
    Channel("UCRvCwDp_1DwOlOpnlJf9iYw", "Professional Darts Corporation", ("darts",), False, (), "darts"),
    Channel("UCvZwbZt6YZQ4wj_7qyjPDZw", "DP World Tour", ("golf",), True, (), "golf"),
    Channel("UCKwGZZMrhNYKzucCtTPY2Nw", "PGA TOUR", ("golf",), False, (), "golf"),
    Channel("UCDVYQ4Zhbm3S2dlz7P1GBDg", "NFL", ("american_football",), False, ("american_football.nfl",), None),
    Channel("UCWJ2lWNubArHWmf3FIHbfcQ", "NBA", ("basketball",), False, ("basketball.nba",), None),
    Channel("UCqFMzb-4AUf6WAIbl132QKA", "NHL", ("ice_hockey",), False, ("ice_hockey.nhl",), None),
)
# Accounts a TheSportsDB link may lead to (handles are unique; display names are not).
OFFICIAL = frozenset({"@nfl", "@nhl", "@nba", "@laliga", "@seriea", "@bundesliga", "@ligue1", "@mls", "@premierleague", "@uefa",
                      "@spfl", "@skysportsfootball", "@skysportspremierleague", "@tntsportsfootball", "@tntsports"})
BY_NAME = {channel.name: channel for channel in CHANNELS}
RANK = {channel.name: position for position, channel in enumerate(CHANNELS)}
# Earliest time after the start at which a match can be over, and the longest a video may follow the start.
OVER_AFTER = {"football": timedelta(minutes=100), "cricket": timedelta(hours=2), "boxing": timedelta(minutes=10)}
DEFAULT_OVER_AFTER = timedelta(minutes=80)
CRICKET_WINDOW = timedelta(days=7)       # a Test match has a video a day

_HIGHLIGHTS = re.compile(r"\bhighlights?\b", re.I)
_NOT_THIS_MATCH = re.compile(
    r"\b(?:classic|archive|every|montage|best (?:bits|moves|moments)|on this day|throwback|rewind|preview|podcast|press conference|weigh[ -]?in|workout|sparring|"
    r"reacts?|reaction|analys[ei]s|analyses|best goals|best saves|top \d+|season review|full match|esports?|"
    r"efootball|fc ?2\d|nba 2k|legends|u-?1[6-9]|u-?2[0-3]|under[ -]?(?:1[6-9]|2[0-3])|youth|academy)\b", re.I)
_OLD_SEASON = re.compile(r"\b(19\d\d|20\d\d)(?:\s*[/-]\s*\d\d(?:\d\d)?)?\b")
_WOMEN = re.compile(r"\b(?:women'?s?|ladies|wsl|w)\b", re.I)
_LEAD = re.compile(r"^\W*(?:(?:extended|full|match|fight|game|free)\s+)*(?:extended|highlights?|recap)\s*[:\-–—]\s*", re.I)
_TAIL = re.compile(r"\s+(?:(?:full|extended|match|game|fight|final|semi-?final|quarter-?final)\s+)*highlights?\b.*$", re.I)
_SCORED = re.compile(r"^(?P<a>.+?)\s+(?P<x>\d{1,3})\s*[-–]\s*(?P<y>\d{1,3})(?:\s*\([^)]*\))?\s+(?P<b>\D.*)$")
_VERSUS = re.compile(r"^(?P<a>.+?)\s+(?:v|vs|at|@)\.?\s+(?P<b>.+)$", re.I)
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_ATOM = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def enabled(conf):
    return conf.get("publish_highlights", True) is True


def active(conf):
    """Collected only for a feed that may carry them: the owner's private one."""
    return bool(enabled(conf) and conf.get("setup_complete") and (conf.get("private_feed") or {}).get("enabled"))


def _when(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _z(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- reading titles --------------------------------------------------------------------------------------------------

def decode_listing(data, channel_id):
    """``[{id, title, published}]`` of one channel listing; rows of another channel are dropped."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("Unexpected document type in a video listing")
    root = ET.fromstring(data)
    if root.tag != "{%s}feed" % _ATOM["a"]:
        raise ValueError("Not a video listing")
    rows = []
    for entry in root.findall("a:entry", _ATOM):
        video, owner = entry.findtext("yt:videoId", "", _ATOM), entry.findtext("yt:channelId", "", _ATOM)
        title, published = entry.findtext("a:title", "", _ATOM), _when(entry.findtext("a:published", "", _ATOM))
        if owner == channel_id and _VIDEO_ID.fullmatch(video) and title.strip() and published:
            rows.append({"id": video, "title": " ".join(title.split())[:200], "published": published})
    return rows


def parse_title(title, year):
    """The fixture a highlights title names: ``{a, b, score, women, extended}``, or None when it names none, or may be about
    another occasion. ``year`` is the year the video was posted."""
    if not _HIGHLIGHTS.search(title) or _NOT_THIS_MATCH.search(title):
        return None
    if any(abs(int(found.group(1)) - year) > 1 for found in _OLD_SEASON.finditer(title)):
        return None
    parts = [_TAIL.sub("", _LEAD.sub("", part)).strip() for part in re.split(r"\s*[|•]\s*|(?<=[!?])\s+", title)]
    # "Victory at Pittodrie | Aberdeen 0-3 Celtic": a part with a score is the fixture; other parts are headline.
    found = [(hit["a"], hit["b"], (int(hit["x"]), int(hit["y"]))) for hit in map(_SCORED.match, parts) if hit]
    found = found or [(hit["a"], hit["b"], None) for hit in map(_VERSUS.match, parts) if hit]
    if len(found) != 1:
        return None
    a, b, score = found[0]
    return {"a": a, "b": b, "score": score, "women": bool(_WOMEN.search(title)),
            "extended": bool(re.search(r"\bextended\b", title, re.I))}


def _names(name, brief, sport):
    """Spellings of one side in a channel's titles: the guide spellings, plus what only a one-sport channel can use
    ("Rangers" for the New York Rangers, "Spurs" for the Tottenham women)."""
    names, base = teams.side_names(name, brief, sport), teams.core(name)
    if sport == "football":
        for full, nicknames in teams.NICKNAMES.items():
            if base in nicknames:
                names += [full] + nicknames
        if base == "london city lionesses":
            names.append("london city")
    elif sport in linking._US_SPORTS:
        plain = teams.norm(name)
        names.append(next((two for two in teams._TWO_WORD_NICKNAMES if plain.endswith(" " + two)), plain.split(" ")[-1]))
    return list(dict.fromkeys(names))


def _same_sides(a, b):
    (a1, a2), (b1, b2) = [[set(side) for side in row["names"]] for row in (a, b)]
    return bool(a1 & b1 and a2 & b2) or bool(a1 & b2 and a2 & b1)


def _is_side(text, names, sport):
    """Whether ``text`` is this side: one of its known spellings, or the same club written with different affixes."""
    plain = teams.norm(teams.plain(text))
    if not plain:
        return False
    if plain in names or teams.core(text) in names:
        return True
    generic = linking._RUGBY_GENERIC | linking._GENERIC if sport.startswith("rugby") else None
    return linking.same_team(linking.team_key(text), linking.team_key(names[0]), generic)


def _fits(row, video, wanted):
    """1 when the title is ``row``'s fixture in that order, -1 when reversed, 0 when it is not."""
    start = _when(row["start"])
    longest = CRICKET_WINDOW if row["sport"] == "cricket" else WINDOW
    if not start + OVER_AFTER.get(row["sport"], DEFAULT_OVER_AFTER) <= video["published"] <= start + longest:
        return 0
    if row["women"] != wanted["women"]:
        return 0
    home, away = row["names"]
    for direction, first, second in ((1, home, away), (-1, away, home)):
        if _is_side(wanted["a"], first, row["sport"]) and _is_side(wanted["b"], second, row["sport"]):
            known = row.get("score")
            if known and wanted["score"] and row["sport"] != "cricket" and list(wanted["score"][::direction]) != list(known):
                return 0
            return direction
    return 0


def match(video, wanted, fixtures, sports):
    """The one fixture a video shows, or None. Two meetings of the same sides: the latest that can be over by then."""
    fits = [row for row in fixtures if row["sport"] in sports and _fits(row, video, wanted)]
    if not fits:
        return None
    fits.sort(key=lambda row: row["start"], reverse=True)
    best = fits[0]
    return best if all(_same_sides(best, row) for row in fits[1:]) else None


# ---- fixtures --------------------------------------------------------------------------------------------------------

def _fixture(ids, sport, competition_id, competition, sides, short, start, score, status, women):
    names = [_names(name, brief, sport) for name, brief in zip(sides, short)]
    if len(sides) != 2 or not all(names):
        return None
    return {"ids": ids, "sport": sport, "competition_id": competition_id, "competition": competition, "home": sides[0],
            "away": sides[1], "names": names, "start": _z(start), "score": score, "status": status, "women": women}


def _from_event(event):
    names, start = event.get("participants") or [], _when(event.get("start_utc"))
    if len(names) != 2 or not start or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS:
        return None
    short = event.get("participants_short") or []
    score, value = event.get("score"), None
    if event.get("status_normalized") == "finished" and isinstance(score, dict):
        value = [score.get("home"), score.get("away")]
        value = value if all(isinstance(v, int) and not isinstance(v, bool) for v in value) else None
    text = " ".join(map(str, names)) + " " + str(event.get("competition") or "")
    women = bool(re.search(r"\b(?:women'?s?|ladies|wfc|wsl)\b", text, re.I)) or event.get("competition_id") in taxonomy._WOMENS_CATEGORIES
    row = _fixture(list(event.get("source_events") or [event["id"]]), event.get("sport") or "other",
                   event.get("competition_id"), event.get("competition") or "", names,
                   short if len(short) == 2 else [None, None], start, value, event.get("status_normalized"), women)
    if row and event.get("participant_crests"):
        row["crests"] = event["participant_crests"]
    if row and isinstance(event.get("highlight_url"), str):
        row["supplied"] = event["highlight_url"]
    return row


def _known_fixtures(store, held, now):
    """Fixtures a video may belong to: started in the last days, from this pass and remembered from earlier ones."""
    found = [row for row in (_from_event(e) for e in ((store.snapshot("sports") or {}).get("data") or {}).get("events") or []
                             if e.get("origin") != "guide_listing") if row]
    documents, _ = season_fixtures._stored(store)
    seen = {i for row in found for i in row["ids"]}
    for doc in documents.values():
        for item in doc.get("matches") or []:
            start = _when(item.get("start_utc"))
            if (item["id"] in seen or not start or not now - WINDOW <= start <= now or not item.get("home") or not item.get("away")):
                continue
            score = item.get("score")
            row = _fixture([item["id"]], "football", doc["competition_id"], doc.get("competition") or "",
                           [item["home"]["name"], item["away"]["name"]], [item["home"]["short"], item["away"]["short"]], start,
                           [score["home"], score["away"]] if item.get("status") == "finished" and score else None,
                           item.get("status"), False)
            if row:
                found.append(row)
    out = {}
    for row in list(held.get("fixtures") or []) + found:
        start = _when(row["start"])
        if not now - REMEMBER - (timedelta(days=3) if row["sport"] == "cricket" else timedelta(0)) <= start <= now:
            continue
        # A later reading replaces the remembered one, whichever source id it leads with.
        twin = next((key for key, old in out.items() if set(old["ids"]) & set(row["ids"])
                     or (abs(_when(old["start"]) - start) <= timedelta(hours=3) and old["sport"] == row["sport"]
                         and old["women"] == row["women"] and set(old["names"][0]) & set(row["names"][0])
                         and set(old["names"][1]) & set(row["names"][1]))), None)
        old = out.pop(twin, {}) if twin else {}
        merged = {k: old.get(k) if row.get(k) is None else row[k] for k in {**old, **row}}     # every field stays present
        merged["ids"] = list(dict.fromkeys(row["ids"] + old.get("ids", [])))
        out[merged["ids"][0]] = merged
    return [row for row in out.values() if row.get("status") not in ("postponed", "cancelled")]


def waiting(fixtures, matches, now, competitions):
    """Finished-by-now fixtures of these competitions that still have no video, with the time since they can be over."""
    done = {i for row in matches.values() for i in row["ids"] if row["videos"]}
    out = []
    for row in fixtures:
        since = now - _when(row["start"]) - OVER_AFTER.get(row["sport"], DEFAULT_OVER_AFTER)
        if row["competition_id"] in competitions and timedelta(0) <= since <= WAITING and not done & set(row["ids"]):
            out.append((row, since))
    return out


def due(store, now):
    """Whether a pass is worth starting (each channel then has its own interval)."""
    last = _when(store._get(STORE_KEY + "_at"))
    return last is None or now - last >= PASS_EVERY


def _interval(channel, fixtures, matches, now):
    ages = [since for _, since in waiting(fixtures, matches, now, channel.expects)]
    return EVERY_URGENT if any(age <= URGENT for age in ages) else EVERY_WAITING if ages else EVERY_IDLE


# ---- collecting ------------------------------------------------------------------------------------------------------

class _Budget(RuntimeError):
    pass


def _get(engine, url, max_bytes):
    try:
        engine.store.increment(COUNTER, DAILY_BUDGET)
    except RuntimeError:
        raise _Budget("daily request budget used") from None
    return providers.fetch(url, max_bytes=max_bytes)


def _listing(engine, channel):
    """The channel's newest videos: full-length uploads only when YouTube offers that list, else every upload."""
    for query in ("playlist_id=UULF" + channel.id[2:], "channel_id=" + channel.id):
        try:
            return decode_listing(_get(engine, LISTING + query, 2_000_000), channel.id)
        except providers.UpstreamHTTPError as exc:
            if exc.status != 404 or query.startswith("channel_id"):
                raise
    return []


def _lookup(engine, video_id):
    """``{"channel", "embeddable"}`` for a video that exists, None for one that is gone. Raises when it cannot tell."""
    target = urllib.parse.quote("https://www.youtube.com/watch?v=" + video_id, safe="")
    try:
        payload = json.loads(_get(engine, OEMBED + target, 100_000))
    except providers.UpstreamHTTPError as exc:
        if exc.status == 401:
            return {"channel": None, "handle": "", "title": "", "embeddable": False}   # YouTube's own player only
        if exc.status in (400, 403, 404):
            return None
        raise
    return {"channel": str(payload.get("author_name") or "")[:80] or None, "embeddable": True,
            "handle": str(payload.get("author_url") or "").rsplit("/", 1)[-1].casefold(),
            "title": " ".join(str(payload.get("title") or "").split())[:200]}


def _order(video):
    return (RANK.get(video["channel"], len(RANK)), video["extended"], video["published"] or "", video["id"])


def _supplied_id(url):
    parsed = urllib.parse.urlsplit(url)
    value = (urllib.parse.parse_qs(parsed.query).get("v") or [""])[0] or parsed.path.strip("/").split("/")[-1]
    return value if _VIDEO_ID.fullmatch(value) else None


def _attach(matches, fixture, video):
    """Add one video to its match; True when that changed something."""
    key = next((k for k, row in matches.items() if set(row["ids"]) & set(fixture["ids"])), fixture["ids"][0])
    row = matches.setdefault(key, {"videos": []})
    row.update({k: fixture[k] for k in ("ids", "sport", "competition_id", "competition", "home", "away", "start")})
    if fixture.get("crests"):
        row["crests"] = fixture["crests"]
    if any(old["id"] == video["id"] for old in row["videos"]):
        return False
    limit = MAX_CRICKET_VIDEOS if fixture["sport"] == "cricket" else MAX_VIDEOS
    kept = sorted(row["videos"] + [video], key=_order)[:limit]
    changed = [v["id"] for v in kept] != [v["id"] for v in row["videos"]]
    row["videos"] = kept
    return changed


def collect(engine, now=None, *, force=()):
    """One pass: read the listings that are due, attach new videos, look new ones up. Returns the number of changes a
    reader would see. ``force``: competitions whose channels are read whatever their interval."""
    from .engine import SAFE_ERRORS, _sports_failure          # engine imports this module
    store, now = engine.store, (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if not active(store.config()):
        return 0
    held = store._get(STORE_KEY) or {}
    stamp = now.isoformat(timespec="seconds")
    store._put(STORE_KEY + "_at", stamp)
    matches = {key: dict(row, videos=[dict(v) for v in row["videos"]]) for key, row in (held.get("matches") or {}).items()
               if _when(row["start"]) >= now - RETAIN}
    latest = {name: [dict(v) for v in rows] for name, rows in (held.get("latest") or {}).items() if name in BY_NAME}
    states, fixtures = dict(held.get("channels") or {}), _known_fixtures(store, held, now)
    changed, read, notes = 0, 0, []
    for channel in CHANNELS:
        state = states.get(channel.id) or {}
        tried = _when(state.get("tried")) or now - timedelta(days=99)
        if now - tried < _interval(channel, fixtures, matches, now) and not set(force) & set(channel.expects):
            continue
        state = states[channel.id] = dict(state, tried=stamp)
        try:
            rows = _listing(engine, channel)
        except _Budget as exc:
            notes.append(str(exc))
            break
        except SAFE_ERRORS as exc:
            state["failures"] = state.get("failures", 0) + 1
            notes.append("%s: %s" % (channel.name, _sports_failure(exc)))
            continue
        read += 1
        state.update(read=stamp, failures=0)
        newest = []
        for item in rows:
            wanted = parse_title(item["title"], item["published"].year)
            fixture = match(item, wanted, fixtures, channel.sports) if wanted else None
            video = {"id": item["id"], "title": item["title"], "channel": channel.name, "published": _z(item["published"]),
                     "extended": bool(wanted and wanted["extended"])}
            if item["id"] in (held.get("refused") or {}):
                continue
            if fixture:
                changed += _attach(matches, fixture, video)
            elif (channel.latest and _HIGHLIGHTS.search(item["title"]) and not _NOT_THIS_MATCH.search(item["title"])
                  and item["published"] >= now - timedelta(days=LATEST_DAYS)):
                newest.append(video)
        if channel.latest:
            known = {video["id"]: video for video in latest.get(channel.name) or []}
            newest = [known.get(video["id"], video) for video in newest[:LATEST_PER_CHANNEL]]
            changed += [v["id"] for v in newest] != list(known)
            latest[channel.name] = newest
    refused = {video: day for video, day in (held.get("refused") or {}).items() if _when(day) >= now - RETAIN}
    _supplied(fixtures, matches, refused)
    changed += _check(engine, matches, latest, refused, now, notes, SAFE_ERRORS)
    matches = {key: row for key, row in matches.items() if row["videos"]}
    kept = {"matches": matches, "latest": latest, "channels": states, "fixtures": fixtures, "refused": refused}
    if kept != held:                         # most passes find nothing due: no write then
        store._put(STORE_KEY, kept)
    if read or changed or notes:
        store.job("highlights", "partial" if notes else "ok", "%d of %d channels read; %d matches with a video; %d changes%s" % (
            read, len(CHANNELS), len(matches), changed, "; " + "; ".join(notes[:3]) if notes else ""))
        engine._log_job("highlights")
    return changed


def _supplied(fixtures, matches, refused):
    """Propose TheSportsDB's own video link for a finished match no channel covers; ``_check`` decides."""
    for row in fixtures:
        video = _supplied_id(row["supplied"]) if row.get("supplied") else None
        has = any(m["videos"] for m in matches.values() if set(m["ids"]) & set(row["ids"]))
        if video and row.get("status") == "finished" and not has and video not in refused:
            _attach(matches, row, {"id": video, "title": "", "channel": None, "published": None, "extended": False,
                                   "supplied": True, "names": row["names"]})


def _trusted(video, found):
    """A supplied link: a competition's own account, playable in an app, naming both sides and no other season."""
    text, year = " %s " % teams.norm(found["title"]), datetime.now(timezone.utc).year
    return (found["embeddable"] and found["handle"] in OFFICIAL and not _NOT_THIS_MATCH.search(found["title"])
            and all(any(" %s " % name in text for name in side) for side in video["names"])
            and all(abs(int(hit.group(1)) - year) <= 1 for hit in _OLD_SEASON.finditer(found["title"])))


def _check(engine, matches, latest, refused, now, notes, errors):
    """Look up videos not looked up yet or not lately; drop those that are gone. Returns the visible changes."""
    changed, lookups = 0, 0
    rows = sorted(matches.values(), key=lambda row: row["start"], reverse=True)
    for holder in [row["videos"] for row in rows] + list(latest.values()):
        for video in list(holder):
            checked = _when(video.get("checked"))
            if checked and now - checked < RECHECK:
                continue
            if lookups >= MAX_LOOKUPS:
                return changed
            lookups += 1
            try:
                found = _lookup(engine, video["id"])
            except _Budget as exc:
                notes.append(str(exc))
                return changed
            except errors:
                continue                             # unknown is not gone: keep it and ask again next pass
            if found is None or (video.get("supplied") and not _trusted(video, found)):
                holder.remove(video)
                changed += bool(checked)
                refused[video["id"]] = now.isoformat(timespec="seconds")
                continue
            changed += video.get("embeddable") != found["embeddable"]
            video.update(embeddable=found["embeddable"], checked=now.isoformat(timespec="seconds"))
            if video.get("supplied"):
                video.update(channel=found["channel"], title=found["title"])
    return changed


# ---- publishing ------------------------------------------------------------------------------------------------------

def _public_video(video):
    channel = BY_NAME.get(video["channel"])
    row = {"video_id": video["id"], "url": "https://www.youtube.com/watch?v=" + video["id"], "title": video["title"],
           "channel": video["channel"], "extended": video["extended"], "embeddable": video["embeddable"]}
    if video["published"]:
        row["published_at"] = video["published"]
    if channel and channel.uk:
        row["uk_available"] = True
    return row


def document(store, conf, events=()):
    """The private feed's ``highlights`` asset, or None. Newest match first; only videos that were looked up."""
    if not enabled(conf):
        return None
    held = store._get(STORE_KEY) or {}
    published = {i: event["id"] for event in events for i in event.get("source_events") or [event["id"]]}
    rows = []
    for row in (held.get("matches") or {}).values():
        videos = [_public_video(v) for v in row["videos"] if v.get("checked")]
        if not videos:
            continue
        out = {"sport": row["sport"], "competition": row["competition"],
               "home": row["home"], "away": row["away"], "start_utc": row["start"], "videos": videos}
        event_id = next((published[i] for i in row["ids"] if i in published), None)
        season_id = next((i for i in row["ids"] if str(i).startswith("football-data:")), None)
        if row.get("competition_id"):
            out["competition_id"] = row["competition_id"]
        if event_id:
            out["event_id"] = event_id
        if season_id:
            out["season_match_id"] = season_id
        if row.get("crests"):
            out["participant_crests"] = row["crests"]
        rows.append(out)
    rows.sort(key=lambda row: (row["start_utc"], row["home"]), reverse=True)
    latest = [dict(_public_video(video), sport=BY_NAME[name].latest)
              for name, videos in (held.get("latest") or {}).items() if name in BY_NAME for video in videos if video.get("checked")]
    latest.sort(key=lambda row: (row["published_at"], row["video_id"]), reverse=True)
    return {"schema": SCHEMA, "matches": rows, "latest": latest} if rows or latest else None
