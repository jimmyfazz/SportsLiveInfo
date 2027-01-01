"""One guide file of adult TV stations for the owner's own TVs (contract 4.11, ``guide_supplement:ADULT``; PRIVATE feed only).

The public dictionary leaves the database's adult rows out, and so do the countries' files. They are read here separately, for this
one file. A station needs no country: operators of many countries list the same one, so every guide already read for the countries'
files is looked through. The rules are those of ``guide_supplement``, and some are stricter, because no country says which feed it is:

* a guide channel counts only under a station's exact name, or with the station's database id. A name that says little ("Invented")
  or that an ordinary channel somewhere also has needs more: the id, the station's own country or the guide's own category;
* a name that two stations could claim goes in neither. A station and its "XXX" sister, and the US and the European one, stay apart;
* guides must agree in their hours as well: the same programmes two hours later are another feed, and then the majority decides;
* one title all day is no schedule.

Titles are never logged or shown; reports have numbers only. Kill switch: config ``publish_adult_guide``.
"""
import csv
import html
import io
import logging
import re
import unicodedata
from collections import Counter, defaultdict

from . import dictionary, guide_supplement as gs, providers
from .guide import COUNTRY_BY_SOURCE, named_country

LOGGER = logging.getLogger("sportsliveinfo")
DIRECTORY = "adult-directory"                             # private snapshot; never part of the channel dictionary
JOB = "adult-guide"

_KIND_WORD = re.compile(r"[\s.]+(?:TV|Channel)\b", re.I)
_EUROPE = re.compile(r"\s+Europe$", re.I)
_XXX = re.compile(r"\s+XXX$", re.I)
_TOO_GENERAL = gs._GENERIC | {"adult", "adults", "erotic", "erotica", "sex", "sexy", "hot", "xxx", "night"}
_TELLING = re.compile(r"xxx|sex|erot|porn", re.I)
_CATEGORY = re.compile(r"xxx|adult|porn|erot|взросл|эрот", re.I)
_SAME, _OFFERED, _ADDED, _SHORTENED = range(4)            # how sure a spelling is, see ``spellings``


# ---- Who the stations are ---------------------------------------------------------------------------------------------
def directory(channels_csv):
    """The database's adult stations, and which of their names a live channel of another kind has too, in any country."""
    stations, others = [], []
    for row in csv.DictReader(io.StringIO(channels_csv)):
        if not row.get("id") or row.get("closed"):
            continue
        kinds = dictionary._split(row.get("categories"))
        entry = {"id": row["id"], "name": row.get("name") or "", "country": row.get("country") or ""}
        if dictionary._split(row.get("alt_names")):
            entry["alt_names"] = dictionary._split(row.get("alt_names"))
        # The mark alone is not enough: music, film and children's channels have it too.
        adult = "xxx" in kinds or row.get("is_nsfw") == "TRUE" and not kinds
        (stations if adult else others).append(entry)
    claimed = {key for station in stations for key in spellings(station)}
    shared = set()
    for entry in others:
        for name in [entry["name"]] + entry.get("alt_names", []):
            shared |= {gs.reader_key(name), gs.reader_key(_KIND_WORD.sub("", name))} & claimed
    return {"stations": sorted(stations, key=lambda s: s["id"]), "shared": sorted(shared)}


def spellings(station):
    """{name as the TV app compares it: (how sure, name)} of one station, its own name first.

    ``_SAME``: a name the database gives. ``_OFFERED``: with or without "TV" or "Channel", or without "Europe". ``_ADDED``: with
    "Europe" (European stations only) or "XXX". ``_SHORTENED``: without "XXX", which may be another station."""
    out = {}

    def add(sure, text):
        words, _ = gs.reader_words(text)
        if sum(c.isalnum() for c in "".join(words)) < 3 or sure and len(words) == 1 and words[0] in _TOO_GENERAL:
            return
        key = gs.reader_key(text)
        if key not in out or sure < out[key][0]:
            out[key] = sure, text
    for name in [station["name"]] + station.get("alt_names", []):
        name = re.sub(r"\s+", " ", gs._QUALITY.sub("", name)).strip()
        add(_SAME, name)
        if gs.is_ultra(name):
            continue
        for text in gs.also_written(name):
            add(_SAME, text)
        european = bool(_EUROPE.search(name))
        name = _EUROPE.sub("", name)
        short = _KIND_WORD.sub("", name)                  # "Invented TV Gold" is also "Invented Gold"
        forms = [name, short]
        last = gs.reader_words(name)[0][-1:]
        if _XXX.search(name):
            add(_SHORTENED, _XXX.sub("", name))
        elif not re.search(r"\d$", name) and (short == name or _KIND_WORD.search(name).end() == len(name)):
            forms += [short + " TV", short + " Channel"]
        for text in forms:
            add(_OFFERED, text)
            if european:
                add(_OFFERED, text + " Europe")
            elif station.get("country") in dictionary.EUROPE and not set(last) & gs._OTHER_COUNTRIES and not last[0].isdigit():
                add(_ADDED, text + " Europe")
            if not _XXX.search(name) and not last[0].isdigit():
                add(_ADDED, text + " XXX")
    return out


