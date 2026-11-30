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

## Evidence and limits

- **Observed:** APK package/version/hash and embedded metadata; decompiled route/client patterns; public HTTP statuses, payload byte sizes and selected JSON counts; public SLI manifest and all event assets referenced by it; local SLI count-generation code.
- **Inferred:** KIPTV's JSON is a prepared feed attributed to TheSportsDB, and its server performs some compilation or preparation. Internal transforms, schedules, cache policy semantics and source licensing were not recovered.
- **Not established:** complete KIPTV event count, endpoint-wide completeness, KIPTV backend implementation, signed APK validity, device behavior, exact source build files, TheSportsDB terms for KIPTV's server, or whether local SLI 0.3.32 corresponds to the live 0.3.34 publisher.
- No application was run, no package installed, and no SLI source data changed in this audit.
