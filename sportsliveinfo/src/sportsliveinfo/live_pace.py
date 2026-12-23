"""How the day's remaining free requests are shared between the Premier League and Champions League matches.

Pure: no clock, network or storage. Two suppliers with separate daily limits:

* API-Sports: the live board (one request, every match: status, score, scorers), the line-ups once a match, and one read
  per match at full time;
* Highlightly: statistics during play, at half-time and at full time, one match a request.

What is certain to be needed is set aside first (line-ups, half-time, full time). The rest is spread evenly over the
minutes still to be played today, so the afternoon cannot use up the evening, and a quiet day is read more often. The sum
is made again before every pass from the stored counters, so a restart, a late kick-off or extra time corrects itself.
"""
from collections import namedtuple
from datetime import timedelta

MATCH = timedelta(hours=2)          # kick-off to final whistle, half-time included
BOARD_FLOOR, BOARD_CEILING = 5, 30              # minutes between live boards
STATS_FLOOR, STATS_CEILING = 5, 45              # minutes between statistics of one match
SPARE_FLOOR = 10                                # the same from API-Sports, for a match Highlightly does not serve
MARGIN = 2                                      # requests not planned for, per supplier
LAST_MINUTES = 15

# phase: before, waiting (kick-off time passed, not seen in play), play, half_time, over, off
# second: Highlightly serves this match's statistics
Match = namedtuple("Match", "phase start needs_lineups needs_half needs_final needs_stats_final second")
Pace = namedtuple("Pace", "board stats spare playing owed_api owed_second board_minutes match_minutes")
ACTIVE = ("before", "waiting", "play", "half_time")


def span(match, now, midnight):
    """(from, to) of the play still to come today, or None."""
    if match.phase not in ACTIVE or match.start >= midnight:
        return None
    end = match.start + MATCH
    if match.phase in ("play", "half_time"):
        end = max(end, now + timedelta(minutes=10))         # extra time, or a late start
    start, end = max(match.start, now), min(end, midnight)
    return (start, end) if end > start else None


def _minutes(delta):
    return delta.total_seconds() / 60


def _pace(minutes, requests, floor, ceiling):
    """Minutes between requests, or None when there are none to spend."""
    return None if requests < 1 else min(ceiling, max(floor, minutes / requests))


def plan(matches, now, api_room, second_room):
    """The pace of everything from ``now`` to UTC midnight, given the requests each supplier still allows today."""
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    # Matches at the same time share the board; each needs its own statistics.
    spans, second, spare = [], 0.0, 0.0
    for match in matches:
        found = span(match, now, midnight)
        if found:
            spans.append(found)
            if match.second:
                second += _minutes(found[1] - found[0])
            else:
                spare += _minutes(found[1] - found[0])
    union, reach = 0.0, now
    for start, end in sorted(spans):
        if end > reach:
            union += _minutes(end - max(start, reach))
            reach = end
    today = [m for m in matches if m.phase != "off" and m.start < midnight]
    owed_api = sum(m.needs_lineups + m.needs_final + (m.needs_half and not m.second) for m in today)
    owed_second = sum((m.needs_stats_final + m.needs_half) for m in today if m.second)
    # The last minutes of the day's last match may use the margin: that is when the final whistle has to be seen.
    free = api_room - owed_api - (0 if union <= LAST_MINUTES else MARGIN)
    board = _pace(union, free, BOARD_FLOOR, BOARD_CEILING) or BOARD_CEILING
    left = free - union / board
    return Pace(board=board, stats=_pace(second, second_room - owed_second - MARGIN, STATS_FLOOR, STATS_CEILING),
                spare=_pace(spare, left, SPARE_FLOOR, STATS_CEILING) if spare else None,
                playing=any(start <= now for start, _ in spans), owed_api=owed_api, owed_second=owed_second,
                board_minutes=union, match_minutes=second)
