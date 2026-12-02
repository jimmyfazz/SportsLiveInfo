# KIPTV Sports feed and SLI comparison — 30 November 2026

## Purpose and scope

This note records a read-only comparison to identify improvements for SportsLiveInfo (SLI). It does not import KIPTV data, call its endpoints from SLI, or change B1 or KIP. No APK was installed or executed. No account, playlist, credential, or private feed data was used.

The inspected TV APK is `KIPTV-4.1-37-tv.apk`, SHA-256 `7b03d7e02b5c0b24295b74f60508915859589a378eb929161f949e0f604610dd`, package `com.kiptv.tv`, version `4.1-fire`, code 37. This evidence is for 4.1-fire/v37, not the earlier 4.0/v36 reference. APK inspection identified `TvActivity`, 17,887 classes, 1,984 resources, min SDK 24, target SDK 35. Signature verification was not performed.

## KIPTV client and build evidence

Static inspection of the APK and its JADX output found:

- Sports requests use `https://sports.kiptv.app/` and the observed request header `X-KIPTV-App: androidtv/4.1-fire`.
- The app consumes typed, prepared JSON files through a Kotlin Ktor client; the APK contains the Ktor OkHttp client module and kotlinx serialization metadata. Cache durations are implemented in the client for several resources; a zero duration on the match call is visible in the decompilation, but its exact cache meaning depends on the cache helper and is not asserted here.
- Route patterns include `v1/catalog.json`, `people.json`, `h2h/{teams}.json`, `bracket/{league}-{season}.json`, `highlights/{event}.json`, `match/{event}.json`, `player/{person}.json`, `results/{id}.json`, `table/{league}.json`, `team/{id}.json` and `winners/{league}.json`; image routes exist for league and player art.
- App text attributes the sports data to TheSportsDB. The catalog identifies provider `tsdb`. This supports attribution to TheSportsDB, but does not reveal the server-side collection, enrichment, or publication pipeline at `sports.kiptv.app`.
- APK build metadata identifies AGP 8.10.1. Kotlin metadata is 2.1.0; a separate recovered audit reports Kotlin plugin/compiler 2.1.10, but the APK does not establish the exact source Gradle wrapper or compiler pin. Compose 1.11.4, Material3 1.4.0, AndroidX TV Foundation 1.0.0, TV Material 1.1.0, Navigation Compose 2.9.0, Lifecycle 2.9.4, Activity Compose 1.10.1, DataStore 1.1.4 and Hilt 2.55 markers were found. APK metadata is not a complete source build definition.
- Native libraries include VLC/MPV and FFmpeg-related components, which are outside this sports-feed comparison.

## Live endpoint checks

Read-only GETs were made on 30 November 2026 against the public host with the client header above. These are point-in-time observations, not a service-level coverage guarantee.

| Resource | Result | Observed payload |
|---|---:|---|
| `v1/catalog.json` | 200 | 1,775,850 bytes; provider `tsdb`; 167 leagues, 4,076 teams; generated `2026-11-30T14:45:37Z` |
| `v1/team/133600.json` (Fulham) | 200 | 10,220 bytes; 10 next, 5 last fixtures, 25 squad entries |
| `v1/winners/4328.json` | 200 | 1,069 bytes; 10 season entries |
| `v1/h2h/133600-133601.json` (Fulham–Tottenham) | 200 | 3,246 bytes; 10 events |
| `v1/people.json` | 200 | 1,890,763 bytes; `teams` root collection |
| `v1/player/34145419.json` | 200 | 2,968 bytes; career 6, honours 2, milestones 1 |
| `v1/table/4328.json` | 200 | 20,881 bytes; 1 group, 30 next, 20 last rows |
| `v1/results/4328.json` | 200 | 64 bytes; empty `rows` array (successful HTTP is not evidence of result coverage) |
| `v1/match/2494111.json` | 200 | 12,474 bytes for one sampled team fixture |
| `v1/match/{id}.json` | 404 | Three other sampled IDs: 2494123, 2494133, 2494105 |
| `v1/highlights/{id}.json` | 404 | All four sampled event IDs, including 2494111 |

