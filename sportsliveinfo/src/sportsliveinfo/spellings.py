"""Published spellings of channels that have no curated service (contract 4.0c, since 0.3.62).

A TV finds a linked channel by reading the playlist's own name: first against ``channels.services``, then by joining the
name's letters into a database id. The second step misses every channel whose id is not spelled like its name ("Fox
Sports 1" is ``FS1.us``) and every regional id (``DAZN1.uk@Germany``). SportsLiveInfo knows those names already, so it
publishes them as further ``services`` rows.

Every spelling comes from the public-domain channel database, never from an owner's playlist, and is published only when
the dictionary reads it back as that one channel in the channel's own market. A spelling that two channels of a market
could claim is left out.
"""
import re
from collections import defaultdict

from . import dictionary
from .guide import SERVICES, normalized_name

MAX_ROWS = 4000
MAX_NAMES = 12
_PLAIN_METHOD = re.compile(r"(?:(?:alias|plural|sport_word|implicit_1|market_suffix):)*(?:exact|decoration)(?::plain_not_4k)?")
# The feed id the database uses for "this channel in that country", by market.
REGION_OF_MARKET = {"DE": "germany", "ES": "spain", "PT": "portugal", "FR": "france", "IT": "italy", "NL": "netherlands",
                    "BE": "belgium", "PL": "poland", "SE": "sweden", "NO": "norway", "DK": "denmark", "FI": "finland",
                    "AT": "austria", "CH": "switzerland"}


# Readers also look a name up in every market at once when a "LIVE | …" section states no country, and use it when one
# market has it. A curated name of another market, or the start of one ("tnt sports" and "tnt sports 1"), must keep that
# reading, so such a spelling is published without its spaces: readers use that form only where the country is known.
_CURATED = [(market, name) for market, table in SERVICES.items() for name in table]


def _sport_forms(name):
    return [name, re.sub(r"\bsports\b", "sport", name), re.sub(r"\bsport\b", "sports", name)]


def _written(name, market):
    """``name`` as it is published for ``market``, or None when it cannot be told from another market's own channel."""
    forms = set(_sport_forms(name))
    if any(other != market and any(known == form or known.startswith(form + " ") for form in forms) for other, known in _CURATED):
        return compact(name) if " " in name or len(name) < 5 else None
    return name


def compact(name):
    return name.replace(" ", "")


def _joined(name, market):
    """The database id a TV makes from a name on its own (``SliServices.databaseIdOf``), or None for a short name."""
    letters = re.sub(r"[^a-z0-9]", "", name)
    return None if len(letters) < 4 else letters + "." + ("uk" if market == "GB" else market.lower())


def market_of_country(country):
    """The feed market a database country is, or None for countries read only as part of a region ("AR | …")."""
    market = "GB" if country == "UK" else country
    countries = dictionary.MARKET_COUNTRIES.get(market) or []
    return market if countries[:1] == [country] else None


def _id_letters(channel):
    return re.sub(r"[^a-z0-9]", "", channel["id"].partition(".")[0].lower())


def _candidates(channel):
    """The names a playlist may write for ``channel``: the database's own, and the id's own letters."""
    out = []
    for name in [channel.get("name") or ""] + list(channel.get("alt_names") or []):
        name = name.lower()
        forms = _sport_forms(name)
        if name and not re.search(r"\d", name):
            forms.append(name + " 1")                      # read back only where the market has a "… 2" as well
        out += [form for form in forms if form and form not in out]
    return out + ([_id_letters(channel)] if _id_letters(channel) not in out else [])


_COUNTRY_WORDS = {"US": ("usa", "us"), "CA": ("canada",), "UK": ("uk",), "FR": ("france",), "DE": ("deutschland", "germany"),
                  "ES": ("espana",), "IT": ("italia",), "AU": ("australia",), "PK": ("pakistan",), "TR": ("turk", "turkiye")}
_ULTRA = re.compile(r"\b(?:4k|uhd)\b")


def _generic(channels):
    """``f(name, channel)``: a former or short name that says a brand, not one channel.

    "TSN" is an alternative name of one TSN channel and the start of six others; "ESPN" was once a name of today's TNT
    Sports 4, but is another country's channel. A channel's present name is never generic."""
    starts = defaultdict(set)
    for channel in channels:
        if not channel.get("closed"):
            for name in [channel.get("name") or ""] + list(channel.get("alt_names") or []):
                words = normalized_name(name).split()
                for size in range(1, len(words)):
                    starts[channel.get("country"), " ".join(words[:size])].add(channel["id"])

    def generic(name, channel, market):
        own = normalized_name(channel.get("name") or "")
        country = _COUNTRY_WORDS.get(channel.get("country"), ())
        if name in _sport_forms(own) or any(own in _sport_forms(name + " " + word) for word in country):
            return False                                     # "beIN Sports" in the United States is "beIN Sports USA"
        # "Sky Bundesliga" starts only the numbered channels that "Sky Sport Bundesliga" starts too: it says as much.
        others = starts.get((channel.get("country"), name), set()) - starts.get((channel.get("country"), own), set())
        return (len(others - {channel["id"]}) > 1
                or any(known == name and other != market for other, known in _CURATED)
                or any(known.startswith(name + " ") and other == market and known[len(name) + 1:].isdigit()
                       for other, known in _CURATED))
    return generic


