"""Which ground an event is at, and which of the owner's pictures and track plans show it (private feed only).

The built-in roster (venue_art_roster.json) always works. When the owner has set a picture repository, its own list
(picture_list.py) is merged over it. SLI only passes on paths and hashes; it never reads or publishes a picture.
"""
from functools import lru_cache
import json
import re
import unicodedata
from pathlib import Path

SCHEMA = "sli.venue-art-roster/1"
REF_SCHEMA = "sli.venue-art-ref/1"
MAP_REF_SCHEMA = "sli.venue-map-ref/1"
IDENTITY_RULE = "exact normalized name; a name shared by several grounds needs sport and home side"
_LETTERS = str.maketrans({"ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "đ": "d", "ł": "l", "ı": "i", "ð": "d", "þ": "th"})

# A picture named "<ground>-<ending>" shows the ground laid out for that sport, so it is only offered for that sport.
SPORT_ENDINGS = {
    "american-football": "american_football", "football": "football", "rugby-league": "rugby_league",
    "rugby-union": "rugby_union", "boxing": "boxing", "mma": "mma", "basketball": "basketball",
    "ice-hockey": "ice_hockey", "handball": "handball", "netball": "netball", "esports": "esports",
    "baseball": "baseball", "cricket": "cricket", "tennis": "tennis", "volleyball": "volleyball",
    "beach-volleyball": "volleyball", "australian-rules-football": "aussie_rules", "athletics": "athletics",
    "track-cycling": "cycling", "wrestlemania-39": "wrestling", "wrestlemania-x8": "wrestling",
    "wwe-backlash-2023": "wrestling",
    # Sports the feed groups under "other".
    "swimming": "other", "diving": "other", "rowing": "other", "curling": "other", "squash": "other",
    "surfing": "other", "speed-skating": "other", "canoe-slalom": "other", "bobsleigh": "other",
    "show-jumping": "other", "lead-climbing": "other",
}


def normalize_venue_name(value):
    if not isinstance(value, str):
        return ""
    # Letters that do not split into a letter and an accent are changed first, or "Brøndby" would lose one.
    value = value.casefold().translate(_LETTERS)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


class Catalog:
    """One version of the grounds and track plans, with the look-ups an event needs. Never changed once built."""

    def __init__(self, document, maps=()):
        self.document = document
        self.venues = {row["venue_id"]: row for row in document["venues"]}
        if len(self.venues) != len(document["venues"]):
            raise ValueError("Missing or duplicate stable venue ID")
        self.names = {}
        for row in document["venues"]:
            for alias in row["aliases"]:
                key = normalize_venue_name(alias)
                if key:
                    self.names.setdefault(key, set()).add(row["venue_id"])
        self.maps_by_name, self.maps_by_circuit = {}, {}
        for number, row in enumerate(maps):
            for index, values in ((self.maps_by_name, row["names"]), (self.maps_by_circuit, row["circuit_ids"])):
                for value in values:
                    key = normalize_venue_name(value)
                    if key:
                        index.setdefault(key, {})[number] = row


@lru_cache(maxsize=1)
def built_in():
    document = json.loads(Path(__file__).with_name("venue_art_roster.json").read_text(encoding="utf-8"))
    if document.get("schema") != SCHEMA or not isinstance(document.get("venues"), list):
        raise ValueError("Unsupported venue-art roster schema")
    return Catalog(document)


def catalog_document(catalog=None):
    """Return the versioned roster sent only to the private KIPTV feed."""
    return (catalog or built_in()).document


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


def resolve_venue_art(venue_name, sport=None, home=None, country=None, catalog=None):
    """Return an exact curated roster reference, or None when identity is ambiguous/unknown."""
    key = normalize_venue_name(venue_name)
    if not key:
        return None
    catalog = catalog or built_in()
    matches = {_shared_name(key, sport, home, country)} if key in SHARED_NAMES else catalog.names.get(key, set())
    if len(matches) != 1:
        return None
    venue = catalog.venues.get(next(iter(matches)))
    if venue is None or (venue.get("sports") and sport not in venue["sports"]):
        return None
    images = _images_for(venue, sport)
    return {
        "schema": REF_SCHEMA,
        "venue_id": venue["venue_id"],
        "catalog_kind": "venue_art_catalog",
        "display_name": venue["display_name"],
        "art_available": bool(images),
        "image_refs": [{key: image[key] for key in ("path", "role", "variant_id", "sha256", "width", "height")}
                       for image in images],
        "rotation": "reader_cycles_ordered_refs",
        "identity_match": "exact_normalized_alias",
    }


def event_references(event, catalog=None):
    """(ground reference, track plan reference) for one event; either may be None.

    Every plan is of a motor racing circuit, so only motorsport looks at them: "Albert Park" is also a football ground."""
    catalog = catalog or built_in()
    venue, sport, sides = event.get("venue"), event.get("sport"), event.get("participants")
    home, country = sides[0] if isinstance(sides, list) and sides else None, event.get("venue_country")
    art = resolve_venue_art(venue, sport, home, country, catalog)
    if art is None and sport == "horse_racing" and isinstance(venue, str) and venue.strip():
        # Racing calendars name a course by its town ("Ayr"). Its picture is called "Ayr Racecourse", so that the town's
        # football or rugby ground is never given it.
        art = resolve_venue_art(venue + " Racecourse", sport, None, country, catalog)
    if sport != "motorsport":
        return art, None
    by_circuit = catalog.maps_by_circuit.get(normalize_venue_name(event.get("circuit_id")), {})
    if art is None and len(by_circuit) == 1:
        found = [resolve_venue_art(name, sport, None, None, catalog) for name in next(iter(by_circuit.values()))["names"]]
        found = {ref["venue_id"]: ref for ref in found if ref}
        art = next(iter(found.values())) if len(found) == 1 else None
    plans = {**catalog.maps_by_name.get(normalize_venue_name(venue), {}), **by_circuit}
    if len(plans) != 1:
        return art, None
    plan = next(iter(plans.values()))
    return art, {"schema": MAP_REF_SCHEMA, "map_id": plan["map_id"], "path": plan["path"], "sha256": plan["sha256"]}