The sample establishes that match details are available for at least one event. It also shows that a route in the app does not imply a payload exists for every event. Guessed season-suffixed table/results/bracket paths returned 404; those guesses do not establish endpoint absence. No complete KIPTV event-row count was derived: the catalog is principally league/team metadata, while fixture records are in detail resources.

## SLI live-feed row audit

The public `LiveSports-EPG/v1/manifest.json` was generated at `2026-11-30T21:52:23+00:00`, revision `c10661c4ab9c5e1ca6e3`, format `sli/1.7`, publisher app `0.3.34`.

- Manifest `coverage.events` declares 2,931 selected/collected event records, with 456 core and 2,475 extra; it also reports 26 known sports and 141 known competitions.
- Summing the `records` fields of the event assets referenced by that manifest gives 1,335 rows: 456 core and 879 extra. The 12 fetched event assets contained 1,335 unique IDs (no duplicates in that set). Extra assets were present only for 30 Nov, 1 Dec and 2 Dec in the observed window.
- Those downloaded rows cover 19 sports and 54 competitions, from 17 distinct source IDs. Their status counts were 354 finished, 42 TBC, 62 should-be-on, 9 starting-soon, 814 upcoming, 10 postponed, 2 cancelled and 42 live. 87 rows had broadcast links; 293 had score objects.
- Source row counts: `api-sports` 450; `api-sports-basketball` 146; `api-sports-hockey` 104; `api-sports-nfl` 23; `api-sports-rugby` 12; `api-sports-baseball` 13; `api-sports-volleyball` 45; `api-sports-handball` 34; `bha` 34; `football-data` 136; `openboxing` 5; `thesportsdb` 19; `openligadb` 44; `f1` 6; `pandascore` 132; `tennis-api` 129; `cricketdata` 3.
- The rows span football 631, basketball 146, tennis 129, ice hockey 105, esports 132, horse racing 34, handball 34, American football 23, baseball 13, rugby 9, cricket 7, motorsport 8, boxing 6, golf 4, MMA 3, rugby union 3, snooker 2, darts 1 and volleyball 45.

This is a difference in counting scope, not a proven publishing defect. Both the local checkout and the current upstream source at commit `65bc39e05fc1473f4fb6fb5ac37b75072feaaebf` (0.3.34) set `coverage.events` from all selected events and separately partition records into London-date `events:<date>` and `events_extra:<date>` assets. Therefore 2,931 is not the number of rows in the currently referenced day assets. The current engine compares per-day asset `records` for publish regression, after the prior regression-gate incident. That is the correct like-for-like comparison basis.

The local checkout inspected here is at 0.3.32 (`0a69285`), while the live manifest advertises 0.3.34. GitHub CLI transport could not resolve `github.com`; the connected GitHub source tool was used to verify current upstream main, its latest commit, and the relevant 0.3.34 source excerpts. There were no open PRs at that check. Thus current count semantics were verified against upstream despite the stale local checkout.

## Source comparison and improvement candidates

SLI's manifest names multiple approved upstream source IDs, including API-Sports products, BHA, football-data.org, TheSportsDB, OpenLigaDB, F1, PandaScore, tennis and cricket providers. The current public feed is broader in source diversity than the single TheSportsDB attribution found in KIPTV's app, while KIPTV exposes useful prepared detail shapes: team fixtures/squad, head-to-head, player profiles, tables, winners, match detail and highlights.

Recommended SLI work, subject to existing rights gates:

