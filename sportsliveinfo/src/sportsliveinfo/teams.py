"""Team names as TV guides write them, and remembered crest references.

``match_names`` lets a thin reader decide whether a guide programme is a given fixture. SportsLiveInfo publishes, per
event and side, the short list of spellings to look for, already checked for ambiguity against the other events of the
same slot; the reader only looks for whole words. "Sheff Utd", "Spurs" or "Villa" are decided here, never on the TV.

The nickname table is curated: these are common names of clubs, not taken from any guide. Rules add only mechanical
variants (affixes dropped, "United" -> "Utd"). Nothing is learned automatically: one wrongly learned name would create
confident false matches everywhere.
"""
import json
import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from . import linking, metadata, taxonomy

AFFIXES = frozenset({"fc", "afc", "cf", "sc", "ac", "ssc", "as", "fk", "bk", "sv", "vfb", "vfl", "tsg", "rcd", "rc",
                     "ud", "cd", "ca", "sd", "ogc", "losc", "rfc", "rufc", "rlfc", "cfc", "club", "the", "de", "wfc", "lfc",
                     "women", "womens", "ladies"})
# Words that never identify a side by themselves.
GENERIC = frozenset({"united", "utd", "city", "town", "rovers", "wanderers", "athletic", "county", "albion", "rangers",
                     "real", "sporting", "racing", "olympique", "borussia", "hotspur", "palace", "forest", "villa",
                     "women", "ladies", "u21", "u23", "saint", "st", "north", "south", "west", "east", "new", "san",
                     "los", "las", "bay", "red", "blue", "royal", "union", "dynamo", "inter", "stade"})

