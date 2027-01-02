"""The owner's own list of ground pictures and track plans, read from a private GitHub repository (optional).

The repository prepares ``sli-venues.json`` by itself whenever a picture is added, so a new ground reaches the TVs without a
new version of this app. Used in this order: the newest valid list, the last good copy, the roster built into the app.
A list that cannot be read or fails one check is ignored as a whole; it never stops or delays a feed.

The repository's name and its token are private: nothing here puts them in a log line, a status text or a feed.
"""
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request

from . import missing_grounds, venue_art

LOGGER = logging.getLogger("sportsliveinfo.pictures")
FILE_NAME = "sli-venues.json"
STATE_KEY = "picture_list"            # the last good copy
STATUS_KEY = "picture_list_status"    # what the last attempt did, for the App's page
GAPS_KEY = "picture_list_gaps"        # upcoming events whose named ground has no picture
MAX_BYTES = 4_000_000
READ_LIMIT = 30.0                     # seconds; a collection never waits longer than this for the list
MAX_VENUES, MAX_IMAGES, MAX_MAPS, MAX_NAMES = 5000, 20_000, 1000, 60
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_merged = {"key": None, "catalog": None}
_merge_lock = threading.Lock()


def target(conf):
    """(owner, repository, token), or None when the owner has not set a picture repository."""
    chosen = conf.get("pictures") or {}
    if not chosen.get("owner") or not chosen.get("repository"):
        return None
    return chosen["owner"], chosen["repository"], chosen.get("token") or (conf.get("github") or {}).get("token") or ""


def target_id(conf):
    found = target(conf)
    return "/".join(found[:2]).casefold() if found else None


# ---- checks ------------------------------------------------------------------------------------------------------
def _require(ok, what):
    if not ok:
        raise ValueError(what)


def _text(value, limit=200):
    return isinstance(value, str) and 0 < len(value.strip()) and len(value) <= limit and value.isprintable()