1. Clarify count scopes in the manifest. Keep `coverage.events` compatible, but document it as selected/collected snapshot records and add an additive published-window summary derived from referenced event assets (core, extra, total, per-day). Generate it from the assets themselves so the figures cannot drift. Update schema, golden fixtures and reader compatibility tests before publishing it.
2. Measure detail availability before designing detail assets. Report per-source/per-sport coverage for team, player, standings, head-to-head and match detail, including empty and missing cases; do not use HTTP 200 alone as a coverage metric.
3. Consider additive team/person/competition detail assets only when an approved SLI upstream provides those fields and its terms allow the intended use. Preserve source IDs, timestamps and field-level provenance. Do not copy KIPTV server payloads or infer that TheSportsDB-derived detail is licensed for SLI redistribution.
4. Preserve SLI's independent source lineage and existing rights/default-deny controls. Do not turn KIPTV's `tsdb` catalog totals into an SLI coverage target: leagues/teams and dated event rows are different units.
5. Reconcile local release documentation with the publisher version once remote access is restored; the observed 0.3.34 feed is ahead of this local 0.3.32 checkout.

## Follow-up: screen evidence and detail parity roadmap — 30 November 2026

This section extends the static audit above. It separates observations of the original KIPTV app from the separate source reconstruction and from SLI feed evidence.

### Original KIPTV Android TV run

The original `com.kiptv.tv` 4.1-fire/v37 APK was installed and launched in a newly created, clean Android TV API 34 AVD on `emulator-5556`, separate from the pre-existing shared emulator. The captured display was 1920×1080. No account or playlist credentials were entered and no personal playlist data was used. The captures were temporary and are not included in this repository.

On the Sports screen, the observed hierarchy was a top navigation row, horizontally browsable date chips, a large featured-event treatment, competition rows, and event cards. Cards combine start time and participants with a playlist search or a suggested channel. The sampled screen showed football and rugby competitions; it did not establish the full sport catalogue. D-pad Down moved selection through the date and competition rails. **An event detail screen was not opened in this run**, so the live UI for match timelines, statistics and team/player pages remains unverified here. This runtime evidence confirms the rendered Sports page and part of its focus navigation only.

### Separate source-rebuild emulator result

The owner reports that `/Users/jamesfasal/KIPTV-Recovery-Attempt2/source-rebuild/` at commit `a5c985a` built from source with `:app:testDebugUnitTest :app:assembleDebug` and 16/16 unit tests passing, then verified a connected Home → Movies/Series → Live/Guide → Search/Settings/Sports navigation slice using D-pad input. This is evidence about the **hand-reconstructed, explicitly incomplete source-rebuild project**, not the original KIPTV APK. Its Sports screen uses reconstructed verified logic in a new Compose shell; the report says it has no real sports backend or playback. The reported first-use Movie detail Dialog Back quirk and remaining gaps are documented in that project’s own PLAN.md and REPORT.md. These results do not close the original-app detail-screen verification gap above.

### What SLI already provides

The local SLI 1.7 manifest snapshot already demonstrates broad event breadth and several useful detail primitives: stable competition IDs, event types, session/round/stage/venue/country, participant IDs and short names, sport-specific session labels, PPV flags, F1 weekend grouping, scores with source/time, participant/competition artwork references, standings assets and broadcast confidence. The inspected SLI day rows include cricket, golf, boxing and motorsport in addition to football and rugby. The gap is not simply adding more sport names: it is **sparse, typed, sourced detail for each event and competition**, with honest availability and freshness.

The KIPTV client model and sampled match JSON show a useful comparison point: match detail can carry live states, timeline entries, statistics and history, lineups, and venue/referee/round information. Other recovered route/model families cover team next/last fixtures and squad, player career/honours/milestones, head-to-head, tables, results, winners, brackets and highlights. These are capabilities evidenced in the APK and at selected public endpoints; they do not prove every route is populated for every event or sport.

### Proposed SLI work, in dependency order