# Normalised full name (affixes dropped) -> other spellings guides use. Single generic words are listed only where the
# word is that club's everyday name ("Villa", "Palace", "Forest", "Rangers"); the slot check removes them when two
# events could claim them.
NICKNAMES = {
    "boston celtics": ["boston celtic"],
    # Premier League and recent members
    "arsenal": [], "aston villa": ["villa"], "bournemouth": [], "brentford": [],
    "brighton and hove albion": ["brighton", "brighton and hove", "brighton hove albion"], "burnley": [], "chelsea": [],
    "crystal palace": ["palace", "c palace"], "everton": [], "fulham": [], "leeds united": ["leeds"],
    "leicester city": ["leicester"], "liverpool": [], "luton town": ["luton"],
    "manchester city": ["man city", "man c"], "manchester united": ["man utd", "man united", "man u"],
    "newcastle united": ["newcastle"], "nottingham forest": ["nottm forest", "nott m forest", "notts forest", "forest", "n forest"],
    "sheffield united": ["sheff utd", "sheff united", "sheffield utd"], "southampton": ["saints"], "sunderland": [],
    "tottenham hotspur": ["tottenham", "spurs"], "west ham united": ["west ham"],
    "wolverhampton wanderers": ["wolves", "wolverhampton"], "ipswich town": ["ipswich"], "hull city": ["hull"],
    "coventry city": ["coventry"],
    # EFL
    "birmingham city": ["birmingham"], "blackburn rovers": ["blackburn"], "bristol city": [], "cardiff city": ["cardiff"],
    "charlton athletic": ["charlton"], "derby county": ["derby"], "middlesbrough": ["boro", "middlesboro"], "millwall": [],
    "norwich city": ["norwich"], "oxford united": ["oxford", "oxford utd"], "portsmouth": ["pompey"],
    "preston north end": ["preston", "pne"], "queens park rangers": ["qpr"],
    "sheffield wednesday": ["sheff wed", "sheff wednesday", "sheffield wed"], "stoke city": ["stoke"], "swansea city": ["swansea"],
    "watford": [], "west bromwich albion": ["west brom", "wba", "west brom albion"], "wrexham": [], "bolton wanderers": ["bolton"],
    "barnsley": [], "blackpool": [], "bradford city": ["bradford"], "burton albion": ["burton"], "cambridge united": ["cambridge", "cambridge utd"],
    "exeter city": ["exeter"], "huddersfield town": ["huddersfield"], "leyton orient": ["orient"], "lincoln city": ["lincoln"],
    "mansfield town": ["mansfield"], "northampton town": ["northampton"], "peterborough united": ["peterborough", "peterboro"],
    "plymouth argyle": ["plymouth"], "port vale": [], "reading": [], "rotherham united": ["rotherham"],
    "stockport county": ["stockport"], "wigan athletic": ["wigan"], "wycombe wanderers": ["wycombe"],
    "wimbledon": ["afc wimbledon"], "accrington stanley": ["accrington"], "barnet": [], "barrow": [],
    "bristol rovers": [], "bromley": [], "cheltenham town": ["cheltenham"], "chesterfield": [], "colchester united": ["colchester"],
    "crawley town": ["crawley"], "crewe alexandra": ["crewe"], "doncaster rovers": ["doncaster"], "fleetwood town": ["fleetwood"],
    "gillingham": [], "grimsby town": ["grimsby"], "harrogate town": ["harrogate"], "milton keynes dons": ["mk dons"],
    "mk dons": ["milton keynes dons"], "morecambe": [], "newport county": ["newport"], "notts county": ["notts co"], "oldham athletic": ["oldham"],
    "salford city": ["salford"], "shrewsbury town": ["shrewsbury"], "swindon town": ["swindon"], "tranmere rovers": ["tranmere"],
    "walsall": [], "carlisle united": ["carlisle"], "york city": ["york"], "rochdale": [], "southend united": ["southend"],
    # Scotland
    "aberdeen": [], "celtic": [], "dundee": [], "dundee united": ["dundee utd"], "falkirk": [],
    "heart of midlothian": ["hearts"], "hibernian": ["hibs"], "kilmarnock": ["killie"], "livingston": [], "motherwell": [],
    "rangers": ["glasgow rangers"], "st johnstone": ["saint johnstone"], "st mirren": ["saint mirren"], "ross county": [],
    "partick thistle": ["partick"], "inverness caledonian thistle": ["inverness", "inverness ct", "caley thistle"],
    # Europe
    "real madrid": ["r madrid"], "barcelona": ["barca"], "atletico madrid": ["atletico", "atl madrid", "atletico de madrid"],
    "club atletico de madrid": ["atletico madrid", "atletico", "atl madrid"], "atletico de madrid": ["atletico madrid", "atletico"],
    "athletic bilbao": ["athletic club", "bilbao"], "athletic": ["athletic bilbao", "athletic club"], "real sociedad": ["sociedad"],
    "real sociedad futbol": ["real sociedad", "sociedad"], "espanyol barcelona": ["espanyol", "rcd espanyol"],
    "real racing santander": ["racing santander", "racing de santander"], "celta vigo": ["celta", "rc celta"],
    "deportivo la coruna": ["rc deportivo", "deportivo coruna"], "deportivo alaves": ["alaves"],
    "rayo vallecano madrid": ["rayo vallecano", "rayo"],
    "real betis": ["betis"], "real betis balompie": ["real betis", "betis"], "sevilla": ["seville"], "villarreal": [], "valencia": [],
    "bayern munchen": ["bayern munich", "bayern"], "bayern munich": ["bayern", "bayern munchen"],
    "borussia dortmund": ["dortmund", "bvb"], "bayer 04 leverkusen": ["bayer leverkusen", "leverkusen"], "bayer leverkusen": ["leverkusen"],
    "rb leipzig": ["leipzig"], "eintracht frankfurt": ["frankfurt"], "borussia monchengladbach": ["monchengladbach", "gladbach"],
    "stuttgart": ["vfb stuttgart"], "inter": ["inter milan", "internazionale"], "internazionale milano": ["inter milan", "inter", "internazionale"],
    "inter milan": ["inter", "internazionale"], "milan": ["ac milan"], "ac milan": ["milan"], "juventus": ["juve"], "napoli": [], "roma": ["as roma"],
    "lazio": [], "atalanta": [], "paris saint germain": ["psg", "paris sg", "paris st germain"], "olympique de marseille": ["marseille"],
    "olympique marseille": ["marseille"], "marseille": [], "olympique lyonnais": ["lyon"], "lyon": [], "monaco": ["as monaco"],
    "lille": ["losc lille"], "ajax": [], "psv": ["psv eindhoven"], "psv eindhoven": ["psv"], "feyenoord": [], "benfica": [], "porto": [],
    "sporting clube de portugal": ["sporting lisbon", "sporting cp", "sporting"], "sporting cp": ["sporting lisbon", "sporting"],
    "brugge": ["club brugge", "bruges"], "galatasaray": [], "fenerbahce": [], "olympiacos": ["olympiakos"], "olympiakos": ["olympiacos"],
    "kobenhavn": ["copenhagen", "fc copenhagen"], "copenhagen": ["fc kobenhavn"], "bodo glimt": ["bodo"], "slavia praha": ["slavia prague"],
    "sparta praha": ["sparta prague"], "koln": ["cologne"], "monchengladbach": ["gladbach"], "crvena zvezda": ["red star belgrade"], "qarabag": [], "union saint gilloise": ["union sg"],
}

