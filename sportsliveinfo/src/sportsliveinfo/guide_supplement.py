"""Programme listings that fill the gaps in the owner's TV guide (contract 4.11, since 0.3.70; PRIVATE feed only).

One optional file per country holds the next 48 hours of the channels SportsLiveInfo can name with certainty. A wrong guide on
a channel is worse than none, so a channel is left out whenever something does not add up:

* a guide channel counts only when its own name, read by the published rules, is exactly one service, and its guide id does not
  say another one. Names that agree only loosely ("Film Network" and "Film TV") are not enough;
* a +1 channel, a local station and a regional version never supply the plain name, nor does another country's version. A +1
  channel counts only under "... +1", and only when its guide really runs an hour behind the main channel's;
* a 4K channel with a schedule of its own is a channel of its own ("@UHD"), never the plain one; with the plain channel's schedule
  its names are added to the plain channel;
* a name that two services of a country could claim goes in neither;
* a channel nobody has listed here yet counts under exactly the name its own country's guide gives it, and no other;
* when guides contradict each other about a channel, the majority decides; without a majority the channel is left out.

Rights: the owner decided on 1 January 2027 to copy listings to their own TVs for private family use. That is a decision, not a
licence (docs/RIGHTS_RECORD.md). A guide is read only when its publisher's terms were looked at (``TERMS``), and never when they
forbid passing listings on (``FORBIDDEN``). Nothing here is ever part of the public feed.

Kill switch: config ``publish_guide_supplement`` (default true; it also needs the private feed).
"""
import hashlib
import html
import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from . import coverage, dictionary, providers
from .guide import (BARE_MARKET_CODES, COUNTRY_BY_SOURCE, REGIONAL_PARENTS, SERVICES, SOURCE_ID_CROSSWALK, channel_variant,
                    foreign_guide_channel, market_key, named_country, regional_service)
from .identity import name_signature

LOGGER = logging.getLogger("sportsliveinfo")
SCHEMA = "sli.guide-supplement/1"
KIND = "guide_supplement"
SNAPSHOT = "guide-supplement:"
REPORT = "guide-supplement"
ADULT = "ADULT"                             # the one file that is no country's (``adult_guide``)
WINDOW = timedelta(hours=48)
KEEP_TEXT = timedelta(hours=72)             # a guide that is unchanged upstream is not read again for up to a day
MAX_BYTES = 4_000_000
MAX_TEXT = 200
LATER_TEXT = 80                             # from tomorrow on a shorter one: by then a newer file has the full text
# Longest description for the first hours and after them: all are shortened alike until a file fits. A readable description for
# what is on soon is worth more than a few words for the whole day; the next file comes at most 11 hours later.
TEXT_STEPS = ((MAX_TEXT, LATER_TEXT, 24), (150, 80, 24), (120, 60, 24), (100, 40, 24), (90, 0, 24), (90, 0, 20), (90, 0, 16), (90, 0, 12),
              (70, 0, 12), (50, 0, 12), (35, 0, 12), (0, 0, 0))
FOCUS = ("GB", "IE", "US", "CA", "FR")      # the owner's countries; the others get shorter descriptions
MAX_VERSIONS = 4
SETTLED = timedelta(hours=24)               # a file is replaced when something in the next 24 hours changed ...
STATIONS_SETTLED = timedelta(hours=12)      # (a US local station's listings reach 20 hours ahead only)
MIN_AHEAD = timedelta(hours=30)             # ... or when it reaches less far ahead than this
MAX_NAMES = 40
MAX_ROWS = 500                              # readers keep no more for one channel
OLD_NAMES = 8

# Guide families whose publisher forbids passing the listings on, with the reason shown to the owner.
FORBIDDEN = {"epgtalk_": "EPGTalk's terms do not allow republishing its guide without written permission"}
# Guides whose times cannot be relied on, compared with two other guides and with real kick-off times on 1 January 2027.
UNRELIABLE = {
    "epgshare_es": "many of its channels run a day late", "iptv_epg_es": "many of its channels run a day late",
    "epgshare_fr": "some of its channels are an hour out", "iptv_epg_fr": "some of its channels are an hour out",
}
# Families whose published pages were read on 1 January 2027 and say nothing against it (docs/RIGHTS_RECORD.md section 4a). A
# guide added later is left out until its terms have been read.
TERMS = ("epgshare_", "iptv_epg_", "farleyflex", "uk_freeview", "mjh_", "m3upt_", "pt_m3upt", "es_doblem", "fr_mena_grab")


def enabled(conf):
    return conf.get("publish_guide_supplement", True) is True and bool((conf.get("private_feed") or {}).get("enabled"))


def adult_enabled(conf):
    return enabled(conf) and conf.get("publish_adult_guide", True) is True


def withheld(source_id):
    """Why a guide's listings may not be used here, or None."""
    for prefix, reason in FORBIDDEN.items():
        if str(source_id).startswith(prefix):
            return reason
    if source_id in UNRELIABLE:
        return UNRELIABLE[source_id]
    return None if str(source_id).startswith(TERMS) else "its publisher's terms have not been read"


def text_window(conf, source_id, now):
    """(from, to) in which a programme's description is kept when a guide is read, or None."""
    return (now, now + KEEP_TEXT) if enabled(conf) and not withheld(source_id) else None


# ---- What a name says --------------------------------------------------------------------------------------------------
_ULTRA = re.compile(r"\b(?:4k|uhd|2160p|ultra\s*hd)\b", re.I)
_LATER = re.compile(r"(?<!canal)\s?\+\s?[12]\b(?!\s*\w)|\bplus\s*1\b|\btime\s?shift\b|\b[12]\s?hr?\b(?:\s*later)?$", re.I)
_QUALITY = re.compile(r"(?<=\S)\s*[\[(]?\b(?:fhd|hd|sd|hevc|h\.?26[45]|1080p|720p)\b[\])]?", re.I)
# How the dictionary may have read a name. "decoration" (same words apart from TV, Channel, Network) and "language_variant" (any
# country) are guesses here; "replaced_by" is right for a playlist's old name, not for a guide's own.
_STRONG = re.compile(r"(?:(?:alias|plural|sport_word|implicit_1|market_suffix|numbered_variant):)*(?:exact|broadcast_area|callsign)"
                     r"(?::plain_not_4k)?")
_NETWORKS = frozenset("abc cbs nbc fox pbs cw mytv univision telemundo unimas ion ctv global citytv cbc tva".split())
_FAST = ("mjh_pluto_", "mjh_samsung_", "mjh_plex_", "mjh_roku_")
_BESIDE = {"FR": ("BE", "CH", "LU", "MC"), "DE": ("AT", "CH")}
_MANY_COUNTRIES = {"fr_mena_grab"}                        # French and Arabic channels in one guide
_FILLER = re.compile(r"(?:to be (?:announced|confirmed)|tb[ac]|no (?:programme |program )?information(?: available)?|no (?:data|title|event)s?|"
                     r"programme information|off[- ]?air|sign[- ]?off|sin informaci[oó]n|sans titre|keine (?:daten|informationen)|"
                     r"sendepause|geen informatie|brak (?:danych|programu)|nessuna informazione|no scheduled programming|"
                     r"interruption des programmes|programme termin[eé]|vivez en direct .{0,80})\W*", re.I)


_OTHER_COUNTRIES = frozenset("russia india poland germany france italy spain portugal turkey romania bulgaria greece hungary israel "
                             "africa australia canada mexico brazil argentina latinamerica asia mena middleeast nordic scandinavia "
                             "netherlands belgium switzerland austria sweden norway denmark finland japan korea china".split())
_HOME_AREAS = {"MY": "asia", "SG": "asia", "HK": "asia china", "IN": "asia india", "GR": "greece", "PL": "poland", "IT": "italy",
               "ES": "spain", "PT": "portugal", "DE": "germany", "FR": "france", "NL": "netherlands", "TR": "turkey", "RO": "romania",
               "NO": "nordic scandinavia norway", "SE": "nordic scandinavia sweden", "DK": "nordic scandinavia denmark",
               "FI": "nordic scandinavia finland", "AU": "australia", "NZ": "australia", "AFRICA": "africa", "CA": "canada"}
# A league's numbered match channels carry other matches at every provider.
_MATCH_SLOTS = re.compile(r"\b(?:extra innings|cent(?:re|er) ice|league pass|game ?pass|sunday ticket|season pass)\b.*\d", re.I)
_PLAIN_WORDS = {"tv", "channel", "network", "television", "uk", "gb", "usa", "us"}


def _one_word_apart(name, other):
    """Whether two names differ only by one side also saying "TV", "Channel", "Network" or its country ("Bounce" and "Bounce TV").
    "Film Network" and "Film TV" are two channels."""
    a, b = (re.sub(r"\b(?:fhd|hd|sd|east)\b", " ", html.unescape(str(text or "")).lower().replace("&", " and ")) for text in (name, other))
    a, b = (re.sub(r"[^\w+ ]", " ", text).split() for text in (a, b))
    more, less = (a, b) if len(a) >= len(b) else (b, a)
    extra = list(more)
    for word in less:
        if word not in extra:
            return False
        extra.remove(word)
    return bool(less) and set(extra) <= _PLAIN_WORDS


