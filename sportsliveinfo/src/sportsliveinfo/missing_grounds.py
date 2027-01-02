"""The file of grounds that still need a picture, for the owner to save and hand to an image maker.

It holds the whole instruction (accurate pictures only, never an imagined ground), every missing ground in order of
importance, and for each one the exact file name and the exact lines that let SportsLiveInfo and the TVs find the picture.
It is made on request from what the last private feed recorded, and is never published. It names no repository or token.
"""
from datetime import datetime
import re

from . import venue_art

HOME_COUNTRIES = {"england", "scotland", "wales", "northern ireland", "ireland", "republic of ireland", "united kingdom"}
PACK = 10
# Views laid out for a second sport; the ending of the file name says which.
VIEW_SPORTS = {"american_football", "football", "rugby_union", "rugby_league", "cricket", "boxing", "mma", "basketball",
               "ice_hockey", "tennis", "baseball", "handball", "netball", "volleyball", "athletics", "swimming", "esports"}
CLUB_SPORTS = {"football", "rugby_union", "rugby_league", "american_football", "basketball", "ice_hockey", "baseball"}
# Names many grounds have. A picture under one of them would show at the wrong ground.
SHARED = {"stadio comunale", "estadio municipal", "stade municipal", "stadion miejski", "municipal stadium", "city stadium",
          "national stadium", "olympic stadium", "central stadium", "showgrounds", "the showgrounds",
          "recreation ground", "the recreation ground", "memorial stadium", "victoria park", "sports complex", "sports ground",
          "university stadium"}
_EMPTY = {"tbc", "tba", "tbd", "to", "be", "confirmed", "announced", "decided", "determined", "venue", "venues", "unknown",
          "various", "stadium", "arena", "none", "n", "a"}
_OTHER_TEAMS = re.compile(r"\b(women|ladies|feminin\w*|femenin\w*|frauen|w|u ?\d\d|ii|b|reserves?|youth|academy)\b", re.I)


def placeholder(name):
    """"TBC, TBC" and the like: not a ground."""
    words = venue_art.normalize_venue_name(name).split()
    return not words or all(word in _EMPTY for word in words)


def _line(value):
    """Names come from many sources; none may break out of its line in the file."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())


def _slug(name):
    """The picture's file name. People write "Quill's Park" as quills-park, which needs a names line to be found again; a name
    that cannot stand in such a line keeps exactly the words the feed's name is read as."""
    plain = str(name).translate({ord(c): None for c in "'’‘`´ʼ"}) if _listable(name) else str(name)
    return venue_art.normalize_venue_name(plain).replace(" ", "-")


def _listable(name):
    """Can this name stand in a names or clubs line? A comma separates names there, = and # have their own meaning."""
    return bool(name) and len(name) <= 80 and name.isprintable() and not set(name) & set(",=#|")


def _title(slug):
    return slug.replace("-", " ").title()


def _country(value):
    value = str(value or "").replace("-", " ").strip()
    return "" if value.casefold() in ("", "world", "international", "europe") else value


def describe(row):
    """What the private feed's row says about its ground, beyond the name."""
    sides = row.get("participants")
    home = sides[0] if isinstance(sides, list) and len(sides) >= 2 and isinstance(sides[0], str) else ""
    details = row.get("venue_details") or {}
    return {"town": _line(details.get("city"))[:80],
            "country": _country(details.get("country") or row.get("venue_country") or row.get("competition_country"))[:60],
            "home": _line(home)[:80], "competition": _line(row.get("competition"))[:80],
            "priority": row.get("category_priority") if isinstance(row.get("category_priority"), int) else 90}


def _order(ground):
    football, home = "football" in ground["sports"], ground["country"].casefold() in HOME_COUNTRIES
    if football and ground["core"]:
        group = 0 if ground["priority"] <= 20 else 1 if home else 2
    elif ground["core"]:
        group = 3
    else:
        group = 4 if football and home else 5 if football else 6
    ground["group"] = group
    return group, ground["priority"] if group != 3 else 0, str(ground["next"]), ground["name"]