# More written forms of one club, one row per club: what a source calls it, then what guides call it. Used for spellings and
# for seeing that two listings are one match, for football only. Kept apart from NICKNAMES because remembered badges are
# stored under keys made from that table.
CLUB_FORMS = (
    # England and Scotland: the abbreviations British listings use ("EFL: Bristol R v Walsall", "Notts v Cambridge U").
    ("accrington stanley", "accrington st", "acc stanley"), ("bristol rovers", "bristol r"), ("bristol city", "bristol c"),
    ("cambridge united", "cambridge u"), ("notts county", "notts co", "notts c", "notts"), ("oxford united", "oxford u"),
    ("peterborough united", "peterborough u"), ("sheffield united", "sheff u", "sheffield u"),
    ("sheffield wednesday", "sheff w", "sheffield w"), ("dundee united", "dundee u"), ("preston north end", "preston ne"),
    ("milton keynes dons", "mk dons"), ("nottingham forest", "nottingham f", "nottm f", "notts f"),
    ("stockport county", "stockport co"), ("newport county", "newport co"), ("colchester united", "colchester u"),
    ("rotherham united", "rotherham u"), ("york city",), ("new york city", "nycfc"), ("aldershot town", "aldershot"), ("boston united", "boston utd"),
    ("forest green rovers", "forest green"), ("halifax town", "halifax"), ("hartlepool united", "hartlepool"),
    ("kidderminster harriers", "kidderminster"), ("scunthorpe united", "scunthorpe"), ("solihull moors", "solihull"),
    ("sutton united", "sutton utd"), ("yeovil town", "yeovil"), ("ayr united", "ayr utd", "ayr"),
    ("dunfermline athletic", "dunfermline"), ("greenock morton", "morton"), ("raith rovers", "raith"),
    # Europe: official and everyday names that share no word, or that differ by more than a dropped suffix.
    ("brest", "stade brestois", "stade brestois 29"), ("rennes", "stade rennais"), ("troyes", "es troyes", "estac troyes"),
    ("red star 93", "red star"), ("boulogne", "boulogne sur mer"),
    ("strasbourg", "strasbourg alsace"), ("lille", "lille osc"), ("angers", "angers sco"), ("reims", "stade de reims", "stade reims"),
    ("sassuolo", "us sassuolo", "us sassuolo calcio"), ("fiorentina", "acf fiorentina"), ("lazio", "ss lazio"),
    ("hellas verona", "verona"), ("deportivo la coruna", "deportivo a coruna", "deportivo de a coruna"),
    ("celta vigo", "celta de vigo"), ("racing santander", "racing de santander", "real racing club de santander", "real racing santander"),
    ("athletic bilbao", "athletic"), ("alaves", "deportivo alaves"),
    ("benfica", "sport lisboa e benfica", "sl benfica"), ("braga", "sporting clube de braga", "sporting braga"),
    ("sporting cp", "sporting clube de portugal"), ("vitoria guimaraes", "vitoria sc", "vitoria de guimaraes"),
)

