"""Exact-name resolution for the owner-created CGI venue art roster.

The paths reference assets in the KIPTV reader's locally bundled venue-art archive.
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


def resolve_venue_art(venue_name):
    """Return an exact curated roster reference, or None when identity is ambiguous/unknown."""
    key = normalize_venue_name(venue_name)
    if not key:
        return None
    catalog, aliases = _load_catalog()
    matches = aliases.get(key, set())
    if len(matches) != 1:
        return None
    venue_id = next(iter(matches))
    venue = next(row for row in catalog["venues"] if row["venue_id"] == venue_id)
    images = venue.get("images", [])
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
