"""Cross-source event fusion, the grouped "today" view and EPG broadcast candidates.

A fixture reported by two independent provider families is "corroborated";
one family is "reported". EPG programme matches are *candidates*: they name a
recognised channel whose guide shows a programme covering kick-off whose
title/sub-title identifies the fixture or a named tournament session. They never set broadcast_verified,
because guide upstream lineage is not yet proven independent.
"""
import hashlib
import unicodedata
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from . import combat, dictionary as channel_dictionary, racing, taxonomy, venue_art
from .guide import (COUNTRY_BY_SOURCE, NEVER_LIVE, REGIONAL_PARENTS, canonical_channel, channel_families, foreign_guide_channel, named_country,
                    normalized_name)
from .identity import name_signature
from .providers import EPG_FAMILY, SCORE_ELIGIBLE, SCORE_SPORTS, SPORT_FAMILY, UNVERIFIED_LINEAGE_FAMILIES

LONDON = ZoneInfo("Europe/London")
UNCONFIRMED_START_PRECISIONS = frozenset({"date_only", "time_tbc"})
PRECISION_RANK = {"scheduled": 0, "provisional": 1, "not_before": 2, "estimated": 3, "time_tbc": 4, "date_only": 5}
SOURCE_PREFERENCE = ["football_data", "openligadb", "jolpica", "openf1", "cricketdata", "api_sports"]
FEATURED_TAGS = {"team:england", "team:england_women", "team:scotland", "team:wales", "team:northern_ireland",
                 "team:ireland", "team:lions", "team:great_britain", "ppv"}

_STOP = {"fc", "afc", "cf", "sc", "ac", "club", "the", "de", "cd", "ud", "sv", "fk", "sk", "bk", "if", "and",
         "v", "vs", "calcio", "1", "football", "rfc", "rlfc", "cc", "ccc",
         # Club-form prefixes that sources add or drop ("DSC Arminia Bielefeld", "TSV Havelse", "RCD Espanyol").
         "dsc", "tsv", "vfl", "vfb", "fsv", "ssv", "spvgg", "rcd", "tsg",
         # S2: name prefixes a guide or source drops ("Borussia Dortmund" / "Dortmund", "Eintracht Frankfurt" /
         # "Frankfurt", "Bayer 04 Leverkusen" / "Leverkusen", "Olympique Marseille" / "Marseille", "RB Leipzig").
         "borussia", "bor", "eintracht", "bayer", "olympique", "rb"}
_ABBR = {"man": "manchester", "utd": "united", "spurs": "tottenham", "wolves": "wolverhampton",
         "nottm": "nottingham", "munchen": "munich", "w": "women", "womens": "women", "ladies": "women", "st": "saint",
         "frauen": "women", "damen": "women", "feminin": "women", "feminine": "women", "feminines": "women",
         "femenino": "women",
         # German exonyms ("1. FC Koeln" / "Cologne", "Nuernberg" / "Nuremberg", "Gladbach"). Dictionary aliases are
         # channel-name rewrites, so team-name spellings belong here.
         "cologne": "koln", "nuremberg": "nurnberg", "gladbach": "monchengladbach",
         # S2 (link coverage): transliterated umlauts and other exonyms, so a feed's "Koeln"/"Muenchen"/"Kiev" meets a
         # guide's "Köln"/"Munich"/"Kyiv". Exact tokens only; both sides of every comparison pass through here.
         "koeln": "koln", "nuernberg": "nurnberg", "moenchengladbach": "monchengladbach", "mgladbach": "monchengladbach",
         "muenchen": "munich", "duesseldorf": "dusseldorf", "fuerth": "furth", "wuerzburg": "wurzburg",
         "wuerzburger": "wurzburger", "luebeck": "lubeck", "saarbruecken": "saarbrucken", "osnabrueck": "osnabruck",
         "hanover": "hannover", "kiev": "kyiv", "bruges": "brugge", "prague": "praha", "vienna": "wien",
         "moscow": "moskva", "lisboa": "lisbon", "lissabon": "lisbon",
         # How German and French guides write clubs elsewhere ("Inter Mailand", "AS Rom", "SSC Neapel", "CFC Genua").
         "mailand": "milan", "rom": "roma", "neapel": "napoli", "naples": "napoli", "genua": "genoa", "barcelone": "barcelona",
         "toulonnais": "toulon", "lyonnais": "lyon", "psg": "paris saint germain",
        
         "cymru": "wales", "rsa": "south africa", "eng": "england", "aus": "australia", "nzl": "new zealand", "ind": "india", "lloegr": "england", "rep": "republic", "ny": "new york",
         "usa": "united states", "gbr": "great britain"}
# Alias expansion is deliberately exact and small. Feed-provided short names are
# also considered below; arbitrary fuzzy/substring team matching is not safe.
_TEAM_ALIASES = {
    "man city": "manchester city", "man utd": "manchester united", "man united": "manchester united",
    "nottm forest": "nottingham forest", "notts forest": "nottingham forest",
    "west brom": "west bromwich albion", "wba": "west bromwich albion",
    "qpr": "queens park rangers", "nz": "new zealand", "all blacks": "new zealand",
    "springboks": "south africa", "wallabies": "australia",
    "estac troyes": "troyes", "es troyes ac": "troyes", "es troyes": "troyes", "troyes ac": "troyes",
    # S2: whole-name aliases where one source adds or drops a word that is not a stop word.
    "bayern munich": "bayern", "bayern munchen": "bayern", "bayern muenchen": "bayern", "fc bayern": "bayern",
    "fc bayern munich": "bayern", "fc bayern munchen": "bayern", "fc bayern muenchen": "bayern",
    "inverness ct": "inverness caledonian thistle", "inverness": "inverness caledonian thistle",
    "hertha bsc": "hertha", "hertha berlin": "hertha", "karlsruher sc": "karlsruhe", "sporting cp": "sporting lisbon",
    # Names the guides of other countries use (seen in the guides, 31 Dec 2026). Whole names only.
    "bae colwyn": "colwyn bay", "glasgow rangers": "rangers", "celtic glasgow": "celtic", "fc venedig": "venezia",
    "as rom": "as roma", "ac florenz": "fiorentina", "acf fiorentina": "fiorentina", "juventus turin": "juventus",
    "fc turin": "torino", "atalanta bergamo": "atalanta", "real betis sevilla": "real betis",
    "real betis balompie": "real betis", "benfica lissabon": "benfica", "sport lisboa e benfica": "benfica",
    "sporting lissabon": "sporting lisbon", "ssc neapel": "napoli", "ssc napoli": "napoli", "lazio rom": "lazio",
    "al hilal saudi fc": "al hilal", "al hilal saudi": "al hilal", "al hilal sfc": "al hilal",
    "lyon ou": "lyon", "lou rugby": "lyon", "lou": "lyon", "racing metro 92": "racing 92",
    "union bordeaux begles": "bordeaux begles", "usa perpignan": "perpignan",
    "yr alban": "scotland", "gogledd iwerddon": "northern ireland", "iwerddon": "ireland",
}
_CLUB_YEAR = re.compile(r"^(?:18|19|20)\d\d$")  # founding-year tokens ("Heidenheim 1846") are droppable, not identifying
# Squad words that make a side a different team even though _VARIANT does not list them; the anchored event rule
# below never lets a side's extra tokens contain these ("Real Madrid" != "Real Madrid Castilla").
_SQUAD = {"castilla", "youth", "academy", "juvenil", "primavera", "amateure", "amateur", "reserve", "junior",
          "juniors", "2", "3", "iii", "ladies", "feminin"}
_VARIANT = {"women", "u17", "u18", "u19", "u20", "u21", "u23", "ii", "b", "reserves", "xi", "a", "jong"}
# Suffix words that may be dropped without changing a club's identity
# ("Leeds" == "Leeds United"). Anything else that differs (Miami, Northern,
# Queens Park, Saint Germain) makes it a different team.
_GENERIC = {"city", "united", "town", "county", "rovers", "athletic", "albion", "wanderers", "hotspur", "hove",
            "fc", "afc", "club", "calcio", "football"}
# These words can occur in place names but are too weak to identify a team by
# themselves. Keep them when comparing names; never use them as the required
# evidence for a side (e.g. "West v North").
_LOW_SIGNAL_TEAM_TOKENS = {"new", "north", "south", "east", "west"}
# Words a programme title may wrap around a fixture without naming a team.
_PROGRAMME_WORDS = {"live", "ppv", "premier", "league", "football", "rugby", "cricket", "cup", "final", "semi", "quarter",
                    "round", "match", "coverage", "uefa", "champions", "europa", "conference", "fa", "efl", "carabao",
                    "championship", "super", "sunday", "monday", "friday", "saturday", "night", "nations", "series",
                    "international", "internationals", "friendly", "qualifier", "qualifiers", "world", "euro", "the",
                    "and", "on", "in", "at", "of", "game", "day", "matchday", "sports", "sport", "tv", "week",
                    # "live" and "matchday" in the guides of other countries.
                    "direto", "directo", "diretta", "direct", "jornada", "spieltag", "giornata", "journee",
                    "mcdonald", "mcdonalds", "s", "bkt"}          # "Ligue 1 McDonald's", "Ligue 2 BKT"
_SIDES = re.compile(r"\b(?:v|vs|versus)\b")
# Other ways guides join two sides, rewritten to "v" before the text is normalised (which removes "@"): "Giants @ Lions",
# "Mar\u00edtimo x Braga", "PSG contre Lyon", and "Radford at Maryland" when the text has no other join.
_JOIN = re.compile(r"(?<=\w)\.?\s*@\s+(?=\w)|(?<=[\w.)])\s+(?:x|contre|gegen|kontra)\s+(?=[^\W\d_a-z])")
_JOIN_AT = re.compile(r"(?<=[\w.)])\s+at\s+(?=[^\W_a-z])")
_NEGATIVE = re.compile(r"\b(highlights|review|studio (?:f r|foran|etter|efter|inf r)|studie|reaction|preview|classic|replay|recorded|aufzeichnung|rewind|magazine|best of|goals show|"
                       r"next game|up next|antevisao|resumo|resumen|melhores momentos|vorbericht|zusammenfassung|sintesi|samenvatting|"
                       r"build up|countdown|extra|debate|analysis|recap|delayed|post game|pre game|postgame|pregame|"
                       # Studio and magazine shows named after a competition (seen in UK guides, 22 Dec 2026).
                       r"premier league show|football show|pre match|post match|football night in america|"
                       # Audio-only coverage on a TV channel (e.g. a club channel's "Radio Commentary"):
                       # the match is not shown, so it is never a viewing candidate.
                       r"radio commentary|audio commentary|commentary only|radio coverage|audio only)\b")
_MAX_PROGRAMME = timedelta(hours=9)
_SESSION_WORDS = {"race": ("race", "grand prix"), "qualifying": ("qualifying",), "sprint": ("sprint",),
                  "sprint_qualifying": ("sprint qualifying", "sprint shootout"),
                  "practice1": ("practice",), "practice2": ("practice",), "practice3": ("practice",)}


# Named events only. Broad tours and ambiguous labels such as "The Masters"
# require sport context in the programme or an unambiguous alternative name.
_TOURNAMENT_NAMES = {
    # Recurring WWE programming and named premium events are series/title matches, not participant
    # fixtures. Keep aliases explicit: a generic "Raw" or "SmackDown" label outside wrestling
    # remains ineligible, and replay/highlights listings are rejected by the negative-title gate.
    "wrestling": (
        ("wwe raw", "monday night raw"), ("wwe smackdown", "smackdown"), ("wwe nxt", "nxt"),
        ("wrestlemania",), ("royal rumble",), ("survivor series",), ("summerslam", "summer slam"),
        ("money in the bank",), ("elimination chamber",), ("wwe backlash",), ("wwe crown jewel",),
        ("john cena classic",),
    ),
    "golf": (
        ("masters tournament", "us masters", "augusta masters", "the masters"),
        ("pga championship", "us pga championship"),
        ("us open golf", "u s open golf", "us open", "u s open"),
        ("the open championship", "the open"),
        ("ryder cup",), ("solheim cup",),
    ),
    "snooker": (
        ("world snooker championship", "world championship snooker"),
        ("uk snooker championship", "snooker uk championship", "uk championship"),
        ("masters snooker", "snooker masters", "the masters"),
        ("champion of champions snooker", "snooker champion of champions", "champion of champions"),
    ),
    "cycling": (
        ("tour de france",), ("giro d italia",), ("vuelta a espana", "la vuelta"),
    ),
    "darts": (
        ("pdc world championship", "pdc world darts championship", "world darts championship"),
        ("premier league darts", "darts premier league"),
        ("world matchplay darts", "darts world matchplay", "world matchplay"),
        ("grand slam of darts",),
    ),
    "athletics": (("world athletics championships",),),
    "horse_racing": (
        ("cheltenham festival", "cheltenham"), ("royal ascot",),
        ("grand national", "aintree grand national"), ("glorious goodwood",),
    ),
}
_AMBIGUOUS_TITLES = frozenset({
    "the masters", "us open", "u s open", "the open", "the open championship",
    "uk championship", "champion of champions", "world matchplay", "cheltenham",
})
_TOURNAMENT_QUALIFIER = re.compile(
    r"\b(stage|round|day|night|session) (\d{1,2})\b|"
    r"\b(quarter finals?|semi finals?|quarterfinals?|semifinals?|finals?|"
    r"morning|afternoon|evening|qualifying|qualification)\b"
)
_UNMAPPED_TITLE = re.compile(
    r"\b(?:" + "|".join(re.escape(name) for groups in _TOURNAMENT_NAMES.values()
                         for aliases in groups for name in aliases)
    + r"|f1|formula 1|formula one|v|vs|versus)\b"
)

_WOMENS_VARIANTS = frozenset({"women", "womens", "ladies", "femmes", "femenina", "femminile", "frauen", "damen",
                               "feminine", "feminines", "feminin"})
_TOURNAMENT_VARIANT = re.compile(r"\b(women|womens|ladies|femmes|femenina|femminile|frauen|damen|feminine|feminines|feminin|w|junior|juniors|u\s*[-]?\s*(?:23|21|20|19|18|17)|seniors|senior|indoor|indoors|para|paralympic|virtual)\b")
_RADIO_OR_SHOPPING = re.compile(r"\b(radio|shopping|shop|retail|qvc|ideal world|bid tv)\b")
_CHANNEL_SPORT_HINTS = {
    "football": {"football", "soccer"}, "rugby": {"rugby"}, "cricket": {"cricket"},
    "tennis": {"tennis"}, "motorsport": {"f1", "formula", "motogp", "moto gp", "motorsport"},
    "horse_racing": {"horse racing", "racing tv", "at the races"}, "golf": {"golf"},
    "basketball": {"basketball", "nba"}, "american_football": {"nfl", "american football"},
    "ice_hockey": {"ice hockey", "nhl", "hockey"}, "baseball": {"baseball", "mlb"},
    "boxing": {"boxing", "box office", "ppv"}, "mma": {"mma", "ufc"},
    "wrestling": {"wwe", "wrestling"},
    "darts": {"darts"}, "snooker": {"snooker"}, "cycling": {"cycling"},
    "athletics": {"athletics"}, "handball": {"handball"}, "volleyball": {"volleyball"},
    "aussie_rules": {"aussie rules", "afl"}, "netball": {"netball"},
}