# A programme with one of these words is a different match or not live, unless the fixture's own names contain it.
EXCLUDE = ("women", "womens", "ladies", "wfc", "u18", "u19", "u20", "u21", "u23", "under 21", "under 18", "youth",
           "academy", "reserves", "legends", "highlights", "replay", "repeat", "recorded", "classic", "rewind", "preview", "review",
           "build up", "countdown", "goal rush", "radio", "commentary", "wsl", "jong", "u16", "u17", "futsal", "esports", "pl2")
_WOMEN = re.compile(r"\b(?:women|womens|ladies|wfc|wsl)\b")
_TWO_WORD_NICKNAMES = ("maple leafs", "red wings", "blue jackets", "golden knights", "trail blazers", "red sox", "white sox",
                       "blue jays")
_UTD = (("united", "utd"), ("athletic", "ath"))
SLOT = timedelta(minutes=140)     # two events whose slot_hint windows overlap
MAX_NAMES = 10


def norm(text):
    return taxonomy.norm(text)


_LETTERS = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae", "Æ": "AE",
                          "œ": "oe", "Œ": "OE", "ı": "i"})


def plain(text):
    """Letters that accent stripping leaves alone, written the way English guides do (Bodø -> Bodo)."""
    return str(text or "").translate(_LETTERS)


def core(name):
    """Normalised name without club affixes ("AFC Bournemouth" -> "bournemouth"); never empty for a real name."""
    words = norm(name).split()
    kept = [w for w in words if w not in AFFIXES and not re.fullmatch(r"1|(?:18|19|20)\d\d", w)]
    return " ".join(kept or words)


# First names several clubs share: "Vitoria SC" is Guimaraes, but "Vitoria FC" is Setubal.
_SHARED = frozenset({"vitoria", "deportivo", "racing", "sporting", "athletic", "atletico", "union", "real"})
_SUFFIXES = ("city", "united", "utd", "town", "county", "rovers", "albion", "wanderers")


def _forms():
    """Every known written form of a football club (as written and without affixes) -> (club, all its forms)."""
    parent = {}

    def find(value):
        while parent.setdefault(value, value) != value:
            value = parent[value]
        return value
    rows = [(base, *others) for base, others in NICKNAMES.items() if base != "boston celtics"] + list(CLUB_FORMS)
    for first, *others in rows:
        for other in (core(first), *others, *(core(o) for o in others if core(o) not in _SHARED)):
            if other not in GENERIC:
                parent[find(norm(other))] = find(norm(first))
    clubs = {}
    for first, *others in rows:
        clubs.setdefault(find(norm(first)), []).extend(norm(v) for v in (first, *others))
    return {value: (find(value), tuple(dict.fromkeys(clubs.get(find(value), ())))) for value in list(parent)}


@lru_cache(maxsize=1)
def _form_index():
    return _forms()


@lru_cache(maxsize=20_000)
def football_club(name):
    """The club this name certainly is ("Brest" and "Stade Brestois 29" give one value), or None when it is not listed."""
    full, base = norm(plain(name)), core(plain(name))
    known = _form_index().get(full) or _form_index().get(base)
    return known[0] if known else None


def names_another_club(text, participants):
    """True when one side of "A v B" is a listed football club that is not in the fixture: "Dundee United v Celtic" is not
    Dundee v Celtic. The longest name next to the "v" counts, so "Inter Miami" is not read as Inter."""
    sides = linking._SIDES.split(" %s " % norm(text))
    if len(sides) != 2:
        return False
    ours = {football_club(str(p)) for p in participants}
    own = {value for p in participants for value in (norm(plain(p)), core(plain(p)))}
    keys = [linking.team_key(str(p)) for p in participants]        # "Köln" is the feed's "1. FC Koeln"
    index = _form_index()
    for side, words in enumerate(part.split() for part in sides):
        for place, word in enumerate(words[1:], 1):
            # "Oxford City" is not Oxford United, whose short name is "Oxford".
            club = index.get(words[place - 1])
            if word in _SUFFIXES and club and club[0] in ours and "%s %s" % (words[place - 1], word.replace("utd", "united")) not in {
                    v.replace("utd", "united") for v in (*own, *club[1])} and any(
                    football_club(str(p)) == club[0] and set(norm(plain(p)).split()) & set(_SUFFIXES) for p in participants):
                return True
        for size in range(min(5, len(words)), 0, -1):
            name = " ".join(words[-size:] if side == 0 else words[:size])
            if name in own or name in index:
                if name not in own and index[name][0] not in ours and not any(
                        linking.same_team(linking.team_key(name), key) and football_club(p) is None
                        for key, p in zip(keys, map(str, participants))):
                    return True
                break
    return False


