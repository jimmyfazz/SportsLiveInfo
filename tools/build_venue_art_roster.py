#!/usr/bin/env python3
"""Refresh the picture references in the venue-art roster from a clone of the owner's private picture repository.

The roster file is the curated list of grounds: identities, names and sport limits are edited there by hand. This tool only
fills in each ground's pictures (path, SHA-256, size), and stops if a picture belongs to no ground or a name is used twice.

  git clone --no-checkout <picture repository> ../b1g-venueart
  python3 tools/build_venue_art_roster.py --art-repo ../b1g-venueart
"""
import argparse
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sportsliveinfo/src"))
from sportsliveinfo.venue_art import SCHEMA, normalize_venue_name  # noqa: E402

ROSTER = Path("sportsliveinfo/src/sportsliveinfo/venue_art_roster.json")
PREFIX = "incoming/"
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
FILE_OVERRIDES = {  # pictures whose file name does not start with the ground's roster slug
    "review-variants/san-siro-webuild-interior.png": "san-siro-stadio-giuseppe-meazza",
    "images/interlagos-senna-s-f1.png": "autodromo-jose-carlos-pace",
}


def pictures(repo):
    """Every PNG under images/ and review-variants/ in the clone's HEAD, read straight from git (no checkout needed)."""
    git = ["git", "-C", str(repo)]
    listing = subprocess.run(git + ["ls-tree", "-r", "HEAD"], check=True, capture_output=True, text=True).stdout
    commit = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    found = []
    for line in listing.splitlines():
        meta, name = line.split("\t", 1)
        name = name[len(PREFIX):] if name.startswith(PREFIX) else name
        if name.startswith(("images/", "review-variants/")) and name.endswith(".png"):
            found.append((name, meta.split()[2]))
    batch = subprocess.Popen(git + ["cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    rows = []
    for name, blob in sorted(found):
        batch.stdin.write((blob + "\n").encode())
        batch.stdin.flush()
        size = int(batch.stdout.readline().split()[2])
        raw = batch.stdout.read(size)
        batch.stdout.read(1)
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Not a PNG picture: " + name)
        width, height = struct.unpack(">II", raw[16:24])
        rows.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": size,
                     "width": width, "height": height})
    batch.stdin.close()
    batch.wait()
    return commit, rows


def assign(venues, rows):
    slugs = {venue["slug"] for venue in venues}
    images = {slug: [] for slug in slugs}
    unmatched = []
    for row in rows:
        stem = Path(row["path"]).stem
        slug = FILE_OVERRIDES.get(row["path"]) or max(
            (value for value in slugs if stem == value or stem.startswith(value + "-")), key=len, default=None)
        if slug not in slugs:
            unmatched.append(row["path"])
            continue
        image = {"path": row["path"], "role": "primary" if row["path"] == "images/" + slug + ".png" else "alternate",
                 "sha256": row["sha256"], "bytes": row["bytes"], "width": row["width"], "height": row["height"],
                 "variant_id": stem}
        sport = SPORT_ENDINGS.get(stem[len(slug) + 1:])
        if sport:
            image["sports"] = [sport]
        images[slug].append(image)
    if unmatched:
        raise ValueError("Pictures that belong to no ground in the roster: " + ", ".join(unmatched))
    return images


def build(venues, commit, rows):
    images = assign(venues, rows)
    owners = {}
    for venue in venues:
        venue["images"] = sorted(images[venue["slug"]], key=lambda item: (item["role"] != "primary", item["path"]))
        venue["art_status"] = "available" if venue["images"] else "missing"
        for alias in venue["aliases"]:
            owners.setdefault(normalize_venue_name(alias), set()).add(venue["venue_id"])
    clashes = {alias: sorted(ids) for alias, ids in owners.items() if len(ids) > 1}
    if clashes:
        raise ValueError("One name for two grounds (use SHARED_NAMES in venue_art.py): " + repr(clashes))
    if len({venue["venue_id"] for venue in venues}) != len(venues):
        raise ValueError("Two grounds share an ID")
    return {"schema": SCHEMA,
            "source": {"repository": "B1G-VenueArt", "commit": commit, "art_files_mapped": len(rows),
                       "venue_count": len(venues), "no_art_count": sum(not venue["images"] for venue in venues),
                       "identity_rule": "exact normalized name; a name shared by several grounds needs sport and home side"},
            "venues": venues}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--art-repo", type=Path, required=True)
    parser.add_argument("--roster", type=Path, default=ROSTER)
    args = parser.parse_args()
    venues = json.loads(args.roster.read_text(encoding="utf-8"))["venues"]
    document = build(venues, *pictures(args.art_repo))
    args.roster.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("%s: %d grounds, %d pictures, %d grounds without one" % (
        args.roster, len(venues), document["source"]["art_files_mapped"], document["source"]["no_art_count"]))


if __name__ == "__main__":
    main()
