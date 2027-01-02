"""Listings of America's local stations, each under its own call sign (contract 4.11, ``guide_supplement:US``; PRIVATE feed only).

One free guide (EPG Share, the family whose terms are recorded in docs/RIGHTS_RECORD.md section 4a) lists every station apart, with
the call sign in its id: "KAAA-DT.us_locals1". Channel lists write "ABC 7 (KAAA) Inventown". Two things must hold before a station
gets its listings, because a wrong guide is worse than none:

* the call sign is the same, letter by letter. Another city's station is never used, nor a station's second channel ("KAAA-DT2");
* the station's own schedule shows that it carries the network the name states. Stations change networks, and lists often name the
  network of a second channel. A schedule shows a network when it has the programmes, at the hours, of the stations known to carry it,
  or programmes that only such stations have, or nearly all of the few programmes that every one of them has (a large station
  shows mostly its own news). What cannot be shown is left out.

The TVs find a station with the name rules the feed already has (``channels.aliases`` and ``channels.services``), so they need no
update. The guide is large, so it is read in pieces at most once a day and only main channels are kept.
Kill switch: config ``publish_us_stations`` (needs ``publish_guide_supplement`` and the private feed).
"""
import gzip
import html
import io
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from . import guide_supplement as gs, providers

LOGGER = logging.getLogger("sportsliveinfo")
URL = "https://epgshare01.online/epgshare01/epg_ripper_US_LOCALS1.xml.gz"
SNAPSHOT = "us-stations"
JOB = "us-stations"
MAX_DOWNLOAD = 100_000_000                  # 62.6 MB on 2 January 2027
MAX_EXPANDED = 900_000_000                  # 539 MB; never held at once
DEADLINE = 420                              # seconds for the download
READ_EVERY = timedelta(hours=20)            # the guide reaches four days ahead
KEEP = timedelta(hours=60)
PROOF = 2                                   # raise it when ``carried`` changes: the guide is then read again at once
FINGERPRINT_STATIONS = 20                   # fewer stations of a network do not show what all of them have
AHEAD = timedelta(hours=20)                 # of each station in a file: collections are at most 11 hours apart
# Database channel -> how a channel list writes the network.
NETWORKS = {"ABC.us": "abc", "NBC.us": "nbc", "CBS.us": "cbs", "Fox.us": "fox", "TheCW.us": "cw", "TheCWPlus.us": "cw",
            "PBS.us": "pbs", "Telemundo.us": "telemundo", "Univision.us": "univision"}
# Others that main channels carry. They only help to tell the networks apart and are not published.
_OTHERS = {"MNT.us": "mytv", "UniMas.us": "unimas", "IONTV.us": "ion", "MeTV.us": "metv"}
_ID = re.compile(r"([KW][A-Z]{2,3})(?:-(DT|D|TV|LD|LP|CD|CA))?1?\.us_locals1")
_FEED = re.compile(r"([KW][A-Z]{2,3}?)(DT|TV|LD|LP|CD|CA)?1?")
_LOW = {"LD": "LD", "LP": "LD", "CD": "CD", "CA": "CD"}
_PROGRAMME = re.compile(r"<programme\s([^>]*)>(.*?)</programme>", re.S)
_ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')
_TITLE = re.compile(r"<title[^>]*>([^<]*)</title>")
_TIME = re.compile(r"(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\d\d(?:\s*([+-])(\d\d)(\d\d))?")
_NETWORK_WORDS = "|".join(sorted(set(NETWORKS.values())))
# Applied to the normalised name, as the feed's other aliases are. Only numbers may stand between the network and the call sign.
_RULE = (r"^(?:the |ca )?(%s)[ \d./-]*\(([kw][a-z]{2,3})%%s1?(?: ?- [^()]*|(?: ?-| )(?!(?:ld|lp|cd|ca|dt|tv|d)\d*\b)[a-z][^()]*)?\)"
         r"(?!.*\b(?:\d+\.[2-9]|dt ?[2-9])).*$" % _NETWORK_WORDS)
# "Inventown, XX KAAA ABC 7": the city first, and nothing after the channel's number.
_CITY_RULE = r"^[a-z][a-z .'/-]*, ?(?:[a-z]{2} )?([kw][a-z]{2,3})(?:-?(?:dt|tv))?1? (%s)(?: \d{1,2})?$" % _NETWORK_WORDS
RULES = [(_RULE % "(?:[ -]?(?:dt|tv))?", r"\1 \2"), (_RULE % "[ -]?(?:ld|lp)", r"\1 \2 ld"), (_RULE % "[ -]?(?:cd|ca)", r"\1 \2 cd"),
         (_CITY_RULE, r"\2 \1")]


def enabled(conf):
    return gs.enabled(conf) and conf.get("publish_us_stations", True) is True


# ---- Reading the guide -------------------------------------------------------------------------------------------------
def _seconds(text, seen):
    if text not in seen:
        found = _TIME.match(text)
        if not found:
            seen[text] = None
        else:
            year, month, day, hour, minute = (int(part) for part in found.groups()[:5])
            try:
                at = int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())
                away = (int(found.group(7)) * 60 + int(found.group(8))) * 60 if found.group(6) else 0
                seen[text] = at - away if found.group(6) == "+" else at + away
            except ValueError:
                seen[text] = None
    return seen[text]


