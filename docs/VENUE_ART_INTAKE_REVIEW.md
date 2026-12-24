# Venue CGI and circuit-map intake review

> **History.** This describes the first archive. Since 0.3.55 the pictures come from the owner's private picture repository: see [the contract](VENUE_ART_PRIVATE_CONTRACT.md).

**Reviewed:** 11 December 2026

**Source:** `~/Downloads/KIP-all-tranches-images-and-maps.zip` and its extracted folder. Read-only inspection; archive contents were not copied into this repository.

## Inventory

- The current `images/` and `review-variants/` folders contain 200 unique PNG files. Exact roster-slug matching plus the San Siro interior variant groups all 200 files against 200 roster identities: 166 canonical images, 34 alternate renders and 34 roster venues with no image yet. The complete archive SHA-256 is `d6e6ffae749f387032f179a61ec032cd2df93f5ccc2ee77f89320db17820e49f`.
- `maps/` contains three circuit sets (Monza, Silverstone and Monaco): three PNG previews and 68 SVG components. The incoming archive has no README, map manifest, layout JSON or license files. A Silverstone preview explicitly labels its drawing “Schematic”; do not present it as surveyed/geospatial track geometry.
- The archive itself is structurally readable, but has no release/approval status, attribution table, focal-point metadata, or revision history. A visual spot-check of `wembley-stadium.png` shows a clean, consistent 16:9 CGI render; it does not verify factual details or all 200 images.

A deterministic catalog is now checked in at `sportsliveinfo/src/sportsliveinfo/venue_art_roster.json`. It assigns stable IDs `venue.<roster-slug>`, maps all 200 PNGs to canonical/alternate paths, and records every image hash, dimension and byte size. The 34 variants are ordered after the canonical image for cyclic reader rotation; the `san-siro-webuild-interior.png` render is now grouped under the San Siro roster identity as an alternate, consistent with the owner's direction that interior/angle variants rotate for the same venue. The owner's rights confirmation is recorded in [`RIGHTS_RECORD.md`](RIGHTS_RECORD.md). The 34 venues without an image retain their IDs and honest no-art status.

## Source and rights evidence

The earlier draft archive contains a 200-slot roster and a 30-image draft manifest. All 30 rows are marked `draft`; it explicitly says a draft or alternate is not release approval. It includes source-photo attributions for some renders, but the newer archive does not add per-image provenance for files outside that manifest. The owner's authorization clears private-app rights for the created art, while existing attribution/provenance notes remain useful intake history and do not establish third-party provider image rights.

For circuit geometry, the earlier package records Silverstone and Monza source data under an MIT license and Monaco as “source map reuse terms unconfirmed.” Those records are not included in the new archive, so a future asset bundle must carry the applicable notice and source metadata alongside the files. All three map sets were marked `draft` in the prior manifest.

## SLI integration decision

The owner's rights authorization permits the created art to be used in the same-app private path. The private feed builder now adds the stable catalog and per-event `venue_art` references, but does not upload image bytes: its references resolve against the KIPTV reader's bundled art package. This avoids transferring a large static image archive on every feed publication. Public feeds receive neither the catalog nor the event references.

Remaining reader-side work: package these source files (or optimized derivatives) in KIPTV, resolve the feed's ordered paths, cycle alternate renders while preserving the matching venue ID, and show the existing gradient fallback for the 34 venues with no image. Focal-point/crop guidance and per-image factual review are not present. For circuit maps, include date/season, geometry source, source license notice and an explicit `schematic` or `verified_geometry` classification before using them as factual track layouts.
