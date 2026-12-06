# Venue CGI and circuit-map intake review

**Reviewed:** 6 December 2026

**Source:** `~/Downloads/KIP-all-tranches-images-and-maps.zip` and its extracted folder. Read-only inspection; archive contents were not copied into this repository.

## Inventory

- `images/` contains 132 unique PNG files (about 358 MB), mostly 1672 × 941 (16:9). There are no duplicate SHA-256 hashes. Three files differ by one pixel in width or height.
- Filename matching against the 200-row production roster from the earlier `venue-art-cgi-collated-drafts.zip` finds 100 venue slugs represented. Thirty-one other files are apparent alternate/interior/angle variants of those identities; `san-siro-webuild-interior.png` is one additional unmatched alias that needs manual confirmation. These files do not add 32 confirmed venue identities.
- Of those 100 represented roster identities, 30 were present in the earlier draft manifest. Twenty-three image files are byte-identical to the earlier canonical file; seven have changed bytes. The other 70 identities have no per-image provenance row in the earlier manifest.
- `maps/` contains three circuit sets (Monza, Silverstone and Monaco): three PNG previews and 68 SVG components. The incoming archive has no README, map manifest, layout JSON or license files. A Silverstone preview explicitly labels its drawing “Schematic”; do not present it as surveyed/geospatial track geometry.
- The archive itself is structurally readable, but has no release/approval status, attribution table, focal-point metadata, image-to-stable-venue-ID map, or revision history. A visual spot-check of `wembley-stadium.png` shows a clean, consistent 16:9 CGI render; that does not verify factual details or all 132 images.

A candidate-only inventory is now recorded in [`VENUE_ART_CANDIDATES.csv`](VENUE_ART_CANDIDATES.csv). It contains one row per image with SHA-256, dimensions, byte size, roster-slug candidate, byte comparison to a previous canonical file where available, and matching prior draft attribution/license fields. The owner has since confirmed rights for all project-created sports venue artwork for use in the private SLI/KIPTV app; see [`RIGHTS_RECORD.md`](RIGHTS_RECORD.md). Asset identity, canonical/alternate selection, and factual review remain pending. The roster slug is a local matching hint, not an SLI venue entity ID.

## Source and rights evidence

The earlier draft archive contains a 200-slot roster and a 30-image draft manifest. All 30 rows are marked `draft`; it explicitly says a draft or alternate is not release approval. It includes source-photo attributions for some renders, but the 70 newly represented venue identities in the larger archive cannot be linked to a source record from the new package. The owner's authorization clears private-app rights for the created art, while the existing attribution/provenance notes remain useful intake history and do not establish third-party provider image rights.

For circuit geometry, the earlier package records Silverstone and Monza source data under an MIT license and Monaco as “source map reuse terms unconfirmed.” Those records are not included in the new archive, so a future asset bundle must carry the applicable notice and source metadata alongside the files. All three map sets were marked `draft` in the prior manifest.

## SLI integration decision

The owner's rights authorization permits the created art to be used in the same-app private path. Keep these files out of either feed until the archive is mapped to stable venue IDs and canonical/alternate rotation is deterministic; the 358 MB source PNG collection is also unnecessarily heavy for feed delivery. This is a packaging and identity gate now, not a pending rights-permission request.

Before integration, prepare a reviewed manifest with one stable venue ID per row, canonical image filename, optional alternate-angle filenames, image SHA-256, focal point/crop guidance, art revision, factual-review status, and per-image source/license/attribution status. Preserve only approved masters in the delivery bundle; convert them to a TV-appropriate image format and verify visual quality before publishing. For circuit maps, include date/season, geometry source, source license notice and an explicit `schematic` or `verified_geometry` classification. Until that review, use the existing venue fallback treatment.
