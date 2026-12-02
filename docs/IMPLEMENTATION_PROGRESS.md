Warning: truncated output (original token count: 28577)
Total output lines: 811

# SportsLiveInfo — implementation progress and agent handover

> **Current documentation context — reviewed 12 November 2026.** Experimental v0.3.1 source is present (13 Nov code audit fixes: see docs/archive/CODE_AUDIT_AND_FIXES_2026-11-13.md). Current source/test evidence and open deployment gates are centralized in CURRENT_STATUS; historical version receipts elsewhere are not current pass claims.
> **Repository roles:** [SportsLiveInfo](https://github.com/jimmyfazz/SportsLiveInfo) is the public App source and installation repository; [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is PUBLIC daily data only. [Current status and evidence](CURRENT_STATUS.md).

## 2 December 2026 — 0.3.37 release and Home Assistant verification

- PR #66 merged as `e2cd459d2b979cfb5264c5d6a80c6b0654e29367`; release CI passed. The candidate passed 697 local tests, compileall, version consistency and fixture regeneration.
- Before update, two app-only backups of 0.3.36 were confirmed (`f2f30efa`, `50d20e5c`); neither was removed. Home Assistant now reports 0.3.37, started, no update pending. Supervisor log: `Ingress HTTP ready on internal port 8099`.
- The authenticated Sports events page shows 3,344 rows from the retained 17:06 UTC snapshot. Combined `api_sports` source and missing venue-capacity filters return 676 events in 13 competition groups. The filter interaction is verified; this is not evidence of a fresh collection.
- No sports refresh or feed publish was triggered. A post-update diagnostics page check was NOT RUN. No TV/device verification was performed.
- Local checkout is consolidated on clean `main` at the release merge commit. Next data-quality step: inspect sanitized responses already saved by SLI to identify additional sport-specific detail fields available without expanding provider calls; keep any added fields local until rights and publication scope are established.

## 2 December 2026 — 0.3.36 deployment verified

- Release commit `b82b8cd4f88049b3bc236d3d6249253faab8977b` (PR #61) is installed on the connected Home Assistant. App-only backup `654799e8` was made from 0.3.35 first.
- Supervisor read-back: 0.3.36, started, watchdog on, no update pending. Authenticated UI: ingress healthy; collection completed 17:06 GMT with 71/71 sources; publishing succeeded 17:37 GMT; no currently failing sources. Sports events page shows 3,344 events from snapshot 17:06 UTC.
- The old disabled-Georgia `iptv_epg_ge` failure alert cleared. Remaining advisories are dictionary size (83% of the 8 MiB reader cap) and public feed history growth (about 8.97 GB/year at the measured rate). Live status still shows API-Sports basketball/hockey backoff and TheSportsDB partial results; these remain provider limits/backoff, not verified release regressions.
- Release PR did not receive a GitHub Actions check run. The underlying code fix PR #59 passed CI; local release validation passed 693 tests, `compileall`, version consistency and 21 fixture regenerations. Recent Supervisor logs show ingress ready with no errors in the fetched window.
- No manual sports refresh was triggered. UI verification used the authenticated Home Assistant page and contains no personal playlist/account data. See [`CURRENT_STATUS.md`](CURRENT_STATUS.md) for the live evidence and caveats.

## 2 December 2026 — local event detail triage

- The private events page now filters by contributing source and missing-detail categories, and summarizes competitions in the filtered local window with links back to each category. The full-snapshot coverage table remains unfiltered and labels missing values as observed gaps, not provider-wide absence.
- Regression test covers source + missing-detail filtering and competition grouping. Validated on the combined tree: full tests, `compileall`, version consistency, feed fixture regeneration and `git diff --check` passed.
- No provider calls, feed fields/assets, collection or publication behavior changed. Live Home Assistant UI verification NOT RUN; do not deploy until the updated page is reviewed.
- Next: inspect sanitized existing provider payloads for sport-specific detail fields; only add mappings for documented fields in already-collected responses. Research any venue enrichment with stable IDs and terms before implementation.

## 2 December 2026 — 0.3.37 release candidate

- Packages the merged PR #64 football form and PR #65 event-source/detail filters and competition overview. No upstream sports requests, public feed contract, fixtures beyond version metadata, or HA account data were added.
- Validation on the candidate: full offline suite passed (697 tests), `compileall`, version consistency and all 21 golden feed fixtures passed; local `pyflakes` is not installed. One earlier full-suite run had transient failures; the focused failure check and full rerun passed.
- The connected app remains at 0.3.36 pending release. Backup → store refresh → update → version/log check follows the 15 November handover. Home Assistant UI verification of the new filters is still pending.

## 2 December 2026 — recovered KIPTV Sports feed readiness audit

- Mapped recovered KIPTV 4.1's event/live/catalog and detail models against SLI's public contract. The consumer expects more than event cards: match timeline/statistics/lineups, competition tables/results/brackets, team/player profiles, venue context, and locally resolved broadcast/play actions.
- Confirmed the main contract gaps: SLI day events are a useful browse foundation, but the public feed does not yet provide the full team/league catalog or KIPTV's detail asset families. Existing local SLI detail rendering is not evidence those fields are in the public projection.
- Added [`KIPTV_SPORTS_FEED_READINESS.md`](KIPTV_SPORTS_FEED_READINESS.md) with evidence boundaries, a field-by-field map, staged SLI work, and compatibility/rights gates. No KIPTV code, API calls, public assets, or schemas changed.
- Validation: documentation review and `git diff --check`. Tests, compilation, live providers, current KIPTV artifact/runtime, and provider-rights recheck: NOT RUN.

## 2 December 2026 — local football team-form detail (branch `codex/football-result-history`)

- **Request / observable result:** carry the KIPTV-style recent football form into SLI's local event detail, showing each team's latest available W/D/L sequence only when a fresh standings row exactly matches the event's competition and participant.
- **Baseline:** `origin/main` at `44ae499`; the existing local detail already joins exact-competition standings and team positions, and the standings decoder validates optional form as W/D/L.
- **Change:** append up to the five newest form letters from those existing standings rows to the existing collapsed table detail. The sequence is labelled oldest to newest and follows the standings asset's observation time. No new provider calls, storage, schema, feed or publication behavior.
- **Validation:** focused form tests pass (3/3); full offline suite passes (696 tests); `compileall` and `git diff --check` pass. Golden fixtures regenerated with no asset changes.
- **NOT RUN:** pyflakes is unavailable in the current Python 3.15 environment; live football-data/standings payloads, Home Assistant browser verification, Android TV consumer changes, or feed publication. The display is local only and introduces no new rights scope.

**Updated:** 12 November 2026  
**Repository:** `jimmyfazz/SportsLiveInfo` (public; it was private when this section was written on 12 November 2026).  
**Historical v0.2 development branch:** `feat/haos-epg-coverage-openligadb-v0.2-20261112`; PR #2. Historical PR #1 delivered v0.1.0.

## 2 December 2026 — local football match context

- **Evidence:** official football-data.org v4 Match documentation shows optional `minute`, `injuryTime`, `attendance` and `referees` fields on the match resource. SLI already collects match-list responses, but did not retain these fields.
- **Change:** parse bounded clock, attendance and official data when present in the existing response, preserve `football-data.org` provenance during cross-source fusion, and render the facts in the local-only match detail disclosure. No extra endpoint, API call, quota use or feed field.
- **Validation:** focused football detail/fusion tests pass (6); full offline suite passes (692); `compileall` and `git diff --check` pass. Golden fixtures regenerated with no file changes. Local pyflakes is unavailable; CI is pending.
- **NOT RUN:** live football-data account/payload or Home Assistant UI. Optional fields may be absent by competition or plan tier.
- **Source:** [official v4 Match resource](https://docs.football-data.org/general/v4/match.html).

## 2 December 2026 — local Test cricket innings detail

- **Coverage evidence:** the coverage-by-sport/source report is implemented in the local Sports events page, but this checkout has no installed Home Assistant `/data/sportsliveinfo.sqlite3` snapshot. Therefore no actual saved-window provider ranking was claimed. Source inspection identified one concrete gap: `cricketdata_events` discarded compact innings scores for Test rows even when the existing `/matches` response included them.
- **Change:** retain those existing match-wide innings summaries across the generated Test-day events and label them as match-wide/repeated in the private local UI. No new provider endpoint, quota, feed field or publication path is introduced.
- **Validation:** focused tests pass (2/2); full offline suite passes (689 tests); `compileall` and `git diff --check` pass. Golden fixtures were regenerated with no file changes. The configured `pyflakes` check could not run because the Mac Python 3.15 environment does not have that module installed; CI has not run yet.
- **NOT RUN:** live CricketData API, installed Home Assistant UI, current provider account coverage, or any provider-rights confirmation. Full batting/bowling/ball-by-ball and per-day Test scorecards remain separate work.

## 2 December 2026 — preserve Test scorecard scope through event fusion

- **Root cause:** `linking.merge_events` copied CricketData's compact innings rows and observed-at timestamp to a corroborated cricket event, but discarded `cricket_scorecard_scope`. On a Test fixture contributed by another provider, the local page therefore showed match-wide figures without the explanatory note.
- **Change:** event fusion now carries the `match` scope from the CricketData row along with the innings and timestamp. This remains local-only and does not change provider calls or either GitHub feed projection.
- **Validation:** focused cricket detail suite passes (3 tests), full offline suite passes (690 tests), `compileall` and golden fixture regeneration pass; generated fixtures are unchanged. Local pyflakes is unavailable; CI pending.
- **NOT RUN:** live provider, installed Home Assistant UI or deployment. The real HA snapshot database remains unavailable from this source checkout.

## 21 November 2026 — live budget fix, live-budget advisory, docs refresh (0.3.28, branch `s6-live-budget`; owner approved CA-09)

- **Root cause (evidence):** on 21 Nov live publishes ran every 15 minutes from 08:43 to 10:13 UTC, then at 10:28 and 11:13, then none until the 12:14 collection although six events were live at 12:00. `engine.live_lane` polled the API-Sports live board every 15 minutes whenever any collected event, extra tier included, was in its window, and `LIVE_DAILY_BUDGET` was 40 calls per product a day (10 hours at 15 minutes), exhausted at about 11:13 UTC.
- **Change:** only core-tier candidates (`feed.event_tier`) trigger a board read; extras are updated opportunistically. Budget computed from the plan (`live_daily_budget` = 80 - 20 = 60; the old extra stop at total use >= limit - reserve double-counted scheduled calls and is replaced by the hard limit for live and settle). `live_allowance`: 30% of the budget (18 calls) held until 17:00 UTC; below 25% left, 30-minute polling while a core event is live. Advisory `live_budget_exhausted:<product>` (200, de-duplicated, clears on the new UTC day or recovery) with a Home Assistant notification; per-product counters in `live_budget` state, the Scheduler page and Service health.
- **Results:** compileall clean, `unittest discover` 657 tests pass (646 baseline plus 11 in `tests/test_live_budget.py`; a MemoryError line from a mock is expected). A simulated Saturday (06:00-23:45 UTC, 15-minute ticks, scheduled and settle calls counted) makes 56 live calls, 16 of them in 17:00-23:00 UTC, and the last at 23:45; an extra-only day makes none. Golden fixtures regenerated (version string only).
- **Docs:** README, add-on README and DOCS, CURRENT_STATUS, contract header, RUNBOOK, DOCUMENTATION_INDEX, OPERATIONS_HARDENING, CHANGELOG headings 0.3.25 to 0.3.27 tidied and 0.3.28 added.
- **NOT RUN:** Home Assistant update, a real notification, a live API-Sports call. The lead backs up and updates Home Assistant. "Prefer fixtures starting within the next 2 hours" was not implemented: the lane only sees events from their start time, it does not pre-poll.

## 20 November 2026 — follow-ups: blocked-publish alert, Publishing toggles, seeded-table review (branch `s3-followups`)

- Root cause: the regression gate stored publisher state `blocked` but `health.py` only counted `failed` rows, so a refusal raised no notification or stall code (runbook finding). Fix: snapshot `publish_gate` (latest non-preview publisher row is `blocked`) and advisory code `publish_gate_blocked` (new name; `publish_blocked` already meant two failed publishes).
- Publishing page: crest toggles with attestation, read-only link-policy line, override form for the seeded tables (`hints.tables_from_config`, validation in `hints.py` and `Store.configure`).
- `docs/SEEDED_TABLES_REVIEW.md`: every seeded entry, its source (none in the repo for most), verified and unverified real-world facts, owner checklist.
- Gate: compileall and `unittest discover` pass (see final run in the session report); golden fixtures regenerated with no diff. NOT RUN: Home Assistant deploy, a real notification, B1 copy of fixtures.

## 20 November 2026 — event metadata, feature ranking and F1 weekends (branch `s2-metadata` for `feat/event-metadata-ranking`)

- **Decision (owner):** rights permitted; everything additive and tolerant so B1G never breaks. SLI decides, B1G follows the feed.
- **Change:** new `metadata.py` (icons and sport order, short names, participant ids, competition logo gating, `feature_rank`, PPV, F1 `session_label` and `weekend_id`); taxonomy, event, today and manifest additions in `feed.py`; API-Sports league ids and OpenF1 meeting keys carried by the decoders; competition logo merge in `linking.merge_events`; nation-name tolerance in `taxonomy.py`. Schemas, golden fixtures, contract section 4.3 and CHANGELOG updated.
- **Results:** compileall and `unittest discover` pass, 469 tests (442 baseline plus 27 new). One old assertion changed deliberately: `today.featured_event_ids` is now the top 10 by rank.
- **NOT RUN:** a rerun against the live feed or Home Assistant (so the "0 of 121 events carry tags" cause is not proven; the pipeline tags fixtures correctly and only exact nation names matched), B1G reading the new fields, the B1 fixture copy, a deploy. No version bump.

## 20 November 2026 — owner statement; fresh-install defaults for scores and crests (branch `chore/defaults-owner-assertion`)
- **Owner statement:** the owner stated that all rights are permitted for this application's use. Recorded in `docs/RIGHTS_RECORD.md` as the owner's statement only. Supplier terms were NOT independently read or verified from the cloud session.
- **Change:** fresh-install defaults `score_approvals` = `["api_sports", "football_data"]` and `publish_crest_refs` = `true`. `publication_approvals` unchanged (empty). A stored configuration without the keys keeps `[]` and `false`. Kill switches tested. Golden fixtures pinned to the legacy values in the generator, so the committed fixtures are unchanged.
- **Results:** `compileall` clean; `unittest discover` 451 pass (442 before, 9 new). Regenerating the golden fixtures gives no diff.
- **Owner to do:** tick sources in Publishing, Publication rights register (with attestation) before anything is public; confirm `approval_log`; decide whether existing installs should also take the new defaults (they do not at present).
- **NOT RUN:** a live API-Sports or football-data.org call, Home Assistant, a deploy. No version bump, no PR, no merge.

## 20 November 2026 — operations runbook and documentation consolidation (branch `s2-runbook`, docs only)

- **Result:** `docs/RUNBOOK.md` added and listed in `DOCUMENTATION_INDEX.md`. `docs/CODE_AUDIT_AND_FIXES_2026-11-13.md` moved to `docs/archive/` with `git mv`; its two inbound links (index and this file) now point at the archive. No other file was moved: the 15 Nov audit, the handovers, the feed contract, the rights record and the B1G backlog are current or binding.
- **Link check:** relative Markdown links in every tracked `.md` file, run before and after. Before: 248 links in 47 files, 1 broken. After: 261 links in 48 files, the same 1 broken. The broken one predates this change: `docs/archive/FORENSIC_SOURCE_AND_LOGIC_INVESTIGATION_2026-11-12.md` line 112 has a literal `...` target. Left alone (archived record).
- **Found while checking the code (for the owner to decide, not changed here):**
  1. `sportsliveinfo/DOCS.md` says the GitHub connection test is GET-only. The code (`engine.py`, connection test) also makes an unreferenced blob write probe. The UI copy says the same.
  2. A regression-gate refusal is recorded as publisher state `blocked`. That state does not count toward the two-failure publish notification or any stall code.
  3. `publish_crest_refs` and `crest_device_lookup_thesportsdb` have no UI. `crest_device_lookup_thesportsdb` only sets a manifest flag; no lookup code exists.
  4. No code path republishes an earlier revision. The runbook gives a manual git procedure and says it is not supported by the App.
  5. There is no standings source, quota or kill switch at `13a8994` (superseded: the standings asset, quota and `publish_standings` kill switch arrive with `feat/standings-asset`, merged in release/20nov).
- **NOT RUN:** the Python suite (no code changed) and the stall checks on a device.
- **Sources read:** `engine.py` (`_publish_job`, `_commit_feed`, `publish_regression`, `_live_tick`, `settle_pass`), `health.py` (`snapshot`, `raw_reasons`, `healthz`), `storage.py` (`DEFAULT`, `configure`), `feed.py` (`crest_settings`, `build_feed` manifest fields), `server.py` (`_action`, Publishing, Scheduler and Diagnostics pages).

## 20 November 2026 — scores per source behind a rights flag (branch `feat/scores-sli-1-7`)

- **Decision (advisor):** ship scores per source behind `score_approvals`, default off; the owner must read the API-Sports and football-data.org terms and approve before anything is published. Design is additive (`sli/1.7`, capability `scores`, `min_reader_minor` unchanged).
- **Change:** decoders keep goals and scores; live lane and settle pass store them with the status observation; a changed score republishes the live asset; merge re-aligns scores to the published participants order; feed publishes final scores in day assets and live scores in the live asset only for approved sources and sports; manifest `compatibility.scores` and `rights.scores`; Ingress approval form; contract §4.4, schemas, SOURCE_REGISTRY, CHANGELOG. See CHANGELOG, Unreleased.
- **Results:** compileall and `unittest discover` pass (see the gate line in the hand-off); the existing golden fixtures are unchanged (disabled output is byte-identical); `schemas/fixtures/sli-v1-scores` is the new `sli/1.7` variant.
- **NOT RUN:** a live API-Sports or football-data.org call, Home Assistant, a deploy; no version bump. The owner must stil…18577 tokens truncated…on 4). Results: compileall clean; `unittest discover` passes (646 tests: 633 plus 13 in `tests/test_owner_calls_20nov.py`; MemoryError line from a mock is expected). Not verified in production: live commit volume on a Saturday, and the regression gate on the first publish after the upgrade.

## 30 November 2026 — KIPTV sports feed comparison

- **Base:** current upstream `main` commit `65bc39e05fc1473f4fb6fb5ac37b75072feaaebf` (0.3.34); no open PRs at inspection. Shell `git fetch` could not resolve GitHub, so current upstream was verified through the connected GitHub source API.
- **Audit:** [KIPTV Sports feed and SLI comparison](KIPTV_SPORTS_FEED_AUDIT_2026-11-30.md). APK evidence is KIPTV 4.1-fire/v37; live endpoint status samples and public SLI assets were checked. No app run/install.
- **Count:** public manifest says 2,931 selected/collected records; 12 referenced event assets contain 1,335 unique rows (456 core, 879 extra). Current upstream `feed.py` confirms `coverage.events` counts selected events, while `engine.py` regression logic compares per-day published asset records. This is a scope distinction, not a confirmed publication defect.
- **Validation:** documentation-only; `git diff --check` passed locally. Test suite not run. No feed, app, Home Assistant, B1 or KIP changes.
- **Status:** audit and references are on this documentation branch; PR and merge pending.

## 30 November 2026 — KIPTV detail parity follow-up

- **Branch:** `codex/kiptv-sli-detail-followup-20261130`, based on fetched upstream `b0864f2` (0.3.34). This is a documentation-only follow-up to the existing audit; it does not change provider code, feed data, schema, B1 or KIP.
- **Original APK runtime:** KIPTV 4.1-fire/v37 was installed and launched on a clean, separate Android TV API 34 AVD (`emulator-5556`). Sports screen capture at 1920×1080 confirmed the top nav, date rail, featured event, competition rails and event cards, with D-pad movement through the date/competition rails. The run did not open an event detail. No credentials or playlist data were entered. Temporary captures remain outside Git.
- **Reconstruction:** owner-reported source-rebuild commit `a5c985a` has a clean assemble and 16/16 unit tests, with a connected screen/navigation slice, but no real backend or playback. It is explicitly recorded as reconstructed-project evidence, not original KIPTV parity; details are in `docs/KIPTV_SPORTS_FEED_AUDIT_2026-11-30.md`.
- **Proposal:** add measured per-sport/per-detail coverage, then an additive sparse detail contract for event/competition/team/person data, typed for each sport and source/time/rights aware. Keep compact event rows, size caps, source quota and broadcast-confidence gates. The full staged proposal and unsupported claims are documented in the audit addendum.
- **Validation:** documentation-only; `git diff --check` passed; no test suite run and no feed publication. Host DNS currently failed for `sports.kiptv.app`, so its latest catalog could not be revalidated.
- **Status:** local worktree update; not pushed or merged.

## 1 December 2026 — SLI published detail coverage baseline

- **Branch:** `codex/sports-detail-pipeline-20261201`, based on the local KIPTV audit follow-up commit, itself based on fetched upstream `b0864f2` (0.3.34).
- **Changes:** `feed.py` now reports exact rows in listed event day assets (`published_window`) separately from legacy selected-snapshot totals, including per-day/core/extra/history counts and published standings competitions. It reports per-sport presence counts for currently emitted detail fields, plus event IDs represented in the optional live and live-score overlay. The event adapters preserve explicit season labels where supplied and publish F1 circuit IDs/rounds; no season or circuit value is inferred from dates/names.
- **Contract/docs:** added optional manifest capabilities `published_window_coverage` and `event_detail_coverage`; extended manifest and event schemas, the SLI contract, changelog and KIPTV audit. `sli/1.7` remains backward-compatible; existing readers ignore the additions.
- **Data/risk:** no provider calls, keys, external datasets, feed publication, Home Assistant deployment, B1 or KIP changes. This establishes coverage measurement and enriches existing event data; timelines, match statistics, lineups, competition/team/person profiles and sport-specific results are still not collected.
- **Validation:** schema JSON parses, `git diff --check` passes, and `tools/generate_feed_fixtures.py` regenerated both manifests and the changed synthetic F1 event assets. The test suite was not run (per task instructions); provider-specific and B1 interop tests remain required before release.
- **Status:** implementation committed locally as `a6f48f5`; not pushed or merged.

## 1 December 2026 — SLI source contribution coverage

- **Changes:** extended `coverage.published_window` with per-source published row appearances by sport and `multi_source_rows`. A merged event is counted once for each listed contributor; totals are intentionally non-additive and no merged detail field is attributed to an individual provider.
- **Contract:** added `event_source_coverage` and an explicit compatibility rule; regenerated the synthetic manifests.
- **Validation:** JSON parse, fixture generation and `git diff --check`; no tests run. No provider calls or publication.
- **Status:** follow-up implementation in the existing feature branch; pending review and commit.

## 1 December 2026 — SLI standings asset summaries

- **Changes:** `coverage.published_window.standings_tables` now summarizes each listed standings asset with source season, provider, observation timestamp, team/expected counts, completeness, optional matchday and group count. The table payload remains solely in the existing per-competition asset.
- **Contract:** added `standings_summary` and a compatibility rule; updated manifest schema, feed contract, audit and changelog.
- **Validation:** fixtures regenerated; schema JSON parses and `git diff --check` passes. Synthetic output includes both a complete Premier League table and an explicitly incomplete Champions League table. No test suite or provider calls.
- **Status:** working-tree follow-up on `codex/sports-detail-pipeline-20261201`; not committed, pushed or published.

## 1 December 2026 — sport detail adapter inventory

- **Changes:** added `docs/SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`, a code-derived inventory of what current event adapters emit and the highest-value detail not mapped yet across cricket, tennis, football, team sports, motorsport, combat sports, golf, racing and esports.
- **Evidence limits:** no live provider payloads or current terms were checked. The matrix distinguishes source-code omission from upstream unavailability and sets cricket innings/scorecards, tennis set scores and bounded API-Sports detail as candidate work, gated on provider contract/rights review.
- **Validation:** documentation review and `git diff --check`; no tests, provider calls or publishing.
- **Status:** local documentation follow-up; not committed, pushed or merged.

## 2 December 2026 — provider detail and publication-rights check

- **Finding:** official CricketData documentation demonstrates that its matches payload can carry innings scores (`r`, `w`, `o`, `inning`) and its Fantasy Scorecard API can carry batting/bowling/catching/extras/totals. SLI's current cricket decoder discards these fields. API-Sports documents fixture events, lineups and statistics endpoints beyond the current fixture decoder.
- **Publication gate:** CricketData terms describe personal/non-commercial site use and proprietary materials with copying/distribution restricted absent express written permission. API-Sports terms say no publication license is provided and the user must obtain applicable authorizations. Neither provider's API documentation alone establishes rights to redistribute detailed match data from SLI's public feed. The matrix now records this as a concrete blocker, not a technical gap to bypass.
- **Action:** do not add provider detail calls or publish scorecards/lineups/statistics until written rights for this public-feed use, the configured plan's endpoint access, and source-specific quota are established. No API key or provider account was accessed.
- **Validation:** official documentation/terms reviewed and linked in `docs/SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`; `git diff --check` passed. No provider calls, tests or publication.
- **Status:** local documentation update on the existing detail branch; not committed, pushed or merged.

## 2 December 2026 — local CricketData innings summary

- **Changes:** the existing `/matches` decoder now normalizes provider-supplied innings labels, runs, wickets and overs for one-day cricket formats. The source observation time is retained through event fusion. The local Home Assistant “Sports events” page renders an expandable, escaped innings summary.
- **Boundary:** this is local UI display only. No new provider request is made; Test match rows are skipped because they represent one row per day while the innings data is match-wide. The detail is absent from both public and private GitHub feed assets until publication rights for remote use are established.
- **Validation:** Python syntax compilation, schema JSON parsing and `git diff --check` passed. No unit tests, live API calls or feed publication.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — local sports event detail summaries

- **Changes:** the local Sports events page now surfaces collected season, round/stage, session, venue/country, combat weight class and PPV marker fields. Match scores use the existing `score_approvals`/eligible-source check before display. Cricket innings summary remains a separate expandable section.
- **Boundary:** local Ingress UI only; no new network calls and no feed/schema changes. PPV is labeled as an event marker, not stream availability.
- **Validation:** Python syntax compilation and `git diff --check`; no unit tests, provider calls or publication.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — local per-sport detail coverage panel

- **Changes:** the Sports events page now has a collapsed summary table for each sport in the local snapshot: event counts and rows containing participants, approved scores, venue, season/round/session, CricketData innings or combat-sport weight class.
- **Evidence boundary:** counts describe this collected local window only; they are not provider completeness claims. Score rows are calculated through the existing approval gate. No feed/schema changes or new provider calls.
- **Validation:** Python syntax compilation and `git diff --check`; no test suite or UI runtime verification.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — local event-to-standings context

- **Changes:** the Sports events page now offers a collapsed “Current table positions” detail for football events where the competition ID exactly matches a fresh enabled standings asset and both participant names resolve uniquely after SLI's team-name normalization. It displays positions, points, season, source observation time and marks incomplete tables as partial.
- **Safety:** ambiguous team-name matches and unsupported competitions show no table context. Uses the existing cached standings snapshot and respects the standings kill switch/age limit; no new provider calls and no feed/schema changes.
- **Validation:** Python syntax compilation and `git diff --check`; no test suite or Home Assistant runtime verification.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — local venue location and capacity

- **Changes:** API-Sports fixture adapters retain an explicit venue city and capacity when supplied; OpenLigaDB retains its explicit stadium city; TheSportsDB retains explicit event city/capacity fields when present. Event fusion fills a missing city/capacity only when contributing source rows agree. The local Sports events page displays venue, city, known venue/event country and explicit capacity, and its coverage table counts city/capacity availability.
- **Evidence boundary:** fixture feeds rarely contain venue capacities; no number is inferred from attendance or venue name. Competition country is not treated as venue country. No venue lookup endpoint or extra request was added. These fields remain local-only and are excluded by the feed event-field allowlist.
- **Validation:** Python syntax compilation and `git diff --check`; no tests, provider calls or Home Assistant UI runtime verification.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — optional football match detail and provider review

- **Changes:** the existing football-data match response is now inspected for already-included goals, cards, substitutions, lineups, formation, coach and bench, and shown as a local-only expandable match detail when present. Normalization is bounded; fusion preserves that exact provider's detail. No detail endpoint/request was added. `football_detail` is not in the feed allowlist.
- **Provider research:** the adapter matrix now compares official docs, access/pricing and terms for football-data.org, API-Sports, Sportmonks, Sportradar, DataGolf, OpenF1, CricketData and Wikidata venue data. API-Sports terms disclaim publication licensing; Sportmonks requires prior written consent for data storage/distribution; DataGolf downstream rights are unknown; Wikidata is CC0 but identity matching and completeness remain unresolved. Paid tiers were researched only; no account was created or money spent.
- **Evidence boundary:** football-data.org key tier/current payload availability are unknown; no credentials or provider APIs were accessed. The plan and any account rights are not inferred from the docs.
- **Validation:** Python syntax compilation and `git diff --check`; no tests, provider calls or Home Assistant UI runtime verification.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — venue fact provenance and Wikidata feasibility

- **Changes:** existing venue city/capacity values from API-Sports, TheSportsDB and OpenLigaDB now retain source IDs per field. Event fusion carries those IDs with the existing exact-agreement rule, and the local events page names the source. These are local-only fields outside the feed allowlist; no provider requests were added.
- **Provider research:** API-Sports documents stable venue IDs and a venue lookup endpoint (recommended daily refresh); Wikidata provides CC0 structured data including capacity, but its query service has rate limits and no shared stable identifier was found in SLI's current venue records. Automatic name-only joining is deferred. The adapter matrix records this boundary.
- **Validation:** focused synthetic provenance tests pass (3/3); full unit suite passes (674 tests); `compileall`, feed-fixture generation, version check and `git diff --check` pass. `pyflakes` was not run because it is not installed in this environment. No live provider calls or Home Assistant UI verification.
- **PR check follow-up:** GitHub Actions initially stopped at pyflakes on duplicate `circuit_id` keys in the Jolpica event literal; removed the redundant key. Full local suite passes again. CI rerun pending.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 2 December 2026 — local tennis live-board detail

- **Changes:** the existing Tennis API live-board response is now inspected for optional set score, current game points, server indicator and tournament surface/level/country. SLI shows validated fields in its local sports events page and preserves them through event fusion. No new endpoint/call; `tennis_detail` remains outside public and private feed event allowlists.
- **Provider research:** current official Tennis API docs describe the embedded fields and separate statistics/point-by-point endpoints available across plans. Those endpoints need new calls and were not added. Tennis source redistribution terms remain unrecorded, so the improvement is local-only.
- **Validation:** focused synthetic tests pass (4/4); full repository suite passes (678 tests); `compileall`, feed-fixture generation, version check and `git diff --check` pass. `pyflakes` is unavailable locally; PR CI will run it. No provider API or Home Assistant UI verification.
- **Status:** working-tree implementation on the tennis detail branch; review and commit pending.

## 2 December 2026 — local football score-period detail

- **Changes:** SLI now parses bounded integer pairs for half-time, full-time, extra-time and penalties from the existing football-data match-list response, plus its recognized duration value. The local match panel labels each period separately. This does not add score fields or change score approvals in either feed.
- **Evidence:** the official match schema documents those score objects and duration; no provider API call was made. Terms/public redistribution remain unrecorded, so this stays local-only.
- **Validation:** focused synthetic tests pass (2/2); full repository suite passes (680 tests); `compileall`, feed-fixture generation, version check and `git diff --check` pass. `pyflakes` is unavailable locally; PR CI will run it. No Home Assistant UI verification.
- **Status:** working-tree implementation on the sports-detail branch; review and commit pending.

## 2 December 2026 — local detail coverage by sport and source

- **Changes:** the local Sporting events coverage panel now breaks score-period/set/innings detail, other match detail, venue city and capacity out by sport and contributing source. It reports event denominators, missing counts/rates and each source snapshot's last-success timestamp. Football detail fusion now retains per-source provenance for score periods versus timeline/lineup detail.
- **Evidence boundary:** counts are from the current saved local event window. Missing means absent in those saved rows, not proof of source-wide unavailability. The report and provenance remain private/local; no feed fields or provider calls were added.
- **Validation:** focused report/provenance tests pass; full repository suite passes (687 tests); `compileall` and `git diff --check` pass. No live provider call or Home Assistant UI runtime verification.
- **Status:** working-tree implementation on the detail branch; review and commit pending.
# 2 December 2026 — live diagnostics follow-up

Audited the connected 0.3.35 health page: the scheduler and ingress are healthy; the 14:03 collection was degraded by the Georgia GE1 EPG endpoint (HTTP 404), while the 14:04 publication succeeded. The selected-source table no longer included Georgia after it was disabled, but health still showed its three earlier failures. Fixed health to consider only currently enabled sources and retired the absent GE1 endpoint from the selectable catalogue; retained cached data. Live API-Sports backoff, TheSportsDB 429/request-budget deferrals, feed-asset size and repository-history growth are separate constraints, not collector code failures. No new provider requests or HA changes were made during this follow-up. Validation: full offline suite 693/693, targeted disable/recovery test passed, `compileall` and `git diff --check` passed, and 21 feed fixtures regenerated.

# 2 December 2026 — 0.3.36 release preparation

Prepared App version 0.3.36 from the merged diagnostics fix. The release PR included the required version metadata, changelog and refreshed publisher-version fixtures. Deployment and post-update verification are recorded above.