def club_forms(name):
    """The other written forms of a listed football club, or an empty list."""
    known = _form_index().get(norm(plain(name))) or _form_index().get(core(plain(name)))
    return list(known[1]) if known else []


def side_names(name, short=None, sport=None):
    """Spellings of one side, longest first. Never a lone generic word unless it is that club's everyday name."""
    raw, name, short = norm(name), plain(name), plain(short)
    full = norm(name)
    if not full or full in metadata._PLACEHOLDER:
        return []
    base = core(name)
    curated = list(NICKNAMES.get(base) or NICKNAMES.get(full) or [])
    if sport == "football":
        # A source that writes the short name ("Plymouth", "Accrington ST") gets the club's other names as well.
        curated += [value for value in club_forms(name) if value not in curated]
    out = [full, base, raw] + [norm(n) for n in curated]
    if short:
        out += [norm(short), core(short)]
        out += [norm(n) for n in NICKNAMES.get(core(short)) or []]
    for value in list(out):
        for word, abbreviation in _UTD:
            if re.search(r"\b%s$" % word, value):
                out.append(re.sub(r"\b%s$" % word, abbreviation, value))
    if sport in metadata._INDIVIDUAL_SPORTS:
        out.append(norm(metadata._surname(name)))
    if sport in linking._US_SPORTS and len(full.split()) > 1:
        # "Toronto at Detroit": North American listings name the city or the nickname alone.
        cut = 2 if full.endswith(_TWO_WORD_NICKNAMES) and len(full.split()) > 2 else 1
        out += [" ".join(full.split()[:-cut]), " ".join(full.split()[-cut:])]
    allowed = {norm(n) for n in curated} | {full, base}
    seen = []
    for value in out:
        value = value.strip()
        if len(value) < 3 or value in seen or (value in GENERIC and value not in allowed):
            continue
        seen.append(value)
    return sorted(seen, key=lambda v: (-len(v), v))[:MAX_NAMES]


def match_names(events):
    """``{event id: {"sides": [[...], [...]], "exclude": [...]}}`` for two-sided events with a confirmed start.

    A spelling that another event of the same competition starting within SLOT could also claim is dropped from both. An
    event of another competition blocks it only when a spelling of the opponents is shared as well: "Sharks @ Jets" is San
    Jose at Winnipeg however many college teams called Sharks play that evening. A reader needs one spelling of each side,
    so it still finds at most one event."""
    rows = []
    for event in events:
        names = event.get("participants") or []
        if len(names) != 2 or event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS:
            continue
        try:
            start = linking._dt(event["start_utc"])
        except (KeyError, TypeError, ValueError):
            continue
        short = event.get("participants_short") or [None, None]
        short = short if len(short) == 2 else [None, None]
        sides = [side_names(n, s, event.get("sport")) for n, s in zip(names, short)]
        if all(sides):
            rows.append((start, event, sides))
    rows.sort(key=lambda row: (row[0], str(row[1]["id"])))
    claims = {}
    for index, (_, event, sides) in enumerate(rows):
        for side, values in enumerate(sides):
            for value in values:
                claims.setdefault((event.get("sport"), value), []).append((index, side))
    out = {}
    for index, (start, event, sides) in enumerate(rows):
        kept = []
        for side, values in enumerate(sides):
            fullest = values[0]
            kept.append([value for value in values if value == fullest or not any(
                other != index and abs(rows[other][0] - start) <= SLOT and value not in (rows[other][2][s][0],)
                and (rows[other][1].get("competition_id") == event.get("competition_id")
                     or set(rows[other][2][1 - s]) & set(sides[1 - side]))
                for other, s in claims[(event.get("sport"), value)])
                and value not in sides[1 - side]])
        text = " ".join(norm(n) for n in event["participants"]) + " " + norm(event.get("competition"))
        if _WOMEN.search(text) or event.get("competition_id") in taxonomy._WOMENS_CATEGORIES:
            text += " women womens ladies wfc wsl"
        out[event["id"]] = {"sides": kept,
                            "exclude": [word for word in EXCLUDE if not re.search(r"\b%s\b" % re.escape(word), text)]}
    return out


