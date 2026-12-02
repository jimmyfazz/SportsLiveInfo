# Venue artwork rights and design proposal

**Date:** 2 December 2026  
**Status:** Stage 5 proposal only. No implementation, schema, feed, provider configuration, or published asset changed. No provider API was called and no paid service was used.

## Recommendation

Venue art should be an optional, individually rights-cleared enhancement, never a prerequisite for a usable sports card. For a future Stage 5, prefer a reviewed Commons file associated with a confidently identified Wikidata venue item; consider TheSportsDB only as a secondary candidate after its app-store subscription requirement, the specific artwork licence, and attribution are cleared. If neither source has an eligible image, use the receiving app’s existing crest-style gradient fallback. If rights or venue identity are uncertain, use the fallback directly.

Do not treat an image URL as a rights grant. A public feed may expose an asset only after its exact source file, rights basis, attribution, and intended redistribution/display path are documented. The provider’s venue metadata or a Wikidata match alone does not clear image rights.

This proposal follows the staging in [KIPTV sports feed readiness](KIPTV_SPORTS_FEED_READINESS.md): venue media remains Stage 5, after reader foundation and browse parity, and is gated on rights, privacy, and attribution review. It does not claim that Stage 1–2 have landed or validate their implementation.

## SLI gates and scope

Any later implementation must satisfy these existing project gates:

- Document rights for each public image before publication; preserve required creator, source, licence/version, link, and modification information.
- No paid-provider calls or subscription without owner approval.
- Never place credentials or keys in logs, URLs, repository files, fixtures, or public feed assets.
- No runtime LLM use.
- Keep the visual fallback independent of source availability and network success.

The review considered public provider documentation and a representative sample of public venue/activity pages. No authenticated/paid API was queried, no image corpus was downloaded, and no exhaustive per-sport denominator was available. Therefore coverage statements below are qualitative observations, not percentages or guarantees. This is a design/rights review, not legal advice.

## Candidate 1 — TheSportsDB

### Rights and use conditions