def _dt(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def tokens(text):
    normal = taxonomy.norm(text)
    normal = _TEAM_ALIASES.get(normal, normal)
    out = []
    for token in normal.split():
        out.extend(_ABBR.get(token, token).split())
    return out


def team_key(name):
    return frozenset(t for t in tokens(re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", str(name or ""))) if t not in _STOP)      # "Forlì 2.015"


# US college sides: one source writes the school ("Boise State", "Dayton W"), another adds the team's nickname ("Boise State
# Broncos", "Dayton Flyers Women"). Only these nickname words are dropped, and only from the end, because any other extra word
# names a different school (Texas / Texas Southern, North Carolina / North Carolina Central).
_COLLEGE = re.compile(r"^(?:ncaa|ncaaf|ncaab|college (?:football|basketball))\b")
_COLLEGE_NICKNAMES = frozenset("""49ers aces aggies anteaters aztecs badgers beacons bearcats bearkats bears beavers bengals billikens bison bisons
    blazers bluejays bobcats boilermakers bonnies braves broncos broncs bruins buccaneers buckeyes buffaloes bulldogs
    bulls cardinal cardinals catamounts cavaliers celts chanticleers chargers chippewas colonels colonials commodores
    cornhuskers cougars cowboys coyotes crimson crusaders cyclones deacons devilettes devils dolphins dons dragons ducks
    dukes eagles explorers falcons flames flashes flyers friars gaels gamecocks gators gauchos gophers governors
    greyhounds griffins grizzlies hatters hawkeyes hawks highlanders hilltoppers hokies hoos hoosiers hornets hoyas
    hurricanes huskies islanders jackrabbits jaguars jaspers jayhawks keydets knights lancers leathernecks leopards lions
    lobos longhorns lopes lumberjacks mastodons matadors mavericks midshipmen miners minutemen mocs monarchs mountaineers
    musketeers mustangs norse orange orangemen ospreys owls paladins panthers patriots peacocks penguins phoenix pilots
    pioneers pirates pride privateers quakers racers raiders ramblers rams rattlers razorbacks rebels redbirds redhawks
    retrievers revolutionaries roadrunners rockets saints salukis seahawks seawolves seminoles shockers skyhawks sooners
    spartans spiders stags sycamores tarheels terrapins terriers thunderbirds tigers titans tommies toreros trailblazers
    tritons trojans utes vandals vaqueros vikings volunteers warhawks warriors waves wildcats wolfpack wolverines wolves
    yellowjackets zips""".split())
_COLLEGE_PAIRS = frozenset(tuple(pair.split()) for pair in (
    "big green", "black bears", "black knights", "blue demons", "blue devils", "blue hens", "blue hose", "blue jays",
    "blue raiders", "crimson tide", "delta devils", "demon deacons", "fighting camels", "fighting hawks", "fighting illini",
    "fighting irish", "golden bears", "golden eagles", "golden flashes", "golden gophers", "golden griffins", "golden grizzlies",
    "golden hurricane", "golden knights", "golden lions", "golden panthers", "green wave", "horned frogs", "mean green",
    "mountain hawks", "nittany lions", "purple aces", "purple eagles", "ragin cajuns", "rainbow wahine", "rainbow warriors",
    "red flash", "red foxes", "red hawks", "red raiders", "red storm", "red wolves", "river hawks", "runnin bulldogs",
    "scarlet knights", "screaming eagles", "sun devils", "tar heels", "thundering herd", "wolf pack", "yellow jackets"))
_COLLEGE_NAMES = {"southern methodist": "smu", "brigham young": "byu"}


def college_key(name, women=False):
    """The school a US college side stands for, written the same way whichever source named it."""
    text = re.sub(r"\([^)]*\)", " ", str(name or ""))  # "Miami (OH)", "St. Thomas (Minn.)"
    text = re.sub(r"\bEast\.", "Eastern", text)
    words = taxonomy.norm(text).split()
    if len(words) > 1 and words[-1] in ("w", "women", "womens"):
        words, women = words[:-1], True
    end = len(words)
    if end > 2 and tuple(words[-2:]) in _COLLEGE_PAIRS:
        end -= 2
    elif end > 1 and words[-1] in _COLLEGE_NICKNAMES:
        end -= 1
    if end < len(words) and end > 1 and words[end - 1] in ("fightin", "fighting"):
        end -= 1
    words = ["saint" if word in ("st", "saint") and not index else "state" if word == "st" else word
             for index, word in enumerate(words[:end])]
    school = " ".join(words)
    words = _COLLEGE_NAMES.get(school, school).split()
    return frozenset(words + ["women"]) if women else frozenset(words)


def _college_event(event):
    return (_sport_family(event.get("sport")) in ("basketball", "american_football")
            and bool(_COLLEGE.match(taxonomy.norm(event.get("competition")))))


def _event_teams(event):
    """The two sides as comparable keys; US college sides are reduced to the school."""
    competition = taxonomy.norm(event.get("competition"))
    names = (event.get("participants") or [])[:2]
    if _college_event(event):
        return [college_key(name, "women" in competition.split()) for name in names]
    return [team_key(name) for name in names]


# Rugby suffix words a source may add to a side's name ("Scotland Rugby", "Ampthill RUFC", "RC Toulon"). Droppable for
# rugby only, so football matching is unchanged; a side is never identified by these words alone.
_RUGBY_GENERIC = frozenset({"rugby", "rfc", "rufc", "rlfc", "rc", "rugby union", "rugby league"})


def same_team(a, b, generic=None):
    generic = _GENERIC if generic is None else generic
    if not a or not b or "tbc" in a or "tbc" in b:
        return False
    if (a & _VARIANT) != (b & _VARIANT):
        return False
    if a == b:
        return True
    small, large = (a, b) if len(a) < len(b) else (b, a)
    return (small < large and bool(small - generic)
            and all(t in generic or _CLUB_YEAR.match(t) for t in large - small))


def _anchored_side(small, large, blocked=frozenset()):
    """`small` is a strictly shorter name wholly contained in `large` ("Espanyol" in "RCD Espanyol de Barcelona").
    Only meaningful once the other side of the fixture is already equal and kick-offs agree."""
    if not small or not large or not small < large or "tbc" in small or "tbc" in large:
        return False
    if (small & _VARIANT) != (large & _VARIANT) or (small & _SQUAD) != (large & _SQUAD):
        return False
    if not (small - _LOW_SIGNAL_TEAM_TOKENS - _GENERIC):
        return False
    return all((t.isalpha() and t not in blocked) or _CLUB_YEAR.match(t) for t in large - small)


# Football leagues where a club plays at most one match at a time, so one certain club, the league and the kick-off name the
# match. Friendlies, "other" and national-team competitions are left to the name rules.
_NOT_A_CLUB_LEAGUE = re.compile(r"other|friendl|international|qualif|world_cup|nations|euro_|copa_america|youth|women|wsl|frauen|feminin")
_SQUAD_WORDS = (_VARIANT - {"a", "b", "xi"}) | _SQUAD


def _league_clubs(event):
    """The two sides as clubs known for certain (None where not), or None when the event is not a men's club league match."""
    if event.get("sport") != "football" or len(event.get("participants") or []) != 2:
        return None
    competition = event.get("competition_id") or ""
    if not competition or _NOT_A_CLUB_LEAGUE.search(competition):
        return None
    words = set(tokens(" ".join(str(name) for name in event["participants"])))
    if words & _SQUAD_WORDS or "tbc" in words or set(tokens(event.get("competition"))) & (_VARIANT - {"a", "b", "ii", "xi"}):
        return None
    from . import teams                                  # teams imports this module
    return tuple(teams.football_club(str(name)) for name in event["participants"])


def _club_direction(a, b):
    """+1 when two listings are the same league match with home and away in the same order, -1 when swapped, else None.

    "Stade Brestois 29 v Olympique de Marseille" and "Brest v Marseille" share no usable word on one side. One side must be
    the same listed club; the other must not be two different listed clubs."""
    if a.get("competition_id") != b.get("competition_id") or abs((a["_start"] - b["_start"]).total_seconds()) > 900:
        return None
    ca, cb = a.get("_clubs"), b.get("_clubs")
    if not ca or not cb:
        return None

    def fits(order):
        pairs = [(ca[0], cb[order[0]]), (ca[1], cb[order[1]])]
        return any(x and x == y for x, y in pairs) and all(x == y or not x or not y for x, y in pairs)
    straight, swapped = fits((0, 1)), fits((1, 0))
    return None if straight == swapped else 1 if straight else -1


# Team sports where one source writes the town ("Paris v Crvena Zvezda") and another the full name ("Paris Basketball v ...").
_SHORT_NAME_SPORTS = {"basketball", "ice_hockey", "handball", "volleyball", "rugby"}
# As an extra word these name another club or squad, never the same one: "Lyon" is not "Lyon Nord".
_OTHER_CLUB_WORDS = {"state", "tech", "northern", "southern", "eastern", "western", "central", "north", "south", "east", "west",
                     "new", "nord", "sud", "est", "ouest", "sur", "norte", "city", "united", "real", "old", "junior", "youth"}


def _short_names(a, b):
    """True when two sources list one match, one of them with short club names.

    Both sides must agree in the same order, each being the other's name or that name with words added, at the same time and in
    the same league. "W", "U18" and "II" still make another team, and US colleges are left out: there an extra word is another
    school ("Michigan", "Michigan State") and the men and women of two colleges often play at the same hour."""
    if (_sport_family(a.get("sport")) not in _SHORT_NAME_SPORTS or _sport_family(a["sport"]) != _sport_family(b["sport"])
            or _college_event(a) or _college_event(b) or abs((a["_start"] - b["_start"]).total_seconds()) > 300
            or "date_only" in (a.get("start_precision"), b.get("start_precision"))
            or a.get("competition_id") != b.get("competition_id") or len(a["_teams"]) != 2 or len(b["_teams"]) != 2):
        return False
    first, second = (set(tokens(row.get("competition"))) for row in (a, b))
    if str(a.get("competition_id") or "other").endswith("other") and not (first and second and (first <= second or second <= first)):
        return False                                       # "CBA" and "WCBA", or two leagues nobody has named

    def side(x, y):
        x, y = (frozenset(word for word in name if not re.fullmatch(r"\d{2,4}", word)) or name for name in (x, y))
        if same_team(x, y):
            return True
        small, large = sorted((x, y), key=len)
        return not (large - small) & _OTHER_CLUB_WORDS and _anchored_side(small, large)
    return side(a["_teams"][0], b["_teams"][0]) and side(a["_teams"][1], b["_teams"][1])


def _source_rank(source_id):
    try:
        return SOURCE_PREFERENCE.index(source_id)
    except ValueError:
        return len(SOURCE_PREFERENCE) + (0 if source_id.startswith("api_sports") else 1)


def _quality(event):
    return (PRECISION_RANK.get(event.get("start_precision"), 6), _source_rank(event.get("source_id", "")))


def _sport_family(sport):
    return "rugby" if sport in ("rugby", "rugby_union", "rugby_league") else sport


_TITLE_SESSIONS = (
    (re.compile(r"\b(?:practice|fp)\s*(?:1|one)\b|\bfirst practice\b", re.I), "practice1"),
    (re.compile(r"\b(?:practice|fp)\s*(?:2|two)\b|\bsecond practice\b", re.I), "practice2"),
    (re.compile(r"\b(?:practice|fp)\s*(?:3|three)\b|\bthird practice\b", re.I), "practice3"),
    (re.compile(r"\bsprint\s+(?:qualifying|shootout)\b", re.I), "sprint_qualifying"),
    (re.compile(r"\bsprint\b", re.I), "sprint"),
    (re.compile(r"\bqualifying\b", re.I), "qualifying"),
    (re.compile(r"\brace\b", re.I), "race"),
)
# TheSportsDB titles the weekend ("Las Vegas Grand Prix"), not the session, at a session's start time.
_SESSIONLESS_WINDOW = 900


def _motor_session(event):
    """The motorsport session of a row: its own ``session``, else one named in its title, else None."""
    if event.get("session"):
        return event["session"]
    title = str(event.get("title") or "")
    for pattern, session in _TITLE_SESSIONS:
        if pattern.search(title):
            return session
    return None


def _same_motorsport_event(a, b, gap):
    if not (a.get("competition_id") and a.get("competition_id") == b.get("competition_id")):
        return False
    sa, sb = _motor_session(a), _motor_session(b)
    if sa and sb:
        return sa == sb and gap <= 5400
    if not (sa or sb):
        return False
    # One row names no session: the same weekend's session when it starts within 15 minutes. A weekend id, when
    # both rows carry one, must agree.
    wa, wb = a.get("weekend_key"), b.get("weekend_key")
    if wa and wb and wa != wb:
        return False
    return gap <= _SESSIONLESS_WINDOW


# Records anyone may edit. In a league the official fixture list covers, one it does not have is a placeholder or a mistake:
# eight such La Liga "matches" (one against Ajax) stood beside the real round of 3 January 2027.
COMMUNITY_SOURCES = frozenset({"openligadb"})
COVERING_SOURCE = "football_data"
COVERED_WITHIN = timedelta(days=3)


def without_doubtful(events):
    """``events`` without community records that no other source has, where the official list covers that league then.

    Checked before the public and the private merge, so both leave out the same records. A league the official list does not
    carry, or not around that date, keeps everything."""
    def prepared(event):
        return dict(event, _start=_dt(event["start_utc"]), _teams=_event_teams(event), _clubs=_league_clubs(event))
    doubtful = [e for e in events if e.get("source_id") in COMMUNITY_SOURCES and e.get("competition_id")]
    if not doubtful:
        return events
    leagues = {e["competition_id"] for e in doubtful}
    others = defaultdict(list)
    for event in events:
        if event.get("competition_id") in leagues and event.get("source_id") not in COMMUNITY_SOURCES:
            try:
                others[event["competition_id"]].append(prepared(event))
            except (KeyError, ValueError, TypeError):
                continue
    dropped = set()
    for event in doubtful:
        try:
            row = prepared(event)
        except (KeyError, ValueError, TypeError):
            continue
        rows = others[event["competition_id"]]
        covered = any(r["source_id"] == COVERING_SOURCE and abs(r["_start"] - row["_start"]) <= COVERED_WITHIN for r in rows)
        if covered and not any(_same_event(row, r) for r in rows):
            dropped.add(event.get("id"))
    return [e for e in events if e.get("source_id") not in COMMUNITY_SOURCES or e.get("id") not in dropped]


def _same_event(a, b):
    if _sport_family(a["sport"]) != _sport_family(b["sport"]):
        return False
    gap = abs((a["_start"] - b["_start"]).total_seconds())
    if a["sport"] in combat.SPORTS and len(a["_teams"]) == 2 and len(b["_teams"]) == 2:
        return combat.same_event(a, b)
    if a["sport"] == "motorsport":
        return _same_motorsport_event(a, b, gap)
    if gap > 3 * 3600:
        return False
    ca, cb = a.get("competition_id"), b.get("competition_id")
    if ca and cb and ca != cb:
        return False
    ta, tb = a["_teams"], b["_teams"]
    generic = _GENERIC | _RUGBY_GENERIC if _sport_family(a["sport"]) == "rugby" else _GENERIC
    if len(ta) == 2 and len(tb) == 2:
        if ((same_team(ta[0], tb[0], generic) and same_team(ta[1], tb[1], generic)) or
                (same_team(ta[0], tb[1], generic) and same_team(ta[1], tb[0], generic))):
            return True
        # Anchored rule: one side agrees and the other is a contained short form, within 15 minutes.
        # Rugby-only suffix words ("RC", "Rugby") never anchor a football side ("RC Lens" != "Lens" there).
        blocked = frozenset() if _sport_family(a["sport"]) == "rugby" else _RUGBY_GENERIC
        if gap <= 900:
            for x, y in ((tb[0], tb[1]), (tb[1], tb[0])):
                for (a0, a1) in ((ta[0], ta[1]), (ta[1], ta[0])):
                    if same_team(a0, x, generic) and (_anchored_side(a1, y, blocked) or _anchored_side(y, a1, blocked)):
                        return True
        return _club_direction(a, b) is not None
    return gap <= 1800 and taxonomy.norm(a.get("title")) == taxonomy.norm(b.get("title"))


# Audit 15 Nov (C9): how far an event has progressed, for choosing a merged event's status. A terminal state
# (finished, postponed, cancelled) outranks play in progress, which outranks a schedule.
STATUS_PROGRESS = {"unknown": 0, "scheduled": 1, "live": 2, "finished": 3, "postponed": 3, "cancelled": 3}


def status_choice(rows):
    """The record whose status a merged event takes: the most advanced status, then the most recently observed.

    A delayed free feed still showing "TIMED" must not hide another source's "1H" or "FT"."""
    return max(rows, key=lambda r: (STATUS_PROGRESS.get(r.get("status_normalized") or "unknown", 0),
                                    str(r.get("status_observed_at") or "")))


def _orientation(own, other, generic, blocked):
    """+1 when ``other``'s two sides line up with ``own``'s in the same order, -1 when swapped, None when the pairing is
    not certain (a side missing, or both orders plausible). Used so a score stays attached to the right team."""
    if len(own) != 2 or len(other) != 2:
        return None

    def side(x, y):
        return same_team(x, y, generic) or _anchored_side(x, y, blocked) or _anchored_side(y, x, blocked)
    straight = side(own[0], other[0]) and side(own[1], other[1])
    swapped = side(own[0], other[1]) and side(own[1], other[0])
    if straight == swapped:
        return None
    return 1 if straight else -1


def _detail_orientation(primary, source):
    """Direction of a source's home/away or participant-indexed detail relative to the merged event."""
    if source.get("id") == primary.get("id"):
        return 1
    family = _sport_family(primary.get("sport", ""))
    generic = _GENERIC | _RUGBY_GENERIC if family == "rugby" else _GENERIC
    blocked = frozenset() if family == "rugby" else _RUGBY_GENERIC
    return _orientation(primary.get("_teams") or [], source.get("_teams") or [], generic, blocked) or _club_direction(primary, source) \
        or (1 if _short_names(primary, source) else None)


def _swap_indexed_pair(value):
    return [value[1], value[0]] if isinstance(value, list) and len(value) == 2 else value


def _orient_score_detail(detail, direction):
    """Align period/inning team pairs and baseball home/away maps to primary participant order."""
    if not isinstance(detail, dict) or direction not in (-1, 1):
        return None
    result = dict(detail)
    periods = detail.get("period_scores")
    if isinstance(periods, dict):
        result["period_scores"] = {key: _swap_indexed_pair(pair) if direction < 0 else pair
                                   for key, pair in periods.items()}
    stats = detail.get("team_stats")
    if isinstance(stats, dict) and direction < 0:
        result["team_stats"] = {"home": stats.get("away"), "away": stats.get("home")}
    teams = detail.get("teams")
    if isinstance(teams, list) and direction < 0:
        result["teams"] = [dict(row, side={"home": "away", "away": "home"}.get(row.get("side"), row.get("side")))
                           if isinstance(row, dict) else row for row in reversed(teams)]
    innings = detail.get("innings")
    if isinstance(innings, list) and direction < 0:
        result["innings"] = [dict(row, runs=_swap_indexed_pair(row.get("runs"))) if isinstance(row, dict) else row
                             for row in innings]
    timeline = detail.get("timeline")
    if isinstance(timeline, list) and direction < 0:
        aligned = []
        for row in timeline:
            if not isinstance(row, dict):
                aligned.append(row)
                continue
            item = dict(row)
            score = item.get("score")
            match = re.fullmatch(r"(\d{1,2})–(\d{1,2})", score) if isinstance(score, str) else None
            if match:
                item["score"] = "%s–%s" % (match.group(2), match.group(1))
            aligned.append(item)
        result["timeline"] = aligned
    return result


def _orient_tennis_detail(detail, direction):
    """Keep player-indexed live tennis fields aligned; preserve non-indexed tournament facts."""
    if not isinstance(detail, dict):
        return None
    result = dict(detail)
    # Tennis API's embedded stats and matchKey IDs follow participant1/participant2,
    # so keep both indexed lists in the merged event's participant order.
    if direction == -1:
        for key in ("player_ids", "player_stats"):
            result[key] = _swap_indexed_pair(result.get(key))
    elif direction is None:
        for key in ("player_ids", "player_stats"):
            result.pop(key, None)
    if direction == -1:
        score = result.get("set_score")
        if isinstance(score, str):
            # A tie-break annotation cannot be safely re-expressed from the compact score string.
            if "(" in score:
                result.pop("set_score", None)
            else:
                sets = [part.split("-") for part in score.split(",")]
                if all(len(pair) == 2 and all(side.isdigit() for side in pair) for pair in sets):
                    result["set_score"] = ",".join(pair[1] + "-" + pair[0] for pair in sets)
                else:
                    result.pop("set_score", None)
        points = result.get("game_points")
        if isinstance(points, str) and len(points.split("-")) == 2:
            pair = points.split("-")
            result["game_points"] = pair[1] + "-" + pair[0]
        server = result.get("server")
        if server in (1, 2):
            result["server"] = 3 - server
    elif direction not in (None, 1):
        return None
    if direction is None:
        for key in ("set_score", "game_points", "server"):
            result.pop(key, None)
    return result


def _group_scores(rows, primary):
    """(``scores``, ``score_align``) for a merged group (feed sli/1.7). Every contributor's own ``score`` (its home and
    away follow its own participants order) is re-expressed in the merged event's participants order, which is the
    primary record's: ``score_align[source event id]`` is +1 (same order) or -1 (swapped), absent when uncertain, in
    which case that contributor's score is dropped. ``scores`` is {source event id: aligned score candidate}."""
    family = _sport_family(primary["sport"])
    generic = _GENERIC | _RUGBY_GENERIC if family == "rugby" else _GENERIC
    blocked = frozenset() if family == "rugby" else _RUGBY_GENERIC
    align, scores = {}, {}
    for row in rows:
        direction = 1 if row is primary or row["id"] == primary["id"] \
            else _orientation(primary["_teams"], row["_teams"], generic, blocked) or _club_direction(primary, row)
        if direction is None:
            continue
        align[row["id"]] = direction
        score = row.get("score")
        if isinstance(score, dict) and isinstance(score.get("home"), int) and isinstance(score.get("away"), int):
            home, away = (score["home"], score["away"]) if direction == 1 else (score["away"], score["home"])
            scores[row["id"]] = {"home": home, "away": away, "period": score.get("period"),
                                 "source": row.get("source_id"), "observed_at": row.get("status_observed_at"),
                                 "status": row.get("status_normalized")}
    return scores, align


def _merged_crests(rows, primary):
    """``participant_crests`` for a merged fixture, index-aligned with the primary record's ``participants``.

    Each contributor that carries crests is mapped onto the primary's sides with ``same_team`` (straight or home/away
    swapped). A side keeps a crest only when every contributor naming it agrees; an uncertain orientation, a conflict
    or a missing match gives None for that side, never a possibly wrong crest. Returns None when no side has one."""
    teams = primary.get("_teams") or []
    if len(teams) != 2 or len(primary.get("participants") or []) != 2:
        return None
    generic = _GENERIC | _RUGBY_GENERIC if _sport_family(primary["sport"]) == "rugby" else _GENERIC
    seen = [set(), set()]
    for row in rows:
        crests = row.get("participant_crests")
        row_teams = row.get("_teams") or []
        if (not isinstance(crests, list) or len(crests) != 2 or len(row_teams) != 2
                or len(row.get("participants") or []) != 2):
            continue
        straight = same_team(row_teams[0], teams[0], generic) and same_team(row_teams[1], teams[1], generic)
        swapped = same_team(row_teams[0], teams[1], generic) and same_team(row_teams[1], teams[0], generic)
        if straight == swapped:
            direction = None if straight else _club_direction(primary, row)
            if direction is None:
                continue                   # neither, or both: orientation is uncertain
            straight = direction == 1
        for index, crest in enumerate(crests if straight else crests[::-1]):
            if isinstance(crest, dict) and crest.get("src") and crest.get("ref"):
                seen[index].add((crest["src"], crest["ref"]))
    out = [{"src": next(iter(s))[0], "ref": next(iter(s))[1]} if len(s) == 1 else None for s in seen]
    return out if any(out) else None


_GROUND_FILLERS = frozenset("the stadium ground arena stadion stadio estadio stade of at".split())


def _agreed_venue(primary, rows, grounds=None):
    """The ground the contributors name for this event, or None when they really disagree.

    One supplier writes "The MKM Stadium" and another "MKM Stadium". Different wording counts as agreement only when every
    ground that is known by name (the ground list) is the same one, and each other wording either differs from it by filler
    or town words alone, or comes with a town that is in the home side's own name, so it is not a neutral ground. The name
    always comes from a contributor to this event, never from the home side."""
    named = {}
    for row in rows:
        if isinstance(row.get("venue"), str) and row["venue"].strip():
            named.setdefault(taxonomy.norm(row["venue"]), []).append(row)
    if len(named) < 2:
        return next(iter(named.values()))[-1]["venue"] if named else None
    sides = primary.get("participants")
    home = sides[0] if isinstance(sides, list) and sides and isinstance(sides[0], str) else ""
    home_words = set(venue_art.normalize_venue_name(home).split())
    known, other = [], []
    for group in named.values():
        country = next((row["venue_country"] for row in group if row.get("venue_country")), None)
        art = venue_art.resolve_venue_art(group[0]["venue"], primary.get("sport"), home, country, grounds)
        if art:
            known.append((art["venue_id"], group))
        else:
            other.append(group)
    if len({venue_id for venue_id, _ in known}) != 1:
        return None

    def town(row):
        city = row.get("venue_city")
        return set(venue_art.normalize_venue_name(city.split(",")[0]).split()) if isinstance(city, str) else set()

    towns = set().union(*(town(row) for group in named.values() for row in group))
    words = lambda name: set(venue_art.normalize_venue_name(name).split()) - _GROUND_FILLERS
    accepted = [words(group[0]["venue"]) for _, group in known]
    for group in other:
        extra = words(group[0]["venue"])
        same = any(name and extra and not (name ^ extra) - towns for name in accepted)
        at_home = all(town(row) and town(row) <= home_words for row in group)
        if not (same or at_home):
            return None
    return known[0][1][-1]["venue"]


def merge_events(events, grounds=None):
    """Fuse duplicate fixtures across providers; keep the most precise record as primary, and take the status from
    the most advanced, most recently observed contributor. ``grounds``: the ground names to know (built-in list if None)."""
    latest = {}
    for event in events:  # a later copy of the same provider id is the fresher one
        if isinstance(event, dict) and event.get("id"):
            latest[event["id"]] = event
    prepared = []
    for event in latest.values():
        try:
            row = dict(event)
            row["_start"] = _dt(event["start_utc"])
            row["_teams"] = _event_teams(event)
            row["_clubs"] = _league_clubs(event)
            prepared.append(row)
        except (KeyError, ValueError, TypeError):
            continue
    buckets = defaultdict(list)
    for index, row in enumerate(prepared):
        buckets[(_sport_family(row["sport"]), int(row["_start"].timestamp() // 10800))].append(index)
    parent = list(range(len(prepared)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for (sport, bucket), members in buckets.items():
        if sport in combat.SPORTS:
            continue                                  # compared below, whole groups at a time
        neighbours = members + buckets.get((sport, bucket + 1), [])
        for i in members:
            for j in neighbours:
                if j <= i or find(i) == find(j):
                    continue
                if prepared[i]["source_id"] != prepared[j]["source_id"] and _same_event(prepared[i], prepared[j]):
                    parent[find(j)] = find(i)
    # Short club names last, and only when exactly one match fits on each side: two that fit are left as they are.
    short = defaultdict(set)
    for (sport, bucket), members in buckets.items():
        if sport in _SHORT_NAME_SPORTS:
            neighbours = members + buckets.get((sport, bucket + 1), [])
            for i in members:
                for j in neighbours:
                    if (j > i and find(i) != find(j) and prepared[i]["source_id"] != prepared[j]["source_id"]
                            and _short_names(prepared[i], prepared[j])):
                        short[find(i)].add(find(j))
                        short[find(j)].add(find(i))
    supplied = defaultdict(set)
    for index, row in enumerate(prepared):
        supplied[find(index)].add(row["source_id"])
    for i, fits in short.items():
        j = next(iter(fits))
        if i < j and len(fits) == 1 and len(short[j]) == 1 and not supplied[i] & supplied[j]:
            parent[find(j)] = find(i)
    # A bout known only by its date can be many hours from the same bout with a time, so the 3-hour buckets miss it.
    bouts = [i for i, row in enumerate(prepared) if row["sport"] in combat.SPORTS]
    for position, i in enumerate(bouts):
        for j in bouts[position + 1:]:
            if (prepared[i]["source_id"] != prepared[j]["source_id"] and find(i) != find(j)
                    and all(combat.same_event(prepared[a], prepared[b]) for a in bouts if find(a) == find(i)
                            for b in bouts if find(b) == find(j))):       # "J. Charlo" must not join Jermall to Jermell
                parent[find(j)] = find(i)
    groups = defaultdict(list)
    for index in range(len(prepared)):
        groups[find(index)].append(prepared[index])
    merged = []
    for rows in groups.values():
        rows.sort(key=_quality)
        primary = dict(rows[0])
        if len(rows) > 1 and combat.card_title(rows):
            primary["title"] = combat.card_title(rows)
        # TheSportsDB may include a YouTube highlight reference in its existing day-event response.
        # Keep the link local-only and source-bound when the merged row's primary source differs.
        highlight_row = next((row for row in rows if row.get("source_id") == "thesportsdb"
                              and isinstance(row.get("highlight_url"), str)), None)
        if highlight_row:
            primary["highlight_url"] = highlight_row["highlight_url"]
        highlightly_detail_row = next((row for row in rows if row.get("source_id") == "highlightly"
                                       and isinstance(row.get("highlightly_detail"), dict)
                                       and row["highlightly_detail"]), None)
        if highlightly_detail_row:
            # Provider-specific rich detail remains local/private; feed.py decides whether to serialize it.
            primary["highlightly_detail"] = highlightly_detail_row["highlightly_detail"]
        highlightly_clips_row = next((row for row in rows if row.get("source_id") == "highlightly"
                                       and isinstance(row.get("highlightly_highlights"), dict)
                                       and row["highlightly_highlights"]), None)
        if highlightly_clips_row:
            primary["highlightly_highlights"] = highlightly_clips_row["highlightly_highlights"]
        openboxing_row = next((row for row in rows if row.get("source_id") == "openboxing"
                               and isinstance(row.get("boxing_detail"), dict) and row["boxing_detail"]), None)
        if openboxing_row:
            # Open Boxing's title metadata is local/private until its data licence is resolved.
            primary["boxing_detail"] = openboxing_row["boxing_detail"]
        def aligned_detail(source_id, field, orienter=_orient_score_detail):
            source = next((row for row in rows if row.get("source_id") == source_id
                           and isinstance(row.get(field), dict)), None)
            if source is None:
                return None
            return orienter(source[field], _detail_orientation(rows[0], source))

        football_detail = aligned_detail("football_data", "football_detail")
        api_football_detail = aligned_detail("api_sports", "football_detail")
        openligadb_detail = aligned_detail("openligadb", "football_detail")
        if football_detail or api_football_detail or openligadb_detail:
            detail = dict(football_detail or {})
            periods = {}
            for source_detail in (api_football_detail, openligadb_detail, football_detail):
                source_periods = source_detail.get("score_periods") if source_detail else None
                if isinstance(source_periods, dict):
                    periods.update(source_periods)
            if periods:
                detail["score_periods"] = periods
            # Keep one authoritative timeline instead of concatenating potentially
            # duplicated goals from providers; prefer football-data, then ODB.
            if not detail.get("timeline") and openligadb_detail and openligadb_detail.get("timeline"):
                detail["timeline"] = openligadb_detail["timeline"]
            primary["football_detail"] = detail
            oriented_football = {"football_data": football_detail, "api_sports": api_football_detail,
                                 "openligadb": openligadb_detail}
            primary["football_score_sources"] = sorted(source for source, detail_source in oriented_football.items()
                if detail_source and isinstance(detail_source.get("score_periods"), dict) and detail_source["score_periods"])
            primary["football_other_detail_sources"] = sorted(source for source, detail_source in oriented_football.items()
                if detail_source and any(detail_source.get(key) for key in
                    ("timeline", "teams", "match_clock", "attendance", "referees")))
        tennis_detail = aligned_detail("tennis_api", "tennis_detail", _orient_tennis_detail)
        if tennis_detail:
            primary["tennis_detail"] = tennis_detail
        basketball_detail = aligned_detail("api_sports_basketball", "basketball_detail")
        if primary.get("sport") == "basketball" and basketball_detail:
            primary["basketball_detail"] = basketball_detail
        nfl_detail = aligned_detail("api_sports_nfl", "american_football_detail")
        if primary.get("sport") == "american_football" and nfl_detail:
            primary["american_football_detail"] = nfl_detail
        baseball_detail = aligned_detail("api_sports_baseball", "baseball_detail")
        if primary.get("sport") == "baseball" and baseball_detail:
            primary["baseball_detail"] = baseball_detail
        # Record sources that explicitly supplied the selected venue name. Never infer it from a team home ground.
        if not primary.get("venue"):
            # The best record often has no ground (football-data.org): take it when the contributors that name one agree.
            chosen = _agreed_venue(primary, rows, grounds)
            if chosen:
                primary["venue"] = chosen
        venue_name = primary.get("venue")
        if isinstance(venue_name, str) and venue_name.strip():
            venue_key = " ".join(venue_name.casefold().split())
            venue_sources = set()
            for row in rows:
                value = row.get("venue")
                if isinstance(value, str) and " ".join(value.casefold().split()) == venue_key:
                    row_sources = row.get("venue_source_ids")
                    if isinstance(row_sources, list):
                        venue_sources.update(source for source in row_sources if isinstance(source, str) and source)
                    elif isinstance(row.get("source_id"), str) and row["source_id"]:
                        venue_sources.add(row["source_id"])
            if venue_sources:
                primary["venue_source_ids"] = sorted(venue_sources)
        # Preserve venue facts present on an event source, but only borrow a fact when contributors agree.
        # This keeps the display useful without turning a cross-provider disagreement into a guessed location.
        for field in ("venue_city", "venue_country", "venue_capacity"):
            provenance_field = field + "_source_ids"
            def fact_value(row):
                value = row.get(field)
                if field in ("venue_city", "venue_country"):
                    limit = 100 if field == "venue_city" else 80
                    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None
                return value if isinstance(value, int) and not isinstance(value, bool) \
                    and 1 <= value <= 2_000_000 else None

            if primary.get(field) not in (None, ""):
                primary_value = fact_value(primary)
                source_ids = set()
                for row in rows:
                    row_value = fact_value(row)
                    same = (row_value == primary_value if field == "venue_capacity" else
                            isinstance(row_value, str) and isinstance(primary_value, str)
                            and row_value.casefold() == primary_value.casefold())
                    if primary_value is None or not same:
                        continue
                    row_sources = row.get(provenance_field)
                    if isinstance(row_sources, list):
                        source_ids.update(source for source in row_sources if isinstance(source, str) and source)
                    elif isinstance(row.get("source_id"), str) and row["source_id"]:
                        source_ids.add(row["source_id"])
                primary[provenance_field] = sorted(source_ids)
                continue
            contributors = [(row, fact_value(row)) for row in rows if fact_value(row) is not None]
            selected_value = None
            if field in ("venue_city", "venue_country"):
                values = {value.casefold() for _, value in contributors}
                if len(values) == 1:
                    selected_value = contributors[0][1]
            else:
                values = {value for _, value in contributors}
                if len(values) == 1:
                    selected_value = next(iter(values))
            if selected_value is not None:
                primary[field] = selected_value
                source_ids = set()
                for row, value in contributors:
                    same = (value == selected_value if field == "venue_capacity" else
                            isinstance(value, str) and value.casefold() == selected_value.casefold())
                    if not same:
                        continue
                    row_sources = row.get(provenance_field)
                    if isinstance(row_sources, list):
                        source_ids.update(source for source in row_sources if isinstance(source, str) and source)
                    elif isinstance(row.get("source_id"), str) and row["source_id"]:
                        source_ids.add(row["source_id"])
                primary[provenance_field] = sorted(source_ids)
        sources = sorted({r["source_id"] for r in rows})
        families = sorted({SPORT_FAMILY.get(s, s) for s in sources})
        starts = {r["source_id"]: r["start_utc"] for r in rows}
        spread = max(r["_start"] for r in rows) - min(r["_start"] for r in rows)
        if not primary.get("end_utc"):
            ends = [r["end_utc"] for r in rows if r.get("end_utc")]
            if ends:
                primary["end_utc"] = ends[0]
        status = status_choice(rows)
        for field in ("status", "status_normalized", "status_observed_at", "live_observed_at", "live_status_unconfirmed"):
            if field in status:
                primary[field] = status[field]
            else:
                primary.pop(field, None)
        scores, align = _group_scores(rows, rows[0])
        primary.pop("score", None)
        if scores:
            primary["scores"] = scores
        cricket_detail = next((r for r in rows if r.get("source_id") == "cricketdata"
                               and isinstance(r.get("cricket_scorecard"), list) and r["cricket_scorecard"]), None)
        if primary.get("sport") == "cricket" and cricket_detail:
            primary["cricket_scorecard"] = cricket_detail["cricket_scorecard"]
            if cricket_detail.get("cricket_scorecard_scope") == "match":
                primary["cricket_scorecard_scope"] = "match"
            if cricket_detail.get("cricket_scorecard_observed_at"):
                primary["cricket_scorecard_observed_at"] = cricket_detail["cricket_scorecard_observed_at"]
        if len(rows) > 1 and primary.get("sport") in SCORE_SPORTS and any(r["source_id"] in SCORE_ELIGIBLE for r in rows):
            primary["score_align"] = align
        primary.update({
            "sources": sources, "source_events": sorted(r["id"] for r in rows),
            "corroboration": len(families),
            "fixture_confidence": "corroborated" if len(families) > 1 else "reported",
            "start_conflict": spread > timedelta(minutes=15),
        })
        if primary["start_conflict"]:
            primary["start_alternatives"] = starts
        crests = _merged_crests(rows, primary)
        if crests:
            primary["participant_crests"] = crests
        else:
            primary.pop("participant_crests", None)
        logos = {(r["competition_logo"]["src"], r["competition_logo"]["ref"]) for r in rows
                 if r.get("competition_id") == primary.get("competition_id") and isinstance(r.get("competition_logo"), dict)
                 and r["competition_logo"].get("src") and r["competition_logo"].get("ref")}
        if primary.get("competition_id") and len(logos) == 1:
            # The same named competition from any contributor: the fixture takes its logo reference (no guessing).
            primary["competition_logo"] = {"src": next(iter(logos))[0], "ref": next(iter(logos))[1]}
        elif len(logos) != 1:
            primary.pop("competition_logo", None)
        primary.pop("_start", None)
        primary.pop("_teams", None)
        primary.pop("_clubs", None)
        merged.append(primary)
    merged.sort(key=lambda e: e.get("start_utc", ""))
    return merged


LIVE_MAX_AGE = timedelta(minutes=70)     # a "live" observation older than this is not trusted (contract sli/1.6 §1); 30 min poll + 5 CDN + 15 TV poll = 50 min, 20 min headroom
LIVE_TRUST = LIVE_MAX_AGE                # backward-compat alias
LIVE_END_GRACE = timedelta(minutes=30)   # ... nor more than this after the expected end


def expected_end(event):
    """Start + typical duration for the sport/event type (feed contract sli/1.6 §1); a source's own end if given."""
    start = _dt(event["start_utc"])
    if event.get("end_utc"):
        try:
            end = _dt(event["end_utc"])
            if end > start:
                return end
        except (TypeError, ValueError):
            pass
    return start + timedelta(minutes=taxonomy.expected_minutes(event))


def live_state(event, now):
    if event.get("live_status_unconfirmed"):
        return "unknown"
    status = event.get("status_normalized") or "unknown"
    observed = event.get("live_observed_at") or event.get("status_observed_at")
    if status == "live" and observed:
        try:
            if now - _dt(observed) > LIVE_TRUST:
                return "unknown"
        except (TypeError, ValueError):
            return "unknown"
    if status in ("finished", "postponed", "cancelled"):
        return status
    try:
        start = _dt(event["start_utc"])
    except (KeyError, ValueError, TypeError):
        return "unknown"
    typical = timedelta(minutes=taxonomy.typical_minutes(event.get("sport")))
    # A provider "live" flag is trusted only from the start to 30 minutes after the expected end; a stale
    # snapshot or an expanded future cricket day must not stay LIVE indefinitely.
    if status == "live" and start <= now <= expected_end(event) + LIVE_END_GRACE:
        return "live"
    if event.get("start_precision") in UNCONFIRMED_START_PRECISIONS:
        return "time_tbc"
    end = _dt(event["end_utc"]) if event.get("end_utc") else start + typical
    if start <= now < end:
        return "live_probable"
    if now >= end:
        return "probably_finished"
    return "upcoming"


def _registry_channel_id(source_id, channel_id, display_name):
    return canonical_channel(source_id, channel_id, display_name)


def _identity_members(identity_document):
    members, clusters = {}, {}
    if not isinstance(identity_document, dict):
        return members, clusters
    for cluster in identity_document.get("channels", []):
        if not isinstance(cluster, dict) or not cluster.get("id"):
            continue
        cluster_id = str(cluster["id"])
        clusters[cluster_id] = cluster
        for member in cluster.get("members", []):
            if isinstance(member, dict) and member.get("source_id") and member.get("channel_id"):
                members[(str(member["source_id"]), str(member["channel_id"]))] = cluster_id
    return members, clusters


_TIMESHIFT_FEED = re.compile(r"(?:plus\s*[12]|\+\s*[12]|timeshift|1hr|2hr)", re.I)


# Free streaming (FAST) platform guides: their channels are the platform's own brands. A dictionary name match maps
# them to an unrelated broadcast service (15 Nov 2026: Pluto's "Rugby Pass TV" -> Premier Sports 1 Asia), so they are
# identified by the curated registry only.
FAST_GUIDE_PREFIXES = ("mjh_pluto_", "mjh_samsung_", "mjh_plex_", "mjh_roku_")


def is_fast_guide(source_id):
    return str(source_id or "").startswith(FAST_GUIDE_PREFIXES)


_ULTRA_HD = re.compile(r"\b(?:4k|uhd)\b", re.I)


def _adds_4k(resolver, hit, name):
    """True when a name that says nothing of 4K was read as a channel that is only the 4K version."""
    return not _ULTRA_HD.search(str(name)) and any(
        _ULTRA_HD.search(str((resolver.channels.get(entry[0]) or {}).get("name") or "")) for entry in hit.get("ids") or [] if entry)


def _dictionary_hit(resolver, source_id, display_name, channel_id=None):
    display_name, market = named_country(source_id, display_name, COUNTRY_BY_SOURCE.get(source_id))
    if resolver is None or not market or is_fast_guide(source_id) or foreign_guide_channel(market, channel_id):
        return None
    hit = resolver.resolve(display_name, market)
    if not hit or hit.get("confidence") != "high":
        return None
    if _adds_4k(resolver, hit, display_name):
        # "Sky Sport" is not "Sky Sport 4K". One guide names seven numbered channels that way, and only its ids
        # ("SkySport251.it@SD") tell them apart.
        own_id = str(channel_id or "").split("@", 1)[0]
        channel = resolver.channels.get(own_id)
        if not channel or channel.get("closed") or COUNTRY_BY_SOURCE.get(source_id) != market:
            return None
        return own_id, tuple(channel.get("categories", []))
    if {"ts1", "ts2"} & name_signature(display_name)[0]:
        return None                       # a timeshift feed must never resolve to its base channel id
    # One channel; a regional feed keeps its region ("France3.fr@Alsace"), a timeshift feed gives nothing.
    service = channel_dictionary.service_identity(hit)
    if not service:
        return None
    channel = resolver.channels.get(service.split("@", 1)[0], {})
    if channel.get("closed"):
        return None
    return service, tuple(channel.get("categories", []))


_GUIDE_ID = re.compile(r"[A-Za-z0-9]+\.[a-z]{2}(?:@[A-Za-z0-9]+)?")


def _named_by_own_id(resolver, source_id, channel_id, display_name):
    """The dictionary channel a guide's own id names exactly, when the name on screen is that channel's name as well.

    Some guides carry channels of other countries under exact ids ("TSN2.ca" in a British guide), which the guide's own
    market can never read. The id alone is not enough: where the two differ ("DAZN 1" under "ZonaDAZN.it") nothing is said."""
    text = str(channel_id or "")
    if resolver is None or is_fast_guide(source_id) or not _GUIDE_ID.fullmatch(text):
        return None
    base, _, feed = text.partition("@")
    channel = resolver.channels.get(base)
    if not channel or channel.get("closed") or "UHD" in feed or _TIMESHIFT_FEED.search(feed) or _TIMESHIFT_FEED.search(str(display_name)):
        return None
    region = "" if channel_dictionary._MAIN_FEED.fullmatch(feed) else re.sub(r"(?:HD|SD)$", "", feed)
    if region and region not in {str(item.get("id")) for item in channel.get("feeds") or [] if isinstance(item, dict)}:
        return None
    country = str(channel.get("country") or "")
    written, known = (channel_dictionary.market_key(value, country).replace(" ", "")
                      for value in (display_name, channel.get("name") or ""))
    if not written or written != known or bool(_ULTRA_HD.search(str(display_name))) != bool(
            _ULTRA_HD.search(str(channel.get("name")))):
        return None
    service = channel_dictionary.registry_service(display_name, country) if not region else None
    return service or base + ("@" + region if region else ""), tuple(channel.get("categories") or [])


def guide_channel_map(guides, channel_identities, now, days=7):
    """{source_id: [{"id", "name", "service", "method", "programmes_7d"}]}: what each guide channel is.

    Ids, names and counts only (no programme text). B1G uses it to pick the guide channel for a provider
    channel it has identified (provider tvg-id, SLI service id or dictionary id), see the feed contract.
    """
    until = now + timedelta(days=days)
    out = {}
    for source_id, guide in guides:
        counts = defaultdict(int)
        for programme in guide.get("programmes") or []:
            try:
                if _dt(programme["start_utc"]) < until and _dt(programme["end_utc"]) > now:
                    counts[str(programme.get("channel_id", ""))] += 1
            except (KeyError, ValueError, TypeError):
                continue
        rows = []
        for channel_id, name in sorted((guide.get("channels") or {}).items()):
            identity = channel_identities.get((source_id, str(channel_id)))
            row = {"id": str(channel_id), "name": str(name)[:120], "programmes_7d": counts.get(str(channel_id), 0)}
            if identity and identity[0]:
                row["service"], row["method"] = identity[0], identity[1]
            rows.append(row)
        out[source_id] = rows
    return out


SLIM_FIELDS = ("channel_id", "start_utc", "end_utc", "title", "subtitle", "is_live", "is_repeat")
SLIM_PAST, SLIM_FUTURE = timedelta(days=3), timedelta(days=10)


def slim_guide(guide, now):
    """A guide reduced to what linking reads (audit 15 Nov, C4): ids, titles, sub-titles and times for programmes
    inside [now-3 d, now+10 d]. The full guide's overall coverage span is kept as ``_coverage`` so the "guide does not
    cover this time" verdicts are exactly the same as with every programme loaded."""
    keep_from, keep_to = now - SLIM_PAST, now + SLIM_FUTURE
    first = last = None
    rows = []
    for programme in guide.get("programmes") or []:
        try:
            start, end = _dt(programme["start_utc"]), _dt(programme["end_utc"])
        except (KeyError, ValueError, TypeError):
            continue
        if end <= start:
            continue
        first = start if first is None or start < first else first
        last = end if last is None or end > last else last
        if end > keep_from and start < keep_to:
            rows.append({field: programme.get(field) for field in SLIM_FIELDS})
    return {"channels": guide.get("channels") or {}, "programmes": rows, "_coverage": (first, last)}


class GuideStream:
    """Guides loaded one at a time and discarded, re-iterable (audit 15 Nov, C4).

    ``loader(name)`` returns one stored guide. ``channel_views()`` is the small first pass (channel names only);
    ``items()`` is the programme pass, yielding ``(name, slim_guide)`` with only one guide alive at a time. Passing
    this instead of a dict keeps peak memory at one guide however many guides are enabled."""

    def __init__(self, names, loader, now, slim=slim_guide):
        self.names, self.loader, self.now, self.slim = list(names), loader, now, slim
        self.loaded = 0                    # guides loaded so far (for tests and diagnostics)

    def _load(self, name):
        self.loaded += 1
        return self.loader(name)

    def channel_views(self):
        out = []
        for name in self.names:
            guide = self._load(name)
            out.append((name, {"channels": dict((guide or {}).get("channels") or {})}))
            del guide
        return out

    def items(self):
        for name in self.names:
            guide = self._load(name)
            yield name, self.slim(guide or {}, self.now)
            del guide


def _channel_identity_index(epg_guides, dictionary_document=None, identity_document=None, aliases_out=None):
    """Resolve guide channels through the curated registry, identity graph and dictionary.

    Identity auto-ids are revision-scoped, so only curated identity ids or a
    unique stable dictionary id are returned as candidate keys.
    """
    try:
        resolver = channel_dictionary.Resolver(dictionary_document) if isinstance(dictionary_document, dict) else None
    except (KeyError, TypeError, ValueError):
        resolver = None
    member_cluster, clusters = _identity_members(identity_document)
    if isinstance(epg_guides, GuideStream):
        guides = epg_guides.channel_views()
    else:
        guides = list(epg_guides.items()) if isinstance(epg_guides, dict) else list(epg_guides)
    names = {(source_id, str(channel_id)): str(name)
             for source_id, guide in guides
             for channel_id, name in (guide.get("channels") or {}).items()}
    dictionary_by_cluster = defaultdict(set)
    category_by_dictionary_id = {}
    if resolver:
        for member, cluster_id in member_cluster.items():
            name = names.get(member)
            if not name:
                continue
            hit = _dictionary_hit(resolver, member[0], name, member[1])
            if hit:
                dictionary_by_cluster[cluster_id].add(hit[0])
                category_by_dictionary_id[hit[0]] = hit[1]
    # One identity per service: when a guide channel has both a registry id and a
    # unique dictionary id, every other channel resolving to that dictionary id is
    # reported under the registry id (e.g. ITV1.uk -> gb.itv.one).
    registry_for_dictionary = defaultdict(set)
    if resolver:
        for source_id, guide in guides:
            for channel_id, name in (guide.get("channels") or {}).items():
                registry_id = _registry_channel_id(source_id, channel_id, name)
                hit = registry_id and _dictionary_hit(resolver, source_id, name, channel_id)
                if hit:
                    registry_for_dictionary[hit[0]].add(registry_id)
    alias = {dict_id: next(iter(ids)) for dict_id, ids in registry_for_dictionary.items() if len(ids) == 1}
    index = {}
    if aliases_out is not None:          # published in guide_map: a TV that identifies a channel by its
        aliases_out.update(alias)        # dictionary id must also find rows reported under the service id
    for source_id, guide in guides:
        for channel_id, name in (guide.get("channels") or {}).items():
            key = (source_id, str(channel_id))
            cluster_id = member_cluster.get(key)
            cluster = clusters.get(cluster_id, {}) if cluster_id else {}
            canonical = _registry_channel_id(source_id, channel_id, name)
            if canonical:
                index[key] = (canonical, "registry", "high", ())
                continue
            if cluster.get("curated") and cluster.get("id"):
                index[key] = (str(cluster["id"]), "identity_registry", "high", ())
                continue
            hit = _dictionary_hit(resolver, source_id, name, channel_id)
            if hit:
                index[key] = (alias.get(hit[0], hit[0]), "dictionary", "high", hit[1])
                continue
            if cluster_id and len(dictionary_by_cluster.get(cluster_id, ())) == 1:
                stable_id = next(iter(dictionary_by_cluster[cluster_id]))
                index[key] = (alias.get(stable_id, stable_id), "identity_dictionary", "high",
                              category_by_dictionary_id.get(stable_id, ()))
                continue
            hit = _named_by_own_id(resolver, source_id, channel_id, name)
            if hit:
                index[key] = (alias.get(hit[0], hit[0]), "guide_id", "high", hit[1])
    return index, guides


def _programme_index(epg_guides, window_start, window_end, *, include_non_matches=False, coverage=None,
                     channel_identities=None):
    """Index programmes in the window and optionally measure guide dates and unmapped titles."""
    rows = []
    guides = epg_guides.items() if isinstance(epg_guides, dict) else epg_guides
    for source_id, guide in guides:
        if coverage is not None:
            coverage.setdefault(source_id, (None, None))
        span = guide.get("_coverage")          # slim guides carry the full guide's span
        if coverage is not None and span and span[0] is not None:
            first, last = coverage[source_id]
            coverage[source_id] = (min(first, span[0]) if first else span[0], max(last, span[1]) if last else span[1])
        channels = guide.get("channels", {})
        identity = {}
        for programme in guide.get("programmes", []):
            channel_id = programme.get("channel_id", "")
            if channel_id not in identity:
                key = (source_id, str(channel_id))
                identity[channel_id] = (channel_identities or {}).get(key) or (
                    _registry_channel_id(source_id, channel_id, channels.get(channel_id, channel_id)),
                    "registry", "high", ())
            canonical, mapping_method, mapping_confidence, dictionary_categories = identity[channel_id]
            if canonical in NEVER_LIVE or coverage is None and not canonical:
                continue
            try:
                start, end = _dt(programme["start_utc"]), _dt(programme["end_utc"])
            except (KeyError, ValueError, TypeError):
                continue
            if end <= start:
                continue
            if coverage is not None:
                first, last = coverage[source_id]
                coverage[source_id] = (min(first, start) if first else start, max(last, end) if last else end)
            if end <= window_start or start >= window_end or programme.get("is_repeat") or end - start > _MAX_PROGRAMME:
                continue
            if names_past_year(programme.get("title"), programme.get("subtitle"), start.year):
                continue                  # a re-run ("England v Samoa - Rugby World Cup 2023") is never live sport
            if canonical and ".news" in canonical:
                continue
            text = taxonomy.norm("%s %s" % (programme.get("title", ""), programme.get("subtitle", "")))
            excluded = bool(_NEGATIVE.search(text))
            if not canonical and (excluded or not _UNMAPPED_TITLE.search(text)):
                continue
            if excluded and not include_non_matches:
                continue
            parts = [] if excluded else _listing_parts(programme)
            channel_name = channels.get(channel_id, channel_id)
            rows.append((start, end, [p for p in parts if p], text, bool(programme.get("is_live")), canonical,
                         channel_name, source_id, mapping_method, mapping_confidence, dictionary_categories,
                         (str(programme.get("title") or ""), str(programme.get("subtitle") or ""))))
    return rows


_YEAR = re.compile(r"(?<![\d/])((?:19|20)\d\d)(?:\s*[/\u2013-]\s*(\d{4}|\d{2}))?(?![\d/])")


def names_past_year(title, subtitle, current_year):
    """True when a listing names a year (or season) that ended before ``current_year``: a re-run, never live.

    A season keeps its last year ("Premiership 2025/26" is current in 2026); a bare year or a season that ended
    earlier ("Rugby World Cup 2023", "2023-24") is past. Future years are fine ("World Championship 2027")."""
    for match in _YEAR.finditer("%s %s" % (title or "", subtitle or "")):
        first, second = int(match.group(1)), match.group(2)
        if first < 1950:                  # a club's founding year ("Como 1907", "Parma Calcio 1913"): no such broadcast exists
            continue
        last = first
        if second:
            last = int(second) if len(second) == 4 else (first // 100) * 100 + int(second)
            if last < first:              # "1999/00"
                last += 100
            if last - first != 1:         # not a season: judge the first number alone
                last = first
        if last < current_year:
            return True
    return False


_LISTING_DATE = re.compile(r"\s+\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\s*$")
_LISTING_TAG = re.compile(r"\s*[\[(](?:new|live|hd|s|r|repeat|premiere)[\])]\s*", re.I)
# Some guides prefix team names with a pictogram and league tag ("\u26bd [EPL] Chelsea").
_LISTING_BADGE = re.compile(r"[\u2600-\u27bf\U0001f300-\U0001faff]\ufe0f?\s*(?:\[[A-Za-z0-9]{2,6}\]\s*)?")
# Competitions whose name already means the women's game ("Live WSL: Spurs v Everton").
_WOMENS_COMPETITION = re.compile(r"\b(wsl|wsl 2|barclays wsl|women s super league|womens super league|"
                                 r"women s championship|womens championship|lionesses|nwsl|swpl|wbbl|aflw|liga f|arkema premiere ligue)\b")
# Another side of the same clubs, or another sport they play. Refused unless the fixture itself says so.
_OTHER_SIDE = re.compile(r"\b(?:[abc] junioren|junioren|juniorinnen|jugend|youth|pl2|premier league 2|primavera|juvenil|futsal|"
                         r"reserves|g league)\b")
_CLUB_SPORTS = ("basketball", "handball", "volleyball", "ice_hockey", "rugby_union", "rugby_league", "cricket", "american_football",
                "baseball", "darts", "tennis", "netball")


_MATCH_DAY = re.compile(r",\s*(?:\d{1,2}\.\s*(?:spieltag|runde|tag)|(?:achtel|viertel|halb)?finale?)\b.*$", re.I)
_DASH = re.compile(r"\s+[-\u2013|\u00b7]\s+")


def _dash_forms(text):
    """The fixture in a listing that uses a dash: "NBA Special Edition - Celtics v Cavaliers" -> "Celtics v Cavaliers", and
    "FC Millwall - Wolverhampton Wanderers, 25. Spieltag" (German, French and Italian guides) -> "A v B". Only a candidate:
    both sides must still be the two teams of a known fixture."""
    pieces = [piece.strip() for piece in _DASH.split(text)]
    if len(pieces) < 2:
        return []
    named = [piece for piece in pieces if _SIDES.search(taxonomy.norm(piece))]
    if named:
        return named
    slashed = [side.strip() for side in pieces[-1].split(" / ")]
    if len(slashed) == 2 and all(slashed):        # "Top 14 - Lyon / Racing 92" (French guides)
        return [("%s %s v %s" % (" ".join(pieces[:-1]), slashed[0], _MATCH_DAY.sub("", slashed[1]))).strip()]
    # What stands before the fixture stays in the text, and so must be words a listing may carry ("Bundesliga", "25. Spieltag").
    return [("%s %s v %s" % (" ".join(pieces[:-2]), pieces[-2], _MATCH_DAY.sub("", pieces[-1]))).strip()]


def _listing_parts(programme):
    """Title and subtitle, plus each side of a colon ("Northern Series: Wales v New Zealand")."""
    parts = []
    for field in ("title", "subtitle"):
        value = _JOIN.sub(" v ", _clean_listing(programme.get(field, "")))
        if not _SIDES.search(value.casefold()):
            value = _JOIN_AT.sub(" v ", value, count=1)
        pieces = value.split(":")
        candidates = [value] + [":".join(pieces[i:]) for i in range(1, len(pieces))] + \
                     [":".join(pieces[:i]) for i in range(1, len(pieces))] + pieces[1:-1]
        for candidate in candidates:
            for form in (candidate, *_dash_forms(candidate)):
                normal = taxonomy.norm(form)
                if normal and normal not in parts:
                    parts.append(normal)
    return parts


# Romanian guides: "Serie A: Torino-Venezia Etapa 17" ("etapa": round).
_ROUND_FIXTURE = re.compile(r"^([^:]+:\s*)([^:-]+)-([^:-]+?)\s+Etapa\s+\d{1,2}\s*$", re.I)


def _clean_listing(value):
    """Drop guide decorations that are not part of the fixture: a trailing "14.11" date, "[NEW]" or a league badge."""
    text = _LISTING_BADGE.sub(" ", _LISTING_TAG.sub(" ", str(value or "")))
    text = _ROUND_FIXTURE.sub(r"\1\2 v \3", text)
    return _LISTING_DATE.sub("", text).strip()


# Founding numbers that a guide may drop or add ("Mainz 05", "Hannover 96", "Schalke 04", "Heidenheim 1846"). Only
# the guide-title check ignores them, and only beside another distinctive word: the feed's "FSV Mainz 05" meets a
# guide's "Mainz". Clock fragments ("20", "00") are not in this set.
_CLUB_NUMBER = re.compile(r"^(?:0[4579]|9[689]|(?:18|19|20)\d\d)$")


@lru_cache(maxsize=100_000)
def _part_sides(text):
    """The words of the two sides of a listing part, or None when it does not name exactly two."""
    sides = _SIDES.split(text)
    return tuple(frozenset(tokens(side)) - _STOP for side in sides) if len(sides) == 2 else None


def _telling_words(team):
    """The words of ``team`` a listing must contain (see ``_side_matches``)."""
    distinctive = set(team) - _GENERIC - _LOW_SIGNAL_TEAM_TOKENS
    return {t for t in distinctive if not _CLUB_NUMBER.match(t)} or distinctive


def _side_matches(words, team, allowed):
    distinctive = set(team) - _GENERIC - _LOW_SIGNAL_TEAM_TOKENS
    named = {t for t in distinctive if not _CLUB_NUMBER.match(t)}
    if named:
        distinctive = named
        words = {t for t in words if not _CLUB_NUMBER.match(t) or t in team}
    extra = words - set(team) - _LOW_SIGNAL_TEAM_TOKENS
    # A guide may add a club suffix the feed omits ("Cheltenham" -> "Cheltenham Town",
    # "Brighton" -> "Brighton & Hove Albion"), as same_team allows. Only when the
    # feed's own suffix words are present too, so "Manchester City" never matches
    # "Manchester United".
    if set(team) & _GENERIC <= words:
        extra -= _GENERIC
    return (bool(distinctive) and "tbc" not in team and distinctive <= words and extra <= allowed)


def _fixture_in(text, home, away, allowed):
    """True when text names the fixture as '<home> v <away>' (either order) with nothing but programme words around it."""
    sides = _part_sides(text)
    if not sides:
        return False
    left, right = sides
    return ((_side_matches(left, home, allowed) and _side_matches(right, away, allowed)) or
            (_side_matches(left, away, allowed) and _side_matches(right, home, allowed)))


# Leagues whose listings use the nickname alone, which is unique inside the league.
_NICKNAME_LEAGUES = frozenset({"american_football.nfl", "basketball.nba", "basketball.wnba", "ice_hockey.nhl", "baseball.mlb",
                               "cricket.big_bash", "cricket.the_hundred"})
_TWO_WORD_NICKNAMES = frozenset({"maple leafs", "red wings", "blue jackets", "golden knights", "trail blazers", "red sox", "white sox",
                                 "blue jays"})


def nickname(name):
    """"Vegas Golden Knights" -> "golden knights"; "Boston Celtics" -> "celtics"."""
    words = [w for w in taxonomy.norm(name).split() if w not in ("women", "w")]
    two = " ".join(words[-2:])
    return two if two in _TWO_WORD_NICKNAMES else words[-1] if len(words) > 1 else ""


def _team_options(event):
    """Return conservative full/short name alternatives for the two fixture sides."""
    return [list(side) for side in _team_options_cached(tuple(str(p) for p in event.get("participants") or []),
                                                         tuple(str(p or "") for p in event.get("participants_short") or []),
                                                         event.get("sport") == "football",
                                                         event.get("competition_id") in _NICKNAME_LEAGUES,
                                                         _college_event(event))]


@lru_cache(maxsize=50_000)      # per fixture names; the same event is checked against every programme
def _team_options_cached(participants, short, football=False, nicknames=False, college=False):
    if len(participants) < 2:
        return ()
    options = []
    for index in range(2):
        names = [participants[index]]
        if len(short) > index and short[index]:
            names.append(short[index])
        if football:
            from . import teams                      # teams imports this module
            names += teams.club_forms(participants[index])      # "Bristol R", "Notts", "Accrington Stanley"
        if nicknames:
            names.append(nickname(participants[index]))         # "Bengals v Ravens", "Renegades v Sixers"
        keys = []
        if college:                                            # "Iowa Hawkeyes" is "Iowa" in a listing
            keys.append(frozenset(tokens(" ".join(college_key(participants[index])))) - _STOP - _VARIANT)
            keys = [key for key in keys if set(key) - _GENERIC - _LOW_SIGNAL_TEAM_TOKENS]
        for name in names:
            # Age/gender markers ("W", "U21") are checked by _event_identity_variants,
            # not required inside the team name ("Tottenham Hotspur W" == "Tottenham Hotspur").
            key = frozenset(team_key(name) - _VARIANT)
            if key and "tbc" not in key and set(key) - _GENERIC - _LOW_SIGNAL_TEAM_TOKENS:
                if key not in keys:
                    keys.append(key)
        options.append(tuple(keys))
    return tuple(options) if all(options) else ()


def _event_identity_variants(event):
    text = " ".join(str(event.get(field) or "") for field in
                    ("title", "competition", "round", "stage", "session"))
    text += " " + " ".join(str(name) for field in ("participants", "participants_short")
                            for name in (event.get(field) or []))
    return set(_identity_variants_of(text))


@lru_cache(maxsize=50_000)
def _identity_variants_of(text):
    variants = _tournament_variants(taxonomy.norm(text))
    return frozenset("women" if item == "w" else re.sub(r"\s*[- ]\s*", "", item) for item in variants
                     if item == "w" or item.startswith("u") or item in _WOMENS_VARIANTS or item == "women")


def _programme_identity_variants(text):
    variants = _tournament_variants(text)
    if _WOMENS_COMPETITION.search(text):
        variants.add("women")
    return {"women" if item == "w" else re.sub(r"\s*[- ]\s*", "", item) for item in variants
            if item == "w" or item.startswith("u") or item in _WOMENS_VARIANTS or item == "women"}


_IRISH_FEED_NAME = re.compile(r"\b(?:roi|ireland)\b|\(ie\)", re.I)


def _display_name_for(canonical, current, candidate):
    """The guide name shown for a UK service: a UK feed's name over an Irish feed's ("Sky Mix HD" over
    "Sky Mix HD ROI"), otherwise the first name seen (deterministic: rows are in guide order)."""
    if (str(canonical).startswith("gb.") and _IRISH_FEED_NAME.search(current or "")
            and not _IRISH_FEED_NAME.search(candidate or "")):
        return str(candidate)[:120]
    return current


def _eligibility_name(row):
    """The guide's display name plus the recognised service ("SkySp ActionHD" + gb.sky.sports.nfl): abbreviated
    names in id-based guides would otherwise look like non-sport channels."""
    canonical = row[5] or ""
    if not canonical:
        return row[6]
    return "%s %s" % (row[6], canonical.split(".", 1)[-1].replace(".", " ").replace("_", " "))


def _channel_sport_eligible(sport, channel_name, dictionary_categories=()):
    """Reject non-viewing/sport-incompatible channels before a guide link is emitted."""
    return _sport_eligible(str(sport or ""), str(channel_name or ""), tuple(str(c) for c in dictionary_categories or ()))


@lru_cache(maxsize=100_000)     # one answer per (sport, channel): called for every programme row
def _sport_eligible(sport, channel_name, dictionary_categories):
    name = taxonomy.norm(channel_name)
    if not name or _RADIO_OR_SHOPPING.search(name):
        return False
    if {"ts1", "ts2"} & name_signature(channel_name)[0]:
        return False                      # +1/+2 channels air the event later; never a live candidate
    families = set()
    # The existing source registry recognises the named UK/European sports
    # families and free-to-air broadcasters. A generic sports label is also
    # useful for regional feeds whose service names are not in that registry.
    families.update(channel_families(channel_name))
    recognized = bool(families) or "sport" in name or any("sport" in taxonomy.norm(str(c)) for c in dictionary_categories)
    if not recognized:
        return False
    event_sport = _sport_family(sport)
    hints = set()
    for family, terms in _CHANNEL_SPORT_HINTS.items():
        if any(_has_phrase(name, term) for term in terms):
            hints.add(_sport_family(family))
    if event_sport == "darts" and _has_phrase(name, "sky sports f1"):
        return True                       # Sky shows the darts majors here, as "Sky Sports Darts", between F1 seasons
    # A non-specific sports network or general broadcaster can carry any sport;
    # an explicitly sport-branded service must agree with the fixture sport.
    return not hints or event_sport in hints


def _has_phrase(text, phrase):
    return f" {phrase} " in f" {text} "


def _tournament_qualifiers(text):
    qualifiers = set()
    for kind, number, word in _TOURNAMENT_QUALIFIER.findall(text):
        if kind:
            qualifiers.add(f"{kind} {int(number)}")
        else:
            word = word.replace(" ", "").removesuffix("s")
            qualifiers.add("qualifying" if word == "qualification" else word)
    return qualifiers


def _tournament_variants(text):
    variants = set(_TOURNAMENT_VARIANT.findall(text))
    if variants & _WOMENS_VARIANTS:
        variants.difference_update(_WOMENS_VARIANTS)
        variants.add("women")
    if "indoors" in variants:
        variants.remove("indoors")
        variants.add("indoor")
    return variants


def _matches_tournament(event, row):
    sport = event.get("sport")
    series = _TOURNAMENT_NAMES.get(sport)
    if not series:
        return False
    title = taxonomy.norm(event.get("title"))
    competition = taxonomy.norm(event.get("competition"))
    fixture = " ".join((title, competition))
    # Round, stage or session information must agree, including when one
    # source gives a generic tournament listing and the other names a round.
    details = []
    for field in ("session", "round", "stage"):
        value = taxonomy.norm(event.get(field))
        details.append(f"{field} {value}" if value.isdecimal() else value)
    detail = " ".join(details)
    text = row[3]
    if _tournament_qualifiers(f"{fixture} {detail}") != _tournament_qualifiers(text):
        return False
    if _tournament_variants(fixture) != _tournament_variants(text):
        return False
    context = "racing" if sport == "horse_racing" else sport
    # A long-form generic EPG row needs either a live flag or an explicit
    # live title before it can support a tournament or meeting candidate.
    if not row[4] and not _has_phrase(text, "live"):
        return False
    return any(
        any(_has_phrase(fixture, name) for name in aliases)
        and any(_has_phrase(text, name) and (name not in _AMBIGUOUS_TITLES or _has_phrase(text, context))
                for name in aliases)
        for aliases in series
    )


def _matches_bout(event, row):
    """A listing that names both fighters, on a listing that is not another sport's ("Van v Kape" in a football title)."""
    if not row[2] or not combat.names_bout(row[11][0], row[11][1], event["participants"], event.get("title")):
        return False
    return _guide_sport(row[3], "") in (None, "boxing", "mma", "wrestling")


def _another_side(event, text):
    """True when a listing is about the clubs' youth side or another sport ("Futsal: Barcelona v Real Madrid")."""
    own = taxonomy.norm(" ".join([str(event.get("title") or ""), str(event.get("competition") or ""),
                                  *(str(p) for p in event.get("participants") or [])]))
    other = _OTHER_SIDE.search(text)
    if other and other.group() not in own:
        return True
    if event.get("sport") != "football":
        return False
    for sport, pattern in _SPORT_WORDS:
        if sport in _CLUB_SPORTS:
            word = pattern.search(text)
            if word and word.group() not in own:
                return True
    return False


def _matches(event, row):
    parts, text = row[2], row[3]
    if not parts:
        return False
    event_variants = _event_identity_variants(event)
    if event_variants != _programme_identity_variants(text) and (event_variants or _programme_identity_variants(text)):
        return False
    if event.get("sport") == "motorsport":
        if taxonomy.norm(event.get("competition", "")) not in {"f1", "formula 1", "formula one"}:
            return False
        if not re.search(r"\b(f1|formula 1|formula one)\b", text) and row[5] != "gb.sky.sports.f1":
            return False
        session = event.get("session")
        if session in ("practice1", "practice2", "practice3"):
            number = session[-1]
            return bool(re.search(rf"\b(?:practice {number}|fp\s*{number})\b", text))
        if any(w in text for other, words in _SESSION_WORDS.items() if other != session and other[:8] != (session or "")[:8]
               for w in words if w not in _SESSION_WORDS.get(session, ())):
            return False
        return any(w in text for w in _SESSION_WORDS.get(session, ()))
    teams = _team_options(event)
    if not teams:
        return _matches_tournament(event, row)
    allowed = _PROGRAMME_WORDS | set(tokens(event.get("competition", ""))) | event_variants
    found = [part for part in parts if any(_fixture_in(part, home, away, allowed) for home in teams[0] for away in teams[1])]
    if found and event.get("competition_id") in _NICKNAME_LEAGUES:
        said = _guide_sport(text, "")                    # "NHL: Panthers v Jets" is not the NFL's Panthers v Jets
        if said and _sport_family(said) != _sport_family(event.get("sport")):
            return False
        if event.get("sport") != "cricket" and _has_phrase(text, "bbl"):     # the Big Bash, or the British basketball league
            return False
    if found and _another_side(event, text):
        return False
    if found and event.get("sport") == "football":
        from . import teams as club_names                # teams imports this module
        found = [part for part in found if not club_names.names_another_club(part, event["participants"])]
    return bool(found)


_REGIONAL_FAMILIES = {parent for parent, _ in REGIONAL_PARENTS.values()}
_SIMULCAST_TOLERANCE = timedelta(minutes=5)


def _regional_family(canonical):
    if canonical in _REGIONAL_FAMILIES:
        return canonical
    return REGIONAL_PARENTS.get(canonical, (None, None))[0]


def _allocate_regions(found, matched, observed):
    """Allocate network channels to the network id only when the nations carry the event.

    ``matched``/``observed`` map a service id to (start, text, name) rows at kickoff:
    fixture listings, and every listing of a regional-family channel. A nation whose
    listing at the same slot is a shortened title of the fixture listing (e.g. STV's
    "Nations Championship" for ITV1's "Wales v New Zealand: Nations Championship")
    is a simulcast. Any other listing is evidence that the nation opts out.
    """
    families = defaultdict(set)
    for canonical in found:
        family = _regional_family(canonical)
        if family:
            families[family].add(canonical)
    for parent, carriers in families.items():
        listings = [row for canonical in carriers for row in matched.get(canonical, [])]

        def simulcast(canonical):
            for start, text, _ in observed.get(canonical, []):
                words = set(text.split())
                if len(words) >= 2 and any(abs(start - other) <= _SIMULCAST_TOLERANCE and words <= set(full.split())
                                           for other, full, _ in listings):
                    return True
            return False

        nations = {canonical for canonical in observed if REGIONAL_PARENTS.get(canonical, (None,))[0] == parent}
        opted_out = sorted(canonical for canonical in nations - carriers if not simulcast(canonical))
        if parent not in carriers and simulcast(parent):
            template = found[sorted(carriers)[0]]
            name = observed[parent][0][2]
            found[parent] = dict(template, canonical_channel_id=parent, channel_name=name[:120],
                                 epg_sources=list(template["epg_sources"]))
            carriers = carriers | {parent}
        if parent in carriers:
            entry = found[parent]
            names = [name for _, _, name in matched.get(parent, [])]
            if names:                     # "BBC One" rather than an English region's name
                entry["channel_name"] = min(names, key=lambda n: (len(normalized_name(n)), n))[:120]
            for canonical in sorted(carriers - {parent}):
                child = found.pop(canonical)
                entry["epg_live_flag"] = entry["epg_live_flag"] or child["epg_live_flag"]
                entry["epg_sources"].extend(s for s in child["epg_sources"] if s not in entry["epg_sources"])
            entry["coverage"] = "network"
            if opted_out:
                entry["not_on"] = opted_out
        else:
            for canonical in carriers:
                found[canonical]["coverage"] = "regional"
                found[canonical]["parent_channel_id"] = parent
    for entry in found.values():
        entry.setdefault("coverage", "network")


def broadcast_candidates(events, epg_guides, now, *, gaps=None, dictionary_document=None, identity_document=None,
                         guide_events=None, guide_days=8, guide_map=None, service_aliases=None):
    """Return {event_id: (status, [candidate...])} for the given events.

    When ``guide_events`` is a list, live sport listed on recognised channels that
    no event matched is appended to it as private guide-listed events
    (see ``_guide_live_events``); they are never published.
    """
    timed = []
    for event in events:
        bout = event.get("sport") in combat.SPORTS and len(event.get("participants") or []) == 2
        if event.get("start_precision") in UNCONFIRMED_START_PRECISIONS and not bout and not racing.is_meeting(event):
            if gaps is not None:
                gaps[event["id"]] = "time_unconfirmed"
            continue
        if event.get("status_normalized") in ("postponed", "cancelled"):
            if gaps is not None:
                gaps[event["id"]] = "fixture_inactive"
            continue
        try:
            timed.append((event, _dt(event["start_utc"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not timed and guide_events is None:
        return {}
    starts = [start for _, start in timed]
    window_start = min(starts) if starts else now
    window_end = max(starts) + timedelta(minutes=21) if starts else now
    if guide_events is not None:
        window_start, window_end = min(window_start, now), max(window_end, now + timedelta(days=guide_days))
    for event, start in timed:
        if event.get("sport") in combat.SPORTS:
            first, last = combat.window(event, start)
            window_start, window_end = min(window_start, first), max(window_end, last)
        elif racing.is_meeting(event):
            first, last = racing.window(start)
            window_start, window_end = min(window_start, first), max(window_end, last)
    # Bound each lookup by the longest accepted programme and the kickoff tolerance.
    coverage = {} if gaps is not None else None
    channel_identities, guides = _channel_identity_index(epg_guides or {}, dictionary_document, identity_document,
                                                         aliases_out=service_aliases)
    # One guide at a time (a GuideStream loads and drops each); a plain dict or list works the same way.
    programme_guides = epg_guides.items() if isinstance(epg_guides, GuideStream) else guides
    rows = []
    for item in programme_guides:
        if guide_map is not None:
            guide_map.update(guide_channel_map([item], channel_identities, now))
        rows.extend(_programme_index([item], window_start, window_end,
                                     include_non_matches=gaps is not None, coverage=coverage,
                                     channel_identities=channel_identities))
        del item
    guide_periods = [(first, last) for first, last in (coverage or {}).values() if first is not None]
    by_start = sorted(enumerate(rows), key=lambda item: item[1][0])
    programme_starts = [row[0] for _, row in by_start]
    # Rows by word: a fixture between two teams only needs the rows that carry a telling word of one of its sides.
    by_word = defaultdict(set)
    for row_index, row in enumerate(rows):
        for part in row[2]:
            for side in _part_sides(part) or ():
                for word in side:
                    by_word[word].add(row_index)
    slots = {}                       # kick-off -> (its rows in source order, those rows' indexes, regional listings)
    result = {}
    matched_rows = {}                # row index -> the event it was matched to
    for event, start in timed:
        found = {}
        matched = defaultdict(list)
        unmapped_match = False
        earliest_end = start + timedelta(minutes=30)
        latest_start = start + timedelta(minutes=20)
        if start not in slots:
            first = bisect_left(programme_starts, earliest_end - _MAX_PROGRAMME)
            last = bisect_right(programme_starts, latest_start)
            in_slot = sorted((item for item in by_start[first:last] if item[1][1] >= earliest_end), key=lambda item: item[0])
            regional = defaultdict(list)
            for _, row in in_slot:
                if row[5] and _regional_family(row[5]):
                    regional[row[5]].append((row[0], row[3], row[6]))
            slots[start] = (in_slot, {index for index, _ in in_slot}, regional)
        overlapping, slot_rows, observed = slots[start]
        bout = event.get("sport") in combat.SPORTS and len(event.get("participants") or []) == 2
        if bout:
            opens, closes = combat.window(event, start)
            observed = defaultdict(list)
            overlapping = combat.first_showing([
                item for item in by_start[bisect_left(programme_starts, opens):bisect_right(programme_starts, closes)]
                if _matches_bout(event, item[1])])
        meeting = racing.is_meeting(event)
        if meeting:
            opens, closes = racing.window(start)
            observed = defaultdict(list)
            overlapping = [item for item in by_start[bisect_left(programme_starts, opens):bisect_right(programme_starts, closes)]
                           if racing.shows(event, item[1], COUNTRY_BY_SOURCE.get(item[1][7]))]
        if event.get("sport") == "motorsport":
            basis = "epg_f1_session"
        elif len(event.get("participants") or []) < 2:
            basis = "epg_tournament_session"
        else:
            basis = "epg_title_teams"
        possible = overlapping
        teams = () if bout or event.get("sport") == "motorsport" else _team_options(event)
        if teams:
            wanted = {word for side in teams[:1] for team in side for word in list(_telling_words(team))[:1]}
            possible = [(index, rows[index]) for index in sorted(slot_rows.intersection(*[set().union(
                *(by_word.get(word, ()) for word in wanted))]))]
        # Source order (see ``slots``) decides the representative channel name
        # and programme times for a service reported by multiple guides.
        for row_index, row in possible:
            if (bout or meeting) and row[5] and _regional_family(row[5]):
                observed[row[5]].append((row[0], row[3], row[6]))
            if not _channel_sport_eligible(event.get("sport", ""), _eligibility_name(row), row[10]):
                continue
            if not bout and not meeting and not _matches(event, row):
                continue
            canonical = row[5]
            if not canonical:
                unmapped_match = True
                continue
            entry = found.setdefault(canonical, {"canonical_channel_id": canonical, "channel_name": row[6][:120],
                                                 "programme_start_utc": row[0].isoformat(timespec="seconds"),
                                                 "programme_end_utc": row[1].isoformat(timespec="seconds"),
                                                 "epg_live_flag": False, "epg_sources": [], "match_basis": basis,
                                                 "channel_identity_method": row[8],
                                                 "channel_identity_confidence": row[9],
                                                 "match_confidence": "high" if row[9] == "high" else "medium"})
            entry["channel_name"] = _display_name_for(canonical, entry["channel_name"], row[6])
            entry["epg_live_flag"] = entry["epg_live_flag"] or row[4]
            if row[7] not in entry["epg_sources"]:
                entry["epg_sources"].append(row[7])
            matched[canonical].append((row[0], row[3], row[6]))
            matched_rows.setdefault(row_index, event["id"])
        _allocate_regions(found, matched, observed)
        candidates = rank_candidates(found.values())
        if not candidates:
            if gaps is not None:
                if unmapped_match:
                    gap = "matching_channel_unmapped"
                elif any(row[5] for _, row in overlapping):
                    gap = "fixture_title_unmatched"
                elif not guide_periods:
                    gap = "no_guide_data"
                elif not any(first <= latest_start and last >= earliest_end for first, last in guide_periods):
                    gap = "outside_guide_dates"
                else:
                    gap = "no_recognised_guide_slot"
                if event.get("start_precision") in UNCONFIRMED_START_PRECISIONS:
                    gap = "time_unconfirmed"          # a bout known by its date only: "not listed" would be a guess
                gaps[event["id"]] = gap
            continue
        multi = any(len({EPG_FAMILY.get(s, s) for s in c["epg_sources"]}) > 1 for c in candidates)
        result[event["id"]] = ("multi_guide_match" if multi else "single_guide_match", candidates)
    if guide_events is not None:
        # Copies made for the approved-source (public) merge never receive guide listings: the listing step
        # needs exactly one feed event per fixture, and guide-listed links are private only (audit C3).
        # A bout without a time has only a noon placeholder, which says nothing about a listing's hour.
        listing_timed = [(event, start) for event, start in timed if not event.get("_public_copy")
                         and event.get("start_precision") not in UNCONFIRMED_START_PRECISIONS]
        for event in _guide_live_events(by_start, programme_starts, matched_rows, now, listing_timed):
            target = event.pop("_feed_event_id", None)
            if target and target not in result:
                # The guide confirms a feed fixture the strict title match missed (e.g. "NY Rangers at Vancouver").
                result[target] = ("guide_listing_match", event["broadcast_candidates"])
                if gaps is not None:
                    gaps.pop(target, None)
            elif target:
                # Listed there in words the strict match did not read: kept beside the strict links as "guide_listed", which
                # never binds, never corroborates and never reaches the public feed.
                status, candidates = result[target]
                known = {c["canonical_channel_id"] for c in candidates}
                result[target] = (status, rank_candidates(
                    [*candidates, *(c for c in event["broadcast_candidates"] if c["canonical_channel_id"] not in known)]))
            else:
                guide_events.append(event)
    return result


# ---- guide-corroborated links (feed contract sli/1.6 §4) ---------------------
CORROBORATION_RULE = "independent_guides_v1"
CORROBORATION_BEFORE = timedelta(minutes=60)   # programme start no earlier than kick-off - 60 min ...
CORROBORATION_AFTER = timedelta(minutes=20)    # ... and no later than kick-off + 20 min
CURATED_IDENTITY_METHODS = frozenset({"registry", "identity_registry"})
STRICT_MATCH_STATUSES = frozenset({"single_guide_match", "multi_guide_match"})


def independent_guide_families(sources):
    """Distinct upstream families among guide ids whose lineage was audited (see providers.EPG_FAMILY); guides of
    unverified lineage (providers.UNVERIFIED_LINEAGE_FAMILIES) never count as independent evidence."""
    families = {EPG_FAMILY.get(source, source) for source in sources or ()}
    return families - UNVERIFIED_LINEAGE_FAMILIES


# ---- channel ranking ----------------------------------------------------------
# The owner's home market: its channels come first among equally strong links. Readers (B1G) keep the published order,
# so ranking is decided here only.
HOME_MARKETS = ("gb",)
_CURATED_ID = re.compile(r"^([a-z]{2})\.[a-z0-9_.]+$")
_DICTIONARY_MARKET = re.compile(r"\.([a-z]{2})(?:@[^.]*)?$")


_FEED_COUNTRIES = {"Australia": "au", "Austria": "at", "Belgium": "be", "Brazil": "br", "Bulgaria": "bg", "Canada": "ca",
                   "Croatia": "hr", "Czechia": "cz", "Denmark": "dk", "Finland": "fi", "France": "fr", "Germany": "de",
                   "Greece": "gr", "Hungary": "hu", "India": "in", "Ireland": "ie", "Italy": "it", "Japan": "jp",
                   "Mexico": "mx", "Netherlands": "nl", "NewZealand": "nz", "Norway": "no", "Poland": "pl", "Portugal": "pt",
                   "Romania": "ro", "Serbia": "rs", "Slovakia": "sk", "Spain": "es", "Sweden": "se", "Switzerland": "ch",
                   "Taiwan": "tw", "USA": "us"}
_COUNTRY_FEED = re.compile(r"@(%s)(?:S?HD|4K|UHD)?$" % "|".join(_FEED_COUNTRIES))


def channel_market(canonical_id):
    """Two-letter market of a channel id: curated ids lead with it ("gb.itv.one"), dictionary ids end with it
    ("VirginMediaTwo.ie", "BBCOne.uk@London"; uk -> gb). Empty when unknown."""
    cid = str(canonical_id or "")
    curated = _CURATED_ID.match(cid)
    if curated:
        return curated.group(1)
    found = _DICTIONARY_MARKET.search(cid.lower())
    if not found:
        return ""
    abroad = _COUNTRY_FEED.search(cid)          # "DAZN3.uk@Spain" is the Spanish channel of a brand registered in the UK
    if abroad:
        return _FEED_COUNTRIES[abroad.group(1)]
    return "gb" if found.group(1) == "uk" else found.group(1)


def candidate_rank(candidate, event=None, own_epg=True):
    """Sort key, best first, for one broadcast candidate of ``event``:

    1. guide-corroborated (contract sli/1.6 §4) before everything else;
    2. a channel of the home market (``HOME_MARKETS``);
    3. a curated registry channel before a dictionary-only id;
    4. more independent guide families, then more guides;
    5. high match confidence; network before regional coverage;
    6. the channel id, case-insensitively (stable tie-break only).

    Replaces the plain id sort, which put any capitalised dictionary id ("VirginMediaTwo.ie") before every curated id
    ("gb.itv.one") regardless of evidence."""
    cid = str(candidate.get("canonical_channel_id") or "")
    sources = candidate.get("epg_sources") or ()
    market = channel_market(cid)
    corroborated = bool(event) and guide_corroborated(event, candidate, own_epg)
    return (0 if corroborated else 1,
            HOME_MARKETS.index(market) if market in HOME_MARKETS else len(HOME_MARKETS),
            0 if candidate.get("channel_identity_method") in CURATED_IDENTITY_METHODS else 1,
            -len(independent_guide_families(sources)), -len(set(sources)),
            0 if candidate.get("match_confidence") == "high" else 1,
            0 if (candidate.get("coverage") or "network") == "network" else 1,
            cid.casefold(), cid)


def rank_candidates(candidates, event=None, own_epg=True):
    """Broadcast candidates best first (see ``candidate_rank``)."""
    return sorted((c for c in candidates if isinstance(c, dict)), key=lambda c: candidate_rank(c, event, own_epg))


# A broadcaster's own EPG is first-hand evidence for its own channels (S2, lineage audit 15 Nov 2026): the family
# "sky_epg" is Sky's own public EPG (dp247/Freeview-EPG "src": "sky" and the M3UPT Sky files), so a strict, in-window
# listing of a Sky channel in it needs no second family. It never covers another broadcaster's channel (Sky's EPG
# listing of ITV1 is a carriage listing, not ITV's own), and guides of unverified lineage never qualify. Kill switch:
# config ``own_epg_corroboration`` false (feed._link_policy) or emptying this table.
OWN_EPG_FAMILY = {"sky_epg": ("gb.sky.",)}
OWN_EPG_RULE = "broadcaster_own_epg_v1"


def own_epg_listing(candidate):
    """True when a family that is the broadcaster's own EPG lists one of that broadcaster's channels."""
    cid = str(candidate.get("canonical_channel_id") or "")
    families = {EPG_FAMILY.get(source, source) for source in candidate.get("epg_sources") or ()}
    return any(family in families and cid.startswith(prefixes) for family, prefixes in OWN_EPG_FAMILY.items())


def corroboration_rule(event, candidate, own_epg=True):
    """The corroboration rule a candidate meets (``CORROBORATION_RULE`` or ``OWN_EPG_RULE``), else None."""
    if not _corroboration_base(event, candidate):
        return None
    if len(independent_guide_families(candidate.get("epg_sources"))) >= 2:
        return CORROBORATION_RULE
    return OWN_EPG_RULE if own_epg and own_epg_listing(candidate) else None


def guide_corroborated(event, candidate, own_epg=True):
    """See ``corroboration_rule``; the free "guide_corroborated" rule (contract sli/1.6 §4) as a boolean."""
    return corroboration_rule(event, candidate, own_epg) is not None


def _corroboration_base(event, candidate):
    """True when a broadcast candidate meets the free "guide_corroborated" rule (contract sli/1.6 §4):

    * found by the strict title matcher (never the loose guide-listing matcher);
    * the programme starts between kick-off - 60 min and kick-off + 20 min;
    * the channel is a curated registry channel (not a dictionary-only id);
    * two or more independent guide families list it.

    It never makes an event ``broadcast_verified``: the guides show a listing, not provider evidence."""
    return candidate.get("channel_identity_method") in CURATED_IDENTITY_METHODS and _listed_in_slot(event, candidate)


def _listed_in_slot(event, candidate, before=CORROBORATION_BEFORE):
    """A strict title match on a programme that starts at this event's time, up to ``before`` ahead of kick-off."""
    if event.get("broadcast_status") not in STRICT_MATCH_STATUSES or event.get("origin") == "guide_listing" \
            or candidate.get("match_confidence") == "guide_listed":
        return False
    if event.get("start_precision") in UNCONFIRMED_START_PRECISIONS or \
            event.get("status_normalized") in ("postponed", "cancelled"):
        return False
    try:
        kickoff, programme = _dt(event["start_utc"]), _dt(candidate["programme_start_utc"])
    except (KeyError, TypeError, ValueError):
        return False
    return kickoff - before <= programme <= kickoff + CORROBORATION_AFTER


# ---- binding (feed contract §4.3, S2) -------------------------------------------
# A link "binds" when it may name the channel showing the event (Sports Today, "on now"). Legacy rule (0.3.24): guide
# corroborated OR identity confidence high. That let weak foreign listings bind: NBCUniverso.us for Bayern v Köln,
# hk.bein.* for a German third-tier match, nz.sky.sport.* for a European fixture, because "high" only says the guide
# channel was identified well, not that the channel carries the event for this household.
# Narrow rule: guide corroborated, OR (identity confidence high AND a curated registry channel AND the channel's market
# is the owner's market or one of the event's own home markets). Config ``binds_rule``: "narrow" (default) or "legacy".
BINDS_RULES = ("narrow", "legacy")
_COUNTRY_MARKET = {
    "england": "gb", "scotland": "gb", "wales": "gb", "northern ireland": "gb", "united kingdom": "gb", "uk": "gb",
    "great britain": "gb", "britain": "gb", "ireland": "ie", "republic of ireland": "ie", "eire": "ie",
    "france": "fr", "germany": "de", "spain": "es", "italy": "it", "portugal": "pt", "netherlands": "nl",
    "belgium": "be", "switzerland": "ch", "austria": "at", "sweden": "se", "norway": "no", "denmark": "dk",
    "finland": "fi", "turkey": "tr", "poland": "pl", "greece": "gr", "usa": "us", "united states": "us",
    "us": "us", "canada": "ca", "australia": "au", "new zealand": "nz", "hong kong": "hk", "malaysia": "my",
    "singapore": "sg", "india": "in", "south africa": "za", "georgia": "ge", "japan": "jp", "brazil": "br",
    "argentina": "ar", "mexico": "mx",
}
_TAG_MARKET = {"england": "gb", "england_women": "gb", "scotland": "gb", "wales": "gb", "northern_ireland": "gb",
               "great_britain": "gb", "ireland": "ie", "lions": "gb"}


def event_home_markets(event):
    """Markets whose channels may bind for ``event``: the owner's (``HOME_MARKETS``) plus the markets of the event's own
    country (competition country, national-team tags). "World" or an unknown country adds nothing."""
    markets = set(HOME_MARKETS)
    country = taxonomy.norm(event.get("competition_country") or event.get("country") or "")
    if country in _COUNTRY_MARKET:
        markets.add(_COUNTRY_MARKET[country])
    for tag in event.get("tags") or ():
        if isinstance(tag, str) and tag.startswith("team:"):
            slug = tag[5:]
            market = _TAG_MARKET.get(slug) or _COUNTRY_MARKET.get(slug.replace("_", " "))
            if market:
                markets.add(market)
    return markets


def is_curated_candidate(candidate):
    method = candidate.get("channel_identity_method")
    if method is not None:
        return method in CURATED_IDENTITY_METHODS
    return bool(_CURATED_ID.match(str(candidate.get("canonical_channel_id") or "")))


def home_market_link(event, candidate):
    """True when the candidate's channel market is the owner's or one of the event's home markets."""
    return channel_market(candidate.get("canonical_channel_id")) in event_home_markets(event)


def link_binds(event, candidate, corroborated, rule="narrow"):
    """May this link name the channel showing the event? ``rule`` is "narrow" (default) or "legacy" (kill switch)."""
    high = candidate.get("match_confidence") == "high"
    if corroborated:
        return True
    if rule == "legacy":
        return high
    return high and is_curated_candidate(candidate) and home_market_link(event, candidate)


# ---- confirmed in one country (feed contract §4.3, since 0.3.47) ----------------------------------------------------
# ``binds`` answers "may a UK household be told this channel shows it?", so a well-evidenced foreign channel does not
# bind. A viewer whose playlist has that channel needs the other question answered: does it show the match where it
# broadcasts? Measured on the published feeds of 7-22 Dec 2026: about 470 strong foreign links, 6 of them wrong, all six
# one channel given two overlapping matches. ``double_booked`` removes exactly that case.
CONFIRMED_BEFORE = timedelta(hours=2)          # broadcasters start the build-up up to 90 minutes early; as slot_hint
DOUBLE_BOOKED = timedelta(minutes=75)
SAME_FIXTURE = timedelta(minutes=30)
_WEAK_WORDS = frozenset("club united city town real sporting athletic atletico racing women womens ladies calcio "
                        "football cricket rugby team".split())


def _broadcast_country(canonical_id):
    """Two-letter country a channel id broadcasts to, "" when unsure. A dictionary id's feed can be another country's
    ("beINSports3.qa@Australia" is Australia's channel); a feed that is neither a country nor a picture quality is unsure."""
    if _COUNTRY_FEED.search(str(canonical_id or "")):
        return channel_market(canonical_id)          # "DAZN1.uk@Germany": a brand registered in the UK, a German channel
    base, _, feed_name = str(canonical_id or "").partition("@")
    market, feed_name = channel_market(base), taxonomy.norm(feed_name)
    if not feed_name or market == "gb" or feed_name in ("sd", "hd", "fhd", "uhd", "4k"):
        return market
    return _COUNTRY_MARKET.get(feed_name, "")


def _confirmable(event, candidate):
    return (candidate.get("match_confidence") == "high" and bool(_broadcast_country(candidate.get("canonical_channel_id")))
            and _listed_in_slot(event, candidate, CONFIRMED_BEFORE))


def _same_fixture(a, b):
    """Two records of one fixture that were never merged ("Inter" / "FC Internazionale Milano" v Torino)."""
    if a.get("sport") != b.get("sport") or abs(_dt(a["start_utc"]) - _dt(b["start_utc"])) > SAME_FIXTURE:
        return False
    words = [{w for w in taxonomy.norm(" ".join(map(str, e.get("participants") or [e.get("title") or ""]))).split()
              if len(w) > 3} - _WEAK_WORDS for e in (a, b)]
    return bool(words[0] & words[1])


def double_booked(events, other_feed=None):
    """{(event id, channel id)} of strong links that put one channel on two different overlapping events.

    ``other_feed(event, channel id)`` says that the event is on another country's service of that channel (Liverpool v
    Coventry on the Irish Premier Sports 1 while the UK one shows rugby): the two do not clash."""
    booked, out = {}, set()
    for event in events:
        for candidate in event.get("broadcast_candidates") or []:
            if _confirmable(event, candidate):
                booked.setdefault(str(candidate["canonical_channel_id"]), {})[event["id"]] = event
    for channel, rows in booked.items():
        rows = sorted(rows.values(), key=lambda e: _dt(e["start_utc"]))
        elsewhere = {e["id"]: bool(other_feed and other_feed(e, channel)) for e in rows}
        for i, first in enumerate(rows):
            for second in rows[i + 1:]:
                if _dt(second["start_utc"]) - _dt(first["start_utc"]) >= DOUBLE_BOOKED:
                    break
                if elsewhere[first["id"]] != elsewhere[second["id"]]:
                    continue
                if not _same_fixture(first, second):
                    out |= {(first["id"], channel), (second["id"], channel)}
    return out


def confirmed_in(event, candidate, clashes=frozenset()):
    """The country ("NZ") in which this channel is confidently showing the event, or None."""
    if not _confirmable(event, candidate) or (event.get("id"), str(candidate["canonical_channel_id"])) in clashes:
        return None
    return _broadcast_country(candidate["canonical_channel_id"]).upper()


# ---- guide-listed live sport ------------------------------------------------
# Free sports APIs cover a day or two ahead; the guides list a week of live sport
# with the channel. Live listings on recognised channels that no event matched
# become private events, so live action is allocated to a channel even when no
# event source has the fixture. Never published: programme text is not cleared.
_LIVE_TEXT = re.compile(r"^(?:live|en direct|direct|en vivo|in diretta|live ?:)\b")
_SPORT_WORDS = [
    # Before horse racing, whose word "racing" begins these clubs' names.
    ("football", r"\b(la ?liga|racing (?:santander|club de|genk|strasbourg|avellaneda))\b"),
    # Before football, whose words ("championship", "futbol") these titles also carry.
    ("ice_hockey", r"\b(iihf|world juniors?|world junior championship)\b"),
    ("american_football", r"\b(futbol americano|football americain|american football|high school football)\b"),
    ("other", r"\b(skiing|alpine|alpin|ski|biathlon|ski jumping|snowboard|powerlifting|weightlifting|triathlon|gaa|"
              r"hurling|camogie|gaelic|badminton|swimming|natation|diving|gymnastics|gymnastique|bowls|equestrian|"
              r"equitation|sailing|voile|rowing|petanque|escrime|judo|wintersport|skating|patinage)\b"),
    ("darts", r"\bdarts\b"), ("snooker", r"\bsnooker\b"), ("golf", r"\b(golf|pga|lpga|dp world tour|wtgl)\b"),
    ("tennis", r"\b(tennis|atp|wta|davis cup|coupe davis|billie jean king|roland garros)\b"),
    ("cricket", r"\b(cricket|big bash|wbbl|odi|t20|t10|test match)\b"),
    ("rugby_league", r"\brugby league\b|\bsuper league\b|\bnrl\b"),
    ("rugby_union", r"\b(rugby|nations championship|six nations|prem rugby|urc|champions cup|top 14|pro d2|"
                    r"tournoi des six nations)\b"),
    ("american_football", r"\b(nfl|redzone|college football|ncaa football|american football)\b"),
    ("basketball", r"\b(nba|basketball|basket|baloncesto|pallacanestro|euroleague|eurobasket|betclic elite)\b"),
    ("ice_hockey", r"\b(nhl|ice hockey|hockey sur glace|eishockey)\b"),
    ("baseball", r"\b(mlb|baseball)\b"), ("motorsport", r"\b(f1|formula 1|formula one|formule 1|formel 1|formula uno|motogp|moto gp|indycar|nascar|wec|"
                   r"grand prix|gran premio|rallye)\b"),
    ("boxing", r"\b(boxing(?! (?:day|week))|boxe|boxen|boxeo|pugilato)\b"), ("mma", r"\b(ufc|mma|pfl)\b"),
    ("wrestling", r"\b(wwe|wwf|wrestling|wrestlemania|royal rumble|survivor series|summerslam|money in the bank)\b"),
    ("horse_racing", r"\b(racing|raceday|race day|horse|hippisme|quinte|courses hippiques|turf|pferderennen)\b"),
    ("cycling", r"\b(cycling|cyclocross|cyclo cross|cyclisme|radsport|ciclismo|tour de|giro|vuelta)\b"),
    ("athletics", r"\b(athletics|athletisme|leichtathletik|atletismo|atletica|marathon|diamond league)\b"),
    ("aussie_rules", r"\b(afl|aflw|aussie rules)\b"),
    ("netball", r"\bnetball\b"), ("handball", r"\b(handball|balonmano|pallamano)\b"),
    ("volleyball", r"\b(volleyball|volley|voleibol|pallavolo)\b"),
    ("football", r"\b(football|soccer|fussball|futbol|calcio|ligue 1|ligue 2|ligue des champions|ligue europa|"
                 r"coupe de france|wsl|swpl|nwsl|mls|premier league|nations league|fa cup|efl|league one|"
                 r"league two|championship|a league|laliga|la liga|serie a|bundesliga|ligue 1|eredivisie|spfl|super ?cup|supercoppa|supercopa|"
                 r"champions league|europa league|conference league|world cup|euro 20\d\d|copa)\b"),
]
_SPORT_WORDS = [(sport, re.compile(pattern)) for sport, pattern in _SPORT_WORDS]
_CHANNEL_SPORT = [("golf", "golf"), ("cricket", "cricket"), ("tennis", "tennis"), ("motorsport", "f1"),
                  ("horse_racing", "racing"), ("darts", "darts"), ("football", "football")]
_GENERIC_CORE = {"live", "new", "sport", "sports", "football", "tennis", "golf", "cricket", "rugby", "racing", "darts",
                 "snooker", "boxing", "basketball", "baseball", "nfl", "nba", "nhl", "ufc", "wwe", "wwf", "wrestling", "the", "and", "of", "on",
                 "day", "session", "game", "match", "coverage", "beo"}
_FIXTURE_SPLIT = re.compile(r"\s+(?:v|vs|versus)\.?\s+|\s+@\s+", re.I)
# North American listings write "Away at Home"; only trusted for those sports.
_US_SPLIT = re.compile(r"\s+(?:v|vs|versus)\.?\s+|\s+@\s+|\s+at\s+", re.I)
_US_SPORTS = {"american_football", "ice_hockey", "basketball", "baseball"}
_DATE_ONLY = re.compile(r"^\s*\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\s*$")
_LEADING_TAG = re.compile(r"^\s*\[[^\]]{1,20}\]\s*")


# Shows about a sport that guides mark live but that show no match (seen in the guides, 28 Dec 2026).
_STUDIO = re.compile(r"\b(?:nba today|nfl live|nhl tonight|nba tonight|mlb tonight|nfl total access|nfl game ?day|nfl fantasy live|"
                     r"inside the nba|insiders?|scoreboard|awards|just football|street cricket|cricket daily|tea break|big break|"
                     r"b4 the bash|avant match|apres match|blitz|premier league wrap|pl wrap|bonus coverage|good morning football|"
                     r"fantasy football|nfl fantasy|playoff studio|on tnt face off|studion|forstudio|efterstudio)\b")


def _guide_sport(text, channel_name):
    for sport, pattern in _SPORT_WORDS:
        if pattern.search(text):
            return sport
    name = taxonomy.norm(channel_name)
    for sport, word in _CHANNEL_SPORT:
        if _has_phrase(name, word):
            return sport
    return None


# "Eagles v 49ers, Week 17 (Sunday Night Football)", "Mariners v City (Kick-off 8.00am)": not part of a side's name.
_LISTING_NOTE = re.compile(r"\s*(?:,\s*week \d{1,2}\b.*|\(\s*(?:kick[- ]?off|k\.?o\.?)\b[^()]*\)\s*)$", re.I)


def _strip_live(value):
    value = _LISTING_NOTE.sub("", _clean_listing(value))
    value = re.sub(r"^\s*\[?\s*(?:live|en direct|direct)\s*\]?\s*:?\s*", "", value, flags=re.I).strip(" :|-")
    value = _LEADING_TAG.sub("", value)
    value = re.sub(r"\s+", " ", value).strip(" :|-")
    return "" if _DATE_ONLY.match(value) else value


_CRICKET_DAY = re.compile(r"\s+(?:(?:\d(?:st|nd|rd|th)|only)\s+(?:test|t20i?|odi)|game \d|day \d)\b.*$", re.I)
_CRICKET_CODES = {"RSA": "South Africa", "ENG": "England", "AUS": "Australia", "NZL": "New Zealand", "IND": "India",
                  "PAK": "Pakistan", "BAN": "Bangladesh", "AFG": "Afghanistan", "IRE": "Ireland", "ZIM": "Zimbabwe",
                  "SCO": "Scotland", "SL": "Sri Lanka", "WI": "West Indies"}


# "Night 2 USA v KAZ" (New Zealand's guides, team tennis): read only when both sides are codes written in capitals.
_NATION_CODES = {"ARG": "Argentina", "AUS": "Australia", "BEL": "Belgium", "CAN": "Canada", "CRO": "Croatia", "CZE": "Czechia",
                 "DEN": "Denmark", "ESP": "Spain", "FRA": "France", "GBR": "Great Britain", "GER": "Germany", "GRC": "Greece",
                 "GRE": "Greece", "HUN": "Hungary", "ITA": "Italy", "KAZ": "Kazakhstan", "NED": "Netherlands", "NOR": "Norway",
                 "POL": "Poland", "SRB": "Serbia", "SUI": "Switzerland", "USA": "United States"}
_DAY_PREFIX = re.compile(r"^\s*(?:day|night)\s+\d{1,2}\s+(?=[A-Z]{3}$)", re.I)


# "D2 Night Session Italy v Denmark 2027": the day, the session and the year are not part of a side's name.
_SESSION_PREFIX = re.compile(r"^\s*(?:d(?:ay\s*)?\d{1,2}\s+)?(?:day|night|morning|afternoon|evening)\s+session\s*[:-]?\s+(?=\S)", re.I)
_YEAR_SUFFIX = re.compile(r"(?<=\w)\s+20[2-9]\d\s*$")
# A round or a session in the place of a side ("Viertelfinale - Session 1") means the listing names no teams.
_NOT_A_SIDE = re.compile(r"^(?:(?:achtel|viertel|halb)?finals?e?|(?:quarter|semi)[ -]?finals?|(?:day|night|morning|afternoon|evening)? ?session|"
                         r"round|runde|tag|day|last \d+)(?: ?\d+)?$", re.I)


# A listing without sides: "United Cup Tennis \u00b7 D6 Day Session Quarter Finals 2027 - 2", and a guide's own genre list
# ("Tennis,Sports") in the place of a subtitle.
_SESSION_IN_TITLE = re.compile(r"\s*\u00b7\s*d(?:ay\s*)?\d{1,2}\s+(?:day|night|morning|afternoon|evening)\s+session\b\s*(.*?)"
                               r"\s*(?:\b20[2-9]\d)?(?:\s+-\s+\d+)?\s*$", re.I)


def _is_genre_list(text):
    parts = [taxonomy.norm(part) for part in str(text).split(",")]
    return len(parts) > 1 and all(part and set(part.split()) <= _GENERIC_CORE for part in parts)


_SPORT_LABEL = re.compile(r"\s*:\s*(?:fu(?:ss|\u00df)ball|eishockey|handball|basketball|volleyball)\s*$", re.I)
_SEASON_PREFIX = re.compile(r"^[^:]*\b\d\d/\d\d\s*:\s")


def _dash_fixture(field):
    """"NBA - Bucks v 76ers" -> "NBA: Bucks v 76ers"; "EFL: Millwall - Wolves, 25. Spieltag" -> "EFL: Millwall v Wolves"."""
    plain = _SPORT_LABEL.sub("", field)
    if (plain != field or _SEASON_PREFIX.match(field)) and not _FIXTURE_SPLIT.search(plain):
        head, colon, tail = plain.rpartition(": ")
        sides = _DASH.split(tail)                    # "Serie A 26/27: FC Venedig - AS Rom", "FC Porto - Benfica: Fussball"
        if len(sides) == 2:
            return "%s%s%s v %s" % (head, colon, sides[0], _MATCH_DAY.sub("", sides[1]))
    pieces = _DASH.split(field)
    if len(pieces) >= 2 and _FIXTURE_SPLIT.search(pieces[-1]) and not any(_FIXTURE_SPLIT.search(p) for p in pieces[:-1]):
        return "%s: %s" % (", ".join(pieces[:-1]), pieces[-1])      # also "S27 - Lake League - Hilton v Lakeham"
    if len(pieces) == 2 and _MATCH_DAY.search(pieces[1]):
        return "%s v %s" % (pieces[0], _MATCH_DAY.sub("", pieces[1]))
    return field


def _guide_listing(raw_title, raw_subtitle, sport=None):
    """(title, competition, participants) for display, from a live listing."""
    title, subtitle = _strip_live(raw_title), _strip_live(raw_subtitle)
    if title and subtitle and taxonomy.norm(subtitle).startswith(taxonomy.norm(title)):
        title, subtitle = subtitle, ""               # "Darts" + "Darts D1 S1" -> one title
    sides = _DASH.split(title)
    if _SPORT_LABEL.fullmatch(":" + subtitle) and len(sides) == 2 and not _FIXTURE_SPLIT.search(title):
        title = "%s v %s" % tuple(sides)             # "FC Porto - Benfica Lissabon" + "Fussball" (German guides)
    splitter = _US_SPLIT if sport in _US_SPORTS else _FIXTURE_SPLIT
    for field, other in ((subtitle, title), (title, subtitle)):
        pieces = [piece.strip() for piece in re.split(r":|\s\u00b7\s", _dash_fixture(field))]
        for index, piece in enumerate(pieces):
            sides = splitter.split(piece)
            if len(sides) == 2 and all(side.strip() for side in sides):
                prefix = ": ".join(pieces[:index]).strip(" ,")
                parts = [x for x in (other if field is subtitle else "", prefix) if x]
                competition = ", ".join(dict.fromkeys(parts))
                home, away = (side.strip(" -,") for side in sides)
                away = re.split(r"\s+-\s*|-(?=\d)", away)[0].strip()      # "England-2nd ODI"
                if _NOT_A_SIDE.match(home) or _NOT_A_SIDE.match(away):
                    continue
                home, away = _SESSION_PREFIX.sub("", home), _YEAR_SUFFIX.sub("", away)
                home, away = (re.sub(r"^#\d{1,2}\s+(?=\S)", "", side) for side in (home, away))     # a college ranking
                if sport == "tennis" and _DAY_PREFIX.sub("", home) in _NATION_CODES and away in _NATION_CODES:
                    home, away = _NATION_CODES[_DAY_PREFIX.sub("", home)], _NATION_CODES[away]
                if sport == "cricket":                     # "England 2nd Test Day 4": the match day is not part of the name
                    away = _CRICKET_DAY.sub("", away).strip() or away
                    home, away = _CRICKET_CODES.get(home, home), _CRICKET_CODES.get(away, away)
                return "%s v %s" % (home, away), competition[:120], [home[:80], away[:80]]
    title = _SESSION_IN_TITLE.sub(lambda m: " \u00b7 " + m[1] if m[1] else "", title)
    subtitle = "" if title and _is_genre_list(subtitle) else subtitle
    core = set(taxonomy.norm(title).split()) - _GENERIC_CORE
    if subtitle and not core:                         # "Live Tennis" + "ATP Finals Day 1"
        return subtitle[:120], title[:120], []
    return (title + (": " + subtitle if subtitle else ""))[:120], title[:120], []


def _listing_key(sport, participants, title, variants=frozenset()):
    """Sport (plus women's/age-group variant) and the fixture sides or title words."""
    sport_key = sport + ("|" + "|".join(sorted(variants)) if variants else "")
    if participants:
        return (sport_key, frozenset(frozenset(team_key(name) - _VARIANT) for name in participants))
    return (sport_key, frozenset(set(taxonomy.norm(title).split()) - _GENERIC_CORE))


def _is_fixture_key(key):
    return isinstance(next(iter(key[1]), None), frozenset)


def _token_in(token, tokens_):
    # A guide may truncate the last word ("London City Lionesse").
    return token in tokens_ or (len(token) >= 5 and any(len(t) >= 5 and (t.startswith(token) or token.startswith(t))
                                                         for t in tokens_))


def _same_side(a, b):
    if not a - _GENERIC and not b - _GENERIC:
        return bool(a) and a == b                    # "Athletic Club": nothing but everyday words, so they must all agree
    a, b = a - _GENERIC, b - _GENERIC
    return bool(a) and bool(b) and (all(_token_in(t, b) for t in a) or all(_token_in(t, a) for t in b))


@lru_cache(maxsize=4096)
def _club_spellings(name):
    from . import teams                                  # teams imports this module
    return frozenset(frozenset(team_key(spelling) - _VARIANT) for spelling in teams.side_names(name, None, "football"))


def _listed_side(listed, name, football):
    """A listing's side is this participant: the names agree or, in football, it is exactly one of the club's other names
    ("Athletic Club" for Athletic Bilbao)."""
    return _same_side(listed, frozenset(team_key(name) - _VARIANT)) or (football and bool(listed) and listed in _club_spellings(name))


def _feed_event_for(cluster_key, start, timed):
    """The one feed event with the same sport and fixture (names contained) within 3 hours, if any."""
    if not _is_fixture_key(cluster_key):
        return None
    sides = (tuple(cluster_key[1]) * 2)[:2]
    found = []
    for event, event_start in timed:
        if (abs(event_start - start) > timedelta(hours=3)
                or _sport_family(event.get("sport")) != _sport_family(cluster_key[0].split("|")[0])
                or set(_event_identity_variants(event)) != set(cluster_key[0].split("|")[1:])):
            continue
        names, football = (event.get("participants") or [])[:2], event.get("sport") == "football"
        if len(names) == 2 and ((_listed_side(sides[0], names[0], football) and _listed_side(sides[1], names[1], football))
                                or (_listed_side(sides[0], names[1], football) and _listed_side(sides[1], names[0], football))):
            found.append(event)
    return found[0] if len(found) == 1 else None


def _same_listing(a, b):
    """Same sport and the same fixture (sides equal or one name contained in the other) or similar title."""
    if a[0] != b[0]:
        return False
    if _is_fixture_key(a) and _is_fixture_key(b):
        (a1, a2), (b1, b2) = (tuple(a[1]) * 2)[:2], (tuple(b[1]) * 2)[:2]
        return (_same_side(a1, b1) and _same_side(a2, b2)) or (_same_side(a1, b2) and _same_side(a2, b1))
    if _is_fixture_key(a) or _is_fixture_key(b):
        return False
    union = a[1] | b[1]
    return bool(union) and len(a[1] & b[1]) / len(union) >= 0.5


_LONG_MATCHES = frozenset({"american_football", "baseball", "cricket", "golf", "tennis", "ice_hockey", "basketball"})


def _joined(clusters):
    """``clusters`` with each fixture once. A general title ("United Cup Tennis") can open a group that fixtures then join by
    channel, beside the group that began with the fixture's own name. Each such fixture takes its own channels only: a channel
    that gives nothing but the general title stays in the general group, because it may be showing another match."""
    out, fixtures = [], {}

    def add(key, start, members):
        same = next((c for c in fixtures.get(key[0], ()) if abs(start - c[1]) <= timedelta(hours=3) and _same_listing(c[0], key)), None)
        if same:
            same[2].extend(members)
            return
        out.append([key, start, members])
        fixtures.setdefault(key[0], []).append(out[-1])
    for key, start, members in clusters:
        if _is_fixture_key(key):
            add(key, start, members)
            continue
        named, general = [m for m in members if m[4]], []
        groups = []
        for member in named:
            own = _listing_key(key[0].split("|")[0], member[4], member[2], key[0].split("|")[1:])
            group = next((g for g in groups if _same_listing(g[0], own)), None)
            if group:
                group[1].append(member)
            else:
                groups.append((own, [member]))
        for member in members:
            if member[4]:
                continue
            owners = [g for g in groups if any(m[1][5] == member[1][5] and abs(m[1][0] - member[1][0]) <= timedelta(minutes=20) for m in g[1])]
            if len(owners) == 1:
                owners[0][1].append(member)
            elif not owners:
                general.append(member)
        for own, rows in groups:
            add(own, min(m[1][0] for m in rows), rows)
        if general:
            out.append([key, general[0][1][0] if named else start, general])
    # The channel's own fixture may also be in a group that began with another channel.
    for cluster in out:
        if not _is_fixture_key(cluster[0]):
            cluster[2] = [m for m in cluster[2] if not any(m[1][5] == other[1][5] and abs(m[1][0] - other[1][0]) <= timedelta(minutes=20)
                                                           for fixture in fixtures.get(cluster[0][0], ()) for other in fixture[2])]
    return [cluster for cluster in out if cluster[2]]


def _guide_live_events(by_start, programme_starts, matched_rows, now, timed=()):
    clusters = []        # [key, start, [(row_index, row, title, competition, participants)]]
    for row_index, row in by_start:
        canonical, text = row[5], row[3]
        if (not canonical or row[1] <= now or _NEGATIVE.search(text) or _STUDIO.search(text)
                or not (row[4] or _LIVE_TEXT.match(text))):
            continue
        raw_title, raw_subtitle = row[11]
        sport = _guide_sport(text, row[6])
        if not sport or not _channel_sport_eligible(sport, _eligibility_name(row), row[10]):
            continue
        title, competition, participants = _guide_listing(raw_title, raw_subtitle, sport)
        if not title.strip() or participants and all(taxonomy.norm(side) in ("tbc", "tba", "tbd") for side in participants):
            continue
        key = _listing_key(sport, participants, title, frozenset(_programme_identity_variants(text)))
        member = (row_index, row, title, competition, participants)
        home = None
        horizon = timedelta(hours=6) if participants else timedelta(minutes=45)
        for cluster in reversed(clusters):
            if row[0] - cluster[1] > timedelta(hours=6):
                break
            same_slot = any(other[1][5] == row[5] and abs(other[1][0] - row[0]) <= timedelta(minutes=20)
                            for other in cluster[2])
            if (cluster[0][0] == key[0] and same_slot) or (
                    row[0] - cluster[1] <= horizon and _same_listing(cluster[0], key)):
                home = cluster
                break
        if home:
            home[2].append(member)
        else:
            clusters.append([key, row[0], [member]])
    clusters = _joined(clusters)
    events = []
    for key, start, members in clusters:
        owners = {matched_rows[index] for index, *_ in members if index in matched_rows}
        if not owners and all(row[8] == "guide_id" for _, row, *_ in members):
            continue                                      # only on another country's channels: they add to a known match, never a new event
        if owners:
            # The same broadcast already belongs to a fixture. Channels that list it in other words or join it late are kept
            # for that fixture when it is certain which one it is.
            members = [m for m in members if m[0] not in matched_rows]
            if len(owners) > 1 or not members or not _is_fixture_key(key):
                continue
        found, matched, observed = {}, defaultdict(list), defaultdict(list)
        for _, row, *_ in members:
            entry = found.setdefault(row[5], {"canonical_channel_id": row[5], "channel_name": row[6][:120],
                                              "programme_start_utc": row[0].isoformat(timespec="seconds"),
                                              "programme_end_utc": row[1].isoformat(timespec="seconds"),
                                              "epg_live_flag": False, "epg_sources": [], "match_basis": "epg_live_listing",
                                              "channel_identity_method": row[8], "channel_identity_confidence": row[9],
                                              "match_confidence": "guide_listed"})
            entry["channel_name"] = _display_name_for(row[5], entry["channel_name"], row[6])
            entry["epg_live_flag"] = entry["epg_live_flag"] or row[4]
            if row[7] not in entry["epg_sources"]:
                entry["epg_sources"].append(row[7])
            matched[row[5]].append((row[0], row[3], row[6]))
        first = bisect_left(programme_starts, start + timedelta(minutes=30) - _MAX_PROGRAMME)
        last = bisect_right(programme_starts, start + timedelta(minutes=20))
        for _, row in by_start[first:last]:
            if row[1] >= start + timedelta(minutes=30) and row[5] and _regional_family(row[5]):
                observed[row[5]].append((row[0], row[3], row[6]))
        _allocate_regions(found, matched, observed)
        candidates = rank_candidates(found.values())
        # Fixtures: the fullest team names; sessions: the plainest title.
        pick = max if key and _is_fixture_key(key) else min
        _, row, title, competition, participants = pick(members, key=lambda m: (len(m[2]), -m[1][0].timestamp()))
        end = max(member[1][1] for member in members)
        # A teamless listing in Greek, Cyrillic, Arabic and so on is a studio or preview show the word list cannot read,
        # and its title would be shown as it is on an English screen.
        if not participants and any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in title):
            continue
        guides = sorted({source for c in candidates for source in c["epg_sources"]})
        feed_event = _feed_event_for(key, start, timed)
        if participants and not feed_event:
            # One match, two countries' guides: the owner's channels say when it begins here ("Day 3 GER v SUI" from 01:50
            # in New Zealand, from 05:00 on Sky Sports).
            start = min((m[1][0] for m in members if channel_market(m[1][5]) in HOME_MARKETS), default=start)
        digest = hashlib.sha1(("%s|%s|%s" % (key[0], taxonomy.norm(title), start.isoformat())).encode()).hexdigest()[:16]
        if owners:
            if not feed_event or feed_event["id"] not in owners:
                continue
            # Joining late is plausible only in a long match; a football "Live" listing 75 minutes after kick-off is a re-run.
            late = timedelta(minutes=75) if feed_event.get("sport") in _LONG_MATCHES else timedelta(minutes=20)
            kickoff = _dt(feed_event["start_utc"])
            in_time = {m[1][5] for m in members if kickoff - timedelta(minutes=60) <= m[1][0] <= kickoff + late}
            candidates = [c for c in candidates if c["canonical_channel_id"] in in_time]
            if not candidates:
                continue
        if rolling_racing({"origin": "guide_listing", "sport": key[0].split("|")[0], "participants": participants, "title": title,
                           "broadcast_candidates": candidates}):
            continue
        events.append({
            "_feed_event_id": feed_event["id"] if feed_event else None,
            "id": "guide:" + digest, "title": title, "sport": key[0].split("|")[0], "competition": competition or title,
            "participants": participants, "start_utc": start.isoformat(timespec="seconds"),
            "end_utc": end.isoformat(timespec="seconds"), "start_precision": "scheduled",
            "start_basis": "broadcast_start", "event_type": "match" if participants else "session",
            "origin": "guide_listing", "source_id": "guide_listing", "sources": ["guide_listing"],
            "epg_sources": guides, "fixture_confidence": "guide_listed", "corroboration": len(guides),
            "broadcast_verified": False, "broadcast_status": "guide_listed", "broadcast_candidates": candidates,
        })
    return _one_per_id(events)


def _one_per_id(events):
    """One entry per id. The id is the sport, the title and the start, so two groups with one id are the same entry, which
    guides described in different words. Its channels are put together. Feed fixtures are joined by their own id elsewhere."""
    out, held = [], {}
    for event in events:
        first = None if event["_feed_event_id"] else held.get(event["id"])
        if first is None:
            out.append(event)
            if not event["_feed_event_id"]:
                held[event["id"]] = event
            continue
        channels = {c["canonical_channel_id"]: c for c in first["broadcast_candidates"]}
        for candidate in event["broadcast_candidates"]:
            same = channels.get(candidate["canonical_channel_id"])
            if same is None:
                first["broadcast_candidates"].append(candidate)
                continue
            same["epg_sources"] = [*same["epg_sources"], *(s for s in candidate["epg_sources"] if s not in same["epg_sources"])]
            same["epg_live_flag"] = same["epg_live_flag"] or candidate["epg_live_flag"]
            same["programme_start_utc"] = min(same["programme_start_utc"], candidate["programme_start_utc"])
            same["programme_end_utc"] = max(same["programme_end_utc"], candidate["programme_end_utc"])
        first["broadcast_candidates"] = rank_candidates(first["broadcast_candidates"])
        first["epg_sources"] = sorted({*first["epg_sources"], *event["epg_sources"]})
        first["corroboration"] = len(first["epg_sources"])
        first["end_utc"] = max(first["end_utc"], event["end_utc"])
    return out


# Team sports: a listing that names its league but no teams ("NBA Basketball", "NHL Hockey") adds nothing beside that league's
# own matches. (sport, words in the title, the league's competition id; None: a league nothing here has fixtures for)
_LEAGUE_TITLES = tuple((sport, re.compile(r"\b(?:%s)\b" % words), competition) for sport, words, competition in (
    ("basketball", "g league|college basketball|ncaa|baloncesto universitario", None), ("football", "masl|fantasy", None),
    ("basketball", "nba", "basketball.nba"), ("ice_hockey", "nhl", "ice_hockey.nhl"),
    ("american_football", "college football|futbol americano universitario|ncaa", "american_football.ncaa"),
    ("american_football", "nfl", "american_football.nfl"),
    ("football", "saudi", "football.saudi_pro_league"), ("football", "la ?liga|primera division", "football.la_liga"),
    ("football", "serie a", "football.serie_a"), ("football", "ligue 1", "football.ligue_1"),
    ("football", "efl championship|engelska championship", "football.championship"),
    ("football", "scottish prem\\w*", "football.scottish_premiership"),
    ("football", "premier league", "football.premier_league"), ("football", "bundesliga", "football.bundesliga"),
    ("rugby_union", "premiership rugby", "rugby_union.premiership"), ("cricket", "big bash", "cricket.big_bash")))
_OWN_SHOW = re.compile(r"\b(?:red ?zone|konferenz|multiplex|goal ?rush|simulcast|all star|draft|women s|womens|2 bundesliga)\b")


_ROLLING_WORDS = frozenset(("race races racing raceday horse horses turf live day night morning early late afternoon evening weekend today international hq "
                            "coast east west to cap central thoroughbred show tv hd sports channel the of and at on "
                            "monday tuesday wednesday thursday friday saturday sunday").split())


def rolling_racing(event):
    """True for an overseas channel's block of racing that names no meeting ("Lake Racing 1 Early Morning", "Race Day Sunday"):
    it says what the channel is, not what is on. British and Irish racing channels keep theirs."""
    if event.get("origin") != "guide_listing" or event.get("sport") != "horse_racing" or event.get("participants"):
        return False
    shown = [c for c in event.get("broadcast_candidates") or [] if isinstance(c, dict)]
    if any(channel_market(c.get("canonical_channel_id")) in ("gb", "ie") for c in shown):
        return False
    known = _ROLLING_WORDS.union(*(taxonomy.norm(c.get("channel_name")).split() for c in shown))
    return all(word in known or word.isdigit() for word in taxonomy.norm(event.get("title")).split())


def general_listing(event, competitions):
    """True for a guide listing that belongs in the secondary list: it names a league whose own matches are in
    ``competitions`` (ids) but no teams, or it is an overseas channel's rolling racing programme."""
    if event.get("origin") != "guide_listing" or len(event.get("participants") or []) > 1:
        return False
    if event.get("sport") == "horse_racing":
        return not any(channel_market(c.get("canonical_channel_id")) in ("gb", "ie")
                       for c in event.get("broadcast_candidates") or [])
    title = taxonomy.norm(event.get("title"))
    if _OWN_SHOW.search(title) and not re.search(r"\b(?:g league|college|ncaa)\b", title):
        return False
    for sport, words, competition in _LEAGUE_TITLES:
        if sport == event.get("sport") and words.search(title):
            return competition is None or competition in competitions
    return False


_SESSION_SPORTS = {"darts", "snooker", "golf", "horse_racing", "cycling", "tennis", "athletics"}
_SESSION_NOISE = _GENERIC_CORE | {"round", "paddy", "power", "tour", "world", "championship", "championships", "open", "meeting"}


def replaced_by_sessions(event, listed):
    """A tournament day known only by its date ("World Darts Championship Round 2 Day 3", no time, no channel) when the
    guides list that day's live sessions of the same tournament. Private lists show the sessions instead of both."""
    if event.get("start_precision") != "date_only" or event.get("sport") not in _SESSION_SPORTS or len(event.get("participants") or []) > 1:
        return False
    day, words = str(event.get("start_utc") or "")[:10], set(taxonomy.norm(event.get("title")).split())
    for other in listed:
        if other["sport"] != event["sport"] or _dt(other["start_utc"]).astimezone(LONDON).date().isoformat() != day:
            continue
        shared = words & set(taxonomy.norm(other["title"]).split())
        # The tournament is the same when every telling word of the listing is in the event's name.
        telling = {w for w in taxonomy.norm(other["title"]).split() if w not in _SESSION_NOISE and not w.isdigit()}
        if len(shared) >= 2 and telling <= words and (telling or {"world", "championship"} <= shared):
            return True
    return False


def build_today(events, now, epg_guides=None, *, use_saved_candidates=False):
    today = now.astimezone(LONDON).date()
    todays = []
    for event in events:
        try:
            if _dt(event["start_utc"]).astimezone(LONDON).date() == today:
                todays.append(dict(event, live_state=live_state(event, now)))
        except (KeyError, ValueError, TypeError):
            continue
    if not use_saved_candidates:
        links = broadcast_candidates(todays, epg_guides or {}, now)
        for event in todays:
            status, candidates = links.get(event["id"], ("none", []))
            event["broadcast_status"] = status
            event["broadcast_candidates"] = candidates
    sports = defaultdict(lambda: defaultdict(list))
    labels = {}
    for event in todays:
        sports[event["sport"]][event["category_id"]].append(event)
        labels[event["category_id"]] = (event["category_label"], event["category_priority"])
    grouped = []
    for sport in sorted(sports, key=taxonomy.sport_order):
        categories = []
        for cid in sorted(sports[sport], key=lambda c: (labels[c][1], labels[c][0])):
            rows = sorted(sports[sport][cid], key=lambda e: e["start_utc"])
            categories.append({"id": cid, "label": labels[cid][0], "count": len(rows), "events": rows})
        grouped.append({"sport": sport, "label": taxonomy.SPORTS[sport][0],
                        "count": sum(c["count"] for c in categories), "categories": categories})
    featured = [e for e in sorted(todays, key=lambda e: e["start_utc"]) if FEATURED_TAGS & set(e.get("tags", []))]
    return {"date": today.isoformat(), "generated_at": now.isoformat(timespec="seconds"),
            "count": len(todays), "live_now": sum(e["live_state"] in ("live", "live_probable") for e in todays),
            "featured": featured, "sports": grouped,
            "note": "Fixtures are provider-reported; EPG channel matches are unverified candidates."}
