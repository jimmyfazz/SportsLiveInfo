"""Boxing and MMA: reading the two fighters, seeing one bout in two sources, and finding it in the TV guides.

Fight sources differ from team sports in two ways. The fighters often stand only in the title ("UFC 336 Van vs Kape"), and
the time is usually not known until fight week: Open Boxing gives a date only and TheSportsDB writes midnight. Both used to
mean that no channel was ever looked for. Two named fighters on one day are one bout, so the guides are searched over that
day and night instead of around a kick-off."""
import re
from datetime import timedelta

from . import taxonomy

SPORTS = frozenset({"boxing", "mma"})
_VERSUS = re.compile(r"\s+(?:v|vs|versus)\.?\s+", re.I)
_SUFFIX = frozenset({"jr", "sr", "junior", "senior", "ii", "iii", "iv"})
_CARD = re.compile(r"\b(?:ufc|pfl|ksw|bellator|cage warriors|bkfc|rizin|oktagon|one championship|fight night|fight pass|prelims?)\b", re.I)
_NOT_A_FIGHTER = frozenset("tbc tba tbd boxing ufc mma live prelims undercard card main event".split())
# Shows about a fight, and old fights shown again. (Highlights, previews, replays and countdowns are refused for every sport.)
_NOT_THE_FIGHT = re.compile(r"\b(?:weigh ?ins?|press conference|face ?offs?|embedded|fight week|flashback|reloaded|breakdown|"
                            r"ultimate knockouts|ultimate fighter|main events|contender series|the walk|before the bell|"
                            r"gloves are off|fight camp|greatest|great fights|best fights|on this day|unlocked|post fight|pre fight|reaction|"
                            r"full fights?|classics?|boxing gold|rewind|relive)\b")
_LIVE = re.compile(r"\b(?:live|en direct|en vivo|in diretta|ao vivo)\b")
_MEETING = {"ii": 2, "iii": 3}
# Words a listing writes around the fighters. Only after one of these may the name on the left start in mid-text.
_NOISE = frozenset("live boxing boxe boxen boxeo ufc mma pfl ksw bellator rizin bkfc oktagon one fight fights night card main event world "
                   "title championship champion final eliminator ppv office box top rank matchroom queensberry season riyadh wbc wba wbo "
                   "ibf ibo heavyweight cruiserweight middleweight welterweight lightweight featherweight bantamweight flyweight "
                   "undisputed the on in with prelims undercard".split())
_PARTICLES = frozenset("de der den van von da dos la del el".split())
SHORTEST = timedelta(minutes=75)            # shorter programmes are previews
CARD = timedelta(minutes=150)               # unmarked daytime listings must be this long to be a card and not an old fight
SAME_NIGHT = timedelta(hours=6)             # a card's parts start within this; later showings are repeats
CARD_BEFORE, CARD_AFTER = timedelta(hours=4), timedelta(hours=7)


def _words(name):
    words = [w for w in taxonomy.norm(name).split() if not w.isdigit()]
    while len(words) > 1 and words[-1] in _SUFFIX:
        words.pop()
    return words


def fighters(title, sport):
    """The two fighters named in a card's title, or []. "UFC Fight Night 297 Bonfim vs Brady" -> ["Bonfim", "Brady"]."""
    if sport not in SPORTS:
        return []
    sides = _VERSUS.split(" %s " % str(title or "").strip())
    if len(sides) != 2:
        return []
    left, right = sides[0].split(":")[-1].strip(), re.split(r"\s[-\u2013|(]|[:(,]", sides[1].strip())[0].strip()
    right = re.sub(r"\s+(?:\d{1,2}|I{2,3})$", "", right)                     # "Oliveira 2": the second meeting
    if _CARD.search(left) or re.search(r"\d", left):
        numbered = re.split(r"\d+\s+", left)
        left = numbered[-1] if len(numbered) > 1 else left.split()[-1]       # "PFL Lyon Lapilus": only the last word is sure
    out = [left.strip(" -"), right]
    for name in out:
        words = _words(name)
        if not words or len(words) > 5 or len(words[-1]) < 3 or set(words) & _NOT_A_FIGHTER:
            return []
    return out


def same_fighter(a, b):
    """The same person by name: equal surnames, and first names that do not contradict each other."""
    a, b = _words(a), _words(b)
    if not a or not b or a[-1] != b[-1]:
        return False
    if len(a) == 1 or len(b) == 1 or set(a) <= set(b) or set(b) <= set(a):
        return True
    return a[0] == b[0] or (min(len(a[0]), len(b[0])) == 1 and a[0][0] == b[0][0])


def same_bout(a, b):
    return len(a) == 2 and len(b) == 2 and any(
        same_fighter(a[0], b[i]) and same_fighter(a[1], b[1 - i]) for i in (0, 1))