def read(stream, start, end, max_expanded=MAX_EXPANDED, piece=4 << 20):
    """``{call sign: [[start, minutes, title]]}`` of every station's main channel; low-power stations end in "LD" or "CD".

    ``stream`` is the unpacked guide. It is searched piece by piece, so nothing is ever expanded as an XML parser would."""
    text, total, seen, rows = "", 0, {}, defaultdict(dict)
    decoder = io.TextIOWrapper(stream, encoding="utf-8", errors="replace")
    first, last = int(start.timestamp()), int(end.timestamp())
    signs = {}
    while True:
        more = decoder.read(piece)
        if not more:
            break
        total += len(more)
        if total > max_expanded:
            raise ValueError("the guide of US stations is larger than allowed")
        text += more
        done = 0
        for found in _PROGRAMME.finditer(text):
            done = found.end()
            said = dict(_ATTRIBUTE.findall(found.group(1)))
            channel = said.get("channel") or ""
            if channel not in signs:
                match = _ID.fullmatch(channel)
                signs[channel] = match.group(1) + _LOW.get(match.group(2), "") if match else None
            sign = signs[channel]
            if not sign:
                continue
            begins, ends = _seconds(said.get("start") or "", seen), _seconds(said.get("stop") or "", seen)
            if begins is None or ends is None or ends <= first or begins >= last or not 0 < ends - begins <= 86400:
                continue
            title = _TITLE.search(found.group(2))
            title = re.sub(r"\s+", " ", html.unescape(title.group(1))).strip()[:100] if title else ""
            if title and not gs._FILLER.fullmatch(title):
                rows[sign].setdefault((channel, begins), [begins, (ends - begins) // 60, title])
        text = text[done:]
        if len(text) > 4 * piece:                         # no programme ends in all that: not a guide
            raise ValueError("the guide of US stations is damaged")
    out = {}
    for sign, found in rows.items():
        channels = {channel for channel, _ in found}
        ordered = []
        for row in sorted(found.values()) if len(channels) == 1 else ():      # two channels under one call sign: neither
            if row[1] and (not ordered or ordered[-1][0] + ordered[-1][1] * 60 <= row[0]):
                ordered.append(row)
        if len(ordered) >= 10:
            out[sign] = ordered
    return out


# ---- Which network a station carries -----------------------------------------------------------------------------------
def claims(document):
    """``{call sign: networks}`` the public channel database gives a station."""
    out = defaultdict(set)
    for channel in (document or {}).get("channels") or ():
        network = NETWORKS.get(channel.get("id")) or _OTHERS.get(channel.get("id"))
        for feed in (channel.get("feeds") or ()) if network else ():
            found = _FEED.fullmatch(str(feed.get("id") or ""))
            if found and len(found.group(1)) > 2:
                out[found.group(1) + _LOW.get(found.group(2), "")].add(network)
    return out


def carried(stations, claimed):
    """``{call sign: network}`` for the stations whose own schedule shows it."""
    members = defaultdict(list)
    for sign, networks in claimed.items():
        if sign in stations:
            for network in networks:
                members[network].append(sign)
    # First: the same programmes at the same hours as the network's other stations.
    surely = {}
    for network, signs in members.items():
        if len(signs) < 5:
            continue
        common = Counter((row[0], row[2]) for sign in signs for row in stations[sign])
        needed = max(4, len(signs) * 0.05)
        for sign in signs:
            share = sum(common[row[0], row[2]] >= needed for row in stations[sign]) / len(stations[sign])
            if share >= 0.3 and share > surely.get(sign, ("", 0))[1]:
                surely[sign] = network, share
    surely = {sign: network for sign, (network, _) in surely.items()}
    # Then: programmes that, among those, only one network's stations have.
    size, shown = Counter(surely.values()), defaultdict(Counter)
    for sign, network in surely.items():
        for title in {row[2].lower() for row in stations[sign]}:
            shown[title][network] += 1
    telling = {}
    for title, found in shown.items():
        network, number = found.most_common(1)[0]
        others = max([count / size[other] for other, count in found.items() if other != network] or [0])
        if number >= 5 and number / size[network] >= 0.05 and others <= number / size[network] / 5:
            telling[title] = network
    out = {}
    for sign, rows in stations.items():
        found = Counter(telling[row[2].lower()] for row in rows if row[2].lower() in telling).most_common(2)
        network, most = found[0] if found else (surely.get(sign), 0)
        second = found[1][1] if len(found) > 1 else 0
        known = network in claimed.get(sign, ())
        if most >= 10 and most >= 4 * second or known and (most >= 8 and most >= 2 * second or most >= 4 and most >= 4 * second
                                                           or most >= 2 and not second) or network and surely.get(sign) == network:
            out[sign] = network
    out.update(_by_fingerprint({sign: {row[2].lower() for row in rows} for sign, rows in stations.items()}, out, claimed))
    return out


def _by_fingerprint(titles, known, claimed):
    """Stations told by the few programmes that (nearly) every station of one network has and hardly any of another.

    Measured on the guide of 2 January 2027 with half of the known stations hidden: nine in ten recognised, none wrongly."""
    members = defaultdict(list)
    for sign, network in known.items():
        if network in claimed.get(sign, ()):
            members[network].append(sign)
    members = {network: signs for network, signs in members.items() if len(signs) >= FINGERPRINT_STATIONS}
    shown = {network: Counter(title for sign in signs for title in titles[sign]) for network, signs in members.items()}
    marks = {network: {title for title, count in shown[network].items() if count >= 0.9 * len(signs)
                       and all(shown[other][title] <= 0.05 * len(members[other]) for other in members if other != network)}
             for network, signs in members.items()}
    marks = {network: found for network, found in marks.items() if len(found) >= 3}
    out = {}
    for sign, has in titles.items():
        shares = sorted(((len(found & has) / len(found), network) for network, found in marks.items()), reverse=True)
        if shares and shares[0][0] >= 0.7 and (len(shares) < 2 or shares[1][0] <= 0.34):
            network = shares[0][1]
            if network in claimed.get(sign, ()) or len(marks[network]) >= 5:       # a few marks need the database as well
                out[sign] = network
    return out


# ---- Keeping and publishing --------------------------------------------------------------------------------------------
def service_of(network, sign):
    return "us.%s.%s" % (network, sign.lower())


def refresh(store, conf, now, document, *, fetch=None):
    """Read the guide when it is due. Never raises: the last stations stay until their listings run out."""
    if not enabled(conf):
        return None
    try:
        held = (store.snapshot(SNAPSHOT) or {}).get("data") or {}
        if held.get("read_at") and held.get("proof") == PROOF and now - datetime.fromisoformat(held["read_at"]) < READ_EVERY:
            return "fresh"
        if not claims(document):
            store.job(JOB, "failed", "Waiting for the channel database")
            return None
        with providers.deadline_scope(DEADLINE, request=DEADLINE):
            raw = (fetch or providers.fetch)(URL, max_bytes=MAX_DOWNLOAD)
        start = now.replace(microsecond=0)
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as unpacked:
            stations = read(unpacked, start, start + KEEP)
        del raw
        networks = carried(stations, claims(document))
        kept = {sign: {"network": network, "rows": stations[sign]} for sign, network in sorted(networks.items())
                if network in NETWORKS.values()}
        if len(kept) < max(20, len(held.get("stations") or ()) / 2):
            raise ValueError("too few stations")
        store.save_snapshot(SNAPSHOT, {"read_at": now.isoformat(timespec="seconds"), "proof": PROOF, "stations": kept, "listed": sorted(stations)})
        store.job(JOB, "ok", "%d stations with listings of their own, of %d in the guide" % (len(kept), len(stations)))
        return "ok"
    except Exception as exc:
        LOGGER.warning("The guide of US stations was not read (%s)", type(exc).__name__)
        store.job(JOB, "failed", "US stations not refreshed (%s); the last listings stay" % type(exc).__name__)
        return None


def _names(sign, network, listed):
    """How the rules above write a station."""
    base, low = (sign[:-2], sign[-2:].lower()) if len(sign) > 4 and sign[-2:] in ("LD", "CD") else (sign, "")
    if not low and len(sign) == 5:                        # "WHOLD": three letters and "LD"
        base, low = sign[:3], sign[3:].lower()
    plain = "%s %s" % (network, base.lower())
    if not low:
        return [plain]
    alone = not any(other in listed for other in (base, base + "LD", base + "CD") if other != sign)
    return ["%s %s" % (plain, low)] + ([plain] if alone else [])


def _held(store, conf):
    return ((store.snapshot(SNAPSHOT) or {}).get("data") or {}) if enabled(conf) else {}


def _label(network, sign):
    """"KAASLD" -> "FOX (KAAS-LD)"."""
    base = _names(sign, network, {sign, sign[:-2]})[0].split()[1:]
    return "%s (%s)" % (network.upper() if len(network) < 4 else network.title(), "-".join(base).upper())


def service_rows(store, conf):
    """Rows for ``channels.services`` of the PRIVATE feed."""
    held = _held(store, conf)
    listed = set(held.get("listed") or ())
    return [{"id": service_of(one["network"], sign), "market": "US", "names": _names(sign, one["network"], listed),
             "label": _label(one["network"], sign)}
            for sign, one in (held.get("stations") or {}).items()]


def entries(store, conf, now):
    """``[{"service", "names", "programmes"}]`` for the US guide file: the next 20 hours of each station."""
    first, last = int(now.timestamp()), int((now + AHEAD).timestamp())
    out = []
    for sign, one in (_held(store, conf).get("stations") or {}).items():
        rows = [list(row) for row in one["rows"] if row[0] + row[1] * 60 > first and row[0] < last]
        if len(rows) >= 3:
            out.append({"service": service_of(one["network"], sign), "names": [_label(one["network"], sign)], "programmes": rows})
    return out