def grounds(rows, catalog):
    """(grounds to draw in order of importance, [(ground, why it must wait)]) from the recorded rows. One entry per ground,
    whatever the number of sports; a ground that has had its picture since is left out."""
    found = {}
    for row in rows:
        name, sport = row.get("ground"), row.get("sport")
        if not isinstance(name, str) or placeholder(name):
            continue
        art = venue_art.event_references({"venue": name, "sport": sport, "participants": (row.get("homes") or [""])[:1],
                                          "venue_country": row.get("country")}, catalog)[0]
        if art and art["art_available"]:
            continue
        name, key = _line(name), venue_art.normalize_venue_name(name)
        item = found.setdefault(key, {
            "name": name, "sports": [], "towns": [], "country": "", "homes": [], "competition": "",
            "core": False, "priority": 999, "events": 0, "next": row.get("next"), "event": _line(row.get("event")),
            "known": art["venue_id"] if art else None})
        item["sports"] += [sport] if sport and sport not in item["sports"] else []
        item["towns"] += [town for town in row.get("towns") or [] if town not in item["towns"]]
        item["country"] = item["country"] or row.get("country") or ""
        for side in row.get("homes") or []:
            if sport in CLUB_SPORTS and _listable(side) and not _OTHER_TEAMS.search(side) and \
                    venue_art.normalize_venue_name(side) not in map(venue_art.normalize_venue_name, item["homes"]) and (sport == "football" or " " in side):
                item["homes"].append(side)
        item["core"] = item["core"] or bool(row.get("core"))
        item["events"] += row.get("events") or 0
        # Football decides the place of a ground it shares with another sport.
        priority = (row.get("priority", 90) if isinstance(row.get("priority", 90), int) else 90) + (0 if sport == "football" else 200)
        if priority < item["priority"]:
            item.update(priority=priority, competition=row.get("competition") or "")
        if row.get("next") and (not item["next"] or row["next"] < item["next"]):
            item.update(next=row["next"], event=_line(row.get("event")))
    ready, waiting, used = [], [], set()
    drawn = {venue["slug"]: venue for venue in catalog.document["venues"] if venue.get("slug")}
    for key, item in sorted(found.items(), key=lambda pair: _order(pair[1])):
        if {"rugby_union", "rugby_league"} & set(item["sports"]):
            item["sports"] = [sport for sport in item["sports"] if sport != "rugby"]
        item["sports"].sort(key=lambda sport: sport != "football")
        known = catalog.venues.get(item["known"]) if item["known"] else None
        slug = known["slug"] if known else _slug(item["name"])
        if not known and item["sports"] == ["horse_racing"] and "racecourse" not in slug:
            slug += "-racecourse"
        if len(item["towns"]) > 1 or key in SHARED or key in venue_art.SHARED_NAMES:
            waiting.append((item, "more than one ground has this name"))
        elif not known and slug in drawn and drawn[slug].get("images") and _listable(item["name"]):
            # The same words but for an apostrophe: the picture is there and only lacks the name.
            waiting.append((item, "it has a picture already. Put this line under names.txt in your first zip: %s = %s" % (
                _title(slug), item["name"])))
        elif not slug or (not known and (slug in used or slug in drawn or key in catalog.names)):
            waiting.append((item, "the list already has a ground with this name"))
        else:
            used.add(slug)
            item["slug"], item["new"] = slug, not known
            views = [sport for sport in item["sports"][0 if known else 1:] if sport in VIEW_SPORTS]
            item["views"] = ["%s-%s" % (slug, sport.replace("_", "-")) for sport in views]
            if known and not views:
                waiting.append((item, "it has a picture, but not for this sport"))
            else:
                ready.append(item)
    return ready, waiting