1. **Create a detail coverage matrix before expanding collection.** For every SLI sport and competition, record which upstream supports schedule, status/score, live timeline, statistics, participants/lineups, venue, results, standings, bracket, team profile and person profile. Include records attempted, usable, partial, empty, stale and unavailable, grouped by source family and date. Do not count an HTTP 200 with an empty payload as coverage. This identifies the highest-value gaps and avoids adding duplicate provider calls where the detail already exists.
2. **Define a backward-compatible detail contract.** Keep the compact event rail row in `sli.events-day/1`. Add optional, sparse detail assets keyed by stable event/competition IDs; a detail record should carry its schema/version, source ID, observed time, freshness/expiry, completeness state, and attribution/rights eligibility. Distinguish missing, explicitly empty, partial, stale and complete. Publish no field whose source approval or redistribution right is absent. Decide the exact asset granularity only after measuring payload size and consumer behaviour; keep every asset within the existing reader size budget.
3. **Use typed sport-specific sections rather than a forced home/away shape.** Initial detail shapes should cover:
   - football, rugby, basketball and hockey: periods/clock, score events, lineup or roster, substitutions where supplied, and supported match statistics;
   - cricket: format, innings, runs/wickets/overs, batting and bowling figures, and day/session for multi-day matches;
   - tennis: draw/round, surface, set/game scores and match status;
   - F1/motorsport: event/weekend, circuit, session, classification and lap/session state;
   - boxing/MMA: event card, ordered bouts, weight class, scheduled rounds and bout state; a PPV marker must never imply that a stream is available;
   - golf: tournament/round, tee time, leaderboard and hole-level state where a licensed provider supplies it;
   - horse racing and esports: meeting/race/runner/result and tournament/game/series/map respectively.
   Only emit sport-specific facts actually supplied by an approved source; preserve unknowns as unknown rather than manufacturing zeros or default states.
4. **Add competition, team and person detail as separate optional views.** Competition profiles can expose season, format, stages/groups, recent results and a link to the already-supported standings asset. Team profiles can expose roster and next/last fixtures; person profiles can expose career/honours/milestones. Use stable provider-qualified IDs, avoid copying KIPTV payloads, and add TTLs and field-level lineage. Do not publish provider artwork unless existing rights gates explicitly allow the reference.
5. **Use a bounded detail refresh lane.** Refresh active-event details more frequently only while an event is in progress and the source supports it; collect non-live profiles on a slower cadence. Respect provider plan windows, per-key budgets, response caps, backoff and the existing last-good behavior. Keep detail refresh separate from full schedule collection so expensive calls cannot stall the main feed.
6. **Expose detail coverage and source confidence in the feed and operator UI.** Report coverage by sport and detail type, data age, partial-source state, and attribution. Keep event-to-broadcast confidence separate from sport-data confidence. A channel suggestion is not a verified broadcast; PPV classification is not stream entitlement.
7. **Validate on the TV consumer before claiming parity.** Extend the B1 read-only consumer only after the additive schema is reviewed; then compare representative football, cricket, F1, boxing, golf, tennis and rugby detail states on an Android TV device. Use synthetic fixtures in Git, no real playlist/account data. A detail capability is complete only when both its source coverage and its consumer rendering/navigation are measured.

The current public SLI snapshot showed `coverage.events` of 2,931 selected/collected records but 1,335 rows across the referenced daily assets. Preserve the audit’s scope distinction: detail coverage must be reported against actual published detail rows/assets, separately from internal selected-event counts. SLI’s breadth and source attribution already exceed what this KIPTV sample proves; KIPTV is a useful **detail UX/model reference**, not a completeness or rights benchmark.

### SLI implementation started — 1 December 2026

The source-code-only inventory of emitted fields and sport-specific gaps is in [`SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`](SLI_SPORT_DETAIL_ADAPTER_MATRIX.md). It marks unverified provider capabilities as unknown and prioritizes cricket scorecards, tennis set scores and separately budgeted match-detail collection.

The adapter inventory and official provider rights review are recorded in [`SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`](SLI_SPORT_DETAIL_ADAPTER_MATRIX.md). CricketData documents innings and scorecard payloads, and API-Sports documents richer fixture detail endpoints. The reviewed terms do not establish public-feed redistribution permission, so the fields may be displayed only in the local personal-use UI for now. Do not add new detail API requests or publish those records remotely until the owner confirms explicit rights and verifies account plan/quota.