def compact(text):
    return re.sub(r"[^\w+&]", "", str(text).lower())


def _spoken(name):
    return compact(str(name or "").replace("&", " and "))


def is_ultra(name):
    return bool(_ULTRA.search(str(name)))


def is_later(name):
    """A channel an hour or two behind ("Invented Film +1")."""
    return bool(_LATER.search(str(name)) or {"ts1", "ts2"} & name_signature(name)[0])


# A country's letters that are part of a channel's name: (country, compacted name) -> (dictionary id, the name).
_WHOLE_NAMES = {("US", "usanetwork"): ("USANetwork.us", "USA Network")}


def _whole_name(name, market):
    return _WHOLE_NAMES.get((market, compact(re.sub(r"(?i)\beast\b|[()]", " ", _QUALITY.sub(" ", str(name))))))


class Names:
    """Which one service a name is in a country, read strictly. ``aliases``: dictionary id -> service id."""

    def __init__(self, document=None, aliases=None):
        self.resolver = dictionary.Resolver(document) if isinstance(document, dict) and document.get("channels") else None
        self.aliases = {str(k): str(v) for k, v in (aliases or {}).items()}
        self.ids = defaultdict(set)                       # service id -> dictionary ids reported under it
        for dictionary_id, service in self.aliases.items():
            self.ids[service].add(dictionary_id)
        self._seen = {}
        self._main = None
        self._all = None
        self.known = set(self.aliases.values()) | {s for table in SERVICES.values() for s in table.values()}

    def service(self, name, market, *, old_names=True):
        """The service, or None when the name is unknown, unsure, a +1, a bare network or a region under the national id."""
        key = (str(name), market, old_names)
        if key not in self._seen:
            self._seen[key] = self._service(*key)
        return self._seen[key]

    def _service(self, name, market, old_names):
        """Curated names first, then the dictionary. A regional version is never reported as the national service."""
        whole = _whole_name(name, market)
        if whole and not is_later(name) and not is_ultra(name) and self.resolver and whole[0] in self.resolver.channels:
            return self.aliases.get(whole[0], whole[0])
        key = market_key(name, market)
        if is_later(name) or (market in ("US", "CA") and key in _NETWORKS) \
                or (market in ("GB", "IE") and key in ("stv north", "stv central")):
            return None
        curated = self._curated(key, market)
        if curated == "":
            return None
        if not curated and len(compact(key)) < 2:
            return None
        hit = self.resolver.resolve(name, market) if self.resolver else None
        found = self._dictionary(name, key, market, hit, old_names) if hit else None
        if curated:
            return None if found and self.regional(found, market) else curated
        if not found or (not is_ultra(name) and is_ultra((self.channel(found) or {}).get("name") or "")):
            return None                                   # "Sky Sport" is not "Sky Sport 4K"
        if not self._certain(found, key, market, hit["method"]):
            return None
        if self.regional(found, market) or "xxx" in (self.resolver.channels[found.partition("@")[0]].get("categories") or ()):
            return None
        return self.aliases.get(found, found)

    def _certain(self, found, key, market, method):
        """A channel's second or earlier name ("ATV" for Augsburg TV) counts only for the country's own channel, and only when no
        other live channel anywhere has it as its own name."""
        entry = self.resolver.channels[found.partition("@")[0]]
        main = market_key(entry.get("name") or "", market)
        if compact(key) == compact(main) or method.startswith("callsign"):
            return True
        for rule in (market, "*"):                        # a spelling this app knows ("Alibi" for U&Alibi)
            if any(pattern.search(key) and compact(pattern.sub(target, key, count=1)) == compact(main)
                   for pattern, target in dictionary._ALIASES.get(rule, [])):
                return True
        if "@" in found and compact(key).startswith(compact(main)):
            return True                                   # the name of one version: "France 3 Alsace"
        home = dictionary.MARKET_COUNTRIES.get(market, ())[:1]
        return not (home and entry.get("country") not in home) and not self.in_use(key, entry["id"])

    def _dictionary(self, name, key, market, hit, old_names):
        ids = [entry for entry in hit["ids"] if entry and entry[0]]
        if hit.get("confidence") == "ambiguous" and hit["method"] == "exact":
            # Several channels accept the name; one of this country has it as its own name ("Cartoon Network", not "... CEE").
            own = {i for i, feed in ids if not feed and compact(market_key(self.resolver.channels[i].get("name"), market)) == compact(key)
                   and self.resolver.channels[i].get("country") in dictionary.MARKET_COUNTRIES.get(market, ())[:1]}
            return own.pop() if len(own) == 1 else None
        found = dictionary.service_identity(hit)
        if not found and hit.get("confidence") == "high" and len({i for i, _ in ids}) == 1:
            feeds = {re.sub(r"(?:HEVC|UHD|4K|HDR|FHD|HD|SD)$", "", str(feed or "")) for _, feed in ids}
            if len(feeds) == 1:                           # picture qualities of one version ("SD", "HEVC", "UHD")
                found = ids[0][0] + "".join("@" + feed for feed in feeds if feed)
        if not found:
            return None
        if market in ("US", "CA") and found.endswith("@East"):
            found = found[:-5]                            # the eastern feed is the national one
        if _STRONG.fullmatch(hit["method"]) or (old_names and hit["method"] == "replaced_by"):
            return found
        if hit["method"] == "decoration":
            entry = self.resolver.channels[found.partition("@")[0]]
            return found if any(_one_word_apart(name, other) for other in [entry.get("name")] + list(entry.get("alt_names") or [])) else None
        return None

    def regional(self, found, market):
        """A version for part of the country that is otherwise reported as the national service, or one made for another country."""
        base, _, region = found.partition("@")
        if not region or region.lower() in _whole_country(market):
            return False
        if region.lower() in _OTHER_COUNTRIES:
            return region.lower() not in _HOME_AREAS.get(market, "").split()
        return found in self.aliases and self.aliases[found] == self.aliases.get(base, base)

    @staticmethod
    def _curated(key, market):
        """A curated service; "" when the name is an English region of a national channel; None when it is not curated."""
        keys = [key] + [pattern.sub(target, key, count=1) for pattern, target in dictionary._ALIASES.get(market, [])
                        if pattern.search(key)]
        table = SERVICES.get(market, {})
        for candidate in keys:
            if candidate in table:
                return table[candidate]
        for candidate in keys:
            region = regional_service(candidate) if market == "GB" else None
            if region:
                return region if region in REGIONAL_PARENTS else ""
            found = dictionary._COMPACT_SERVICES.get((market, candidate.replace(" ", "")))
            if found:
                return found
        return None

    def in_use(self, name, channel_id):
        """Whether the name is the main name of another live channel, in any country."""
        if self._main is None:
            self._main = defaultdict(set)
            for channel in self.resolver.channels.values():
                if not channel.get("closed"):
                    self._main[_spoken(channel.get("name"))].add(channel["id"])
        return bool(self._main[_spoken(name)] - {channel_id})

    def anyone(self, name, channel_id):
        """Whether another channel of any country has the name, as its own or as another name, closed channels included."""
        if self._all is None:
            self._all = defaultdict(set)
            for channel in self.resolver.channels.values():
                for other in [channel.get("name") or ""] + list(channel.get("alt_names") or []):
                    self._all[_spoken(other)].add(channel["id"])
        return bool(self._all[_spoken(name)] - {channel_id})

    def channel(self, service):
        """The dictionary's entry for a service, when there is exactly one."""
        ids = {i.partition("@")[0] for i in self.ids.get(service, ())} or {str(service).partition("@")[0]}
        channels = getattr(self.resolver, "channels", {})
        return channels.get(next(iter(ids))) if len(ids) == 1 else None


