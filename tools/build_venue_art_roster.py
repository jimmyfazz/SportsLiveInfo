#!/usr/bin/env python3
"""Build the deterministic SLI venue-art catalog from the owner-provided archives.

Example:
  python3 tools/build_venue_art_roster.py --art-archive ~/Downloads/KIP-all-tranches-images-and-maps.zip
"""
import argparse
import csv
import hashlib
import json
import struct
import unicodedata
import zipfile
from pathlib import Path

FILE_OVERRIDES = {
    # Owner-confirmed alternate view of the existing San Siro roster identity.
    "review-variants/san-siro-webuild-interior.png": "san-siro-stadio-giuseppe-meazza",
}
VENUE_ALIASES = {
    "san-siro-stadio-giuseppe-meazza": ["San Siro", "Stadio Giuseppe Meazza", "Giuseppe Meazza Stadium"],
}


def _sha256_path(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normal(value):
    import re
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def build(art_archive, roster_archive):
    art_archive, roster_archive = Path(art_archive), Path(roster_archive)
    with zipfile.ZipFile(roster_archive) as roster_zip:
        rows = list(csv.DictReader(roster_zip.open("production-roster.csv").read().decode("utf-8-sig").splitlines()))
    if len(rows) != len({row["venue_slug"] for row in rows}):
        raise ValueError("Roster venue slugs must be unique")
    slugs = {row["venue_slug"]: row for row in rows}
    assignments = {slug: [] for slug in slugs}
    with zipfile.ZipFile(art_archive) as art_zip:
        names = sorted(name for name in art_zip.namelist()
                       if name.lower().endswith(".png") and name.startswith(("images/", "review-variants/")))
        unmatched = []
        for name in names:
            stem = Path(name).stem
            slug = FILE_OVERRIDES.get(name)
            if slug is None:
                candidates = [value for value in slugs if stem == value or stem.startswith(value + "-")]
                slug = max(candidates, key=len) if candidates else None
            if slug not in slugs:
                unmatched.append(name)
                continue
            raw = art_zip.read(name)
            if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError("Invalid PNG header: " + name)
            width, height = struct.unpack(">II", raw[16:24])
            assignments[slug].append({"path": name,
                                      "role": "primary" if name == "images/" + slug + ".png" else "alternate",
                                      "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                                      "width": width, "height": height, "variant_id": Path(name).stem})
    if unmatched:
        raise ValueError("Unmatched art files require explicit review: " + ", ".join(unmatched))
    venues = []
    for row in rows:
        slug = row["venue_slug"]
        assets = sorted(assignments[slug], key=lambda item: (item["role"] != "primary", item["path"].casefold()))
        aliases = [row["venue_name"], slug.replace("-", " ")] + VENUE_ALIASES.get(slug, [])
        venue = {"venue_id": "venue." + slug, "slug": slug, "display_name": row["venue_name"],
                 "sport_group": row["sport_or_expansion_group"], "aliases": list(dict.fromkeys(aliases)),
                 "art_status": "available" if assets else "missing", "images": assets}
        if slug in VENUE_ALIASES:
            venue["alias_review"] = "owner-confirmed canonical venue identity"
        venues.append(venue)
    alias_owners = {}
    for venue in venues:
        for alias in venue["aliases"]:
            alias_owners.setdefault(_normal(alias), set()).add(venue["venue_id"])
    collisions = {alias: sorted(ids) for alias, ids in alias_owners.items() if len(ids) > 1}
    if collisions:
        raise ValueError("Ambiguous aliases require review: " + repr(collisions))
    alternate_count = sum(sum(image["role"] == "alternate" for image in venue["images"]) for venue in venues)
    return {"schema": "sli.venue-art-roster/1",
            "source": {"archive_name": art_archive.name, "archive_sha256": _sha256_path(art_archive),
                       "roster_archive_name": roster_archive.name, "roster_archive_sha256": _sha256_path(roster_archive),
                       "art_files_mapped": len(names), "venue_count": len(venues),
                       "primary_count": len(names) - alternate_count, "alternate_count": alternate_count,
                       "no_art_count": sum(not venue["images"] for venue in venues),
                       "identity_rule": "exact normalized roster alias only; no fuzzy or home-venue inference"},
            "venues": venues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--art-archive", type=Path, default=Path.home() / "Downloads/KIP-all-tranches-images-and-maps.zip")
    parser.add_argument("--roster-archive", type=Path, default=Path.home() / "Downloads/venue-art-cgi-collated-drafts.zip")
    parser.add_argument("--output", type=Path, default=Path("sportsliveinfo/src/sportsliveinfo/venue_art_roster.json"))
    args = parser.parse_args()
    document = build(args.art_archive, args.roster_archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Wrote %s: %d venues, %d canonical images, %d alternates, %d venues without art" % (
        args.output, document["source"]["venue_count"], document["source"]["primary_count"],
        document["source"]["alternate_count"], document["source"]["no_art_count"]))


if __name__ == "__main__":
    main()