PROMPT = """\
# Pictures of sports grounds: what to make and how to hand it over

You make pictures of real sports grounds for my family's private TV app. This file is the whole instruction. It has:
  Part 1  the rules for the pictures
  Part 2  the zip you give me
  Part 3  the grounds to make, most important first
  Part 4  grounds to leave alone, and why
  Part 5  grounds that already have a picture

Start with pack 1: the first {pack} grounds of Part 3. Give me its zip, then wait. When I say "next", make the next {pack}.


==================================================================
PART 1. THE PICTURES: ACCURATE, OR NOT AT ALL
==================================================================

Every picture must show the real ground as it is today. Nothing may be imagined, guessed, "typical" or borrowed from another
ground. A missing picture is fine. A wrong one is not.

BEFORE each picture
1. Identify the ground from its name, town, country and home club. If two grounds could fit, do not make it.
2. Find at least TWO recent, independent photographs or aerial views of that exact ground, and read its official page or an
   encyclopedia page. Really look them up. Your memory of a ground is not a source.
3. Write down what they show:
   - how many stands, where each one is, and how many tiers each has
   - which sides are open, terraced, or have no stand at all
   - roof: shape, colour, supports, and which stands have none
   - seat colours and any pattern in them
   - floodlights: how many, where, and whether on masts or on the roof
   - corners: open or filled in
   - the surface, and a running track if there is one
   - what can be seen behind the stands
4. If you cannot establish the stands, the roofs and the seat colours from photographs, STOP. Do not make the picture. List the
   ground under "Not made" and say what was missing.

MAKING it
- Photo-realistic, wide, from inside the empty ground, looking across the playing area from a stand or a corner. Choose a
  viewpoint that one of your photographs also shows, so that the two can be compared.
- By day, or at dusk under the ground's own floodlights.
- Draw only what the photographs show. Many of these grounds are small: show them small, with their real terraces, fences and
  trees. Never add a tier, a roof, a screen or a stand to make one look better.
- The playing area is laid out for the sport given: markings, goals or posts, wicket, rink, court, or racecourse with its rails.
- No people, captions, badges, watermarks, and no invented or garbled lettering. Leave a sign blank if it cannot be right.
- If the ground is being rebuilt, show it as it is used now. If it is closed or was demolished, do not make it.

AFTER each picture
5. Put it beside your photographs and check every point of step 3. If the number of stands, a roof, the tiers, the seat colours
   or the surroundings are wrong, make it again. If it is still wrong after three tries, leave it out and list it under
   "Not made". Never hand over the closest one.


==================================================================
PART 2. THE ZIP
==================================================================

Name it upload-pack-01.zip, upload-pack-02.zip and so on. Only the pictures of that pack:

  upload-pack-01.zip
    incoming/
      images/            the main picture of each ground
      review-variants/   only files that Part 3 puts under "also"
    ADD-THESE-LINES.txt  the names that let my software find each picture
    CHECKED.txt          how you checked each picture

- PNG, landscape, 16:9, at least 1672 x 941, each under 25 MB. No other folders. Leave out review-variants if it is empty.
- Use the file names of Part 3 EXACTLY. My software finds a picture by its name, so one changed letter loses it.

ADD-THESE-LINES.txt is essential. Two programs read it: SportsLiveInfo, and B1G Player on the TVs. Write these two headings, and
under each copy the lines that Part 3 gives for the pictures in this zip, letter for letter, accents and apostrophes included:

  names.txt
  Example Park = Example's Park

  clubs.txt
  Example Town = Example Park

- names.txt: the picture's name = the ground's name exactly as the sports feed writes it.
- clubs.txt: the club exactly as the sports feed writes it = the picture's name. Check that the ground is the club's regular home
  this season. If it is not, leave that clubs line out and tell me.
- You may add another official or sponsor's name of the same ground at the end of its names line, after a comma, when you are
  certain of it and no other ground has that name. Change nothing else. Never invent a name.
- Leave out the lines of any picture that is not in the zip.

CHECKED.txt has for every picture: the file name, the ground and town, the addresses of the photographs and pages you used and
the year of each photograph, the stands, roofs, seat colours and floodlights you confirmed, and anything you were unsure of.
Then "Not made": every ground of the pack you left out, and why.

BEFORE you give me the zip, open it again and check: every file is a PNG that opens; every name is exactly as in Part 3; every main
picture has its names line, if Part 3 gives one; CHECKED.txt covers every picture; nothing else is inside. Then show me a short table: file, ground,
made or not made, and how sure you are.

If a ground of Part 3 is the same place as one in Part 5, or as another one in Part 3, under an older, newer or sponsor's name,
do not draw it. Give me a names line instead: the name of the picture that is there = the name from Part 3. Say which ones they are.
"""