def identify(source_id, channel_id, name, names):
    """(market, service, is a 4K channel) of one guide channel, or None. The service of a 4K channel ends in "@UHD" unless the
    channel dictionary has the 4K channel itself."""
    home = COUNTRY_BY_SOURCE.get(source_id)
    channel_id, name = str(channel_id or ""), html.unescape(str(name or ""))
    plain, market = named_country(source_id, name, home)
    only = _ONLY_THERE.get(source_id, {}).get(channel_id)
    if only and names.service(plain, market) == only:
        return market, only, False
    guest = _GUESTS.get(home, {}).get(channel_id.partition("@")[0])
    if guest and market == home and not is_later(name) and not str(source_id).startswith(_FAST):
        return home, guest, False
    if not market or str(source_id).startswith(_FAST) or is_later(name) or is_later(channel_id.replace(".", " ")):
        return None
    abroad = re.match(r"([A-Z]{2})#", channel_id)          # M3UPT numbers the other countries' channels "IT#3659"
    # Belgian and Swiss channels stand in French lists under their own names ("La Une"); their id must say the same channel.
    beside = re.search(r"\.([a-z]{2})$", channel_id) if market == home else None
    beside = beside and beside.group(1).upper() in _BESIDE.get(market, ()) and beside.group(1).upper()
    if market == home and not beside and (foreign_guide_channel(market, channel_id) or abroad and abroad.group(1) != market):
        return None
    if source_id in _MANY_COUNTRIES and not re.match(r"FR\b", name) and not re.search(r"\.[a-z]{2}$", channel_id):
        return None                                       # "MTV" without a country is Lebanon's in this guide
    if plain == channel_id and channel_id.endswith("." + str(market).lower()) and names.resolver and channel_id in names.resolver.channels:
        plain = names.resolver.channels[channel_id]["name"]         # the guide shows its id instead of a name
    ultra = is_ultra(plain) or bool(re.search(r"(?:UHD|4K)(?![a-z])", channel_id))
    exact = SOURCE_ID_CROSSWALK.get(source_id, {}).get(channel_id)
    if re.search(r"radio", channel_id + " " + plain, re.I) or _MATCH_SLOTS.search(plain):
        return None
    service = exact or names.service(plain, market, old_names=False) or _shortened(channel_id, plain, market, names)
    country = (names.channel(service) or {}).get("country") if service else None
    if not service or beside and country != beside:
        return None
    if source_id in _MANY_COUNTRIES and not beside and country in ("BE", "CH"):
        return None                                       # "RTS 1" with a French id is Senegal's, not Switzerland's
    if not exact and names.resolver:
        # The guide's own id is a dictionary id ("France3.fr@Alsace"): it must say the same service and the same region.
        base = channel_id.partition("@")[0]
        if base in names.resolver.channels:
            stated = coverage.identity_from_id(channel_id, names.resolver)
            entry = names.resolver.channels[base]
            if entry.get("closed") and entry.get("replaced_by"):
                stated = base = entry["replaced_by"].partition("@")[0]       # "Toonami.fr" for Warner TV Next
            if not stated or names.aliases.get(stated, stated) != service and names.aliases.get(base, base) != service:
                return None
            if names.regional(stated, market):
                return None
            region = stated.partition("@")[2].lower()
            if region and names.aliases.get(stated, stated) != service and region not in _whole_country(market):
                return None
    if ultra and not is_ultra((names.channel(service) or {}).get("name") or ""):
        service += "@UHD"
    return market, service, ultra


_GENERIC = {"info", "promo", "radio", "sport", "sports", "movie", "movies", "film", "films", "news", "music", "kids", "channel", "tv",
            "local", "national", "cinema", "barker", "preview", "program", "guide", "shopping", "gold", "star", "one"}
_PLACES = ("north", "south", "east", "west", "wales", "scot", "ireland", "ulster", "london", "midlands", "yorkshire", "granada",
           "meridian", "anglia", "central", "border", "tynetees", "channelislands", "regional")


def own_name(source_id, channel_id, name, names):
    """(market, service, name) of a guide channel that no list here knows, or None; the name is None for a known service. Only in
    the one country the guide is for, only under the very name it has there; the service is made of that name
    ("pt.invented.channel")."""
    home = COUNTRY_BY_SOURCE.get(source_id)
    channel_id, name = str(channel_id or ""), html.unescape(str(name or ""))
    plain, market = named_country(source_id, name, home)
    if not home or market != home or source_id in _MANY_COUNTRIES or str(source_id).startswith(_FAST):
        return None
    if is_later(plain) or is_later(channel_id.replace(".", " ")) or is_ultra(plain) or re.search(r"(?:UHD|4K)(?![a-z])", channel_id) \
            or re.search(r"radio|\bfm\b", channel_id + " " + plain, re.I) or _MATCH_SLOTS.search(plain) or plain == channel_id:
        return None
    if foreign_guide_channel(market, channel_id) or re.match(r"[A-Z]{2}#", channel_id):
        return None
    bare = without_country(plain, market)
    if bare != plain:                                     # "Lifetime (Canada)" is the Canadian Lifetime
        service = names.service(bare, market, old_names=False)
        if service and (names.channel(service) or {}).get("country") == dictionary.MARKET_COUNTRIES[market][0]:
            return market, service, None
    text = display(plain, market)
    words = reader_words(text)[0]
    if not words or len(words) == 1 and words[0] in _GENERIC or re.match(r"test ?\d*$", " ".join(words)) or sum(c.isalpha() for c in "".join(words)) < 3:
        return None
    if market in ("US", "CA") and " ".join(words) in _NETWORKS or names.service(text, market) or names.service(plain, market):
        return None
    hit = names.resolver.resolve(plain, market) if names.resolver else None
    found = dictionary.service_identity(hit) if hit else None
    region = (found or "").partition("@")[2].lower() if found and names.regional(found, market) else ""
    said, stated = compact(" ".join(words)), compact(channel_id)
    if region and region not in said or any(place in stated and place not in said for place in _PLACES):
        return None                                       # the id names a region that the name leaves out
    entry = names.resolver.channels.get(channel_id.partition("@")[0]) if names.resolver else None
    if entry and compact(entry.get("name") or "") != said:
        return None                                       # the guide's id is another channel's
    latin = all(c.isascii() for c in said)
    service = "%s.%s" % (market.lower(), ".".join(words) if latin else "name." + hashlib.sha1(said.encode()).hexdigest()[:10])
    return (market, service, text) if service not in names.known else None


# What guides write, and what the channel is called on screen.
LONG_NAMES = {
    "CA": {
        "cablepulse24cp24": "CP24", "thelearningchannel": "TLC", "reseaudessportsrds": "RDS", "reseaudessportsinfo": "RDS Info",
        "aboriginalpeoplestelevisionnetwork": "APTN", "turnerclassicmovies": "TCM", "crimeplusinvestigation": "Crime & Investigation",
        "eentertainmenttelevision": "E! Entertainment", "lecanalvie": "Canal Vie", "tv5latelevisioninternationale": "TV5 Canada",
        "meteomediamm": "Meteo Media", "historytelevision": "History", "historiacanalhistoire": "Historia",
        "weathernetworkcwea": "The Weather Network"},
    "GB": {
        "5": "Channel 5", "animalplnt": "Animal Planet", "cn": "Cartoon Network", "comedycent": "Comedy Central",
        "crimeplusinv": "Crime+ Investigation", "dischistory": "Discovery History", "discsci": "Discovery Science",
        "discturbo": "Discovery Turbo", "foodnetwrk": "Food Network", "gromance": "Great! Romance", "gmystery": "Great! Mystery",
        "id": "Investigation Discovery", "natgeo": "National Geographic", "skyhistoryhd": "Sky History",
        "skypremiere": "Sky Cinema Premiere", "talkingpictures": "Talking Pictures TV"},
    "US": {
        "masnmidatlanticsportsnetwork": "MASN", "masn2midatlanticsportsnetwork2": "MASN2", "discoverylifechannel": "Discovery Life",
        "discoveryfamilychannel": "Discovery Family", "fyichannel": "FYI", "nesnplusnewenglandsportsnetworkplus": "NESN+"},
}
# Further spellings of a channel in use in its country; each still counts only when no other channel there has it.
ALSO = {
    "GB": {"Crime+ Investigation": ("Crime and Investigation",), "Investigation Discovery": ("ID",), "Sky Cinema Premiere": ("Sky Premiere",)},
    "US": {"American Heroes Channel": ("American Heroes Channel (AHC)", "AHC"), "Magnolia Network": ("Magnolia",), "Big Ten Network": ("Big Ten",),
           "History": ("History Channel", "The History Channel"), "Discovery Life": ("Discovery Life Channel",), "FYI": ("FYI Channel",),
           "Discovery Family": ("Discovery Family Channel",), "Nat Geo Wild": ("National Geographic Wild",)},
    "CA": {"RDS": ("RDS 1",), "GameTV": ("Game TV",), "Documentary": ("Documentary Channel",), "Game Show Network": ("GSN",),
           "History 2": ("H2",), "E! Entertainment": ("E! Canada",), "APTN": ("Aboriginal Peoples Television Network",),
           "Crime & Investigation": ("Crime Investigation",), "ICI ARTV": ("ICI ART",),
           # Local stations: the same station under its city, its province or its call sign.
           "CBMT - CBC Montreal": ("CBC Montreal",), "CBCT": ("CBC Charlottetown",), "CBC Saskatchewan": ("CBC Regina",),
           "CBC Television-Windsor 9": ("CBC Windsor",), "Global BC": ("Global Vancouver",), "Global Manitoba": ("Global Winnipeg",),
           "Global Maritimes": ("Global Halifax",), "MCTV/CTV North Bay": ("CTV North Bay",), "MCTV/CTV Timmins": ("CTV Timmins",),
           "MCTV/CTV Sault Ste. Marie": ("CTV Sault Ste. Marie",), "MCTV/CTV Sudbury Ch.5": ("CTV Sudbury",),
           "CTV Two - Vancouver/Victoria": ("CTV2 Victoria", "CTV2 Vancouver Island")},
    "FR": {"CNews": ("C News",), "franceinfo": ("France Info",), "L'Equipe": ("L'Equipe TV",), "Ushuaia TV": ("Ushuaia",),
           "CGTN Français": ("CGTN FR",), "CGTN Francais": ("CGTN FR",)},
}
# Lists often add the province to a Canadian station's city: "CTV Calgary Alberta", "CBC Calgary AB".
_PROVINCES = {"Alberta": ("AB", "Calgary Edmonton Lethbridge"), "British Columbia": ("BC", "Vancouver Victoria"),
              "Manitoba": ("MB", "Winnipeg"), "New Brunswick": ("NB", "Moncton Fredericton"), "Nova Scotia": ("NS", "Halifax Sydney"),
              "Ontario": ("ON", "Toronto Ottawa Windsor Kitchener Sudbury Timmins Kingston Peterborough|North Bay|Thunder Bay"),
              "Prince Edward Island": ("PE", "Charlottetown"), "Quebec": ("QC", "Montreal"),
              "Saskatchewan": ("SK", "Regina Saskatoon Yorkton|Prince Albert")}
