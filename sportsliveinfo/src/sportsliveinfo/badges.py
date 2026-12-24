"""Badges, competition logos and countries in the season files and highlights, and how complete they are (contract 4.3)."""

from collections import Counter

from . import nations, taxonomy, teams

# Sides here are people, or teams no enabled source has an approved badge for: listing them would hide the real gaps.
NOT_COUNTED = frozenset({"tennis", "esports", "boxing", "mma", "darts", "snooker", "golf", "wrestling", "horse_racing"})
MISSING_LIMIT = 150
_NOT_TEAMS = frozenset({"", "tbc", "tba", "tbd", "to be confirmed", "to be decided"})


class Badges:
    """What is known about sides and competitions, for files that are not built from the collected events."""

    def __init__(self, store, enabled):
        self.enabled = enabled
        self.crests = store._get(teams.CREST_KEY) if enabled else None
        self.logos = store._get(teams.LOGO_KEY) if enabled else None

    def season(self, doc):
        """The season document with ``competition_logo`` and ``crests`` / ``countries`` per team id, where known."""
        context = {"sport": "football", "competition_id": doc["competition_id"], "competition": doc["competition"]}
        crests, countries = {}, {}
        for match in doc["matches"]:
            sides = [match.get("home") or {}, match.get("away") or {}]
            codes = nations.countries(dict(context, participants=[side.get("name") for side in sides])) or [None, None]
            for side, code in zip(sides, codes):
                team = side.get("id")
                if not team:
                    continue
                if code:
                    countries[team] = code
                if self.enabled and team not in crests:
                    crests[team] = (teams.known_crest(self.crests, context, side["name"])
                                    or teams.known_crest(self.crests, context, side.get("short")))
        out, crests = dict(doc), {team: ref for team, ref in crests.items() if ref}
        logo = teams.known_logo(self.logos, context) if self.enabled else None
        out.update({key: value for key, value in (("competition_logo", logo), ("crests", crests), ("countries", countries)) if value})
        return out

    def highlight(self, row):
        """One row of the highlights file with the same fields an event carries."""
        out = dict(row)
        event = dict(row, participants=[row["home"], row["away"]])
        held = out.pop("participant_crests", None)
        if self.enabled:
            held = held if isinstance(held, list) and len(held) == 2 else [None, None]
            refs = [ref or teams.known_crest(self.crests, event, name) for ref, name in zip(held, event["participants"])]
            logo = teams.known_logo(self.logos, event)
            out.update({key: value for key, value in (("participant_crests", refs if any(refs) else None),
                                                      ("competition_logo", logo)) if value})
        codes = nations.countries(event)
        if codes:
            out["participant_countries"] = codes
        return out


def coverage(events, crests=True):
    """Sides with a badge or a country, by competition, and the names still without either; football's first."""
    rows, missing, logos = {}, Counter(), Counter()
    order = {sport: index for index, sport in enumerate(taxonomy.SPORTS)}
    for event in events:
        names, sport = event.get("participants") or [], event.get("sport")
        if len(names) != 2 or sport in NOT_COUNTED:
            continue
        label = str(event.get("competition_id") or event.get("competition") or sport)
        refs = event.get("participant_crests") if crests else None
        refs = refs if isinstance(refs, list) and len(refs) == 2 else [None, None]
        codes = nations.countries(event) or [None, None]
        row = rows.setdefault((sport, label), {"sport": sport, "competition": label, "sides": 0, "crest": 0, "country": 0})
        if crests and event.get("competition_id") and not event.get("competition_logo"):
            logos[label] += 1
        for name, ref, code in zip(names, refs, codes):
            if taxonomy.norm(name) in _NOT_TEAMS:
                continue
            row["sides"] += 1
            row["crest"] += bool(ref)
            row["country"] += bool(code)
            if not ref and not code:
                missing[(sport, label, str(name)[:80])] += 1
    ranked = sorted(missing, key=lambda key: (order.get(key[0], 99), key[1].endswith(".other"), key[1], key[2]))
    sides = sum(row["sides"] for row in rows.values())
    return {"sides": sides, "identified": sides - sum(missing.values()),
            "by_competition": sorted(rows.values(), key=lambda row: (order.get(row["sport"], 99), row["competition"])),
            "missing": [{"competition": label, "name": name} for _, label, name in ranked[:MISSING_LIMIT]],
            "missing_total": len(missing), "competitions_without_logo": sorted(logos)}