class Stations:
    def __init__(self, found):
        self.by_id = {station["id"]: station for station in found.get("stations") or ()}
        self.shared = set(found.get("shared") or ())
        self.spelled = {sid: spellings(station) for sid, station in self.by_id.items()}
        self.claims = defaultdict(dict)
        for sid, names in self.spelled.items():
            for key, (sure, _) in names.items():
                self.claims[key][sid] = sure

    def likely(self, key):
        """The stations that could well have this name."""
        return {sid for sid, sure in self.claims.get(key, {}).items() if sure <= _OFFERED}

    def owner(self, key):
        """The one station a name belongs to, or None when two could claim it."""
        found = self.likely(key) or set(self.claims.get(key, ()))
        return next(iter(found)) if len(found) == 1 else None

    def identify(self, source_id, channel_id, name, categories, ordinary=()):
        """The station of one guide channel, or None. ``categories()``: whether the guide itself calls its programmes adult.
        ``ordinary``: ids of channels that are something else."""
        channel_id, name = str(channel_id or ""), html.unescape(str(name or "")).strip()
        base, _, feed = channel_id.partition("@")
        home = COUNTRY_BY_SOURCE.get(source_id)
        if name == channel_id:                            # the guide shows its id instead of a name
            name = self.by_id[base]["name"] if base in self.by_id else re.sub(r"\.[a-z]{2}$", "", base)
        name = named_country(source_id, name, home)[0]
        if gs.is_later(name) or gs.is_later(channel_id.replace(".", " ")) or not dictionary._MAIN_FEED.fullmatch(feed) \
                or re.search(r"(?:UHD|4K)(?![a-z])", channel_id) and not gs.is_ultra(name):
            return None
        key = gs.reader_key(name)
        if base in self.by_id:                            # the id says it; the name must not say something else
            (words, ultra), own = gs.reader_words(name), [gs.reader_words(text) for text in
                                                          [self.by_id[base]["name"]] + self.by_id[base].get("alt_names", [])]
            agrees = key in self.spelled[base] or words and any(set(words) <= set(w) and ultra == u for w, u in own)
            return base if agrees else None
        sid = self.owner(key)
        if not sid or base in ordinary or self.claims[key][sid] > _OFFERED:
            return None
        sure, text = self.spelled[sid][key]
        if key not in self.shared:
            if _TELLING.search(text) or sure == _SAME and len(gs.reader_words(text)[0]) > 1 \
                    or self.by_id[sid].get("country") in dictionary.MARKET_COUNTRIES.get(home, ()):
                return sid
        return sid if categories() else None

    def names(self, published):
        """{station: names} for the stations in the file."""
        out = {sid: {key: text for key, (_, text) in sorted(self.spelled[sid].items(), key=lambda item: item[1][0])
                     if self.owner(key) == sid} for sid in published}
        # The TV app takes a last "XXX" off when it finds nothing. So a name whose "XXX" sister is not in the file is left out:
        # the sister would get the plain station's programmes.
        present = {key for names in out.values() for key in names}
        return {sid: [text for text in names.values()
                      if gs.reader_key(text + " XXX") in present or not self.likely(gs.reader_key(text + " XXX")) - {sid}][:gs.MAX_NAMES]
                for sid, names in out.items()}


# ---- Their listings ---------------------------------------------------------------------------------------------------
def says_adult(programmes):
    """Whether a guide files at least a fifth of a channel's programmes under an adult category."""
    def adult(programme):
        text = unicodedata.normalize("NFKD", " ".join(programme.get("categories") or ()))
        return bool(_CATEGORY.search("".join(c for c in text if not unicodedata.combining(c))))
    return bool(programmes) and 5 * sum(map(adult, programmes)) >= len(programmes)


def repeated(rows, names):
    """Whether a "schedule" is one title over and over, or little besides the station's own name."""
    titles = Counter(gs.compact(row[2]) or row[2] for row in rows)
    own = {gs.compact(name) for name in names}
    return len(set(titles) - own) < 3 or 4 * max(titles.values()) >= 3 * len(rows)


