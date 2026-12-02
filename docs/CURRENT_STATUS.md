# Current implementation and verification status

**2 December 2026 · SportsLiveInfo 0.3.36 is installed and verified on Home Assistant.** Release commit `b82b8cd4f88049b3bc236d3d6249253faab8977b` (PR #61, merged after 693 local tests, compileall, version consistency and fixture regeneration). GitHub did not create a release-PR check run, so release-branch CI is unverified; the underlying code fix PR #59 passed CI. Before updating, app-only backup `654799e8` captured 0.3.35. Supervisor reports 0.3.36, started, watchdog on and no update pending. Ingress returned healthy after restart.

**Post-update verification:** refreshed authenticated Home Assistant UI shows collection finished at 17:06 GMT (71/71 sources), publication succeeded at 17:37 GMT, no currently failing sources, and the Sports events page shows 3,344 events in the eight-day window (snapshot timestamp 17:06 UTC). The retained 404 alert for disabled `iptv_epg_ge` cleared. Current advisories remain `asset_size` (channel dictionary at 83% of the 8 MiB reader cap) and `feed_growth` (about 8.97 GB/year of history at the measured rate). Live status has Basketball and Ice Hockey live-board refusals in backoff until 4 Dec; TheSportsDB remains partial due to its 3-row limit, HTTP 429 and request-budget deferrals. Recent Supervisor logs showed ingress ready and no error records in the fetched window. No manual refresh was triggered.

**Post-update detail audit:** the expanded local coverage table confirms that event volume is broad but deeper detail is uneven: 965 football rows have venue capacity on 0, venue city on 139; 37 cricket rows have innings detail on 0; 585 tennis rows have score breakdown on 79; 31 motorsport rows have venue on 5; 28 golf rows have no venue. These are observed missing fields in this saved window, not proof the providers cannot supply them. This is the next data-quality target; investigate existing payloads and provider plan/rights before adding calls or publishing fields.

**2 December diagnostics audit before release:** authenticated Home Assistant Diagnostics showed healthy ingress/scheduler and a successful 14:04 publication. The last full collection (14:03) was degraded by a Georgia GE1 upstream HTTP 404; the source had been disabled but its old alert remained because health counted disabled sources. PR #59 filters alerts to enabled sources and retires GE1 from the selectable catalogue; cached data is retained. See the post-update verification above for the confirmed recovery.

**Recovered KIPTV consumer readiness:** [KIPTV Sports feed readiness](KIPTV_SPORTS_FEED_READINESS.md) maps recovered KIPTV 4.1 Sports data models to SLI's current contract. It is a design note only; no KIPTV-specific wire format, provider endpoint, or public feed addition has been implemented.

**Current release candidate: 0.3.37 (not installed).** PR #65 is merged. The private Sports events page filters by contributing source and missing-detail categories, and shows a competition overview for the filtered local window with links back to categories. No collection, publication, feed asset, account data or settings behavior changes. The connected Home Assistant still runs 0.3.36; live verification of the new UI is pending the versioned update. See the release PR and deployment record after it is verified.

**Historical — 2 December 2026 · SportsLiveInfo 0.3.35.** Before the 0.3.36 update, the authenticated Events page showed 3,250 events from a 12:08 UTC snapshot. This earlier snapshot did not prove a post-update collection. Two app-only backups of 0.3.34 were confirmed before the 0.3.35 update. The public feed remains `sli/1.7` when scores are approved, otherwise `sli/1.6`. The public [SportsLiveInfo source repository](https://github.com/jimmyfazz/SportsLiveInfo) builds the Home Assistant App; [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is the public data destination. Credentials, guide programme text and App settings stay on Home Assistant.

- **Historical 0.3.35 source follow-up:** merged PRs #51–#54 added local detail coverage by sport/source, CricketData's compact match-wide Test innings scope retention, and football-data's optional match clock/injury time, attendance and officials. These use existing responses and add no provider calls or public feed fields.

- **Format and capabilities (20 Nov 2026):** `sli/1.7`, `min_reader_minor` 0. Capabilities: taxonomy, channel_registry, channel_families, guide_catalogue, events_by_day, today, source_health, fixture_corroboration, status_observed_at, event_tiers, event_history, display_state, channel_identity, channel_hints, channel_dictionary, channel_dictionary_parts and guide_map_parts (only when over the 8 MiB reader cap), guide_map, live_status, broadcast_links, guide_corroborated_broadcasts, scores, standings, team_crests (when crest references are published), taxonomy_icons, participant_metadata, feature_rank, ppv_flag, f1_weekends, competition_logos. Audit fixes are in the CHANGELOG under 0.3.27. Measured on the live feed: dictionary 6,969,653 bytes (83% of the 8 MiB reader cap, alert at 80%), crest references: 0 of 265 core events on 20 Nov, about 440 of 488 on the 21 Nov feed (owner config, see the Publishing page preview).
- **0.3.34 (25 Nov, upload timeout):** the morning publish uploads the new 7 MB channel dictionary (9.3 MB base64) in one request; with a fixed 30 s timeout a slow uplink failed it every time from 04:11 to 05:16 on 25 Nov ("URLError while uploading feed files"). The timeout now grows with the upload (30 s + 1 s per 100 kB, at most 300 s), and network errors name their cause.
- **0.3.33 (25 Nov, publishing resilience):** after 0.3.31, two more causes showed on 25 Nov: the gate counted the day that becomes history at London midnight (every live publish refused 00:11-03:41), and a network drop at 04:11 failed both feeds with nothing retrying until the next status change or refresh. The gate now compares only days that are today or later in both feeds; GitHub requests are retried (5 s, 20 s) and a publication that failed on a network or GitHub server error is retried every 10 minutes (at most 6 times). The manifest now declares the 0.3.32 live timing correctly (30 min lane, 70 min trust). Main was red after 0.3.32 (12 tests); 670 pass.
- **0.3.31 (24 Nov, publish-gate fix):** on 23 and 24 Nov every automatic and live publish after the 04:00 collection was refused ("events fell from 5387 to 3294", "3331 to 2031"), leaving the public feed stale for up to 17 hours until a manual publish. Cause: the gate compared `coverage.events`, the whole collected snapshot, which loses the previous day every morning (about 40%, 50% on Mondays). The gate now compares published records per day over the days both feeds publish, and compares bindings only while the window is on the same day. Main had 3 failing tests after 0.3.29 and 0.3.30 (stale golden fixtures, the Setanta label); all 659 now pass. 0.3.29 (another session) moved the `iptv_epg_*` guides to epgshare01.online, so 20 of them now download the same file as an `epgshare_*` guide; switch one of each pair off.
- **Installed (21 Nov):** 0.3.28 (live budget fix, below). 0.3.27 carried the owner decisions CA-16 (wrestling and sumo removed), CA-17 (tennis lapse and extra tier) and CA-18 (live re-stamp every 15 minutes) and the audit fixes; the first automatic publish after it passed the regression gate. Live crest references on the 21 Nov feed: about 440 of 488 core events. B1G now reads history, display state, standings, channel hints and dictionary/guide-map parts.
- **Installed (15 Nov, older):** 0.3.24 on Home Assistant since 15 Nov 11:06 UTC (backup `2f1c1ebc` of 0.3.23 first) — channels ranked by evidence (ITV1 first, not Irish/Asian ids), past-year re-runs never live, free streaming channels not mistaken for broadcast services, rugby duplicates merged, and the feed now carries the decisions B1G follows (`rank`, `binds`, `live_until_utc`; [contract §4.3](FEED_CONTRACT_SLI_V1.md)). 329 tests pass.
- **Previously:** 0.3.23 (15 Nov 08:59 UTC). Backup `9542a582` of 0.3.21 was taken first, and auto-update is on. The App started cleanly ("Ingress HTTP ready").
- **Public feed:**
  - **`sli/1.6`:** live since 09:00 UTC on 15 Nov. At 10:30 UTC the manifest read `sli/1.6` (publisher 0.3.23) with the `live` and `events_extra` assets.
  - **What `sli/1.6` adds:** status observation times, a `live_state_rule`, an optional `live` asset, core and extra tiers, and guide-corroborated links (never "verified").
  - **No programme rows:** the feed still carries no EPG programme listings.
- **Live-status lane:** running on Home Assistant. It republishes the `live` asset every 15 minutes while matches are on: at 10:30 UTC it held 42 events (34 live, 8 unknown). One publish failed on a GitHub HTTP 500 and the next succeeded.
- **B1G:** has read the feed since B1 PR #827. PR #828 (merged 15 Nov, B1 `main` `7269e5f`) applies the `sli/1.6` reader rules. A B1 interop test reads this repository's golden 1.6 feed.
  - **Unit tests:** the Gradle unit suite (2,179 tests) passes, run in a cloud session.
  - **CI:** B1's GitHub Actions do not run (account billing; the owner does not use them).
  - **On a TV:** **device acceptance not yet run.**
- **Private feed:** enabled; publishes with the public feed.
- **Fresh-install defaults (20 Nov 2026):** scores for `api_sports` and `football_data`, and crest references, are on for a fresh install. Publication approvals stay empty, so nothing is public until the owner approves a source. A configuration saved before these keys existed keeps them off. Kill switches: `score_approvals` empty, `publish_crest_refs` false. See [RIGHTS_RECORD.md](RIGHTS_RECORD.md) (owner statement 20 Nov 2026).
- **Live sport allocation (three public UK guides, 14–20 Nov):** 234 of 244 live UK sports broadcasts have a channel; 14 of 14 labelled fixtures match; no radio, shopping, +1 or commentary candidates.
- **Channel identification (owner's list, 0.3.18):**
  - UK and Europe: 61.5 % by the dictionary; 71.2 % of their sport channels.
  - France: 66.9 %.
  - The whole 21,250-channel list: 50.1 % with all optional world regions.
- **Known limits:**
  - **API-Sports free key:** yesterday, today and tomorrow only.
  - **TheSportsDB free key:** at most 3 events per request.
  - **Not checked from the cloud session:** French guide listing formats and Docker/Supervisor build internals.
  - **Publication rights:** no supplier permission is recorded in the repository for any source. The owner stated on 20 Nov 2026 that rights are permitted for this application's use: used with owner-stated permission; supplier terms not independently verified. Per-source status and the owner checklist are in [RIGHTS_RECORD.md](RIGHTS_RECORD.md). Provider terms could not be read from the cloud session.

## Validation

```sh
python3 -m compileall -q sportsliveinfo/src tests
PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -s tests
```

**Local result on 0.3.28 (21 Nov 2026):** 657 tests pass (646 on 0.3.27 plus 11 in `tests/test_live_budget.py`). **Earlier:** 451 tests passed on `chore/defaults-owner-assertion` (20 Nov 2026). **Earlier result:** 329 tests passed on 0.3.24 (`origin/main` 8da6e83, re-run 20 Nov 2026). The 315 figure belongs to the earlier 0.3.23 run (15 Nov 2026) and is kept only in [implementation progress](IMPLEMENTATION_PROGRESS.md). CI (`verify.yml`) passes on every merged PR. See [implementation progress](IMPLEMENTATION_PROGRESS.md) for measurements and the [document index](DOCUMENTATION_INDEX.md) for earlier records.

## Owner decisions, 20 and 21 Nov 2026 (shipped in 0.3.27 and 0.3.28)

- **CA-09 (changed 21 Nov, 0.3.28):** the live lane polls only for core-tier events (extra-tier events never trigger a call but are updated when a call is made); the live budget is computed from the plan, 60 calls a day per product (limit 80 minus reserve 20; it was 40, which ran out at about 11:13 UTC on 21 Nov while six events were live at 12:00); 30% of it (18 calls) is held back until 17:00 UTC; below 25% left the lane polls every 30 minutes while a core event is live; advisory `live_budget_exhausted` with a Home Assistant notification; counters (used/limit, last live call, core/extra in play) on the Scheduler page and in Service health.
- **CA-18: live refresh 15 minutes** (`LIVE_REFRESH`), `LIVE_MAX_AGE` stays 45. About 4 live commits an hour in play, tracked in a separate live budget (60 a day, 7-day average) so the `feed_growth` alert is not tripped by live commits.
- **CA-16: wrestling and sumo removed** from the feed entirely (decoder and feed build).
- **CA-17: tennis.** Unsettled rows dropped after expected end + 30 minutes (never published `finished`); only Grand Slams, ATP/WTA main tour, Davis Cup, BJK Cup, United Cup and Olympics are core, all other tennis is extra.
- 0.3.27: the first automatic publish after the upgrade passed the regression gate.

## SportsLiveInfo — 20 Nov 2026 handover (release/20nov, merged to main)

Written so Claude or ChatGPT can resume (history: 0.3.25 to 0.3.27 have since been released; see the CHANGELOG).

**Branch map (all merged into `release/20nov`, in this order):** `integration/all` (live-lane expiry and publish regression gate, cross-source dedupe, settle pass, F1 and cricket fixes, crest refs, scores, health alerts, rights docs) → `feat/history-display-state` (yesterday asset `events:<history_from>`, `display_state`, `state_until_utc`, `finished_at_utc`, guaranteed `competition_id`; contract 4.5) → `feat/event-metadata-ranking` (icons, short names, participant ids, competition logos, `feature_rank`, PPV, F1 weekends; contract 4.3) → `feat/standings-asset` (optional `standings:<competition_id>` assets; contract 4.6, kill switch `publish_standings`) → `chore/defaults-owner-assertion` (fresh-install defaults: scores for `api_sports` and `football_data`, crest refs on) → `docs/runbook-and-consolidation` (`docs/RUNBOOK.md`) → `feat/channel-hints-and-binds` (`channel_hints` asset, narrow `binds` rule with `binds_rule: legacy` kill switch, link coverage and binds dry run in health) → `fix/ops-hardening` (collection deadline, asset size budget with 80% alert, dictionary and guide-map parts above the 8 MiB reader cap).

**Open items (owner or next agent):**
- Defaults: crest refs, scores, standings and the narrow binds rule are on for fresh installs; existing installs keep their saved values. `publication_approvals` is still empty, so nothing is public until the owner ticks a source and attests. Rights rest on the owner's statement only (`docs/RIGHTS_RECORD.md`); supplier terms were not read.
- Standings (football-data.org, API-Sports) and several score payload shapes follow public documentation and are NOT verified against a live response.
- Home Assistant verification NOT RUN: the Supervisor watchdog request may be refused by the Ingress address check (403 risk, restart loop); check `/healthz?scope=liveness`.
- Rollback is unsupported by the App; the corrected manual procedure (republish as a new revision) and `tools/republish_revision.py` are in the runbook section 5.
- A regression-gate refusal now raises the advisory `publish_gate_blocked` (0.3.26); the budget advisory `live_budget_exhausted` is new in 0.3.28.
- Dictionary and guide-map parts (`dictionary:*`, `guide_map:<n>`, capabilities `channel_dictionary_parts`, `guide_map_parts`): the plain `dictionary` kind is kept as an alias of the UK/Europe part.
- B1G now reads history, display state, standings, hints and dictionary/guide-map parts (B1 side); B1G device acceptance is not run.
- Release gate result: compileall clean; `unittest discover` 597 tests pass at the final merge (MemoryError line from a mock is expected).
