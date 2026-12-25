"""Channels that belong to one club ("EFL CH | Lake City (Stream 1)", "LAKE CITY F.C (MATCH-TIME ONLY)").

Many playlists carry a channel per club that has a picture only while that club plays. No guide lists them and their
guide ids are unreliable (one club's channel carries another club's id), so the club is read from the name alone. What a
name proves is limited: it says whose channel this is, never that a match will be shown there. So the TV shows it as
"club channel", after every confirmed channel, and nothing here binds, confirms or changes a link.

The rules are published as data (``channels.club_channels``): a reader applies the patterns, so a correction needs no TV
update. This module is the reference; ``schemas/fixtures/sli-v1/club-cases.json`` holds the results a reader must give.
The playlist itself never leaves the TV.
"""
import re
from datetime import datetime, timedelta, timezone

from . import event_slots, teams

EFL = ["football.championship", "football.league_one", "football.league_two"]
# First pattern found in the name wins; group 1 is the club. Competitions are the league matches such a channel carries:
# cup ties and other clubs of the same name (women, youth) are left out because these services do not promise them.
RULES = [
    {"id": "nba_team", "pattern": r"^\s*(?:US\s+)?NBA\b\s*(?:\([A-Z]{2,3}\))?\s+(.+)$", "competitions": ["basketball.nba"]},
    {"id": "efl", "pattern": r"^\s*EFL\s+(?:CH|L1|L2)\s*\|\s*(.+)$", "competitions": EFL},
    {"id": "spfl", "pattern": r"^\s*SPFL\s*\|\s*(.+)$", "competitions": ["football.scottish_premiership"]},
    {"id": "match_time_only", "pattern": r"^\s*([^|:]+?)\s*\(\s*match[- ]time only\s*\)\s*$",
     "competitions": ["football.premier_league", "football.la_liga", *EFL, "football.scottish_premiership"]},
    # Spanish club channels carry the club's own next kick-off: "LAKE CITY CF (Sun 17:30 UK)".
    {"id": "club_with_time", "pattern": r"^\s*([^|:(]+?)\s*\(\s*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+\d{1,2}[:.]\d{2}\s*uk\s*\)\s*$",
     "competitions": ["football.la_liga"]},
]
# Removed from the club text, in order, until nothing changes.
STRIP = [r"\s*\([^()]*\)\s*$", r"\s+(?:hd|fhd|uhd|sd|4k)\s*$", r"\s+(?:player\s+)?tv\s*$"]
OPENS_BEFORE = timedelta(minutes=15)       # from here to the expected end the channel may be offered as "on now"
AHEAD = timedelta(days=8)

_RULES = [(rule, re.compile(rule["pattern"], re.I)) for rule in RULES]
_STRIP = [re.compile(pattern, re.I) for pattern in STRIP]


def document():
    """The rules as published in the ``channels`` asset."""
    return {"rules": RULES, "strip": STRIP, "label": "club_channel", "opens_before_minutes": int(OPENS_BEFORE.total_seconds() // 60),
            "pattern_syntax": "java/ecmascript regex, find() ignoring case on the provider name; group 1 is the club"}


def club_of(name):
    """{"names": [spellings], "competitions": [...]} for a club channel's name, else None."""
    for rule, pattern in _RULES:
        match = pattern.search(str(name or ""))
        if not match:
            continue
        text, before = match.group(1), None
        while text != before:
            before = text
            for strip in _STRIP:
                text = strip.sub("", text)
        text = re.sub(r"(?<![^\W\d_])([^\W\d_])\.(?=[^\W\d_](?![^\W\d_]))", r"\1", text)      # "A.F.C" -> "AFC"
        names = list(dict.fromkeys(value for value in (teams.norm(teams.plain(text)), teams.core(teams.plain(text)))
                                   if len(value) >= 3))
        # An event channel ("SPFL | Lake City vs Hill Town") or a numbered one ("League Pass 01") is not a club's channel.
        if not names or re.search(r"\d$", text) or event_slots._SIDES.search(" " + text + " "):
            return None
        return {"names": names, "competitions": list(rule["competitions"])}
    return None


def side_of(club, event):
    """0 or 1: the side of ``event`` this club is, or None. One whole published spelling, in one of the competitions."""
    if not club or event.get("competition_id") not in club["competitions"]:
        return None
    sides = (event.get("match_names") or {}).get("sides") or []
    if len(sides) != 2:
        return None
    if any(teams._WOMEN.search(value) for side in sides for value in side):
        return None                                  # these services carry the men's matches
    hits = [side for side in (0, 1) if set(club["names"]) & set(sides[side])]
    return hits[0] if len(hits) == 1 else None


def next_match(club, events, now):
    """The club's match under way or next to start within ``AHEAD``: (event, side, "now"|"later"), or None."""
    found = []
    for event in events:
        side = side_of(club, event)
        if side is None or event.get("status_normalized") in ("finished", "postponed", "cancelled"):
            continue
        try:
            start = datetime.fromisoformat(event["start_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
            end = datetime.fromisoformat(event["expected_end_utc"].replace("Z", "+00:00")) if event.get("expected_end_utc") \
                else start + timedelta(hours=2)
        except (KeyError, TypeError, ValueError):
            continue
        if end > now and start <= now + AHEAD:
            found.append((start, str(event["id"]), event, side))
    if not found:
        return None
    start, _, event, side = min(found, key=lambda row: row[:2])
    return event, side, "now" if start - OPENS_BEFORE <= now else "later"
