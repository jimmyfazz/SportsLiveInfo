"""British race meetings and the channels that show them.

The meeting source (British Horseracing Authority) gives dates and courses, no times and no television. The racing channels'
own guides say "Live Racing" in the title and name the day's courses in the description, so a meeting could never be linked.
Only the course names are read from a description; the description itself is not kept.
"""
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from . import taxonomy

LONDON = ZoneInfo("Europe/London")
# Guides of the two markets whose channels show British racing. "Newcastle", "Ascot" and "Sandown" are also Australian courses.
MARKETS = frozenset({"GB", "IE"})
COURSES = ("aintree", "ascot", "ayr", "bangor on dee", "bath", "beverley", "brighton", "carlisle", "cartmel", "catterick",
           "chelmsford", "cheltenham", "chepstow", "chester", "doncaster", "epsom", "exeter", "fakenham", "ffos las",
           "fontwell", "goodwood", "hamilton", "haydock", "hereford", "hexham", "huntingdon", "kelso", "kempton", "leicester",
           "lingfield", "ludlow", "market rasen", "musselburgh", "newbury", "newcastle", "newmarket", "newton abbot",
           "nottingham", "perth", "plumpton", "pontefract", "redcar", "ripon", "salisbury", "sandown", "sedgefield",
           "southwell", "stratford", "taunton", "thirsk", "uttoxeter", "warwick", "wetherby", "wincanton", "windsor",
           "wolverhampton", "worcester", "yarmouth", "york")
_COURSE = re.compile(r"(?<!new )\b(%s)\b" % "|".join(sorted(COURSES, key=len, reverse=True)))
_RACING = re.compile(r"\b(?:racing|raceday|race day)\b")
_LIVE = re.compile(r"\blive\b")
_NOT_LIVE = re.compile(r"\b(?:another chance|yesterday|replays?|preview|review|highlights|look back|looks back|tomorrow|classic|"
                       r"best of|archive|greyhounds?|greyhound racing|motor racing|(?:19|20)\d\d gold cup)\b")
_EARLIEST, _LATEST = 9, 21                    # London hours in which live coverage of a British meeting starts


def courses_named(title, subtitle, description):
    """The British courses a live racing programme says it covers, in the order it names them; [] for anything else."""
    heading = taxonomy.norm("%s %s" % (title, subtitle))
    text = taxonomy.norm("%s %s" % (heading, description))
    if not _RACING.search(heading) or not _LIVE.search(text) or _NOT_LIVE.search(text):
        return []
    return list(dict.fromkeys(_COURSE.findall(text)))


def is_meeting(event):
    return event.get("sport") == "horse_racing" and event.get("event_type") == "meeting" and bool(course(event))


def course(event):
    """The course of a meeting as guides write it ("Catterick Bridge" -> "catterick"); None when it is not a known one."""
    name = taxonomy.norm(event.get("venue"))
    found = _COURSE.search(name)
    if not found or found.start() and not name.startswith("great "):
        return None
    return found.group(1)


def window(start):
    """(first, last) programme start to consider for a meeting known by its date."""
    day = start.astimezone(LONDON).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(hours=_EARLIEST), day + timedelta(hours=_LATEST)


def shows(event, row, market):
    """A live racing programme (``row`` of the programme index) whose named courses include this meeting's."""
    return bool(market in MARKETS and row[4] and not _NOT_LIVE.search(row[3]) and _RACING.search(row[3])
                and course(event) in _COURSE.findall(row[3]))


def time_from_guide(event):
    """Give an afternoon meeting the time its coverage starts (private feed only: it comes from guide data). Evening meetings
    keep their date only, because the racing channels' programme begins in the morning."""
    if (not is_meeting(event) or event.get("start_precision") != "date_only" or not event.get("broadcast_candidates")
            or "afternoon" not in taxonomy.norm(event.get("session"))):
        return False
    event["start_utc"] = min(c["programme_start_utc"] for c in event["broadcast_candidates"])
    event["start_precision"], event["start_basis"] = "estimated", "broadcast_start"
    return True