def _whole(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _safe_path(value):
    return (_text(value, 300) and not value.startswith("/") and "\\" not in value and ":" not in value
            and all(part not in ("", ".", "..") for part in value.split("/")) and ".." not in value)


def _names(value):
    return isinstance(value, list) and len(value) <= MAX_NAMES and all(_text(name) for name in value)


def check(document):
    """The parts of a list this app uses, or ValueError with a plain reason. All or nothing."""
    _require(isinstance(document, dict) and document.get("schema") == venue_art.SCHEMA, "it is not in the expected format")
    source, venues, maps = document.get("source"), document.get("venues"), document.get("maps", [])
    _require(isinstance(source, dict) and _whole(source.get("version"), 0, 10**12), "it has no version number")
    _require(isinstance(venues, list) and 0 < len(venues) <= MAX_VENUES, "it has no grounds, or too many")
    _require(isinstance(maps, list) and len(maps) <= MAX_MAPS, "its track plans are not a list, or too many")
    out, ids, paths = [], set(), set()
    for row in venues:
        _require(isinstance(row, dict), "a ground is not a record")
        slug, images = row.get("slug"), row.get("images")
        _require(_text(slug) and _SLUG.fullmatch(slug) and row.get("venue_id") == "venue." + slug, "a ground has a wrong ID")
        _require(slug not in ids, "two grounds have the same ID")
        ids.add(slug)
        _require(_text(row.get("display_name")) and _names(row.get("aliases")), "a ground has a wrong name")
        _require(isinstance(images, list), "a ground's pictures are not a list")
        kept = []
        for image in images:
            _require(isinstance(image, dict), "a picture is not a record")
            _require(_safe_path(image.get("path")) and image["path"] not in paths, "a picture has an unsafe or repeated path")
            paths.add(image["path"])
            _require(isinstance(image.get("sha256"), str) and _SHA256.fullmatch(image["sha256"]), "a picture has a wrong hash")
            _require(image.get("role") in ("primary", "alternate") and _text(image.get("variant_id")), "a picture lacks a field")
            _require(_whole(image.get("bytes"), 1, 10**9) and _whole(image.get("width"), 1, 12_000)
                     and _whole(image.get("height"), 1, 12_000), "a picture has a wrong size")
            kept.append({key: image[key] for key in ("path", "role", "sha256", "bytes", "width", "height", "variant_id")})
        group = row.get("sport_group")
        out.append({"venue_id": row["venue_id"], "slug": slug, "display_name": row["display_name"],
                    "sport_group": group if _text(group) else "Other", "aliases": list(row["aliases"]), "images": kept})
    _require(len(paths) <= MAX_IMAGES, "it has too many pictures")
    plans, ids = [], set()
    for row in maps:
        _require(isinstance(row, dict) and _text(row.get("map_id")) and row["map_id"] not in ids, "a track plan has a wrong ID")
        ids.add(row["map_id"])
        _require(_names(row.get("names")) and _names(row.get("circuit_ids")), "a track plan has a wrong name")
        _require(_safe_path(row.get("path")) and isinstance(row.get("sha256"), str) and _SHA256.fullmatch(row["sha256"]),
                 "a track plan has a wrong path or hash")
        plans.append({key: row[key] for key in ("map_id", "names", "circuit_ids", "path", "sha256")})
    return {"version": source["version"], "venues": out, "maps": plans}


# ---- reading -----------------------------------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never carry the token to another address."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("GitHub answered with a redirect")


def _open(request, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


_HTTP_REASONS = {401: "GitHub refused the sign-in", 403: "GitHub refused the sign-in or its limit is used up",
                 404: "the list was not found, or this sign-in may not read the repository"}


def _download(owner, repository, token, etag):
    """(bytes or None when unchanged, new ETag)."""
    headers = {"Accept": "application/vnd.github.raw+json", "User-Agent": "SportsLiveInfo/0.3"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if etag:
        headers["If-None-Match"] = etag
    url = "https://api.github.com/repos/%s/%s/contents/%s?ref=main" % (owner, repository, FILE_NAME)
    try:
        with _open(urllib.request.Request(url, headers=headers), timeout=15) as response:
            raw, until = b"", time.monotonic() + READ_LIMIT
            while len(raw) <= MAX_BYTES:
                chunk = response.read(65_536)
                if not chunk:
                    break
                raw += chunk
                _require(time.monotonic() < until, "GitHub answered too slowly")
            found = str(response.headers.get("ETag") or "")
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code == 304 and etag:
            return None, etag
        raise ValueError(_HTTP_REASONS.get(code, "GitHub answered with error %d" % code)) from None
    except (OSError, urllib.error.URLError):
        raise ValueError("GitHub could not be reached") from None
    _require(len(raw) <= MAX_BYTES, "it is too large")
    return raw, found if len(found) <= 256 and found.isprintable() else ""


def refresh(store, conf, now=None):
    """Read the list if it changed. Never raises; returns True when a new version is in use."""
    chosen = target(conf)
    if not chosen or not (conf.get("private_feed") or {}).get("enabled"):
        return False
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    own_token = bool((conf.get("pictures") or {}).get("token"))
    held = None
    try:
        held = kept(store, conf)
        raw, etag = _download(*chosen, (held or {}).get("etag"))
        if raw is None:
            store._put(STATE_KEY, dict(held, read_at=stamp))
            store._put(STATUS_KEY, {"at": stamp, "ok": True, "own_token": own_token, "target": target_id(conf)})
            return False
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError("it is not valid JSON") from None
        checked = check(document)
        merge(venue_art.built_in(), checked)          # a list that cannot be merged is not kept either
        store._put(STATE_KEY, {"target": target_id(conf), "etag": etag, "read_at": stamp, "changed_at": stamp,
                               "digest": hashlib.sha256(raw).hexdigest(), "list": checked})
        store._put(STATUS_KEY, {"at": stamp, "ok": True, "own_token": own_token, "target": target_id(conf)})
        LOGGER.info("Ground pictures: list version %d read, %d grounds, %d pictures, %d track plans", checked["version"],
                    len(checked["venues"]), sum(len(row["images"]) for row in checked["venues"]), len(checked["maps"]))
        return True
    except Exception as exc:
        # Only this module's own ValueErrors are shown: any other text could contain the address.
        reason = str(exc) if type(exc) is ValueError else "unexpected " + type(exc).__name__
        LOGGER.warning("Ground pictures: the list was not used (%s); keeping %s", reason,
                       "the last good copy" if held else "the built-in list")
        try:
            store._put(STATUS_KEY, {"at": stamp, "ok": False, "reason": reason, "own_token": own_token, "target": target_id(conf)})
        except Exception:
            pass
        return False


def test_connection(conf):
    """Read the repository and its list once and say what was found; ValueError with a plain reason when it cannot be used.
    Stores nothing, downloads no picture and writes nothing. The repository's name is never in the answer."""
    chosen = target(conf)
    _require(chosen, "no picture repository is saved yet")
    owner, repository, token = chosen
    _require(token, "no GitHub token is saved")
    headers = {"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token, "User-Agent": "SportsLiveInfo/0.3"}
    try:
        with _open(urllib.request.Request("https://api.github.com/repos/%s/%s" % (owner, repository), headers=headers), timeout=12) as response:
            info = json.loads(response.read(64_000))
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise ValueError({401: "GitHub refused the sign-in; the token may be wrong or expired",
                          404: "the repository was not found, or this token may not read it"}.get(
                              code, _HTTP_REASONS.get(code, "GitHub answered with error %d" % code))) from None
    except (OSError, urllib.error.URLError):
        raise ValueError("GitHub could not be reached") from None
    except (ValueError, RecursionError) as exc:
        raise ValueError(str(exc) if "redirect" in str(exc) else "GitHub gave an unexpected answer") from None
    _require(isinstance(info, dict) and info.get("private") is True, "the picture repository is not private; make it private on GitHub first")
    raw, _ = _download(owner, repository, token, "")
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("its list is not valid JSON") from None
    checked = check(document)
    merge(venue_art.built_in(), checked)
    return "Picture repository confirmed private and its list read with %s: version %d, %d grounds, %d pictures, %d track plans%s" % (
        "its own token" if (conf.get("pictures") or {}).get("token") else "the GitHub token above", checked["version"],
        len(checked["venues"]), sum(len(row["images"]) for row in checked["venues"]), len(checked["maps"]),
        "" if (conf.get("private_feed") or {}).get("enabled") else ". It is only used while the private feed is enabled")


def kept(store, conf):
    """The last good copy, when it came from the repository that is set now."""
    state = store._get(STATE_KEY)
    wanted = target_id(conf)
    return state if wanted and isinstance(state, dict) and state.get("target") == wanted and state.get("list") else None


# ---- merging -----------------------------------------------------------------------------------------------------
def _home_of(slug, known, placed, images):
    """The known ground a separately listed picture belongs to: "eden-park-cricket" is Eden Park laid out for cricket."""
    for ending in venue_art.SPORT_ENDINGS:
        if slug.endswith("-" + ending) and slug[:-len(ending) - 1] in known:
            return slug[:-len(ending) - 1]
    homes = {placed.get(image["path"]) for image in images}
    return next(iter(homes)) if len(homes) == 1 else None


def _homes(venues, listed):
    """{listed slug: slug of the ground its pictures go to}."""
    placed = {image["path"]: slug for slug, row in venues.items() for image in row["images"]}
    known, homes = set(venues) | {row["slug"] for row in listed}, {}
    for row in listed:
        slug = row["slug"]
        homes[slug] = slug if slug in venues else _home_of(slug, known, placed, row["images"]) or slug
    return {slug: homes.get(home, home) for slug, home in homes.items()}


def merge(base, listed):
    """The built-in grounds with the owner's list over them, as a venue_art.Catalog."""
    venues = {row["slug"]: dict(row, aliases=list(row["aliases"]), images=list(row["images"]))
              for row in base.document["venues"]}
    homes = _homes(venues, listed["venues"])
    pictures, names = {}, {}
    for row in listed["venues"]:
        slug = homes[row["slug"]]
        for image in row["images"]:
            image, ending = dict(image), image["variant_id"][len(slug) + 1:] if image["variant_id"].startswith(slug + "-") else ""
            if ending in venue_art.SPORT_ENDINGS:
                image["sports"] = [venue_art.SPORT_ENDINGS[ending]]
            if slug != row["slug"]:
                image["role"] = "alternate"
            pictures.setdefault(slug, []).append(image)
        names.setdefault(slug, []).extend(row["aliases"])
        if slug == row["slug"] and slug not in venues:
            venues[slug] = {"venue_id": row["venue_id"], "slug": slug, "display_name": row["display_name"],
                            "sport_group": row["sport_group"], "aliases": [], "art_status": "missing", "images": []}
    used = {image["path"] for images in pictures.values() for image in images}
    for slug, row in venues.items():
        images = pictures.get(slug) or [image for image in row["images"] if image["path"] not in used]
        row["images"] = sorted(images, key=lambda image: (image["role"] != "primary", image["path"]))
        row["art_status"] = "available" if images else "missing"
    _add_names(venues, names)
    document = {"schema": venue_art.SCHEMA,
                "source": {"version": listed["version"], "venue_count": len(venues),
                           "art_files_mapped": sum(len(row["images"]) for row in venues.values()),
                           "no_art_count": sum(not row["images"] for row in venues.values()),
                           "identity_rule": venue_art.IDENTITY_RULE},
                "venues": list(venues.values())}
    return venue_art.Catalog(document, listed["maps"])


def _add_names(venues, names):
    """Add the list's names. A name another ground has, or that two grounds ask for, is given to neither."""
    owned = {venue_art.normalize_venue_name(alias): slug for slug, row in venues.items() for alias in row["aliases"]}

    def claim(wanted):
        askers = {}
        for slug, aliases in wanted.items():
            for alias in aliases:
                askers.setdefault(venue_art.normalize_venue_name(alias), set()).add(slug)
        for slug, aliases in wanted.items():
            for alias in aliases:
                key = venue_art.normalize_venue_name(alias)
                if key and key not in owned and key not in venue_art.SHARED_NAMES and askers[key] == {slug}:
                    venues[slug]["aliases"].append(alias)
                    owned[key] = slug

    claim(names)
    claim({slug: [row["display_name"]] for slug, row in venues.items() if not row["aliases"]})


def current(store, conf):
    """The grounds and plans to use now. Falls back to the built-in roster on any problem."""
    try:
        state = kept(store, conf)
        if not state:
            return venue_art.built_in()
        key = (state["target"], state["digest"])
        with _merge_lock:
            if _merged["key"] != key:
                _merged.update(catalog=merge(venue_art.built_in(), state["list"]), key=key)
            return _merged["catalog"]
    except Exception as exc:
        LOGGER.warning("Ground pictures: the kept list could not be used (%s); using the built-in list", type(exc).__name__)
        return venue_art.built_in()


# ---- what to add next --------------------------------------------------------------------------------------------
def gaps(rows, now, limit=1500):
    """Upcoming private events whose named ground has no picture: main list first, then the soonest."""
    stamp = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    found = {}
    for row in rows:
        name = row.get("venue")
        if (not isinstance(name, str) or missing_grounds.placeholder(name) or str(row.get("start_utc")) < stamp
                or row.get("status_normalized") in ("finished", "postponed", "cancelled")
                or (row.get("venue_art") or {}).get("art_available")):
            continue
        item = found.setdefault((venue_art.normalize_venue_name(name), row.get("sport")), {
            "ground": name[:120], "sport": row.get("sport"), "events": 0, "core": False, "next": None, "event": "", "homes": [],
            "towns": [], "country": "", "competition": "", "priority": 99})
        about = missing_grounds.describe(row)
        item["events"] += 1
        item["country"] = item["country"] or about["country"]
        if about["town"] and about["town"] not in item["towns"] and len(item["towns"]) < 4:
            item["towns"].append(about["town"])
        if about["home"] and about["home"] not in item["homes"] and len(item["homes"]) < 4:
            item["homes"].append(about["home"])
        if about["priority"] < item["priority"]:
            item.update(priority=about["priority"], competition=about["competition"])
        item["core"] = item["core"] or row.get("tier") == "core"
        if item["next"] is None or row["start_utc"] < item["next"]:
            item.update(next=row["start_utc"], event=str(row.get("title") or "")[:120])
    ordered = sorted(found.values(), key=lambda item: (not item["core"], item["next"]))
    return {"total": len(ordered), "grounds": ordered[:limit]}
