# Private CGI venue-art catalog contract

**Status:** implemented in the SLI private feed as an optional additive asset and event reference. SLI sends paths and hashes, never a picture; storing, delivering and drawing pictures is the reader's work.

## Stable roster

`sportsliveinfo/src/sportsliveinfo/venue_art_roster.json` is the curated list of grounds: stable ID `venue.<slug>`, display name, sport group, exact names and ordered picture records. It is edited by hand; `tools/build_venue_art_roster.py --art-repo <clone>` fills in the pictures from the owner's private `B1G-VenueArt` repository (`source.commit` says which commit) and stops if a picture has no ground or a name has two. IDs do not change while the slug does not.

At commit `2b60e8d` it has 407 grounds and 488 pictures. Twickenham is the one ground without a picture. `path` is the file's path under `incoming/` in that repository; `sha256`, `bytes`, `width` and `height` describe that original PNG, not a copy a reader has converted.

**Changed in 0.3.55:** `images/anfield.png` has a new hash (the repository holds a different file from the first archive; same scene).

## Resolution rules

- Resolve only an exact normalized match against a listed name. Normalization is Unicode decomposition, case folding, punctuation-to-space and whitespace collapse.
- Never use fuzzy similarity, team home grounds, competition names, city alone, or an event title to invent a venue.
- **Shared names** (`venue_art.SHARED_NAMES`): "Allianz Stadium" is Turin, Twickenham or Sydney, and "St James' Park" is Newcastle or Exeter. Sport, first-named side and country choose between the grounds that have the name; if none fits, `venue_art` is omitted.
- **Limited names:** a ground with `sports` in the roster (Windsor Park, The Valley and others) is only recognised for those sports.
- **Sport pictures:** a picture with `sports` shows the ground laid out for that sport. `image_refs` holds the pictures for the event's sport when there are any, otherwise the general ones, and never one made for another sport.
- `venue_art` with `art_available: false` means the ground is known and has no suitable picture. **A reader must then not look for a picture by the ground's name**, or an England match at Twickenham could show the stadium in Turin.
- If the event venue is missing, ambiguous or unrecognised, `venue_art` is omitted and KIPTV uses its own fallback.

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

The `image_refs` list is included on the event for convenience; the catalog is the complete authoritative roster. SLI sends no image bytes and does not host these assets. The reader should verify the original file against SHA-256, or keep its own index from original hash to converted copy, cycle the ordered refs, and use its gradient fallback if a file is missing or fails validation. Public manifests and events never include this catalog or these references.

## Validation boundary

Automated tests cover stable ID/file counts, hashes, unique and shared names, sport pictures, deterministic path ordering, rejection of event-title guesses, and private-only feed visibility. This does not verify that a given render is factually accurate, that the KIPTV build contains the referenced file, or that the TV displays it. The incoming circuit maps remain governed by their own geometry/license review and are not included in this image roster.