# Names that say one channel but cannot be read back with certainty: the name a channel had before (the database's own record:
# CBS Reality became True Crime), or how another public guide writes it. Every name here is in the channel database or in a
# public guide; never add one that was only seen in somebody's playlist.
ALSO_CALLED = {
    "GB": {"gb.cgtn": ("CGTN", "CGTN News"), "gb.cgtn.documentary": ("CGTN Documentary",), "TrueCrime.uk": ("CBS Reality",),
           "gb.sky.sports.stories": ("Sky Sports Stories",),
           # Names some channel lists still use (since 0.3.75).
           "GREATmovies.uk": ("Sony Great! Movies",), "GREATaction.uk": ("Sony Great! Action",), "GREATtv.uk": ("Sony Great! TV",),
           "gb.bbc.one": ("BBC One Yorkshire & North Midlands",),
           "gb.stv": ("STV East", "STV West")},      # parts of STV Central, whose timetable is STV's own
    "IE": {"gb.stv": ("STV East", "STV West")},
    "US": {"us.me.tv.network": ("MeTV", "MeTV Network"), "MeTV.us": ("MeTV", "MeTV Network"), "GameShowNetwork.us": ("Game Show Network", "GSN"),
           "LawCrime.us": ("Law & Crime",), "NewsmaxTV.us": ("Newsmax", "Newsmax TV"), "CSPAN.us": ("C-SPAN",), "Grit.us": ("Grit",),
           "OneAmericaNewsNetwork.us": ("One America News Network",), "SundanceTV.us": ("Sundance TV",),
           "TheAfricaChannel.us": ("The Africa Channel",), "DiscoveryChannel.us": ("Discovery",)},
    "CA": {"GameTV.ca": ("Game TV",), "TLN.ca": ("TLN",), "PrimeAsiaTV.ca": ("Prime Asia",), "CBCNewsNetwork.ca": ("CBC News",),
           "GameShowNetwork.us": ("Game Show Network",)},
    "FR": {"CinePlusFamily.fr": ("Ciné+ Famiz",), "PlanetePlusCrime.fr": ("Planète+ CI", "Planète+ Crime+Investigation"),
           "PlanetePlusAventure.fr": ("Planète+ A&E",), "ChassePeche.fr": ("Chasse et Pêche",),
           "RMCSportAccess1.fr": ("RMC Sport Access 1",), "LCP.fr": ("La Chaîne Parlementaire",), "RMCStory.fr": ("Numéro 23",)},
}
# One channel under one name in both countries' lists: Ireland's file has the British listings.
SAME_IN = {"IE": ("gb.s4c", "gb.stv", "gb.utv")}
# Names with too few letters for a reader to compare ("FX", "E!", "S4C"): they are published as services instead (``short_name_rows``).
SHORT_NAMES = {("FX.us", "US"): ("FX",), ("FX.ca", "CA"): ("FX",), ("E.us", "US"): ("E!",), ("E.ca", "CA"): ("E!",),
               ("gb.s4c", "IE"): ("S4C",)}
# A channel of another country that a country's guide carries under its database id.
_GUESTS = {"GB": {"CGTN.cn": "gb.cgtn", "CGTNDocumentary.cn": "gb.cgtn.documentary"}}
# The one channel used from a streaming platform's guide: it exists on no other, and its id there is certain.
_ONLY_THERE = {"mjh_samsung_gb": {"GB2700013Y7": "gb.sky.sports.stories"}}
_PROVINCE_OF = {city: (province, code) for province, (code, cities) in _PROVINCES.items()
                for part, words in enumerate(cities.split("|")) for city in (words.split() if part == 0 else [words])}
_LOCAL_STATION = re.compile(r"(?:CBC|CTV ?(?:2|Two)?|Citytv|City|Global)\s+(?:-\s+)?(?P<city>%s)" % "|".join(_PROVINCE_OF), re.I)


def with_province(name):
    """"CTV Calgary" -> ("CTV Calgary Alberta", "CTV Calgary AB"); () for anything but a local station of a known city."""
    found = _LOCAL_STATION.fullmatch(name)
    return tuple("%s %s" % (name, said) for said in _PROVINCE_OF[found["city"].title()]) if found else ()


def on_screen(name, market):
    """A guide's long name as the channel's own: "Cable Pulse 24 (CP24) HD" -> "CP24"."""
    if market not in LONG_NAMES:
        return name
    return LONG_NAMES[market].get(compact(_QUALITY.sub("", without_country(html.unescape(str(name)), market))), name)


_PLUS_ONE = re.compile(r"(?P<base>.*\S)\s*\+\s?1\s*(?:F?HD|SD)?$", re.I)
PLUS_ONE = "@Plus1"


def an_hour_later(source_id, channel_id, name, names):
    """(market, service + "@Plus1", plain name) of a guide's own +1 channel, which has its own listings there. Never the plain channel."""
    market = COUNTRY_BY_SOURCE.get(source_id)
    match = _PLUS_ONE.match(html.unescape(str(name or "")).strip())
    if market not in FOCUS or not match or not is_later(name) or source_id in _MANY_COUNTRIES or str(source_id).startswith(_FAST):
        return None
    if foreign_guide_channel(market, channel_id) or re.match(r"[A-Z]{2}#", str(channel_id)) or is_later(match["base"]):
        return None
    base, home = named_country(source_id, on_screen(match["base"], market), market)
    service = names.service(base, market, old_names=False) if home == market else None
    return (market, service + PLUS_ONE, display(base, market)) if service and "@" not in service else None


_WESTERN = re.compile(r"(?P<base>.*\S)\s+(?:\(Pacific(?: [A-Z] Feed)?\)|\(West\)|Pacific|West)$", re.I)
WEST = "@West"
# What a guide writes out in full before "(Pacific)", compacted.
_WEST_NAMES = {"thediscoverychannel": "Discovery Channel", "thetravelchannel": "Travel Channel", "usanetwork": "USA Network",
               "unimas": "UniMás", "hbo2": "HBO2", "mtvmusictelevision": "MTV", "galavisioncablenetwork": "Galavisión"}


def western(source_id, channel_id, name, names):
    """(market, service + "@West", the plain service's own name if no list knows it) of the western feed of a national American channel, or None. Guides say "Bravo (Pacific)",
    lists say "Bravo (West)". Only in the USA: Canada's Sportsnet Pacific and Sportsnet West are two channels."""
    if COUNTRY_BY_SOURCE.get(source_id) != "US" or str(source_id).startswith(_FAST):
        return None
    name = re.sub(r"\s+", " ", html.unescape(str(name or ""))).strip()
    match = _WESTERN.match(name)
    if not match or is_later(name) or is_ultra(name) or foreign_guide_channel("US", channel_id):
        return None
    base = _WEST_NAMES.get(compact(_QUALITY.sub("", match["base"])), match["base"])
    base, home = (base, "US") if base in _WEST_NAMES.values() else named_country(source_id, base, "US")
    if home != "US":
        return None
    service, own = names.service(base, "US", old_names=False), None
    if not service:                                       # "HBO2 (Pacific)", where the guide's "HBO2" goes by its own name too
        service, own = (own_name(source_id, "", base, names) or (None, None, None))[1:]
    return ("US", service + WEST, own) if service and "@" not in service else None


_COUNTRY_WORD = {"CA": r"canada", "GB": r"uk"}


def without_country(name, market):
    """"AMC Canada HD" -> "AMC HD" in Canada's own guide; other names unchanged."""
    word = _COUNTRY_WORD.get(market)
    bare = re.sub(r"(?<=\S)\s*(?:\(%s\)|\b%s\b)(?=\s*(?:(?:F?HD|SD)\s*)?$)" % (word, word), " ", str(name), flags=re.I) if word else str(name)
    bare = re.sub(r"\s+", " ", bare).strip()
    return bare if sum(c.isalpha() for c in _QUALITY.sub("", bare)) >= 2 else str(name)


