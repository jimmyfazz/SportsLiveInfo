"""League tables worked out from results, for the leagues no source gives a complete table of.

On 1 Jan 2027 seven leagues had every result in the feed and no table: football-data.org's free plan leaves out League One,
League Two, the National League, the Scottish leagues and the Women's Super League, and TheSportsDB's free key answers with
the top five only. The published season (``fixtures:<competition_id>``) already holds what a table is made of.

A table from a source always wins. One is worked out only when every round played so far is held, and is withheld while
results are missing, so a wrong order is never shown. Points a league has taken away are not in any result: confirmed
ones are listed in ``DEDUCTIONS``. Documents are ordinary ``sli.standings/1`` ones with ``calculated`` true.

Everything here is pure: no network, no storage. Rights follow the results it is given: no scores, no table.
"""
from datetime import datetime, timedelta

from . import season_fixtures, standings

# competition_id -> number of clubs, in the owner's priority order.
COMPETITIONS = {
    "football.league_one": 24,
    "football.league_two": 24,
    "football.scottish_premiership": 12,
    "football.national_league": 24,
    "football.wsl": 14,
    "football.scottish_championship": 10,
    "football.bundesliga": 18,
}
# From this round on the league plays in two halves and no club can leave its half.
SPLIT = {"football.scottish_premiership": (33, 6)}
# (competition_id, year the season starts) -> {team id: points}. Only what the league itself announced. Searched on 1 Jan 2027:
# none found for these leagues in 2026-27 (Southampton's four points are in the Championship table its source gives).
DEDUCTIONS = {}
OVERDUE = timedelta(hours=20)        # a match without a result this long after kick-off is a gap, not a match in play
GAPS = 1                             # an abandoned match may wait for weeks; more gaps than this withhold the table


def _when(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _tally(matches):
    table = {}
    for match in matches:
        for side, other in (("home", "away"), ("away", "home")):
            team, score = match[side], match["score"]
            row = table.setdefault(team["id"], {"team": team, "won": 0, "drawn": 0, "lost": 0, "for": 0, "against": 0})
            row["team"] = team                                        # matches are in start order: the newest spelling
            row["won" if score[side] > score[other] else "lost" if score[side] < score[other] else "drawn"] += 1
            row["for"] += score[side]
            row["against"] += score[other]
    return table


def _order(table, deducted):
    def key(team):
        row = table[team]
        return (-(3 * row["won"] + row["drawn"] - deducted.get(team, 0)), row["against"] - row["for"], -row["for"],
                row["team"]["name"])
    return sorted(table, key=key)


def table(document, now, checked_at=None):
    """A ``sli.standings/1`` document from one season document, or None when it cannot be right."""
    cid = document.get("competition_id")
    if cid not in COMPETITIONS or not document.get("clubs") or document.get("complete") is False:
        return None
    league = [m for m in document["matches"] if m.get("stage") in season_fixtures.LEAGUE_STAGES and m.get("home") and m.get("away")]
    clubs = {m[side]["id"]: m[side] for m in league for side in ("home", "away")}
    if len(clubs) != COMPETITIONS[cid] or None in clubs:
        return None
    played = [m for m in league if m["status"] == "finished" and m.get("score")]
    gaps = sum(1 for m in league if not m.get("score") and (m["status"] == "finished" or (
        m["status"] not in ("postponed", "cancelled") and now - _when(m["start_utc"]) > OVERDUE)))
    if not played or gaps > GAPS:
        return None
    start = int(str(document["season"])[:4])
    deducted = DEDUCTIONS.get((cid, start), {})
    rows = _tally(played)
    for team, club in clubs.items():
        rows.setdefault(team, {"team": club, "won": 0, "drawn": 0, "lost": 0, "for": 0, "against": 0})
    order = _order(rows, deducted)
    last, half = SPLIT.get(cid, (None, None))
    if last and any((m.get("matchday") or 0) > last for m in played):
        before = _tally([m for m in played if (m.get("matchday") or 0) <= last])
        top = set(_order(before, deducted)[:half])
        order = [t for t in order if t in top] + [t for t in order if t not in top]
    letters = season_fixtures.form(document)
    out = []
    for position, team in enumerate(order, 1):
        row = rows[team]
        item = {"position": position, "participant": row["team"]["name"], "played": row["won"] + row["drawn"] + row["lost"],
                "won": row["won"], "drawn": row["drawn"], "lost": row["lost"], "goals_for": row["for"],
                "goals_against": row["against"], "goal_diff": row["for"] - row["against"],
                "points": max(0, 3 * row["won"] + row["drawn"] - deducted.get(team, 0)), "participant_id": team}
        if row["team"].get("short") and row["team"]["short"] != item["participant"]:
            item["participant_short"] = row["team"]["short"]
        if letters.get(team):
            item["form"] = letters[team]
        if deducted.get(team):
            item["points_deducted"] = deducted[team]
        out.append(item)
    return {"schema": standings.SCHEMA, "competition_id": cid, "competition": document["competition"],
            "season": standings.season_label(start), "season_start_year": start, "groups": [{"name": None, "rows": out}],
            "teams": len(out), "expected_teams": COMPETITIONS[cid], "table_complete": True, "calculated": True,
            "observed_at": standings._z(checked_at or document["observed_at"]), "source": document["source"]}


def fill(tables, seasons, now, checked=None):
    """``tables`` plus one worked-out table for each competition that has none."""
    have, out = {doc["competition_id"] for doc in tables}, list(tables)
    by_id = {doc["competition_id"]: doc for doc in seasons}
    for cid in COMPETITIONS:
        if cid in by_id and cid not in have:
            made = table(by_id[cid], now, (checked or {}).get(cid))
            if made and now - _when(made["observed_at"]) <= timedelta(days=standings.MAX_AGE_DAYS):
                out.append(made)
    return out