def programme_matches(sides, exclude, text):
    """The reader's rule, kept here so the tests and the coverage report use exactly what the contract states."""
    haystack = " %s " % norm(text)
    if any(" %s " % word in haystack for word in exclude):
        return False
    return all(any(" %s " % name in haystack for name in side) for side in sides)


# ---- remembered crest references ---------------------------------------------------------------------------------
CREST_KEY = "crest_memory"
CREST_DAYS = 400
_WOMEN_SIDE = re.compile(r"\b(?:women|womens|ladies|frauen|wfc|w)\b")
_WOMEN_COMPETITIONS = taxonomy._WOMENS_CATEGORIES | {"football.frauen_bundesliga"}


def _groups():
    """Every spelling in NICKNAMES -> one representative, so "Brighton" and "Brighton & Hove Albion FC" are one club."""
    parent = {}

    def find(value):
        while parent.setdefault(value, value) != value:
            value = parent[value]
        return value
    for base, others in NICKNAMES.items():
        for other in others:
            if norm(other) not in GENERIC:
                parent[find(core(other))] = find(base)
    return {value: find(value) for value in list(parent)}


_GROUP = _groups()


def club_key(name):
    base = core(plain(name))
    return None if not base or base in metadata._PLACEHOLDER else _GROUP.get(base, base)


# College basketball has no competition id of its own, and one source writes "Lakeham State", another "Lakeham State Tigers".
# Its badges are remembered apart from every other club, so a college never takes the badge of a professional side of its town.
_COLLEGE = re.compile(r"ncaa(?: (?:women|womens|men|mens|division i))*")
_COLLEGE_NICKNAMES = frozenset((
    "49ers|aces|aggies|anteaters|aztecs|badgers|beacons|bearcats|bearkats|bears|beavers|bengals|billikens|bison|bisons|blazers|bluejays|"
    "bobcats|boilermakers|bonnies|braves|broncos|broncs|bruins|buccaneers|buckeyes|buffaloes|bulldogs|bulls|camels|cardinal|cardinals|"
    "catamounts|cavaliers|chanticleers|chargers|chippewas|colonels|colonials|commodores|cornhuskers|cougars|cowboys|cowgirls|coyotes|"
    "crimson|crusaders|cyclones|dolphins|dons|dragons|ducks|dukes|eagles|explorers|falcons|flames|flyers|friars|gaels|gamecocks|"
    "gators|gauchos|governors|greyhounds|griffins|grizzlies|hatters|hawkeyes|hawks|highlanders|hilltoppers|hokies|hoosiers|hornets|hoyas|"
    "hurricanes|huskies|islanders|jackrabbits|jaguars|jaspers|jayhawks|keydets|knights|lakers|lancers|leathernecks|leopards|lions|lobos|"
    "longhorns|lopes|lumberjacks|mastodons|mavericks|midshipmen|miners|minutemen|mocs|monarchs|mountaineers|musketeers|mustangs|norse|"
    "ospreys|owls|paladins|panthers|patriots|peacocks|penguins|phoenix|pilots|pioneers|pirates|pride|privateers|quakers|racers|"
    "raiders|ramblers|rams|rattlers|razorbacks|rebels|redbirds|redhawks|retrievers|roadrunners|rockets|roos|royals|saints|salukis|"
    "seahawks|seawolves|seminoles|sharks|shockers|skyhawks|sooners|spartans|spiders|stags|sycamores|terrapins|terriers|texans|"
    "thunderbirds|tigers|titans|tommies|toreros|trailblazers|tribe|tritons|trojans|utes|vaqueros|vikings|volunteers|warhawks|warriors|"
    "waves|wildcats|wolfpack|wolverines|wolves|yellowjackets|zips|big green|big red|black bears|black knights|blue demons|blue devils|"
    "blue hens|blue hose|blue raiders|crimson tide|delta devils|demon deacons|fighting camels|fighting hawks|fighting illini|fighting irish|"
    "golden bears|golden eagles|golden flashes|golden gophers|golden griffins|golden grizzlies|golden hurricane|golden lions|golden panthers|"
    "great danes|green wave|horned frogs|lady raiders|lady tigers|lady vols|mean green|mountain hawks|nittany lions|purple aces|"
    "purple eagles|ragin cajuns|rainbow wahine|rainbow warriors|red flash|red foxes|red raiders|red storm|red wolves|river hawks|"
    "scarlet knights|screaming eagles|sun devils|tar heels|thundering herd|wolf pack|yellow jackets").split("|"))