def _markets(channel):
    """``[(market, region or None)]``: the channel's home market, and those with a feed of their own ("@Germany")."""
    home = market_of_country(channel.get("country"))
    out = [(home, None)] if home else []
    feeds = {re.sub(r"(?:hd|sd)$", "", str(feed.get("id") or "").lower()) for feed in channel.get("feeds") or []}
    return out + [(market, region) for market, region in REGION_OF_MARKET.items() if region in feeds and market != home]


def service_rows(document, aliases=None, linked=()):
    """``[{"id", "market", "names", "label"}]`` for the open sports channels of ``document`` and any other channel in ``linked``.

    ``aliases`` is dictionary id -> service id: links use the service id, so its row carries the names. A name the curated
    services, their aliases or the regional rules already read as another service is never published here."""
    channels = (document or {}).get("channels") or []
    if not channels:
        return []
    aliases, resolver, generic = aliases or {}, dictionary.Resolver(document), _generic(channels)
    known = {compact(name) for _, name in _CURATED}
    wanted = {str(cid).partition("@")[0] for cid in linked}
    claims = defaultdict(set)                                # (market, name without spaces) -> service ids
    spelled = defaultdict(list)                              # (service id, market) -> names
    labels = {}
    for channel in channels:
        if channel.get("closed") or not ("sports" in (channel.get("categories") or ()) or channel["id"] in wanted):
            continue
        # A TV that reads any name of a service stops joining letters into its id, so a published row includes the id's own.
        letters = _id_letters(channel)
        for market, region in _markets(channel):
            for text in _candidates(channel):
                key = dictionary.market_key(text, market)
                if len(key) < 3 or not re.search(r"[a-z]", key) or (_ULTRA.search(text) and not _ULTRA.search(key)):
                    continue                                 # "TSN 4K" is read as "TSN", which is not that channel
                hit = resolver.resolve(key, market)
                if hit is None and region is None and text == letters and key not in known:
                    hit = {"ids": [(channel["id"], None)], "method": "exact", "confidence": "high"}
                identity = dictionary.service_identity(hit)
                if not identity or identity.partition("@")[0] != channel["id"]:
                    continue
                feed = identity.partition("@")[2].lower()
                if feed != (region or ""):
                    continue
                if text != letters and generic(key, channel, market):
                    continue
                plain = _PLAIN_METHOD.fullmatch(hit["method"])
                if not plain and not (region and hit["method"] in ("broadcast_area", "sport_word:broadcast_area",
                                                                   "implicit_1:broadcast_area")):
                    continue
                service = str(aliases.get(identity, identity))
                labels.setdefault(service, str(channel.get("name") or "")[:80])
                claims[market, compact(key)].add(service)
                curated = dictionary.registry_service(key, market)
                if curated:
                    claims[market, compact(key)].add(curated)
                elif key not in spelled[service, market]:
                    spelled[service, market].append(key)
    rows = {}
    for (service, market), names in sorted(spelled.items()):
        kept = {}
        for name in names:
            written = _written(name, market) if len(claims[market, compact(name)]) == 1 else None
            if written:
                kept.setdefault(compact(name), written)      # readers compare names without spaces as well
        names = list(kept.values())[:MAX_NAMES]
        if all(_joined(name, market) == service.lower() for name in names):
            continue                                         # nothing to add: the TV reads the id from the name itself
        if service not in rows or len(names) > len(rows[service]["names"]):
            rows[service] = {"id": service, "market": market, "names": names, "label": labels[service]}
    return [rows[service] for service in sorted(rows)][:MAX_ROWS]


def merged(services, rows):
    """``services`` (id -> published row) with ``rows`` added. A curated row keeps its market and its own names first."""
    taken = {(row["market"], compact(name)): row["id"] for row in services.values() for name in row["names"]}
    out = {cid: dict(row, names=list(row["names"])) for cid, row in services.items()}
    for row in rows or ():
        cid, market = str(row["id"]), str(row["market"])
        names = [str(name) for name in row["names"] if taken.get((market, compact(str(name))), cid) == cid]
        if cid in out:
            if out[cid]["market"] == market:
                out[cid]["names"] += [name for name in names if name not in out[cid]["names"]]
        elif names:
            out[cid] = dict({"id": cid, "market": market, "names": names},
                            **({"label": str(row["label"])} if row.get("label") else {}))
        for name in names:
            taken.setdefault((market, compact(name)), cid)
    return out