def reader_words(name):
    """(words, whether it says 4K) of a name as the TV app reads it: "+" and "&" spelled out, without quality words."""
    text = "".join(c for c in unicodedata.normalize("NFKD", str(name)) if not unicodedata.combining(c)).lower()
    text = re.sub(r"['\u2019]", "", text).replace("+", " plus ").replace("&", " and ")
    words, quality, ultra = [], False, False
    for word in re.findall(r"[^\W_]+", text):
        if word in _READER_ULTRA:
            quality = ultra = True
        elif word in _READER_QUALITY:
            quality = True
        elif word != "raw" or not quality:                # "Invented HD RAW" is a copy, "Invented Raw" a name
            words.append(word)
            quality = False
    return words, ultra


def reader_key(name):
    """A name as the TV app compares it: without spaces ("Sport 1 1" is not "Sport 11"), a 4K channel's apart from the plain one's."""
    words, ultra = reader_words(name)
    return re.sub(r"(?<=\d) (?=\d)", ".", " ".join(words)).replace(" ", "") + ("|uhd" if ultra else "")


_THE = ("network", "channel")
_READER_ULTRA = frozenset("uhd 4k 8k 2160p".split())
_READER_QUALITY = frozenset("sd hd fhd hevc h264 h265 x264 x265 vip backup 50fps 60fps 720p 1080p 1080i".split())


def also_written(name):
    """Other ways the same name is written: "CTV Two Inventown", "CTV2 Inventown"; "Citytv", "City"; "The Invented Network"."""
    words, _ = reader_words(name)
    line = " ".join(words)
    forms = [re.sub(r"^ctv two\b", "ctv2", line), re.sub(r"^citytv ", "city ", line), line.replace("bein sports", "bein sport")]
    if line.startswith("the ") and len(words) > 2:
        forms.append(line[4:])
    elif len(words) > 1 and words[-1] in _THE:
        forms.append("the " + line)
    return [text for text in dict.fromkeys(forms) if text and text != line]


def _shortened(channel_id, name, market, names):
    """The service when a guide shortens a name but its id is the dictionary's ("SkyCinemaAction.uk@HD", shown as "Sky Action HD")."""
    entry = names.resolver.channels.get(channel_id.partition("@")[0]) if names.resolver else None
    short, full = compact(_QUALITY.sub("", name)), compact((entry or {}).get("name") or "")
    short = re.sub(r"(?:fhd|hd|sd)$", "", short)
    if not entry or len(short) < 5 or len(short) * 5 < len(full) * 2 or short[:1] != full[:1] or is_ultra(entry["name"]):
        return None
    letters = iter(full)
    if not all(letter in letters for letter in short):
        return None                                       # "Nick Alvin" is not "Nicktoons": the channel is renamed for an event
    return names.service(entry["name"], market, old_names=False)


def _whole_country(market):
    from .spellings import REGION_OF_MARKET
    return {REGION_OF_MARKET.get(market, ""), {"GB": "uk", "US": "usa"}.get(market, market.lower()), "national"}


# ---- Every accepted spelling ------------------------------------------------------------------------------------------
def _expand(pattern):
    """Every text a short alias pattern stands for ("^now ?hk (golf|spotv)$" has four), or [] when it is open-ended."""
    parser = re._parser if hasattr(re, "_parser") else __import__("sre_parse")

    def walk(nodes):
        out = [""]
        for op, value in nodes:
            kind = str(op)
            if kind == "LITERAL":
                parts = [chr(value)]
            elif kind == "AT":
                parts = [""]
            elif kind == "IN":
                parts = [c for item in value for c in (
                    [chr(item[1])] if str(item[0]) == "LITERAL" else
                    [chr(x) for x in range(item[1][0], item[1][1] + 1)] if str(item[0]) == "RANGE" else
                    list("123456789") if str(item[1]) == "CATEGORY_DIGIT" else [None])]
            elif kind == "SUBPATTERN":
                parts = walk(value[-1])
            elif kind == "BRANCH":
                parts = [text for branch in value[1] for text in walk(branch)]
            elif kind == "MAX_REPEAT" and value[1] == 1:
                parts = ([""] if value[0] == 0 else []) + walk(value[2])
            else:
                raise ValueError(kind)
            if None in parts or len(out) * len(parts) > 400:
                raise ValueError("open-ended")
            out = [a + b for a in out for b in parts]
        return out
    try:
        return walk(parser.parse(pattern))
    except (ValueError, TypeError, re.error):
        return []


def _alias_spellings():
    """market -> [(the other spelling, the name it stands for, whole name)]."""
    out = defaultdict(list)
    for market, rules in dictionary._ALIASES.items():
        for pattern, target in rules:
            for text in _expand(pattern.pattern):
                out[market].append((text.strip(), pattern.sub(target, text, count=1).strip(), pattern.pattern.endswith("$")))
    return out


_ALIAS_SPELLINGS = None


def _aliases_of(key, market):
    global _ALIAS_SPELLINGS
    if _ALIAS_SPELLINGS is None:
        _ALIAS_SPELLINGS = _alias_spellings()
    for other, stands_for, whole in _ALIAS_SPELLINGS.get(market, []) + _ALIAS_SPELLINGS.get("*", []):
        if not other or not stands_for:
            continue
        if key == stands_for:
            yield other
        elif not whole and key.startswith(stands_for + " "):
            yield other + key[len(stands_for):]


def display(name, market):
    """A name as it is published: without country marks and quality words. Its lower-case form is always the matching key."""
    if _whole_name(name, market) and not is_later(name) and not is_ultra(name):
        return _whole_name(name, market)[1]
    key = market_key(name, market)
    text = re.sub(r"\s+", " ", _QUALITY.sub(" ", channel_variant(html.unescape(str(name)))["base"])).strip(" -|:/")
    if text.lower() != key and compact(text) == market.lower() + compact(key):
        return text                                       # "GB News": the country is part of the name
    return text if text.lower() == key else key


def spellings_of(service, market, names, rows, guide_names, predecessors):
    """Candidate names of a service, most official first; the caller keeps only those that read back as this service."""
    plain = service[:-4] if service.endswith("@UHD") else service
    channel = names.channel(plain)
    region = plain.partition("@")[2]
    if not region:
        region = next((i.partition("@")[2] for i in names.ids.get(plain, ()) if "@" in i), "")
    out = []
    if channel:
        # An earlier name that is another channel's name today ("ESPN") is not used.
        bases = [channel.get("name") or ""] + [name for name in channel.get("alt_names") or []
                                               if not names.in_use(name, channel["id"])
                                               # "UK Gold 2" would be read as "Gold 2", a second copy of another channel.
                                               and not re.match(r"(?:UK|US|USA|GB)\s", name)]
        out += bases
        for feed in channel.get("feeds") or []:
            if region and re.sub(r"(?:HD|SD)$", "", str(feed.get("id") or "")) == region:
                out += [base + " " + label for base in bases for label in [feed.get("name") or ""] + list(feed.get("alt_names") or [])]
        out += predecessors.get(channel["id"], [])
    out += list(guide_names) + list(rows.get((market, plain), ()))
    for name in list(out):
        out += list(_aliases_of(market_key(name, market), market))
    if channel:                                           # "Access 2", now part of "Access 1", may still be shown on its own
        number = re.compile(r"\d+")
        main = str(channel.get("name") or "").lower()
        out = [name for name in out if number.sub("#", name.lower()) != number.sub("#", main) or number.findall(name) == number.findall(main)]
    return [name for name in dict.fromkeys(out) if name]


def _predecessors(names, now):
    """Live dictionary channel -> names of the channels that became it, closed in the last ``OLD_NAMES`` years: older names are
    often those of other channels by now."""
    oldest = str(now.year - OLD_NAMES)
    out = defaultdict(list)
    channels = getattr(names.resolver, "channels", {})
    for channel in channels.values():
        target, hops = channel, 0
        while target and target.get("closed") and hops < 4:
            target, hops = channels.get(target.get("replaced_by")), hops + 1
        if str(channel.get("closed") or "") >= oldest and target and not target.get("closed"):
            out[target["id"]] += [channel.get("name") or ""] + list(channel.get("alt_names") or [])
    return out