# Several colleges share these names, and the nickname is what tells them apart.
_COLLEGES_ALIKE = frozenset({"miami", "loyola", "saint francis", "st francis", "concordia", "trinity", "union", "westminster", "augustana",
                             "columbia", "wheaton", "st thomas", "saint thomas", "st marys", "saint marys", "st johns", "saint johns"})


def _college(event):
    return event.get("sport") == "basketball" and bool(_COLLEGE.fullmatch(norm(event.get("competition"))))


def _school(key):
    """A college's memory key without its nickname; the key itself when that would leave a name several colleges share."""
    head, _, rest = key.partition("|")
    words, women = rest.removesuffix("|w").split(), rest.endswith("|w")
    for count in (2, 1):
        if len(words) > count and " ".join(words[-count:]) in _COLLEGE_NICKNAMES:
            school = " ".join(words[:-count])
            return key if school in _COLLEGES_ALIKE else "%s|%s%s" % (head, school, "|w" if women else "")
    return key


def _schools(memory):
    """``{school key: reference}`` from the remembered and seeded colleges; None where two references disagree."""
    known = {key: {"src": "apisports", "ref": ref} for key, ref in crest_seed().items() if key.startswith("college|")}
    known.update((key, value) for key, value in (memory or {}).items() if key.startswith("college|"))
    out = {}
    for key, value in known.items():
        ref, school = None if value.get("ambiguous") else {"src": value["src"], "ref": value["ref"]}, _school(key)
        out[school] = ref if out.get(school, ref) == ref else None
    return out


def _college_crest(schools, event, name):
    """A college's badge: its own side's first, else the same college's other side (they wear the same one)."""
    key = _school(_crest_key(event, name) or "|")
    return schools.get(key) or schools.get(key.removesuffix("|w") if key.endswith("|w") else key + "|w")


def _crest_key(event, name):
    """``sport|club``, with ``|w`` for a women's side: "Arsenal W", "Arsenal WFC" and "Arsenal Women" are one club."""
    text = norm(name)
    women = (_WOMEN_SIDE.search(text) or _WOMEN.search(norm(event.get("competition")))
             or event.get("competition_id") in _WOMEN_COMPETITIONS)
    key = club_key(_WOMEN_SIDE.sub(" ", norm(plain(name))) if women else name)
    return "%s|%s%s" % ("college" if _college(event) else event.get("sport"), key, "|w" if women else "") if key else None


@lru_cache(maxsize=1)
def _seed():
    return json.loads((Path(__file__).with_name("crest_seed.json")).read_text(encoding="utf-8"))


def crest_seed():
    """References SportsLiveInfo's own feed already published for named competitions (Nov-Dec 2026): API-Sports id paths,
    never images. A starting point, so a badge does not wait until a club has played once; newer sightings replace it.
    Other sources' spellings of the same club are entries of their own."""
    return _seed()["clubs"]


def _elsewhere(event, key):
    """True when several clubs share this name and the event is outside the competitions the known one can play in."""
    allowed = _seed()["home_only"].get(key)
    return allowed is not None and event.get("competition_id") not in allowed


