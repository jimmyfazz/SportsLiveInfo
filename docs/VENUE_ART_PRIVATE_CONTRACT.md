# Private CGI venue-art catalog contract

**Status:** implemented in the SLI private feed as an optional additive asset and event reference. Image delivery and KIPTV rendering remain reader-side work.

## Stable roster

`sportsliveinfo/src/sportsliveinfo/venue_art_roster.json` is generated from the 200-row `production-roster.csv` in the owner's current CGI archive intake. Each row has stable local ID `venue.<venue_slug>`, canonical display name, sport group, exact aliases and ordered image records. IDs are roster keys, not global provider IDs; they stay stable while the slug remains unchanged. Any slug change requires an explicit migration.

The current archive has 200 PNG files: 166 canonical images and 34 alternates grouped to their venue identity. There are 34 roster venues with no image. Each file record stores its source archive path, SHA-256, dimensions and byte size. Canonical art comes first; alternate paths are sorted case-insensitively after it so all readers get the same cycle order. The San Siro Webuild interior is grouped as an alternate under the existing San Siro identity per the owner's direction.

## Resolution rules

- Resolve only an exact normalized match against a canonical name or curated alias. Normalization is Unicode decomposition, case folding, punctuation-to-space and whitespace collapse.
- Never use fuzzy similarity, team home grounds, competition names, city alone, or an event title to invent a venue.
- If the event venue is missing, ambiguous or unrecognized, omit `venue_art` and let KIPTV use its existing gradient fallback. For example, `Stade de France` resolves to `venue.stade-de-france`; `SFmatch` does not identify a venue.
- Stable IDs exist for all 200 roster entries, including those with no art, so a reader can distinguish an identified venue with no image from an unidentified venue.

## Private feed shape

Private manifests may list a content-addressed asset with kind `venue_art_catalog`, schema `sli.venue-art-roster/1`, and record count. The manifest advertises `venue_art_catalog_private`; when an event resolves, it also advertises `venue_art_private` and includes an event `venue_art` reference:

```json
{
  "schema": "sli.venue-art-ref/1",
  "venue_id": "venue.stade-de-france",
  "catalog_kind": "venue_art_catalog",
  "display_name": "Stade de France",
  "art_available": true,
  "image_refs": [
    {"path":"images/stade-de-france.png","role":"primary","sha256":"…","width":1672,"height":941}
  ],
  "rotation": "reader_cycles_ordered_refs",
  "identity_match": "exact_normalized_alias"
}
```

The `image_refs` list is included on the event for convenience; the catalog is the complete authoritative roster. Paths are relative to the venue-art bundle already packaged by the KIPTV reader. SLI sends no image bytes and does not host these assets. The reader should verify its local file against SHA-256, cycle the ordered refs, and use its gradient fallback if a file is missing or fails validation. Public manifests and events never include this catalog or these references.

## Validation boundary

Automated tests cover stable ID/file counts, hashes, exact Stade de France and San Siro resolution, deterministic path ordering, rejection of event-title guesses, and private-only feed visibility. This does not verify that a given render is factually accurate, that the KIPTV build contains the referenced file, or that the TV displays it. The incoming circuit maps remain governed by their own geometry/license review and are not included in this image roster.
