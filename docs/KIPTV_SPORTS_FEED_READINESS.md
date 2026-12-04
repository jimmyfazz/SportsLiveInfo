# KIPTV Sports consumer readiness for SportsLiveInfo

**Status:** the analysis and staged recommendations below remain the original readiness audit; see the dated implementation follow-up at the end. They map recovered KIPTV 4.1 consumer models to SLI and do not describe a KIPTV reader implementation.

## Evidence and scope

Target examined: the local recovered/decompiled KIPTV 4.1 project (`com.kiptv.tv`, version code 37) in `KIPTV-Recovered-4.1`. This is static evidence from its JADX serializers, data classes, route declarations and existing recovery audits. It is not the original source repository, does not prove every branch ran, and does not describe the unfinished/current KIPTV APK decompilation. No KIPTV service was queried in this audit.

Key local evidence includes:

- `kotlin-reconstruction/src/main/kotlin/com/kiptv/recovered/sports/SportsFeedEvent.kt`: reconstructed event/live-overlay fields.
- `SportsFeedEvent$$serializer.java`, `SportsFeedTeam$$serializer.java`, `SportsFeedLeague$$serializer.java`: serialized event, team and league fields.
- `SportsMatchFile$$serializer.java` and nested serializers: match state, timeline, statistics, lineups and event info.
- `SportsTableFile`, `SportsResultsFile`, `SportsBracketFile`, `SportsWinnersFile`, `SportsTeamFile`, `SportsPlayerFile`, `SportsPeopleFile`, `SportsStadiumsFile`, `SportsH2HFile` and `SportsHighlightsFile`: separate detail/catalog families.
- `B6/z.java`: match, team, league, player and session routes.
- `kotlin-reconstruction/FRONTEND_RUNTIME_AND_SOURCE_AUDIT.md` and `ERROR_RECOVERY_APP_METHODS.md`: screen evidence, reconstructed section policy and limits.

The decompiled Sports repository state names `catalog`, `eventsByDay`, `eventById`, `matches`, `repeats`, `archive`, `channels`, channel languages/countries, guide/category league maps, stadium images and extra events. The screen has a date strip, featured event area, event rails and an expandable other-leagues area. Reconstructed section logic prioritizes live/followed-team events, then followed leagues, and groups remaining leagues. It depends on user preferences for selected sports and followed teams/leagues.

## Consumer needs mapped to the current SLI feed

| KIPTV consumer need | Recovered fields or asset family | SLI today | Readiness gap |
|---|---|---|---|
| Schedule cards and date rails | ID, sport, league, home/away or event name, kickoff, date-only, status/raw status, progress, score, round, venue | Day assets, taxonomy, status/live assets, optional score, participant IDs/short names/crests and feature rank | Adapt UTC ISO strings to epoch milliseconds; preserve date-only and uncertain times; do not assume participant index 0 is home unless the source says so. |
| Team/league naming, search and follows | Stable team ID, full/short name, sport, league membership, aliases, country, season, language, live marker, team colours/badge/stadium | Competition taxonomy and participant metadata exist; full team/league catalog and stable alias graph do not | Establish canonical participant IDs and alias/crosswalk semantics. SLI's `key:` participant fallback may change when a provider ID becomes known, so it must not silently become a durable user-favourite key. |
| Live state and scores | Status, raw status, match clock/progress, score, observation time/history | Separate live asset and expiry rules; optional approved-source scores | Keep stale status from becoming LIVE; map score only when participant alignment is proven; retain source and observation time. |
| Match detail | State history; timeline kind/detail/minute/side/player/assist; stats snapshots; lineups/formations; venue/referee/spectators/round | Some local SLI event detail renderers exist, but these are not all in the public event-day schema | No public match-detail asset family; make detail optional and load only when the match is opened. |
| Competition detail | Table groups/rows, form, fixtures/results, bracket rounds/ties/legs, winners and seasons | Standings assets cover selected football competitions | Add results/brackets/season records only where source coverage and publication rights are documented. Model league tables separately from race/tournament leaderboards. |
| Team and player detail | Stadium, capacity, location, squad; player biography, nationality, position, career, honours, milestones and seasons | Event venue and limited participant metadata only; local SLI event rendering has richer facts than the public contract | Separate profile assets and stable entity links; do not infer a stadium from a name-only join. Avoid personal/social fields unless necessary, sourced and rights-approved. |
| Broadcast and play actions | Event TV listing plus channel, language/country/guide maps and live/catch-up callbacks | SLI has guide-listed/verified broadcast link concepts and canonical channel IDs | Preserve evidence level and territory. KIPTV's compact `tv` keys (`k`, `c`, `x`) remain semantically unresolved; do not imitate them. KIP must resolve a link against its current local lineup before enabling play. |
| Featured ordering | Event priority, live state, followed teams/leagues, selected sports and day | SLI publishes `feature_rank`, `today` ordering and display policy; KIPTV applies user follow preferences locally | Keep user preferences local. Use SLI ranking as a default/tie-break for remaining events, not as a replacement for KIPTV's followed-team/league ordering. |
| Loading/empty/error/stale states | Load phase, event availability, cached catalog and last-good data | SLI manifest freshness, health and coverage assets | Distinguish empty schedule, source-partial, stale snapshot and fetch failure; retain last-good data on transient errors. |