def remember_crests(memory, events, now):
    """Update ``{key: {"src","ref","seen","comp"}}`` from events that carry a reference (an id path, never an image)."""
    stamp, memory = now.date().isoformat(), dict(memory or {})
    for event in events:
        names, refs = event.get("participants") or [], event.get("participant_crests")
        if not isinstance(refs, list) or len(refs) != len(names) or not (event.get("competition_id") or _college(event)):
            continue
        for name, ref in zip(names, refs):
            key = _crest_key(event, name)
            if key and isinstance(ref, dict) and ref.get("src") and ref.get("ref") and not _elsewhere(event, key):
                old = memory.get(key)
                if old and old["ref"] != ref["ref"] and old["seen"] == stamp:
                    memory[key] = dict(old, ambiguous=True)      # two clubs share the name today: use neither
                elif not (old or {}).get("ambiguous") or old["seen"] != stamp:
                    memory[key] = {"src": ref["src"], "ref": ref["ref"], "seen": stamp}
    oldest = (now - timedelta(days=CREST_DAYS)).date().isoformat()
    return {key: value for key, value in memory.items() if value["seen"] >= oldest}


def known_crest(memory, event, name):
    """The remembered or seeded reference of one side, or None: unknown, ambiguous, or another club of that name."""
    key = _crest_key(event, name)
    if not key or not event.get("competition_id") or _elsewhere(event, key):
        return None
    known = (memory or {}).get(key) or ({"src": "apisports", "ref": crest_seed()[key]} if key in crest_seed() else None)
    return {"src": known["src"], "ref": known["ref"]} if known and not known.get("ambiguous") else None


def recall_crests(memory, events):
    """Fill missing references on events of a named competition. Returns how many events gained one."""
    filled, schools = 0, None
    for event in events:
        names = event.get("participants") or []
        if len(names) != 2:
            continue
        college = _college(event)
        if college and schools is None:
            schools = _schools(memory)
        refs = event.get("participant_crests")
        refs = list(refs) if isinstance(refs, list) and len(refs) == 2 else [None, None]
        before = list(refs)
        refs = [ref or (_college_crest(schools, event, name) if college else known_crest(memory, event, name))
                for ref, name in zip(refs, names)]
        if refs != before:
            event["participant_crests"] = refs
            filled += 1
    return filled


# ---- remembered competition logos --------------------------------------------------------------------------------
LOGO_KEY = "logo_memory"
# One id here stands for several competitions, so one logo cannot serve them all; some are listed by name in the seed.
_SEVERAL = frozenset({"football.domestic_cups_europe", "football.scandinavia", "football.wc_qualifying", "football.euro_qualifying",
                      "rugby_union.test_matches", "rugby_league.internationals", "cricket.other_t20_leagues"})


def remember_logos(memory, events):
    """``{competition_id: ref}`` learned from events that carry a logo reference, for competitions the seed does not
    know. A competition seen with two different references is kept as None: use neither."""
    memory, seed = dict(memory or {}), _seed()["competitions"]
    for event in events:
        cid, logo = event.get("competition_id"), event.get("competition_logo")
        if cid and cid not in seed and cid not in _SEVERAL and isinstance(logo, dict) and logo.get("ref"):
            memory[cid] = logo["ref"] if memory.get(cid, logo["ref"]) == logo["ref"] else None
    return memory


def known_logo(memory, event):
    cid, seed = event.get("competition_id"), _seed()["competitions"]
    if not cid:
        return None
    ref = seed.get("%s|%s" % (cid, norm(event.get("competition")))) if cid in _SEVERAL else seed.get(cid) or (memory or {}).get(cid)
    return {"src": "apisports", "ref": ref} if ref else None


def recall_logos(memory, events):
    """Fill a missing ``competition_logo`` on events of a named competition. Returns how many events gained one."""
    filled = 0
    for event in events:
        if not event.get("competition_logo"):
            logo = known_logo(memory, event)
            if logo:
                event["competition_logo"] = logo
                filled += 1
    return filled


__all__ = ["known_crest", "known_logo", "match_names", "programme_matches", "recall_crests", "recall_logos",
           "remember_crests", "remember_logos", "side_names"]