The current [TheSportsDB Terms of Service](https://api.thesportsdb.com/docs_terms_of_use.php) (shown as updated 26 November 2026) permit copying and modifying API content subject to image licensing and third-party rights. Free API usage is for development and does not permit publishing app-store apps; paid subscription is required for that distribution. Paid access to API data does not grant rights to third-party artwork. The terms distinguish original/custom artwork from third-party photographs and logos and require the user to check the actual image’s source and licence. A generic API permission, an image field, or a `strCreativeCommons` indicator is not enough to clear an individual venue photograph.

Accordingly, SLI cannot assume that redistributing a venue image—or passing a stable reference to it through the public feed—is permitted. A URL is still a means of making the image available and does not cure missing rights. Before using an image, retain evidence for that exact asset: creator/rightsholder, source page, applicable licence and conditions, attribution text, and confirmation that the planned use (including caching, resizing/cropping, and public feed delivery) fits those terms. Where the provider’s record does not supply verifiable image-level information, do not publish it.

The [API documentation](https://www.thesportsdb.com/documentation) describes venue search and lookup endpoints. Its documented legacy v1 authentication places a key in the URL path; that pattern is incompatible with SLI’s no-credentials-in-URLs gate. The newer v2 uses an `X-API-KEY` header and is premium-only. Do not use the legacy key-in-path pattern. Do not use paid v2 until explicitly approved; if approved later, keep the secret in the existing protected configuration path and redact request diagnostics.

The [pricing page](https://www.thesportsdb.com/pricing) currently lists Free at 30 requests/minute, Single Developer at US$9/month and 100 requests/minute, and higher tiers; the terms impose the separate app-store publishing condition. API docs distinguish endpoint limits; for example, venue search is more constrained on the free tier than paid access. These are mutable provider terms and limits, so recheck before any future integration. The actual tier needed depends on whether SLI performs a one-time curated lookup or ongoing catalogue refresh; this proposal makes no purchase recommendation or API call.

### Attribution

TheSportsDB’s general data attribution is described as optional/welcome, but this does not override the image-specific licence. For public venue art, preserve the exact image’s required credit and licence, link to the source, indicate modifications where required, and do not imply endorsement. If attribution cannot be established, exclude the image. Any future TheSportsDB attribution line should distinguish the data provider from the image creator/rightsholder.

### Observed coverage shape

TheSportsDB has venue entities and artwork fields, but public evidence indicates uneven community-maintained media coverage rather than a complete all-sports image catalogue. Public activity pages are change streams, not inventory reports:

| Sport area | Sampled public evidence | Coverage assessment |
|---|---|---|
| Football / association football | Provider forum contributors reported broad Premier League venue artwork coverage; individual venue pages can still show unknown image source. | Likely strongest for prominent leagues; not proof of every venue or image rights. |
| Motorsport | Contributors reported F1 venue work; activity also shows circuits outside F1 with no venue thumbnail and some with images. | F1 may be comparatively well represented; other series, rally stages, temporary street circuits, and local tracks are mixed or unknown. |
| Golf | Activity includes courses with and without venue thumbnails. | Mixed; famous courses may exist, but a course record does not ensure cleared photo art. |
| Tennis | Activity includes major court complexes with thumbnails and other venues without them. | Mixed; tournament complex versus named show court is a matching issue. |
| Cricket | Some grounds have thumbnails; many activity entries report no venue thumbnail. | Mixed, with visible gaps across countries and domestic venues. |
| Basketball, baseball, rugby, darts, netball, athletics, multi-sport | Sampled activity includes both image-bearing and no-thumbnail venue updates. | Mixed; activity is not a complete inventory. |
| Boxing / MMA / fighting | Scattered arena image updates and no-image entries. | Sparse/mixed; the event venue is a building, while the fight ring is temporary equipment and should not be conflated with venue identity. |
| Esports | Sparse venue updates include both image and no-image records. | Mixed; studios, event halls, and online-only events complicate coverage. |
| Remaining SLI taxonomy | No systematic inventory audit was performed for each remaining sport. | Unknown; do not infer coverage from football or from the existence of a venue endpoint. |

The provider’s [venue activity examples](https://api.thesportsdb.com/activity?s=golf), [motorsport](https://api.thesportsdb.com/activity?s=motorsport), [tennis](https://api.thesportsdb.com/activity?s=tennis), [cricket](https://api.thesportsdb.com/activity?s=cricket), [basketball](https://api.thesportsdb.com/activity?s=basketball), and [fighting](https://api.thesportsdb.com/activity?s=fighting) show the mixed pattern. These pages show recent edits, not the denominator of all known venues. A public forum thread claiming coverage of selected competitions is anecdotal and dated, not a completeness guarantee.

**Assessment:** useful as a later candidate/lookup source for well-known venues, but not a safe primary public image source until each image is rights-verified and provider plan terms are approved. Its community contribution breadth may be good in selected sports, but breadth and image licensing are separate questions.

## Candidate 2 — Wikimedia Commons and Wikidata

### Rights and attribution

Wikidata structured data is released under [CC0](https://www.wikidata.org/wiki/Wikidata:Licensing), making it suitable for entity identifiers and factual matching, subject to ordinary accuracy and privacy checks. This does **not** make a linked Commons image CC0. Commons files have individual licences and sources; the [Commons reuse guidance](https://commons.wikimedia.org/wiki/Commons:Reuse) says users must check the particular file page and follow that file’s conditions. Licences can include CC BY, CC BY-SA, public-domain/CC0, and other terms. Some files may have additional concerns such as personality/privacy, moral rights, trademarks, or local freedom-of-panorama rules.

For CC BY 4.0, provide appropriate credit, link the licence, and indicate changes; CC BY-SA adds a share-alike condition for adapted material. Other licence versions have their own terms. SLI should preserve file title, creator, source file page, exact licence identifier/version and licence URL, required credit, and any modifications. A consumer-facing attribution affordance must make this information readily available with the artwork. A compact credit on the card plus a focusable “Image credits” detail panel is a design candidate; legal review should approve the final presentation per licence. Do not strip the file page link or assume an app’s generic credits page is sufficient.

The MediaWiki [`imageinfo` API](https://www.mediawiki.org/wiki/API:Imageinfo) can return file URLs, thumbnail URLs, and extended metadata. It is metadata retrieval, not rights clearance; returned fields must be inspected and mapped to the actual Commons file page. [Commons’ technical reuse guidance](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia/technical) explains that hotlinking does not remove licence duties. Wikimedia API use requires a meaningful identifying User-Agent and must follow [API etiquette](https://www.mediawiki.org/wiki/API:Etiquette/en), caching guidance, concurrency guidance, and current [rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits). Current published guidance lists 200 requests/minute for a compliant User-Agent-only client, with lower unidentified limits; the limits are explicitly subject to change. This is not a paid service and no API key is required for ordinary public reads, but respectful request volume and caching still matter.

### Identity and matching risk

Use Wikidata QIDs as candidate stable venue identities, not fuzzy image search as an automatic publication rule. A safe future matching workflow should prefer a reviewed crosswalk from SLI venue ID to QID. If no crosswalk exists, require a human-reviewed match using name plus city/country and, when available, coordinates and venue type. Account for sponsor renames, former venue names, shared buildings, named courts inside a complex, multi-course golf resorts, temporary street circuits, neutral venues, and events with a city but no exact venue. If two plausible venue entities remain, publish no image.

For a selected QID, inspect the linked Commons file (for example a P18 image statement) and its file page/image metadata. Verify that the image depicts the venue itself and the intended view, that the licence permits the contemplated public use, and that the credit metadata is complete. Do not use a Wikipedia article image or prose as a substitute for file-level provenance. Never infer that a venue is the same from a name-only match.

### Observed coverage shape

Commons offers broader long-tail potential for distinctive venues than a sports-specific API, especially notable buildings and landmark locations. Public categories contain many images for [Lord’s Cricket Ground](https://commons.wikimedia.org/wiki/Category:Lord%27s_Cricket_Ground), [Silverstone Circuit](https://commons.wikimedia.org/wiki/Category:Silverstone_Circuit), [Wembley Stadium](https://commons.wikimedia.org/wiki/Category:Wembley_Stadium), [Madison Square Garden](https://commons.wikimedia.org/wiki/Category:Madison_Square_Garden), [Centre Court](https://commons.wikimedia.org/wiki/Category:Centre_Court), and [velodromes](https://commons.wikimedia.org/wiki/Category:Velodromes). This is evidence of useful examples, not a sport-wide availability guarantee: categories can include crowd/event photographs or images that do not suit a card crop, and small venues may have no file or no reliably linkable Wikidata item. Even a famous venue image needs an individual file-page rights check.

**Assessment:** best candidate primary source for individually curated venue art because file-level licensing and attribution are visible, and Wikidata can assist identity resolution. Costs are review effort, matching ambiguity, heterogeneous licences, display obligations, and uneven long-tail coverage. Commons availability is not equivalent to “free of restrictions.”

## Sport and venue model coverage

The feed taxonomy has 26 sports. Venue identity should model the physical/event venue type, not force every sport into a stadium. The table records design scope; it is not a claim that either source has complete coverage.

| SLI sport | Venue concept to distinguish | TheSportsDB / Commons outlook |
|---|---|---|
| Football | Stadium, ground, neutral venue | TheSportsDB likely strongest for prominent leagues; Commons has landmark grounds. Lower tiers and image rights remain gaps. |
| Rugby union | Ground/stadium; sometimes shared football venue | Mixed provider coverage; Commons likely for major venues. Verify exact event venue. |
| Rugby league | Ground/stadium; shared venues | Coverage likely thinner outside top competitions; Commons case-by-case. |
| Rugby (unresolved/general code) | Keep code and venue identity explicit; ground/stadium | Do not infer union/league from a generic taxonomy label. Unknown until source code is resolved. |
| Cricket | Ground/stadium; named pitch is usually not a separate building | Mixed TheSportsDB sample; Commons examples include Lord’s. Country/domestic gaps expected. |
| Tennis | Venue complex and individual court are separate entities | Mixed provider sample; Commons has major courts. Match a named court only when exact. |
| Motorsport | Permanent circuit, temporary street circuit, rally stage, kart track | F1 contributors report coverage, but broader circuit sample is mixed. Commons is useful for landmarks; stages are sparse. |
| Boxing | Arena/building versus temporary ring | Sparse provider evidence; Commons may have venue exteriors/interiors, but avoid depicting a ring as the fixed venue. |
| MMA | Arena/building versus temporary cage/ring | Sparse/mixed; event may be at a shared arena. Same identity rule as boxing. |
| Golf | Course, course within resort, clubhouse (not interchangeable) | Mixed provider sample; Commons has notable courses but course views may be copyrighted/ambiguous. |
| Darts | Arena/exhibition hall versus temporary stage/oche | Mixed provider activity; Commons venue architecture possible, stage imagery may be event artwork. |
| Snooker | Arena/theatre versus temporary table stage | Coverage unknown/mixed; do not use tournament stage art as venue art without rights. |
| Horse racing | Racecourse and track configuration | Provider and Commons coverage varies by course; image should depict actual racecourse, not generic horse/race photo. |
| Cycling | Velodrome, road start/finish, MTB/BMX course | Velodromes have category examples; temporary roads and courses need event-specific matching. |
| Athletics | Stadium/track, indoor hall, road/cross-country course | Mixed provider sample; Commons likely for established facilities, variable for temporary routes. |
| Bowling | Bowling centre/lanes | Likely sparse venue-specific art; exact centre matching required. |
| Esports | Arena, studio, event hall, or online/no physical venue | Mixed sparse provider evidence; represent online/no venue explicitly rather than fabricating a building. |
| Basketball | Arena and court | Mixed provider sample; Commons has major arenas. Court inside arena should not become a separate venue absent source evidence. |
| American football | Stadium/field | Provider sample not separately audited here; major stadiums may be represented. Check field versus stadium identity. |
| Ice hockey | Arena/rink | Not separately audited; image should match arena, not generic rink or team branding. |
| Baseball | Ballpark/ground | Mixed provider sample; Commons can cover notable parks. Preserve park identity across sponsorship/name changes. |
| Handball | Indoor arena/court | Not separately audited; smaller club venues likely long-tail gaps. |
| Volleyball | Indoor arena or outdoor/beach court | Not separately audited; distinguish temporary beach venue from permanent facility. |
| Australian rules football | Oval/ground/stadium | Likely stronger for major grounds; Commons landmark potential. Confirm exact ground and local naming. |
| Netball | Indoor arena/court | Sampled activity is mixed with missing thumbnails; Commons long-tail likely uneven. |
| Other | Typed venue only when source identifies one | No generic sport inference. Keep image absent unless a reviewed venue match exists. |

A venue can serve several sports. Store one canonical physical venue identity with typed sport/event relationships where evidence supports them; do not duplicate an arena into unrelated venue records solely because different sports use it. Conversely, a tennis court, golf course, motorsport layout, or temporary road course may be a distinct sub-venue and should not collapse into the larger complex when the event source names it specifically.

## Proposed future fallback and display order

1. **Primary: Wikimedia Commons image selected through a reviewed venue identity.** Use only after exact-file licence, attribution, depiction, and public redistribution/display review. Wikidata is an identity aid; Commons file metadata is the rights evidence.
2. **Secondary: TheSportsDB venue image.** Consider only if that exact image’s underlying licence/source is verifiable, the planned use is permitted, attribution is complete, and any paid/app-store subscription requirement is approved. An unknown/missing source is a rejection, not a permissive default.
3. **Final safety net: the receiving app’s existing crest-style gradient fallback.** Use when either source has no image, venue match is ambiguous, rights are incomplete, request fails, or an image is removed. Do not block event browsing while art loads.

Do not silently switch from one provider’s unlicensed asset to another. Persist a positive rights decision per image. An attribution requirement that cannot be met in the intended Android TV layout means that file is ineligible, even if it is otherwise discoverable.

## Stage 5 design checklist (not implementation)

Before the project accepts venue art into the public feed, Stage 1–2 must be complete and accepted, then a separate proposal/implementation review should settle:

- A stable SLI venue ID and reviewed QID/provider crosswalk, with match evidence and ambiguity state.
- A small, optional image set per venue (prefer one wide venue view; never assume logo, event poster, crowd photo, and venue photo are equivalent).
- A visual acceptance bar for the receiving app: use an authentic, clearly recognizable venue photograph with a wide landscape composition; target at least 1920×1080 pixels after crop and prefer a larger original where available. Never upscale a small source to meet the target. Check the actual Android TV card crop at display size; keep the venue’s defining feature inside the safe area. Reject blurry, heavily compressed, badly exposed, watermarked, poster-like, or unrelated crowd/action images. Select a consistent photographic treatment that sits well with the app’s dark UI, while keeping the venue’s real colours and appearance. Resolution alone is not a quality pass.
- Owner-supplied photographs can be candidate primary assets when the owner confirms they hold the needed rights or have explicit redistribution permission. Record the photographer/source and any required credit; still review venue identity, image quality, privacy and any visible third-party marks before publication.
- Per-image provenance sufficient for audit: source/provider, source file page, source image identifier, creator/rightsholder, licence identifier/version and URL, required attribution, modifications/crop, retrieval/review timestamps, and approval state.
- A named attribution presentation in the receiving app (visible credit and an accessible source/licence details action), approved against each licence class and TV remote navigation.
- A delivery decision: direct source URL versus SLI-hosted derivative. Either path must retain source attribution and comply with the original licence; mirroring is not a way around terms. Document host allowlisting, HTTPS, dimensions, content type, file size limits, cache lifetime, takedown/replacement handling, and stale URL behavior.
- Rights and privacy checks for identifiable people, trademarks, architecture/freedom-of-panorama concerns, and images whose framing centers athletes or spectators rather than the venue.
- A curated coverage pilot across every taxonomy family before widening publication. Report counts as “reviewed eligible / candidate venues sampled,” and label unsampled sports unknown; never convert a sample into a coverage claim.
- A review ledger and removal path so an image can be withdrawn promptly without changing the underlying event or venue record.

## Sources and review limits

Provider terms, pricing, API docs, Wikimedia policy/API guidance, and representative public activity/category pages were reviewed on 2 December 2026. TheSportsDB activity pages and Commons categories are samples only. No SLI provider credentials were used; no paid API, authenticated API, or private sports backend was accessed. Recheck mutable terms, pricing, and API limits immediately before any future integration. This document is a product/engineering rights gate, not legal advice.

## Validation record

Documentation review only. No code, schemas, tests, compilation, provider calls, API keys, image downloads, feed generation, or publication were involved. Tests, compilation, and runtime verification: **NOT RUN**.