## Recommended SLI work before the KIPTV reader

### 1. Freeze an adapter contract, not KIPTV's private wire format

Define a documented mapping from SLI entities to a clean KIP Sports domain model. Keep SLI's normalized IDs and provenance. Do not reproduce the original `sports.kiptv.app` endpoint format or its unresolved compact TV keys. The target app can adapt the public SLI contract locally.

Explicit mapping is needed for: UTC ISO time to epoch milliseconds; `start_precision` to date-only/not-before/time-TBC display; normalized status and `live_until_utc`; SLI participant ordering versus verified home/away; structured score to sport-aware display; competition ID and season/session; and channel-link status to user-facing confidence/action.

### 2. Add stable participant/team and competition identity

Publish a compact optional sports catalogue/identity asset with stable SLI entity IDs, display and short names, sport, country, competition membership, reviewed aliases and source identifiers. Treat source-specific IDs as crosswalk values, not public canonical IDs. Keep follows bound to stable IDs. Include badge/colour/stadium references only after rights and URL/cache rules are recorded.

### 3. Add event hierarchy and sport-specific detail by reference

Keep day assets small. Add an optional `detail_ref` to an event and immutable content-addressed detail documents fetched lazily. Use a common envelope (`schema`, `event_id`, `observed_at`, `source`, provenance/completeness) with typed optional sections rather than a bag of provider JSON. Proposed first detail families:

- match timeline, period scores, statistics and lineups;
- cricket innings/scorecard scope and day/session context;
- competition tables, race/tournament leaderboards, results and brackets;
- venue and team profile;
- player profile only after scope, rights and privacy review.

Each family needs size ceilings, stale/partial semantics, source attribution, cache expiry and safe missing-data behavior. Do not insert raw provider payloads into the public feed. Any new asset kind/capability requires schema, manifest, golden fixtures, reader unknown-field/asset behavior and consumer compatibility review before publication.

### 4. Measure multi-sport coverage

For every enabled sport and priority competition, record covered time window, source family, last successful collection, completeness/pagination state and rows accepted/rejected. Report `complete`, `partial`, `stale`, `unavailable` or `unknown`; an empty provider response does not prove that no event exists. Keep source-family independence visible so mirrored providers do not count as corroboration. Taxonomy breadth is not proof of event-coverage breadth.

### 5. Preserve presentation decisions as feed inputs

Keep event ranking and deterministic tie-break rules documented in SLI. Keep featured team/league rules and preferences device-side. Supply all in-scope candidates, not just the ten currently featured cards. Include hierarchy for F1 weekend sessions, multi-day cricket, tennis rounds, golf rounds, and boxing/MMA cards and bouts. The consumer can then build the recovered rails without sport-specific assumptions in its network parser.

### 6. Stage delivery

1. **Reader foundation:** fixture-backed mapping for current manifest/day/live/taxonomy/standings assets; stable time/status/score/broadcast semantics.
2. **Browse parity:** team/league identity catalogue, all candidate events, selected-day grouping, stable IDs, deterministic ordering, coverage-aware loading/empty states.
3. **First rich detail:** match timeline/stats/lineups and venue facts from existing, permitted payloads; separate on-demand assets.
4. **Multi-sport depth:** competition formats, tournament/race results, brackets and season winners, prioritized by measured source coverage.
5. **Profiles and media:** team/player profiles, stadium imagery and highlights only after rights, privacy and attribution review.
6. **Acceptance:** sanitized multi-sport fixtures and receiver checks for backward compatibility, stale/live expiry, unknown fields, missing detail, score orientation, date-only events, and ten-device read-only/no-upstream-call behavior.

## Immediate recommendation

Start with the reader foundation and catalog/identity gap. Then add match detail from already collected, documented, publication-permitted fields before adding providers or endpoints. Do not change the public feed until identity/detail schemas have synthetic fixtures and the receiving app proves it safely ignores unknown optional assets.

This readiness plan does **not** claim current SLI source coverage is comprehensive or that every KIPTV detail type is available from SLI sources. Installed coverage and collection health remain in [`CURRENT_STATUS.md`](CURRENT_STATUS.md); live-provider, rights and current-KIPTV-decompilation checks remain separate gates.

## 2 December 2026 — Stage 1–2 offline producer foundation

- **Changes:** added deterministic fixture-backed browse candidate IDs, a sport-neutral participant and competition catalogue, selected-day all-candidate indexes, ordering/grouping, and explicit `unknown`/`partial`/`stale`/`unavailable` coverage semantics. Existing timestamp, status, score, broadcast and standings mappings remain covered by fixtures. Candidate names are not fuzzy-merged; participant kind/country are not inferred.
- **Publication gate:** the extension is `sli/1.8` behind `publish_sports_browse`, default **false**. Existing feed output remains on its established `sli/1.6` or `sli/1.7` path unless explicitly enabled. No live source calls or public feed changes were made. This does not complete Stage 1–2 acceptance: a receiving KIPTV reader has not validated unknown assets, IDs or empty/stale handling.
- **Validation:** see the matching dated entry in [`IMPLEMENTATION_PROGRESS.md`](IMPLEMENTATION_PROGRESS.md) for exact test totals and commands.
- **NOT RUN:** receiving-app compatibility/device checks, live-provider coverage checks, Home Assistant runtime verification, deployment or publication.