def _when(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return "%d %s" % (moment.day, moment.strftime("%b %Y"))


def _entry(number, item):
    lines = ["%d. %s" % (number, item["name"])]

    def add(label, value):
        if value:
            lines.append("   %-11s %s" % (label + ":", value))
    add("where", ", ".join(filter(None, item["towns"][:1] + [item["country"]])))
    add("sport", ", ".join(sport.replace("_", " ") for sport in item["sports"]))
    add("home of", ", ".join(item["homes"][:3]))
    add("used in", item["competition"])
    add("next event", ", ".join(filter(None, [item["event"], _when(item["next"])])))
    if item["new"]:
        add("file", "incoming/images/%s.png" % item["slug"])
    for view in item["views"]:
        add("also" if item["new"] else "file", "incoming/review-variants/%s.png" % view)
    picture = _title(item["slug"])
    # A racecourse listed by its town keeps the full name ("Newcastle" is also a football town): event_references() finds it.
    course = item["sports"] == ["horse_racing"] and "racecourse" not in venue_art.normalize_venue_name(item["name"])
    if item["new"] and _listable(item["name"]):
        add("names.txt", "%s = %s" % (picture, item["name"] + (" Racecourse" if course else "")))
    if item["new"] and item["homes"]:
        add("clubs.txt", "%s = %s" % (", ".join(item["homes"][:3]), picture))
    return "\n".join(lines)


def text(gaps, catalog, now):
    """(file name, the whole file)."""
    ready, waiting = grounds(gaps.get("grounds") or [], catalog)
    rule = "=" * 66
    parts = [PROMPT.format(pack=PACK), "\n%s\nPART 3. THE GROUNDS TO MAKE (%d)\n%s\n" % (rule, len(ready), rule)]
    for index, item in enumerate(ready):
        if index % PACK == 0:
            parts.append("\n---- Pack %d ----\n" % (index // PACK + 1))
        if item["group"] >= 4 and (not index or ready[index - 1]["group"] < 4):
            parts.append("(From here on: smaller competitions. Make these last.)\n")
        parts.append(_entry(index + 1, item) + "\n")
    parts.append("\n%s\nPART 4. DO NOT MAKE THESE EITHER (%d)\n%s\n" % (rule, len(waiting), rule))
    parts += ["- %s%s: %s" % (item["name"], " (%s)" % ", ".join(item["towns"]) if item["towns"] else "", why)
              for item, why in waiting]
    have = sorted((venue for venue in catalog.document["venues"] if venue.get("images")), key=lambda venue: venue["slug"])
    parts.append("\n%s\nPART 5. ALREADY HAVE A PICTURE: DO NOT MAKE THESE (%d)\n%s\n" % (rule, len(have), rule))
    for venue in have:
        name, others = _title(venue["slug"]), []
        for alias in venue["aliases"]:
            if venue_art.normalize_venue_name(alias) != venue["slug"].replace("-", " ") and alias not in others:
                others.append(alias)
        parts.append("- %s%s" % (name, " (also: %s)" % ", ".join(others[:6]) if others else ""))
    day = now.strftime("%Y-%m-%d")
    parts.insert(1, "\nMade by SportsLiveInfo on %s, from the events in its last feed.\n" % day)
    return "missing-grounds-%s.txt" % day, "\n".join(parts) + "\n"
