"""Exact-name resolution for the owner-created CGI venue art roster.

The paths and hashes refer to the owner's private picture repository (tools/build_venue_art_roster.py fills them in).
SLI publishes the catalog and stable IDs in its private feed; it does not upload images.
"""
from functools import lru_cache
import json
import re
import unicodedata
from pathlib import Path

SCHEMA = "sli.venue-art-roster/1"
REF_SCHEMA = "sli.venue-art-ref/1"


def normalize_venue_name(value):
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


@lru_cache(maxsize=1)
def _load_catalog():
    path = Path(__file__).with_name("venue_art_roster.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if catalog.get("schema") != SCHEMA or not isinstance(catalog.get("venues"), list):
        raise ValueError("Unsupported venue-art roster schema")
    aliases = {}
    ids = set()
    for venue in catalog["venues"]:
        venue_id = venue.get("venue_id")
        if not isinstance(venue_id, str) or venue_id in ids:
            raise ValueError("Missing or duplicate stable venue ID")
        ids.add(venue_id)
        for image in venue.get("images", []):
            asset_path = image.get("path")
            if not isinstance(asset_path, str) or asset_path.startswith("/") or ".." in Path(asset_path).parts:
                raise ValueError("Unsafe venue-art asset path")
        for alias in venue.get("aliases", []):
            key = normalize_venue_name(alias)
            if key:
                aliases.setdefault(key, set()).add(venue_id)
    return catalog, aliases


def catalog_document():
    """Return the versioned roster sent only to the private KIPTV feed."""
    return _load_catalog()[0]


# Names that belong to more than one ground, by normalized name. Each rule is (sports, home sides or None for any, country
# or None, ground); the first that fits wins, and when none fits the ground is not identified rather than guessed.
SHARED_NAMES = {
    "allianz stadium": (
        ({"football"}, re.compile(r"juventus\b"), "italy", "venue.allianz-stadium"),
        ({"football", "rugby_league", "rugby_union"},
         re.compile(r"(sydney|new south wales|nsw|waratahs|australia|wallabies|matildas|socceroos)\b"), "australia",
         "venue.sydney-football-stadium-moore-park"),
        ({"rugby_union"}, None, None, "venue.twickenham-stadium"),
    ),
    "st james park": (
        ({"football"}, re.compile(r"exeter\b"), None, "venue.st-james-park-exeter"),
        ({"football", "rugby_league", "rugby_union"}, None, None, "venue.st-james-park"),
    ),
}


def _shared_name(key, sport, home, country):
    """The ground a shared name means for this event. The home side only chooses between grounds that really have the name;
    it never supplies a ground to an event without one."""
    home, country = normalize_venue_name(home), normalize_venue_name(country)
    for sports, sides, where, venue_id in SHARED_NAMES[key]:
        if sport not in sports:
            continue
        if sides is None or (country and country == where) or (not country and sides.match(home)):
            return venue_id
    return None


def _images_for(venue, sport):
    """Pictures laid out for this sport when there are any, otherwise the ground's general pictures. A picture made for
    another sport is never offered."""
    images = venue.get("images", [])
    return ([image for image in images if sport in image.get("sports", ())]
            or [image for image in images if not image.get("sports")])


def resolve_venue_art(venue_name, sport=None, home=None, country=None):
    """Return an exact curated roster reference, or None when identity is ambiguous/unknown."""
    key = normalize_venue_name(venue_name)
    if not key:
        return None
    catalog, aliases = _load_catalog()
    matches = {_shared_name(key, sport, home, country)} if key in SHARED_NAMES else aliases.get(key, set())
    if len(matches) != 1:
        return None
    venue_id = next(iter(matches))
    venue = next((row for row in catalog["venues"] if row["venue_id"] == venue_id), None)
    if venue is None or (venue.get("sports") and sport not in venue["sports"]):
        return None
    images = _images_for(venue, sport)
    return {
        "schema": REF_SCHEMA,
        "venue_id": venue_id,
        "catalog_kind": "venue_art_catalog",
        "display_name": venue["display_name"],
        "art_available": bool(images),
        "image_refs": [{key: image[key] for key in ("path", "role", "variant_id", "sha256", "width", "height")}
                       for image in images],
        "rotation": "reader_cycles_ordered_refs",
        "identity_match": "exact_normalized_alias",
    }
