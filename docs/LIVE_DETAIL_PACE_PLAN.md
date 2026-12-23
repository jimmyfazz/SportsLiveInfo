# Plan: match statistics as often as the free requests allow

**State: a plan only (23 Dec 2026). No code changed. Written against `main` `61c8e4b` (0.3.51), where the full suite passed: 861 tests.**

**Owner's request:** more efficient use of the daily requests, so that statistics for live matches are fresher, and a rule that "adjusts dependent on number of games". No paid source. Nothing for the owner to match or correct by hand.

## What is there today

| | Code | Today |
|---|---|---|
| Live board, football | `engine.live_lane`, `LIVE_PRIORITY_INTERVAL` | every 10 minutes during a Premier League or Champions League match, else 30 |
| Statistics and line-ups | `match_details.collect`, `LIVE_EVERY`, `DAILY_BUDGET` | every 30 minutes, at most 20 calls a day |
| Matches in one detail call | `match_details.BATCH` | up to 20 (`fixtures?ids=`) |
| Football live budget | `live_daily_budget(80)` | 60 a day, 20 kept back for the scheduled refreshes |

One detail call serves every match being played at that moment. **So the cost follows the hours of play, not the number of matches:** ten matches at 15:00 cost the same as one.

A detail call returns whole fixture records, so it can also carry the score and status of its matches. While it runs, the 10-minute board reads for those same matches are not needed.

## The change

1. **During priority play, the detail call becomes the fast one.** It also updates `live_observations` (status, score) for its matches, through the same checks as the board. The board goes back to every 30 minutes and serves the other matches.
2. **Its pace follows the day.** At each tick:
   - `left` = minutes of priority play still to come today (UTC day, overlapping matches counted once);
   - `free` = live budget - used - board reads still needed - one full-time call per kick-off slot - 2;
   - `pace` = `left / free`, never faster than 5 minutes, never slower than 30.
3. **Which matches ride along:** the due Premier League and Champions League matches first, then other followed UK football by the feed's own rank, up to 20. Others never cause a call of their own. A competition without statistics simply has none.
4. **Line-ups and the full-time call stay as they are.** `DAILY_BUDGET = 20` goes; the live budget is the only cap.
5. **If `ids` is refused** (`match_details_single`), today's behaviour stays: board every 10 minutes, one match a call.

## What it costs (arithmetic, no network)

A model of the rule with the feed's own constants. Boards are counted for other football from 12:00 to 23:00 UTC except in the first row.

| Day | Board | Detail | Total of 60 | Minutes between detail calls |
|---|---|---|---|---|
| One evening match, nothing else | 4 | 25 | 29 | 5 |
| One match | 22 | 25 | 47 | 5 |
| Two kick-off times | 22 | 36 | 58 | 5 to 8 |
| Saturday, three kick-off times | 22 | 36 | 58 | 5 to 14 |
| Saturday, four kick-off times | 22 | 37 | 59 | 5 to 20 |
| Champions League night, 18 matches | 22 | 36 | 58 | 5 to 8 |

3,000 random days never passed 60. **Not in the model:** line-up calls before kick-off, retries, the evening reserve (`LIVE_EVENING_SHARE`), the 10-minute guard in `_live_tick`, and extra time. The real rule must count them.

## Where

- `match_details.py`: a pure `detail_pace(now, spans, used, budget, board_needed)`; `_due` uses its answer in place of `LIVE_EVERY`; `COMPETITIONS` split into priority and riding along.
- `engine.py`: `_live_tick` guard (now 10 minutes) lowered to the pace; `live_lane` leaves the 10-minute cadence to the detail call; `_live_priority` keeps back calls by the new sum; the detail call's rows also go to the observations.
- `feed.py`: `refresh.live_lane` and its rule texts, `LIVE_PRIORITY_INTERVAL_MINUTES` and the contract §4.9 must say the new cadence, in the same change.
- **Publications:** a 5-minute pace is up to 24 publications for one match, about 36 on a busy day, against `GROWTH_LIVE_COMMITS_PER_DAY_BUDGET` = 60. Publish only when something a reader shows changed, and one publication for all matches of a call.

## Tests to write

1. The table above, as cases of the pure function, and the random-day property: used + kept back never above the budget.
2. Ten matches at one time cost the same as one.
3. A restart in mid-afternoon: the pace comes from the stored counters; no burst.
4. A match that starts late, is postponed, or goes to extra time.
5. A failed call is counted and not repeated at once; 429 defers as today.
6. `ids` refused: today's behaviour, unchanged.
7. Score and status from the detail call equal those from the board; an older answer never replaces a newer one.
8. More than 20 matches at once: the best 20.
9. The public feed is byte for byte unchanged by `match_details`.
10. Midnight UTC during a match: the new day's scheduled refreshes are still kept back.

## To be checked with the owner's key, before relying on it

- That the plan accepts `ids` and fills `statistics` during play. The Scheduler page's match-detail "Last pass" shows it on a match day; "Provider plan or season restriction" means refused.
- How often the supplier refreshes statistics. If it is every few minutes, a 5-minute pace gains little over it.
- Whether the plan's day starts at 00:00 UTC, and the supplier's own remaining-requests header against our count.
- The supplier's terms, as the source registry already asks.

## Second, only if Highlightly is switched on

It is off by default. When on, up to 63 of its 80 daily requests are fixture lists (7 lists for 7 days, then two reruns of today: `_plan`, `_days`, `DAY_HORIZON`), and other sources hold most of those fixtures: football, rugby and basketball for today and tomorrow, the Premier League and Championship and cricket for a week ahead. Ask it for a league and day only when a stored fixture needs its match number, or where no other source looks that far. About 10 a day should do (an estimate). It is not needed for the change above.