def same_event(a, b):
    """Two records of one bout (rows prepared by ``linking.merge_events``): the same fighters within a day of each other,
    or within five hours when both sources state a time."""
    if a["sport"] not in SPORTS or b["sport"] not in SPORTS:
        return False
    dated = "date_only" in (a.get("start_precision"), b.get("start_precision"))
    if abs(a["_start"] - b["_start"]) > timedelta(hours=26 if dated else 5):
        return False
    return same_bout(a.get("participants") or [], b.get("participants") or [])


def card_title(rows):
    """The title that names the card ("UFC 336 Van vs Kape"), when one of a merged bout's sources has it."""
    return next((row["title"] for row in rows if row["sport"] == "mma" and _CARD.search(str(row.get("title") or ""))), None)


def _meeting(words):
    """The number written straight after a name: 3 for "Usyk 3" or "Usyk III"; None without one."""
    if not words:
        return None
    return _MEETING.get(words[0]) or (int(words[0]) if re.fullmatch(r"[1-9]", words[0]) else None)


def _left_name(text):
    """The name that ends the text before the "v": everything after the last word that belongs to the card."""
    words = taxonomy.norm(text).split()
    cut = max((i + 1 for i, word in enumerate(words) if word in _NOISE or word.isdigit()), default=0)
    return " ".join(words[cut:])


def _starts_with(text, fighter):
    """(True, words after the name) when the text after the "v" starts with this fighter's name."""
    words = taxonomy.norm(text).split()
    for size in range(1, min(5, len(words)) + 1):
        if same_fighter(" ".join(words[:size]), fighter) and not words[size - 1].isdigit():
            rest = words[size:]
            if rest and rest[0] in _SUFFIX and rest[0] not in _MEETING:
                rest = rest[1:]
            if not (words[size - 1] in _PARTICLES and rest):
                return True, rest
    return False, []


def names_bout(title, subtitle, participants, event_title=""):
    """True when a guide listing names both fighters either side of a "v" and is the fight itself: whole names, so Tommy Fury is
    not Tyson Fury, and not an earlier meeting ("Fury v Usyk 1", or "2" when the third is on)."""
    text = taxonomy.norm("%s %s" % (title or "", subtitle or ""))
    if _NOT_THE_FIGHT.search(text) or len(participants) != 2:
        return False
    for field in (subtitle, title):
        sides = _VERSUS.split(" %s " % str(field or "").replace(":", " : "))
        if len(sides) != 2:
            continue
        left, right = _left_name(sides[0].split(":")[-1]), sides[1].split(":")[0]
        for i in (0, 1):
            found, rest = _starts_with(right, participants[1 - i])
            if not found or not left or not same_fighter(left, participants[i]):
                continue
            listed = _meeting(rest)
            ours = _VERSUS.split(" %s " % str(event_title or ""))
            number = next((_meeting(_starts_with(ours[1], name)[1]) for name in participants
                           if len(ours) == 2 and _starts_with(ours[1], name)[0]), None)
            if listed and (listed == 1 or number and listed != number):
                continue
            return True
    return False


def window(event, start):
    """(first, last) programme start to consider. A date-only bout is looked for all that day and the following night."""
    if event.get("start_precision") == "date_only":
        day = start.replace(hour=0, minute=0, second=0, microsecond=0)
        # From the evening before: a source that writes midnight UTC means a card that starts late the previous day.
        return day - CARD_BEFORE, day + timedelta(hours=33)
    return start - CARD_BEFORE, start + CARD_AFTER


def first_showing(rows):
    """Of the listings that name the bout, those of its first showing: live ones if any, else the evening's, else a daytime
    one long enough to be a card. Nothing that starts long after the first (a repeat). ``rows``: (index, programme row) with
    row[0] start, row[1] end, row[3] text, row[4] live."""
    rows = [item for item in rows if item[1][1] - item[1][0] >= SHORTEST]
    live = [item for item in rows if item[1][4] or _LIVE.search(item[1][3])]
    evening = [item for item in rows if item[1][0].hour >= 16 or item[1][0].hour < 5]
    chosen = live or evening or [item for item in rows if item[1][1] - item[1][0] >= CARD]
    if not chosen:
        return []
    first = min(item[1][0] for item in chosen)
    return [item for item in rows if first - timedelta(hours=1) <= item[1][0] <= first + SAME_NIGHT]


def time_from_guide(event):
    """Give a date-only bout the time its first showing starts (private feed only: it comes from guide data)."""
    if (event.get("sport") not in SPORTS or event.get("start_precision") != "date_only" or not event.get("broadcast_candidates")
            or event.get("broadcast_status") not in ("single_guide_match", "multi_guide_match")):
        return False
    event["start_utc"] = min(c["programme_start_utc"] for c in event["broadcast_candidates"])
    event["start_precision"], event["start_basis"] = "estimated", "broadcast_start"
    return True