On 2 December the existing CricketData `/matches` response was used for a local-only improvement: non-Test compact innings runs/wickets/overs are now retained in the Home Assistant event snapshot and rendered on the local Sports events page with their source observation time. This adds no API calls and changes no public or private GitHub feed assets. The local Sports events page also surfaces existing season, round/stage, session, venue, explicit venue city/country/capacity where supplied, combat weight-class and PPV-marker metadata, and only displays match scores passing the existing score-approval gate. Merged venue details are borrowed only when providers agree; competition country is not presented as stadium location. Capacity is usually absent from fixture payloads, so it is never inferred and no venue lookup requests were added. A collapsed per-sport local coverage table counts the fields present in the collected event snapshot, explicitly not upstream-wide availability. Football event rows can also show standings context when the current cached table matches the exact competition and both teams uniquely; incomplete tables are labeled. Full scorecards and multi-day Test innings are still absent; public-feed publication remains gated on written rights.

A 2 December provider review found the lowest-cost near-term football detail is optional data already embedded in football-data.org match responses; SLI now reads it locally when present, without new calls. API-Sports and Sportmonks document deeper match-center detail, DataGolf specializes in golf leaderboards/stats, OpenF1 adds telemetry and timing, and Wikidata may fill some static stadium capacity facts. These are not blanket source approvals: the review records current plan limits and terms in the adapter matrix and rights register. No new provider was connected or paid for.

The first implementation slice adds `coverage.published_window` with exact daily/core/extra/history row counts and published standings competition IDs; `details_by_sport` counts published rows carrying participant IDs, scores, venue, round/stage, season, circuit ID, artwork references, PPV, sessions and broadcast links. `source_rows` adds non-additive provider appearances by sport and `multi_source_rows` counts merged events, without pretending merged fields have per-source provenance. `standings_tables` summarizes each actually published standings asset with season, source, observation time, completeness, and team/group counts, without duplicating table rows. It also retains explicit season labels in supported event adapters and exposes provider-supplied F1 circuit IDs and rounds. This is a backward-compatible measurement and metadata improvement; it does **not** yet add timelines, statistics, lineups, golf leaderboards, cricket innings, fight-card profiles or team/person detail payloads. Those require source-by-source availability, plan/quota and redistribution-right review before adding detail collection.

The schema fixtures were regenerated on the feature branch. The automated test suite has not been run for this implementation slice; do not treat it as production-ready until the required offline tests, cross-reader checks and licensed-source validation pass.

## Evidence and limits

- **Observed:** APK package/version/hash and embedded metadata; decompiled route/client patterns; selected public HTTP statuses, payload byte sizes and JSON counts; public SLI manifest and event assets; local SLI count-generation code; the original APK launched on a separate clean Android TV AVD and the Sports page captured at 1920×1080.
- **Owner-reported, not independently reproduced here:** source-rebuild commit `a5c985a`, its build and unit-test results, D-pad screen paths, four emulator-found fixes and remaining gaps.
- **Inferred:** KIPTV's JSON is a prepared feed attributed to TheSportsDB, and its server performs some compilation or preparation. Internal transforms, schedules, cache policy semantics and source licensing were not recovered.
- **Not established:** complete KIPTV event count, endpoint-wide completeness, KIPTV backend implementation, signed APK validity, detail-screen UI or D-pad return behavior, exact source build files, TheSportsDB terms for KIPTV's server, or whether local SLI 0.3.32 corresponds to the live 0.3.34 publisher. The latest host lookup of `sports.kiptv.app` failed to resolve, so no live catalog refresh was confirmed after the earlier point-in-time endpoint checks.
- No SLI runtime/source data, credentials, or APK artifacts were added to Git. The original-app emulator run was on `emulator-5556`; the shared `emulator-5554` was not used in the follow-up run.
