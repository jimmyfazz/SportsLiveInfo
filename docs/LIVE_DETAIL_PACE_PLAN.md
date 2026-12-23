# Match statistics as often as the free requests allow

**State: built in 0.3.52 (23 Dec 2026).** This page first held a plan written before the providers were tested; its central idea (one API-Sports call for every match in play) does not work on the owner's plan, which refuses `fixtures?ids=`. What follows is what was built.

**Owner's request:** fresher statistics for live matches from the free daily requests, shared by a rule that "adjusts dependent on number of games". No paid source, nothing to match or correct by hand, one key per service.

## What the providers allow (tested 23 Dec 2026 with `tools/probe_match_statistics.py`)

| | API-Sports | Highlightly |
|---|---|---|
| Live board: all scores, goals and cards in one call | yes | not used |
| Statistics during play | yes, 8 a team, one match a call | yes, 13 a team in a smaller league, one match a call |
| Statistics after full time | expected, not seen for a Premier League match | yes, 40 a team (Premier League) |
| Several matches in one call | **refused** | not tested |
| Day ends | midnight UTC | set by RapidAPI; every answer says how many calls are left |

**Not proven:** Highlightly statistics during a Premier League match, and how often either provider changes its figures.

## The rule (`live_pace.py`)

1. **Set aside what is certain to be needed:** one line-up call and one full-time call per match (API-Sports); one half-time and one full-time call per match (Highlightly).
2. **Spread the rest over the minutes still to be played today.** Matches at the same time share the live board, but each needs its own statistics.
3. **Limits:** boards 5 to 30 minutes apart, statistics of one match 5 to 45 minutes apart.
4. **Work it out again before every pass** from the stored counters, so a restart, a late kick-off, extra time or a postponement corrects itself.

A match Highlightly does not serve (two empty answers, no certain match number, a refusal, or no calls left) gets half-time, full-time and any spare calls from API-Sports. During play one match never mixes the two.

## Results: real SLI code, made-up answers, whole days in one-minute steps

| Day | Live board every | Statistics of each match | API-Sports live calls (limit 60) | Highlightly calls (limit 80, 20 already used) |
|---|---|---|---|---|
| Boxing Day, 7 matches | 11-12 min | 12 min in the evening, 12-24 in the afternoon | 60 | 78 |
| Saturday, 8 matches | 12-14 min | 12-24 min | 60 | 78 |
| Champions League, 2 + 7 | 5-6 min | 12-24 min | 58 | 80 |
| 18 matches at once | 5-6 min | twice or three times, and full time | 58 | 80 |
| One evening match | 5 min | 5 min | 26 | 40 |
| Boxing Day without Highlightly | 13-15 min | half-time and full time | 60 | 0 |

Every match on every one of these days got its line-ups and full-time statistics. A finished match is seen within about 13 minutes of the whistle.

## Other parts

- **Highlightly's own lists are cut:** football lists for today only, once a day. Whole seasons and rounds come from other sources. On match days the scheduled collections leave up to 60 calls for the matches.
- **"Requests left":** `supplier_room` follows the number Highlightly sends until its day ends, and keeps three unused.
- **TV refresh:** the private manifest says 5 minutes instead of 30 from an hour before kick-off until about half an hour after the match. TVs that already obey `reader_poll_minutes` need no update.
- **Privacy:** none of this reaches the public feed. Highlightly's status and score are never copied into `live_observations`, which the public feed uses.

## Not done, on purpose

- **More than one key or account per service.** Both providers' terms rule it out (`RIGHTS_RECORD.md`).
- **A higher daily cap for Highlightly** (80 of its 100): after some weeks of reading its own count.

## To check on 26 December from 12:30 UK

Match-detail line in the App log ("API-Sports and Highlightly calls ... statistics held for N of M in play"), `statistics_source` in the private `match_details` asset, and whether figures move between reads.