# ---- One channel's listings -------------------------------------------------------------------------------------------
def _text(value, limit):
    value = re.sub(r"^[-–·|:\s]+(?=\w)", "", re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip())
    if len(value) <= limit:
        return value
    cut = value[:limit - 1]
    return (cut[:cut.rfind(" ")] if " " in cut[limit // 2:] else cut).rstrip(" ,;:-") + "…"


def listings(programmes, channel_name, start, end):
    """Programmes of one guide channel as ``[start, minutes, title, description]`` in order and never overlapping, from the one on
    at ``start`` to the last that begins before ``end``. [] when they are no real schedule."""
    first, last = int(start.timestamp()), int(end.timestamp())
    rows = {}
    for programme in programmes:
        try:
            begins = int(datetime.fromisoformat(programme["start_utc"]).timestamp())
            ends = int(datetime.fromisoformat(programme["end_utc"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
        title = _text(programme.get("title"), 160)
        if ends <= first or begins >= last or ends <= begins or ends - begins > 86400 or not title or _FILLER.fullmatch(title):
            continue
        about = [_text(programme.get(field), MAX_TEXT) for field in ("subtitle", "description")]
        about = [part for i, part in enumerate(about) if part and part.lower() != title.lower() and part not in about[:i]]
        if len(about) == 2 and about[1].startswith(about[0]):
            about = about[1:]
        row = [begins, ends, title, _text(". ".join(part.rstrip(".") if i == 0 and len(about) > 1 else part
                                                    for i, part in enumerate(about)), MAX_TEXT)]
        if begins not in rows or ends < rows[begins][1]:
            rows[begins] = row
    ordered = []
    for begins in sorted(rows):                           # one programme listed twice, its start some minutes apart
        before = ordered[-1] if ordered else None
        if not (before and rows[begins][2] == before[2] and begins - before[0] < 900 and before[1] > begins + 60):
            ordered.append(rows[begins])
    overlaps = sum(a[1] > b[0] + 60 for a, b in zip(ordered, ordered[1:]))
    if overlaps > 2 and overlaps * 5 > len(ordered):
        return []                                         # two schedules under one guide id
    out = []
    for index, (begins, ends, title, about) in enumerate(ordered):
        if index + 1 < len(ordered):
            ends = min(ends, ordered[index + 1][0])
        minutes = (ends - begins) // 60
        if minutes >= 1:
            out.append([begins, minutes, title] + ([about] if about else []))
    hours = sum(min(row[0] + row[1] * 60, last) - max(row[0], first) for row in out) / 3600
    own = compact(channel_name)
    # One title all day is a marathon when its descriptions differ, and a notice ("Channel closed") when they do not.
    notice = len({row[2] for row in out}) == 1 and len({tuple(row[3:]) for row in out}) < 3
    if len(out) < 3 or hours < 6 or notice or all(compact(row[2]) in own or own in compact(row[2]) for row in out):
        return []
    return out[:MAX_ROWS]


def agreement(one, other):
    """Share of programmes that begin together in the hours both cover, or None when they share too little to tell."""
    low, high = max(one[0][0], other[0][0]), min(one[-1][0], other[-1][0])
    a, b = ([row[0] for row in rows if low <= row[0] <= high] for rows in (one, other))
    if min(len(a), len(b)) < 4:
        return None
    if len(a) > len(b):
        one, other, a, b = other, one, b, a
    times = {start // 60 + shift for start in b for shift in range(-5, 6)}
    # A title shown only a few times may begin up to 20 minutes apart. Not "News" or a cartoon shown all day: those would also
    # agree in a guide that is an hour out.
    titles = [Counter(compact(row[2]) for row in rows) for rows in (one, other)]
    starts = defaultdict(list)
    for row in other:
        starts[compact(row[2])].append(row[0])
    near = {row[0] for row in one if max(count[compact(row[2])] for count in titles) <= 5
            and any(abs(start - row[0]) <= 1200 for start in starts[compact(row[2])])}
    return sum(start // 60 in times or start in near for start in a) / len(a)


AGREES = 0.8


def choose(candidates, agree=agreement):
    """The candidate with the most programmes among those that agree: ``(candidate or None, reason)``.

    ``candidates``: dicts with ``rows``, ``family`` and ``source``. Guides of one publisher count once in a vote."""
    best_first = sorted(candidates, key=lambda c: (-len(c["rows"]), c["source"], c["id"]))
    groups = []
    for candidate in best_first:
        for group in groups:
            value = agree(group[0]["rows"], candidate["rows"])
            if value is None or value >= AGREES:
                group.append(candidate)
                break
        else:
            groups.append([candidate])
    if len(groups) == 1:
        return groups[0][0], "one" if len(candidates) == 1 else "agree"
    votes = sorted(((len({c["family"] for c in group}), -i) for i, group in enumerate(groups)), reverse=True)
    if votes[0][0] > votes[1][0]:
        return groups[-votes[0][1]][0], "majority"
    return None, "contradiction"


def _nearest(candidates, market):
    """A country's own guides; another country's guide ("BBC One UK" in Norway's) only when they do not have the channel."""
    return [c for c in candidates if COUNTRY_BY_SOURCE.get(c["source"]) == market] or candidates


def contradicted(found):
    """{(guide, country)} whose listings others contradict on a quarter or more of at least eight shared channels, without a
    majority to say who is right: what only such a guide says is not used that day."""
    shared, against = Counter(), Counter()
    for (market, _), candidates in found.items():
        candidates = _nearest(candidates, market)
        if len({c["family"] for c in candidates}) < 2:
            continue
        best, _ = choose(candidates)
        for candidate in candidates:
            pair = candidate["source"], market
            shared[pair] += 1
            value = agreement(best["rows"], candidate["rows"]) if best else 0
            against[pair] += value is not None and value < AGREES
    return {pair for pair, count in shared.items() if count >= 8 and against[pair] * 4 >= count}


# ---- The files --------------------------------------------------------------------------------------------------------
def encode(document):
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_BABY = re.compile(r"\bbaby|\bduck ?tv\b|\btoddler", re.I)


def is_baby(channel):
    """Channels for babies matter least (owner, 1 January 2027): titles and times only, and the first to go from a full file."""
    return bool(_BABY.search(channel["names"][0]))


def _fitted(document):
    """Full descriptions for the first 24 hours and short ones after that. The file's bytes within ``MAX_BYTES``: descriptions are shortened
    first, then given for fewer hours; then the channels with the fewest programmes go."""
    begins = datetime.fromisoformat(document["from_utc"].replace("Z", "+00:00")).timestamp()
    for limit, later, hours in TEXT_STEPS if document["market"] in FOCUS else TEXT_STEPS[4:]:
        for channel in document["channels"]:
            baby = is_baby(channel)
            for row in channel["programmes"]:
                if len(row) > 3:
                    most = 0 if baby else limit if row[0] < begins + hours * 3600 else later
                    row[3:] = [_text(row[3], most)] if most else []
        data = encode(document)
        if len(data) <= MAX_BYTES:
            return data, limit, 0
    dropped = 0
    while len(data) > MAX_BYTES and document["channels"]:
        weakest = min(document["channels"], key=lambda channel: (not is_baby(channel), len(channel["programmes"]), channel["service"]))
        document["channels"].remove(weakest)
        dropped += 1
        data = encode(document)
    return data, 0, dropped


def source_names(names_enabled):
    """(guides to read, {guide left out: why}): one of each file, since several entries of the catalogue are the same file."""
    use, left, urls = [], {}, {}
    for name in names_enabled:
        reason = withheld(name)
        url = providers.EPG[name][1] if name in providers.EPG else name
        if reason:
            left[name] = reason
        elif str(name).startswith(_FAST) and name not in _ONLY_THERE:
            left[name] = "a streaming platform's own channels, whose names are also those of other broadcasters' channels"
        elif not COUNTRY_BY_SOURCE.get(name):
            left[name] = "a guide for many countries that does not say which one a channel belongs to"
        elif url in urls:
            left[name] = "the same file as " + urls[url]
        else:
            urls[url] = name
            use.append(name)
    return use, left


def build(guide_names, load, now, *, document=None, aliases=None, rows=(), also=None, stations=()):
    """``({market: (bytes, document)}, report)``. ``load(name)`` returns one stored guide; one is held at a time.

    ``rows``: published service rows (``channels.services``), whose names are accepted spellings as well.
    ``also(name, guide)`` is called with each guide while it is held; it changes nothing here.
    ``stations``: ready entries of US local stations (``us_stations.entries``)."""
    start, end = now.replace(microsecond=0), now.replace(microsecond=0) + WINDOW
    names = Names(document, aliases)
    use, left = source_names(guide_names)
    found, heard, own = defaultdict(list), defaultdict(list), {}
    report = {"guides": {}, "left_out": left, "markets": {}}
    for source_id in use:
        guide = load(source_id) or {}
        if also:
            also(source_id, guide)
        channels = {}
        for channel_id, name in (guide.get("channels") or {}).items():
            name = on_screen(name, COUNTRY_BY_SOURCE.get(source_id))
            identity = identify(source_id, channel_id, name, names)
            later = None if identity else an_hour_later(source_id, channel_id, name, names) or western(source_id, channel_id, name, names)
            if later:
                channels[str(channel_id)] = (later[0], later[1], False)
                if later[1].endswith(WEST) and later[2]:
                    own.setdefault((later[0], later[1][:-len(WEST)]), later[2])
                continue
            if identity:
                channels[str(channel_id)] = identity
            else:
                named = own_name(source_id, channel_id, name, names)
                if named:
                    channels[str(channel_id)] = (named[0], named[1], False)
                    if named[2]:
                        own.setdefault(named[:2], named[2])
        by_channel = defaultdict(list)
        for programme in guide.get("programmes") or []:
            if str(programme.get("channel_id") or "") in channels:
                by_channel[str(programme["channel_id"])].append(programme)
        used = 0
        for channel_id, (market, service, ultra) in channels.items():
            name = on_screen(guide["channels"].get(channel_id) or channel_id, COUNTRY_BY_SOURCE.get(source_id))
            schedule = listings(by_channel.get(channel_id, ()), name, start, end)
            if schedule:
                used += 1
                found[market, service].append({"rows": schedule, "source": source_id, "id": channel_id, "ultra": ultra,
                                               "family": providers.EPG_FAMILY.get(source_id, source_id)})
                heard[market, service].append(named_country(source_id, html.unescape(str(name)), market)[0])
        report["guides"][source_id] = {"channels": len(guide.get("channels") or {}), "identified": len(channels), "with_listings": used}
        del guide, by_channel
    chosen, skipped = {}, defaultdict(Counter)
    doubtful = contradicted(found)
    report["doubtful"] = sorted("%s (%s)" % pair for pair in doubtful)
    for (market, service), candidates in found.items():
        candidates = _nearest(candidates, market)
        best, why = choose(candidates)
        if best and why == "one" and (best["source"], market) in doubtful:
            best, why = None, "only_in_a_doubtful_guide"
        if best is None:
            skipped[market][why] += 1
        else:
            chosen[market, service] = best
    copies = set()
    for (market, service), best in list(chosen.items()):
        twin = chosen.get((market, service[:-4])) if service.endswith("@UHD") else None
        if twin and (agreement(twin["rows"], best["rows"]) or 0) >= 0.9:
            copies.add((market, service[:-4]))           # the plain channel's listings serve the 4K copy
            del chosen[market, service]
    later = {key: chosen.pop(key) for key in list(chosen) if key[1].endswith(PLUS_ONE)}
    west = {(market, service): (market, service[:-len(WEST)]) for market, service in chosen if market == "US" and service.endswith(WEST)}
    spelled = _spell(chosen, names, rows, heard, now, own)
    absent = _spell([plain for plain in west.values() if plain not in chosen], names, rows, heard, now, own)
    for key, plain in west.items():                       # every name of the channel, always with "West" or "Pacific"
        spelled[key] = list(dict.fromkeys((spelled.get(key) or []) + [
            name + word for word in (" West", " Pacific") for name in spelled.get(plain) or absent.get(plain) or () if not re.search(r"\b(?:east|west|pacific)\b", name, re.I)]))[:MAX_NAMES]
        spelled[key] = [name for name in spelled[key] if not re.search(r"\beast\b", name, re.I)]
        if plain in chosen and not hours_behind(chosen[plain]["rows"], chosen[key]["rows"]):
            skipped["US"]["west_not_three_hours_behind"] += 1
            del chosen[key]
    for (market, service), best in later.items():         # "+1" is always part of the name
        plain = service[:-len(PLUS_ONE)]
        if not an_hour_behind((chosen.get((market, plain)) or {}).get("rows"), best["rows"]):
            skipped[market]["plus_one_not_an_hour_behind"] += 1
            continue
        spelled[market, service] = [base + " +1" for base in spelled.get((market, plain)) or ()]
        chosen[market, service] = best
    for market, service in copies:
        spelled[market, service] = spelled.get((market, service), []) + [name + tail for name in spelled.get((market, service), [])[:3]
                                                                         for tail in (" UHD", " 4K")]
    _regions_together(chosen, spelled)
    for market, services in SAME_IN.items():
        for service in services:
            if ("GB", service) in chosen and (market, service) not in chosen:
                chosen[market, service], spelled[market, service] = chosen["GB", service], list(spelled.get(("GB", service)) or ())
    _also_called(chosen, spelled)
    _word_forms(chosen, spelled, names)
    spelled = _one_service_each(spelled)
    files = {}
    for market in sorted({market for market, _ in chosen} | ({"US"} if stations else set())):
        channels, kinds = [], Counter()
        for service in sorted(service for m, service in chosen if m == market):
            accepted = spelled.get((market, service)) or [name for name in SHORT_NAMES.get((service, market), ())]
            if not accepted:
                skipped[market]["no_name_of_its_own"] += 1
                continue
            channels.append({"service": service, "names": accepted,
                             "programmes": [list(row) for row in chosen[market, service]["rows"]]})
        local = list(stations) if market == "US" else []
        channels += local
        if not channels:
            continue
        doc = {"schema": SCHEMA, "market": market, "generated_at": _stamp(now), "from_utc": _stamp(start), "to_utc": _stamp(end),
               "channels": channels}
        data, limit, dropped = _fitted(doc)
        if dropped:
            skipped[market]["file_full"] += dropped
        for channel in doc["channels"]:
            kinds[kind_of(channel, names)] += 1
        files[market] = (data, doc)
        report["markets"][market] = {
            "channels": len(doc["channels"]), "kinds": dict(kinds), "bytes": len(data), "text_limit": limit,
            "programmes": sum(len(channel["programmes"]) for channel in doc["channels"]), "left_out": dict(skipped[market]),
            "sources": dict(Counter(chosen[market, channel["service"]]["source"] if (market, channel["service"]) in chosen
                                    else "us_stations" for channel in doc["channels"]))}
        if local:
            report["markets"][market]["stations"] = len(local)
    return files, report


def _regions_together(chosen, spelled):
    """The English regions of BBC One and ITV1 are read as the national channel (``regional_services``), so a TV asks for that
    one. Where a region's listings begin at the national channel's times, as they do but for the titles of the regional news, its
    names go to the national entry and the regional news is called just that. A region with hours of its own stays apart."""
    for market, service in [key for key in chosen if key[0] == "GB" and key[1] not in REGIONAL_PARENTS]:
        name = next(iter(spelled.get((market, service)) or ()), "")
        main = regional_service(market_key(name, market)) if name else None
        if not main or main == service or main in REGIONAL_PARENTS or (market, main) not in chosen or main not in ("gb.bbc.one", "gb.itv.one"):
            continue
        rows, region = chosen[market, main]["rows"], chosen[market, service]["rows"]
        starts, own = {row[0] for row in rows}, {row[0] for row in region}
        if len(starts & own) < 0.95 * max(len(starts), len(own)):
            continue
        spelled.setdefault((market, main), []).extend(
            [text for text in spelled.pop((market, service)) if text not in spelled.get((market, main), ())])
        del chosen[market, service]
        chosen[market, main] = dict(chosen[market, main], rows=[
            [row[0], row[1], "ITV Regional News"] if row[2].startswith("ITV News London") else row for row in rows])


def _also_called(chosen, spelled):
    """Add ``ALSO_CALLED``; a name that another channel in the same file has is not taken from it."""
    used = defaultdict(set)
    for (market, service), accepted in spelled.items():
        if (market, service) in chosen:
            for name in accepted:
                used[market, reader_key(name)].add(service)
    for market, table in ALSO_CALLED.items():
        for service, others in table.items():
            for copy, tail in ((service, ""), (service + PLUS_ONE, " +1")):
                if (market, copy) in chosen:
                    held = spelled.setdefault((market, copy), [])
                    held += [name + tail for name in others if not used[market, reader_key(name + tail)]]


def word_forms(name, market, *, west=False):
    """Other ways to write a name that say no less: "Invented Nature TV" and "Invented Nature", "Invented Law" and "Invented Law
    Network", "The Invented Channel" and "Invented Channel". A name that would be one word is left alone: "Nature" says too little.
    Only American and Canadian lists add a word. ``west``: the channel has a western feed, so the other one is its "East"."""
    words, out = name.split(), []
    if words and words[-1] in ("TV", "Network"):
        out += [" ".join(words[:-1])] if len(words) > 2 else []
    elif market in ("US", "CA") and len(words) < 4 and not re.search(r"(?i)\b(?:tv|network|channel|international)\b", name):
        out += [name + " TV", name + " Network"]
    if words and words[0] == "The" and len(words) > 2:
        out.append(" ".join(words[1:]))
    return out + ([name + " East"] if west else [])


def _word_forms(chosen, spelled, names):
    """Add ``word_forms`` in the main countries where nobody else has the name: no channel of the file and none in the database."""
    used = defaultdict(set)
    for (market, service), accepted in spelled.items():
        for name in accepted:
            used[market, reader_key(name)].add(service)
    more = defaultdict(set)
    for (market, service) in chosen:
        entry = names.channel(service) if market in FOCUS and "@" not in service else None
        if entry:
            for name in {entry.get("name") or "", *(ALSO_CALLED.get(market, {}).get(service) or ())} - {""}:
                for form in word_forms(name, market, west=any(feed.get("id") == "West" for feed in entry.get("feeds") or ())):
                    if not used[market, reader_key(form)] and not names.anyone(form, entry["id"]):
                        more[market, reader_key(form)].add((service, form))
    for (market, _), found in more.items():
        if len({service for service, _ in found}) == 1:
            service, form = sorted(found)[0]
            spelled.setdefault((market, service), []).append(form)


def short_name_rows():
    """Rows for ``channels.services`` of the PRIVATE feed: readers compare names of three letters or more, services by any."""
    return [{"id": service, "market": market, "names": [market_key(name, market) for name in names]}
            for (service, market), names in SHORT_NAMES.items()]


def an_hour_behind(plain, later):
    """Whether a +1 channel's listings are its main channel's one hour on, for at least six programmes in ten. Without the main
    channel's own listings nobody can tell, so the answer is no."""
    on = {(row[0] + 3600, compact(row[2])) for row in plain or ()}
    return bool(on) and sum((row[0], compact(row[2])) in on for row in later) >= 0.6 * len(later)


def hours_behind(east, west, hours=3):
    """Whether a western feed's listings are its main channel's three hours on, or the same at the same time as live events
    are, for at least six programmes in ten."""
    main = {(row[0], compact(row[2])) for row in east}
    return sum((row[0] - hours * 3600, compact(row[2])) in main or (row[0], compact(row[2])) in main for row in west) >= 0.6 * len(west)


def kind_of(channel, names):
    service = channel["service"]
    for copy in ("@UHD", PLUS_ONE):
        service = service.removesuffix(copy)
    entry = names.channel(service) or {}
    return coverage.genre_of("", channel["names"][0], tuple(entry.get("categories") or ())) or "general"


def _spell(chosen, names, rows, heard, now, own=None):
    """{(market, service): names}. A name must read back as the service, and no other service of the country may claim it."""
    published = defaultdict(list)
    for row in rows or ():
        published[str(row.get("market") or ""), str(row.get("id") or "")] += [str(name) for name in row.get("names") or ()]
    for market, table in SERVICES.items():
        for name, service in table.items():
            published[market, service].append(name)
    before = _predecessors(names, now)
    claims, kept = defaultdict(set), defaultdict(dict)
    for market, service in chosen:
        ultra = service.endswith("@UHD") or is_ultra((names.channel(service) or {}).get("name") or "")
        plain = service[:-4] if service.endswith("@UHD") else service
        if (market, service) in (own or {}):
            text = own[market, service]
            bare = re.sub(r"\s*\([A-Z]{2,5}\)$", "", without_country(text, market))      # "Invented Network (CINV)"
            for shown in dict.fromkeys((text, display(bare, market))):
                if sum(c.isalpha() for c in shown) >= 3:
                    claims[market, compact(shown)].add(service)
                    kept[market, service][compact(shown)] = shown
            continue
        for name in spellings_of(service, market, names, published, heard.get((market, service), ()), before):
            if names.service(name, market) != plain:
                continue
            text = display(name, market)
            if names.service(text, market) != plain and not ultra:
                continue
            for shown in ([re.sub(r"\s+", " ", _ULTRA.sub(" ", text)).strip() + tail for tail in (" UHD", " 4K")] if ultra else [text]):
                claims[market, compact(shown)].add(service)
                kept[market, service].setdefault(compact(shown), shown)
    out = {}
    for (market, service), found in kept.items():
        accepted = [text for key, text in found.items() if len(claims[market, key]) == 1]
        plain = service[:-4] if service.endswith("@UHD") else service
        for main, others in ALSO.get(market, {}).items():
            if compact(main) in found:
                accepted += [text for text in others if compact(text) not in found and len(claims[market, compact(text)]) == 0
                             and names.service(text, market) in (None, plain)]
        if market == "CA":
            accepted += [text for name in list(accepted) for text in with_province(name)
                         if compact(text) not in found and not claims[market, compact(text)] and names.service(text, market) in (None, plain)]
        if market == "GB":                                # "GB News" loses its "GB" in readers that take a country code off first
            accepted += ["UK " + text for text in accepted if re.match(r"GB\s", text)]
        if market == "US" and accepted and not re.search(r"@(?!East)", service):
            accepted += [text + " East" for text in accepted[:4] if not re.search(r"\b(?:east|west|pacific)\b", text, re.I)]   # the national feed
        known = {reader_key(text) for text in accepted}
        for text in list(accepted):
            for other in also_written(text):
                if reader_key(other) not in known and sum(c.isalpha() for c in other) >= 3 and not is_ultra(text):
                    known.add(reader_key(other))
                    accepted.append(other)
        out[market, service] = accepted[:MAX_NAMES]
    return _one_service_each(out)


def _one_service_each(spelled):
    """Without the names that two services of a country share when they are compared as the TV app does."""
    claims = defaultdict(set)
    for (market, service), accepted in spelled.items():
        for name in accepted:
            claims[market, reader_key(name)].add(service)
    return {(market, service): [name for name in accepted if len(claims[market, reader_key(name)]) == 1]
            for (market, service), accepted in spelled.items()}


_STATION = re.compile(r"us\.[a-z]+\.[kw][a-z]{2,5}")


# ---- Keeping and publishing -------------------------------------------------------------------------------------------
def _still_ahead(document, start, end):
    """What a file says about the programmes that begin in this time: names, starts, lengths and titles."""
    first, last = int(start.timestamp()), int(end.timestamp())
    soon = min(last, first + int(STATIONS_SETTLED.total_seconds()))
    return {channel["service"]: (channel["names"], rows) for channel in document.get("channels") or []
            for until in [soon if _STATION.fullmatch(channel["service"]) else last]
            for rows in [[row[:3] for row in channel["programmes"] if first <= row[0] < until]] if rows}


def changed(old, new):
    """Whether ``new`` is worth sending to every TV: something in the next 24 hours is different, or ``old`` is running out. What
    was only added at the far end, or is over, is not. So most days each file is sent once, not at every collection."""
    if not old:
        return True
    start = datetime.fromisoformat(new["from_utc"].replace("Z", "+00:00"))
    if datetime.fromisoformat(old["to_utc"].replace("Z", "+00:00")) - start < MIN_AHEAD:
        return True
    end = start + SETTLED
    return _still_ahead(old, start, end) != _still_ahead(new, start, end)


def save(store, files, report, now):
    """Keep each country's new file when it changed and fewer than ``MAX_VERSIONS`` were made in the last 24 hours."""
    known = set((store.snapshot(REPORT) or {}).get("data", {}).get("markets") or {})
    since = (now - timedelta(hours=24)).isoformat()
    result = Counter()
    for market in sorted(known | set(files)):
        previous = (store.snapshot(SNAPSHOT + market) or {}).get("data") or {}
        made = [stamp for stamp in previous.get("made") or [] if stamp > since]
        if market not in files:
            result["kept"] += 1                          # no guide answered: the last file stays until it runs out
            report["markets"].setdefault(market, {"channels": 0, "state": "not refreshed"})
            continue
        data, document = files[market]
        old = json.loads(previous["json"]) if previous.get("json") else None
        if not changed(old, document):
            result["unchanged"] += 1
        elif len(made) >= MAX_VERSIONS:
            result["waiting"] += 1
        else:
            store.save_snapshot(SNAPSHOT + market, {"json": data.decode("utf-8"), "made": made + [now.isoformat()],
                                                    "to_utc": document["to_utc"], "records": len(document["channels"])})
            result["new"] += 1
    store.save_snapshot(REPORT, dict(report, generated_at=now.isoformat(timespec="seconds"), result=dict(result)))
    return result


def refresh(store, conf, guide_names, now, *, document=None, aliases=None, rows=(), adult=None, stations=()):
    """Build and keep the files after a collection. Never raises: the sports feed does not depend on it.

    ``adult``: an ``adult_guide.Reader``, or None."""
    if not enabled(conf):
        return None
    try:
        files, report = build(guide_names, lambda name: (store.snapshot("epg:" + name) or {}).get("data"), now,
                              document=document, aliases=aliases, rows=rows, also=adult.read if adult else None, stations=stations)
        countries, channels = len(files), sum(row.get("channels", 0) for row in report["markets"].values())
        made = adult.file({pair.partition(" (")[0] for pair in report["doubtful"]}) if adult else None
        if made:
            files[ADULT], report["markets"][ADULT] = made[:2], made[2]
        result = save(store, files, report, now)
        store.job(REPORT, "ok", "%d channels in %d countries; %d files new, %d unchanged, %d waiting (at most %d a day each)" % (
            channels, countries, result["new"], result["unchanged"],
            result["waiting"], MAX_VERSIONS))
        if adult:
            store.job("adult-guide", "failed" if adult.failed else "ok", "%d stations, %d programmes%s" % (
                made[2]["channels"] if made else 0, made[2]["programmes"] if made else 0, "" if made else "; the last file stays"))
        return report
    except Exception as exc:
        LOGGER.exception("Guide listings for the TVs were not refreshed")
        store.job(REPORT, "failed", "Guide listings for the TVs not refreshed (%s); the last files stay" % type(exc).__name__)
        return None


def assets(store, conf, now):
    """``[(market, bytes, number of channels)]`` for the private feed: the kept files that still have hours ahead."""
    if not enabled(conf):
        return []
    out = []
    for market in sorted((store.snapshot(REPORT) or {}).get("data", {}).get("markets") or {}):
        if market == ADULT and not adult_enabled(conf):
            continue
        kept = (store.snapshot(SNAPSHOT + market) or {}).get("data") or {}
        if kept.get("json") and str(kept.get("to_utc") or "") > _stamp(now):
            out.append((market, kept["json"].encode("utf-8"), int(kept.get("records") or 0)))
    return out


assert set(SERVICES) <= set(BARE_MARKET_CODES) | {"BE", "GE"}   # every country a name can be read in