def same_hours(one, other):
    """1.0 when two guides have one feed at the same hours, else 0.0, also when that cannot be told. Programmes often begin on the
    hour, so starts alone do not tell a feed from its copy an hour later: titles do, or starts that fit at no other hour."""
    low, high = max(one[0][0], other[0][0]), min(one[-1][0], other[-1][0])
    one, other = ([(row[0] // 60, gs.compact(row[2])) for row in rows if low <= row[0] <= high] for rows in (one, other))
    if min(len(one), len(other)) < 4:
        return 0.0
    if len(one) > len(other):
        one, other = other, one
    starts, titled = {start for start, _ in other}, set(other)

    def share(hours, titles):
        def there(start, title):
            return any(((at, title) in titled) if titles else at in starts for at in range(start + hours * 60 - 5, start + hours * 60 + 6))
        return sum(there(*row) for row in one) / len(one)
    others = [hours for hours in range(-12, 13) if hours]
    now, elsewhere = share(0, True), max(share(hours, True) for hours in others)
    if max(now, elsewhere) >= 0.5:
        return float(now >= elsewhere)
    return float(share(0, False) >= gs.AGREES > max(share(hours, False) for hours in others))


class Reader:
    """Looks through each guide while the countries' files are made, then makes the one file. It never raises."""

    def __init__(self, found, now, ordinary=()):
        self.stations, self.ordinary = Stations(found), ordinary
        self.start = now.replace(microsecond=0)
        self.end = self.start + gs.WINDOW
        self.found, self.failed = defaultdict(list), ""

    def _safely(self, work, *args):
        try:
            return work(*args)
        except Exception as exc:                          # the type only: a message could hold a title
            self.failed = type(exc).__name__
            LOGGER.error("The guide file of adult stations was not made (%s)", self.failed)

    def read(self, source_id, guide):
        if not self.failed:
            self._safely(self._read, source_id, guide)

    def _read(self, source_id, guide):
        by_channel = defaultdict(list)
        channels = guide.get("channels") or {}
        wanted = {str(cid) for cid, name in channels.items()
                  if self.stations.identify(source_id, cid, name, lambda: True, self.ordinary)}
        if not wanted:
            return
        for programme in guide.get("programmes") or ():
            if str(programme.get("channel_id") or "") in wanted:
                by_channel[str(programme["channel_id"])].append(programme)
        for cid, name in channels.items():
            programmes = by_channel.get(str(cid))
            sid = programmes and self.stations.identify(source_id, cid, name, lambda: says_adult(programmes), self.ordinary)
            rows = gs.listings(programmes, name, self.start, self.end) if sid else []
            if rows and not repeated(rows, [name, self.stations.by_id[sid]["name"]]):
                self.found[sid].append({"rows": rows, "source": source_id, "id": str(cid),
                                        "family": providers.EPG_FAMILY.get(source_id, source_id)})

    def file(self, doubtful=()):
        """``(bytes, document, report row)`` or None. ``doubtful``: guides that others contradict too often to be believed alone."""
        return None if self.failed else self._safely(self._file, doubtful)

    def _file(self, doubtful):
        chosen, left = {}, Counter()
        for sid, candidates in self.found.items():
            best, why = gs.choose(candidates, same_hours)
            if best and why == "one" and best["source"] in doubtful:
                best, why = None, "only_in_a_doubtful_guide"
            if best:
                chosen[sid] = best
            else:
                left[why] += 1
        names = self.stations.names(chosen)
        left["no_name_of_its_own"] += sum(not names[sid] for sid in chosen)
        channels = [{"service": sid, "names": names[sid], "programmes": [list(row) for row in chosen[sid]["rows"]]}
                    for sid in sorted(chosen) if names[sid]]
        if not channels:
            return None
        document = {"schema": gs.SCHEMA, "market": gs.ADULT, "generated_at": gs._stamp(self.start), "from_utc": gs._stamp(self.start),
                    "to_utc": gs._stamp(self.end), "channels": channels}
        data, limit, dropped = gs._fitted(document)
        left["file_full"] += dropped
        return data, document, {
            "channels": len(document["channels"]), "bytes": len(data), "text_limit": limit,
            "programmes": sum(len(channel["programmes"]) for channel in document["channels"]), "left_out": dict(+left),
            "sources": dict(Counter(chosen[channel["service"]]["source"] for channel in document["channels"]))}


def reader(store, conf, now, document=None):
    """The reader for one collection, or None: switched off, or the database has not been read yet."""
    found = (store.snapshot(DIRECTORY) or {}).get("data") if gs.adult_enabled(conf) else None
    if not found or not found.get("stations"):
        return None
    ordinary = {channel["id"] for channel in (document or {}).get("channels") or ()}
    return Reader(found, now, ordinary)
