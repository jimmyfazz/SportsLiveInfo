# SportsLiveInfo — implementation progress and agent handover

## 11 December 2026 — private KIPTV venue-detail enrichment (0.3.43 release candidate)

- **Change:** based on `origin/main` `fcdaca1`, isolated branch `codex/kiptv-venue-enrichment` adds a private `venue_details` event object with explicit name, city, country, capacity and per-field provenance. It hydrates venue data from existing Highlightly football/cricket/rugby/basketball detail paths and retains explicit locality/country from existing Jolpica/OpenF1 circuit data. Facts are attached only when explicitly supplied and source IDs agree; no home-ground or fuzzy-name inference is used.
- **KIPTV handoff:** the private manifest advertises `venue_details_private` when details exist. Public event allowlist and feed output remain unchanged. This provides the SLI payload foundation; KIPTV reader consumption/rendering is not verified here.
- **Venue artwork mapping:** added a catalog for all 200 roster IDs and all 200 PNGs in the current archive: 166 canonical images, 34 ordered alternate renders, and 34 roster venues with no image yet. Every image has a SHA-256, dimensions, byte size and source-archive path. Events resolve only through exact normalized canonical names or reviewed aliases; the feed attaches stable `venue.<slug>` IDs and ordered image references. `Stade de France` resolves to `venue.stade-de-france`; labels such as `SFmatch` intentionally remain unmapped. The private manifest/catalog is delivered; image bytes remain in the KIPTV reader's local art bundle.
- **Budget and operation:** Highlightly remains opt-in and disabled by default; hydration is cache-first and limited to eight detail calls per UTC day within its existing 80-call provider ceiling. No new provider, key, live API call or HA configuration change was introduced.
- **Validation:** targeted venue-art/provenance suite **11/11 passed** for all 200 IDs/200 files, exact Stade de France and San Siro aliases, missing-art fallback, variant ordering, no fuzzy event-title match, and private-only catalog/reference delivery. Full offline suite **729/729 passed**; `compileall`, version consistency, all 21 synthetic feed fixtures and `git diff --check` passed. `pyflakes` NOT RUN (not installed). Live Highlightly, HA deployment, private-feed round-trip and emulator/TV verification NOT RUN. No feed was published. KIPTV image bundling/rendering remains outstanding.


## 6 December 2026 — Highlightly source plumbing (0.3.42 release candidate)

- **Change:** added the opt-in Highlightly All Sports RapidAPI source to the existing SLI collection path, following the existing provider key/quota storage. Explicit match mappers now cover football, cricket, rugby and basketball, based on each sport's published response fields. Football competitions default to Premier League, UEFA Champions League, FA Cup and Championship; the other mapped sports can be selected independently and are queried by date. Other Highlightly prefixes remain unavailable until separately mapped. The seven-day schedule honors pagination with a bounded eight-page limit and retains last-good data on incomplete/inconsistent pages. Free-plan messages that warn results may be hidden mark coverage partial. The app-side aggregate hard cap is 80/day against the listed 100/day Basic quota. Source remains disabled by default.
- **Scope:** fixture scores are normalized only for documented football, rugby and basketball score shapes; cricket preserves innings notation, match format, day type and source report as a private `highlightly_score_display` object, never flattening runs/wickets into a false numeric pair. Basketball quarter and overtime strings are carried in `highlightly_period_scores`. A bounded cached sample of football `matches/{id}` detail retains match events, team statistics, venue and referee when present. Detail collection is limited to 8 additional requests/day; Championship match clips are limited to a separate 8/day sub-cap and only `VERIFIED` clips are retained. Those calls count against the same 80/day aggregate cap. The local Events page renders returned detail and HTTPS clip links; private-only detail, highlights and sport-specific score extensions can be serialized into the owner's private TV feed. Public feed schema/output, separate `/statistics` and `/lineups` calls, F1 provider, Highlightly boxing path and KIPTV rebuild are unchanged. RapidAPI headers are `x-rapidapi-key` and `x-rapidapi-host`; key remains in HA configuration.
- **Rights/visibility:** owner confirms SLI is an internal sports-data component of the same privately owned KIPTV app. When Highlightly and the private feed are enabled, the SLI-to-KIPTV path can carry these fields for display inside that app; the provider clarification email is not a prerequisite for this internal path. Public-feed/third-party distribution stays fail-closed behind `highlightly_feed_delivery_approved` (default false) and the independent source-approval gate. No calls or feed publication were made.
- **Setup path:** after this release is installed, open the SportsLiveInfo Home Assistant App's Ingress page, go to **Sources & API keys**, expand **Sports provider settings and connection tests**, then find **Multi-sport · Highlightly All Sports API (RapidAPI)**. Enter the RapidAPI key in that card, tick **Enabled**, and select **Save this provider**. Configure sports/football competitions in **Source options**. The card remains within the expandable provider panel; it is not visible in Home Assistant 0.3.38. Open Boxing requires no key and is enabled under **Sports providers without API keys**.
- **Regression found/fixed:** Highlightly options appeared in the UI but storage rejected their option names, so the selection form could not save them. `Store.configure` now validates the implemented Highlightly sports and supported competition choices. A cricket `startDate` with date-only precision was also being dropped as a naive timestamp; it now receives a sortable UTC-midnight value while remaining marked date-only. Regression tests verify persisted options, default-disabled state, key masking/storage, visible card, keyless Open Boxing selection, sport-specific score mapping, detail sanitization, clip filtering and private-only feed fields.
- **Validation:** `PYTHONPATH=sportsliveinfo/src python3 -m compileall -q sportsliveinfo/src tools tests` passed; `python3 tools/bump_version.py --check` passed (all three files at 0.3.42); `PYTHONPATH=sportsliveinfo/src python3 tools/generate_feed_fixtures.py` regenerated all 21 synthetic fixtures; full offline suite **717/717 passed**; local staged/unstaged diff checks passed. GitHub Actions run `47699528127` passed lint, syntax, schema, version, unit tests, golden fixtures and app layout. RapidAPI connection, HA UI, private TV feed round-trip and emulator/physical-TV verification: NOT RUN. No key was supplied/stored and no live API calls or feed writes were made. Commit `d035366` is on PR [#78](https://github.com/jimmyfazz/SportsLiveInfo/pull/78), based on `origin/main` `db053ba`; PR is open and unmerged, and HA deployment is blocked until an App backup can be confirmed.
- **Provider detail research:** the match-by-ID route includes match events, statistics, venue, forecast, news and referee where covered; its response is an array. This code reads only events/statistics/venue/referee and intentionally excludes predictions, external news links and images. The free highlights route supports `matchId`; its current free coverage list includes the English Championship but not the Premier League, Champions League or FA Cup. The collector is limited to Championship, eight match requests/day, and carries only HTTPS clip links plus returned source/channel/category/verification labels. Basic/Free has no geo-restriction endpoint, so link availability is not guaranteed. Separate `/statistics/{matchId}` and `/lineups/{matchId}` routes exist but are not used. [Match detail](https://highlightly.net/football-api/documentation/matches/by-id/), [statistics](https://highlightly.net/football-api/documentation/statistics/), [lineups](https://highlightly.net/football-api/documentation/lineups/), [highlights and free coverage](https://highlightly.net/football-api/documentation/highlights/).
- **Multi-sport mapping evidence:** official docs confirm the All Sports API exposes sport-specific `/matches` paths; the cricket example uses `startTime`/`startDate`, `state.teams.{home,away}.score/info`, `format` and `dayType`; basketball uses `date`, `state.score.current` and period strings; rugby uses `date` and a score string. Mappers preserve cricket innings notation without coercing it to a two-number score. These are published OpenAPI examples, not live captures. [All Sports coverage](https://highlightly.net/sport-api/documentation/coverage/), [cricket match schema](https://highlightly.net/cricket-api/documentation/matches/), [basketball match schema](https://highlightly.net/basketball-api/documentation/matches/), [rugby match schema](https://highlightly.net/rugby-api/documentation/matches/).
- **Private reader contract:** [`HIGHLIGHTLY_PRIVATE_DETAIL.md`](HIGHLIGHTLY_PRIVATE_DETAIL.md) specifies the optional private-only detail object and unavailable semantics. Its example is illustrative; provider payload compatibility and the SLI-to-TV round trip remain unverified.
- **Venue-art archive review:** the newer `~/Downloads/KIP-all-tranches-images-and-maps.zip` contains 132 unique 16:9 PNG renders, corresponding by filename to 100 of the 200 roster slugs (plus 31 apparent variants and one unresolved San Siro alias), and three circuit-map sets. The owner has confirmed rights for all project-created sports venue artwork for private SLI/KIPTV app use. Remaining work is the per-image stable venue-ID map, canonical/alternate selection, and factual review. I created a candidate inventory with file hashes, dimensions, byte sizes, roster-slug candidates and prior draft metadata. No artwork was copied into or published by the feed. See [`VENUE_ART_INTAKE_REVIEW.md`](VENUE_ART_INTAKE_REVIEW.md), [`VENUE_ART_CANDIDATES.csv`](VENUE_ART_CANDIDATES.csv) and [`RIGHTS_RECORD.md`](RIGHTS_RECORD.md).
- **Next:** owner review and merge/release, then back up HA and deploy before the source card can appear. Only after the owner enters the key should a manual connection test be run. Verify private-feed delivery with the future TV reader. Separate lineups/statistics endpoints remain deferred. Public feed remains gated pending provider clarification and separate source approval.

## 6 December 2026 — Open Boxing bout-detail enrichment (0.3.42 release candidate)

- **Change:** the existing scheduled-bout response now retains supported data already present in Open Boxing's JSON: scheduled rounds, weight limit, title organisations/weight classes at stake, venue locality and coordinates, plus boxer champion IDs and valid birth dates. A cache-first profile hydrator uses at most 2 additional champion-profile requests per UTC day, within Open Boxing's existing 4-call source cap, prioritizing heavyweight bouts; it maps the last five world-title bouts and title reigns where the endpoint returns them. The private Events page renders these facts and links known champion IDs to their Open Boxing profile pages. Feed `feature_rank` now gives confirmed heavyweight world-title bouts a 15-point priority boost; the existing 25-point PPV boost still requires explicit PPV evidence. It does not label a bout as PPV, infer card billing, or invent an event time; Open Boxing's scheduled date remains `date_only`.
- **Feed/rights boundary:** `boxing_detail` is available in the owner's private SLI-to-KIPTV feed as an internal component path. Open Boxing data is excluded from public/third-party output by default through `openboxing_feed_delivery_approved=false`, separately from the general publication approval list. Open Boxing documents its world-title history and API shape but does not state a data licence on its API page; no public redistribution permission is inferred. Profile calls remain within the existing four-call daily source cap.
- **Private reader contract:** [`OPENBOXING_PRIVATE_DETAIL.md`](OPENBOXING_PRIVATE_DETAIL.md) defines field shape and distinguishes missing champion IDs, empty histories and failed profile lookups for a future TV reader.
- **Evidence:** Open Boxing documents scheduled and historical world-title bouts, champions, bout results, titles, and venue details; it also warns the data is in early development and may contain errors or omissions. The site currently describes thousands of historical bouts, but this change only maps fields found in scheduled rows. [API field and endpoint documentation](https://openboxing.org/api/); [data scope and current row counts](https://www.openboxing.org/data/). A GitHub issue asks the project owner to clarify the data licence and upstream permission, with no resolution recorded in the visible thread. [Open Boxing licence question](https://github.com/edhwright/open-boxing/issues/4).
- **Validation:** included in the 0.3.42 release candidate validation above: full offline suite **717/717 passed**, compileall, version check, all 21 fixture regeneration, and staged/unstaged diff checks passed. Live Open Boxing calls, HA UI and TV-reader verification: NOT RUN. No credentials, live calls, public feed writes or deployments.

## 4 December 2026 — local broadcast-gap review filter and 0.3.41 release candidate

- **Change:** added a reason-specific `Broadcast-link gap` filter to the private Sports Events page. Operators can isolate local saved events marked title-unmatched, channel-unmapped, inactive, time-unconfirmed, missing guide data, outside guide dates, or another recognized gap. The existing per-sport coverage summary remains the single summary; no duplicate report was added.
- **Safety:** filter reads the saved local event snapshot only. It does not expose guide programme text, alter public health/feed assets or schemas, or call providers. A title-unmatched result remains a review queue, not proof of a missed broadcast.
- **Validation:** focused Events UI suite **48/48 passed**; full offline suite **710/710 passed** after release bump; Python `compileall`, version consistency, `git diff --check` and regeneration of all 21 golden fixtures passed. Existing mocked failure-path logs appeared as expected. `pyflakes` NOT RUN because it is not installed. Home Assistant runtime and real saved-snapshot behavior: NOT RUN.
- **Status:** PR #75 was merged as `75ca706bd6ffca31c1459931e9505b6d42e03ec6`. Release candidate changes are prepared locally on `release/0.3.41-local-gap-filter`; the installed HA app remains 0.3.38 pending release and backup.

## 3 December 2026 — WWE event scope and safer guide matching (0.3.40 work in progress)

- **Change:** restored explicitly WWE-branded scheduled rows as local `wrestling` events and a distinct WWE competition category. Sumo and non-WWE promotions remain excluded. When the source labels a WWE show under generic "Professional Wrestling", classification uses the event title only if it includes an explicit WWE marker. Guide matching recognizes named WWE programming (including Raw, SmackDown, NXT and listed premium events) on recognized live channels. Highlight/replay/recap/preview programme titles no longer create private guide-listed live events.
- **Rights boundary:** all WWE events remain denied by the public-feed allowlist, including old snapshots and rows carrying an approved TheSportsDB source flag. No source rights were assumed and no provider was contacted. This change does not publish EPG programme text or alter the feed schema's event fields.
- **Validation:** fixture tests for WWE decode/category, promotion and Sumo exclusions, old-snapshot public-feed denial, live guide linking and highlights rejection: **28 focused tests passed**; full offline suite: **705 tests passed**. Python `compileall`, version consistency and `git diff --check` passed. Golden fixtures regenerated (21 assets). `pyflakes` was not run because the module is not installed. Live providers, Home Assistant UI and KIPTV runtime: NOT RUN.
- **Status:** committed as `bb73dd5` on `codex/wwe-scope`; PR [#74](https://github.com/jimmyfazz/SportsLiveInfo/pull/74) is open against `main` and GitHub reports mergeable. PR CI is in progress. Origin fetch succeeded; base is current `main` at `79c6865`. No HA update/deploy and no KIPTV rebuild edits.

> **Current documentation context — reviewed 12 November 2026.** Experimental v0.3.1 source is present (13 Nov code audit fixes: see docs/archive/CODE_AUDIT_AND_FIXES_2026-11-13.md). Current source/test evidence and open deployment gates are centralized in CURRENT_STATUS; historical version receipts elsewhere are not current pass claims.
> **Repository roles:** [SportsLiveInfo](https://github.com/jimmyfazz/SportsLiveInfo) is the public App source and installation repository; [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is PUBLIC daily data only. [Current status and evidence](CURRENT_STATUS.md).

## 3 December 2026 — player identity and participant-aligned tennis detail

- **Change:** the existing Tennis API live-board parser now retains bounded player IDs and its optional compact per-player statistics only when embedded in the already-requested board response. It renders each available stat under its corresponding event participant and labels IDs as Tennis API-local, not global identity. No detailed-stat or point-by-point request was added.
- **Identity/ordering safety:** event fusion now reorders tennis player IDs, stats, server and score together when the source participant order differs from the primary event. When participant order is uncertain, participant-indexed tennis fields are omitted. Existing football player contributions remain keyed to provider-local person IDs and show team attribution only when uniquely resolved; team/period stat arrays are aligned to the merged participant order or withheld when unresolved.
- **Provenance and scope:** the Tennis API documents `matchKey` as player1/player2/tournament/round IDs and exposes optional compact summary values in the live response ([official documentation](https://docs.tennis-api.com/live-event-and-odds)). Provider-local IDs are not cross-provider identities. These details remain private/local and outside feed allowlists; no provider was contacted, no paid service was used, and no public fields changed.
- **Validation:** source review, version consistency check, `git diff --check`, and regeneration of 21 synthetic feed fixtures completed. PR #72's final GitHub Actions run passed lint, schema, version, 704 offline tests, golden fixtures and App layout. No tests or Python compilation were run locally. Earlier CI runs surfaced legacy assertions about prior display strings; these were retained while appending participant labels. Live providers and Home Assistant rendering: NOT RUN.
- **Status:** merged as 0.3.39 in `03ac7b7b666baf0c606f15a812b1136e67ba4677` via PR #72. HA backup/version read/update and post-update verification remain pending because HA management tools and browser access were unavailable; last confirmed installed version remains 0.3.37 (2 December).

## 3 December 2026 — local event detail and highlight-link groundwork

- **Changes:** existing TheSportsDB day-event rows may now retain a strict HTTPS YouTube URL as `highlight_url`; event fusion carries it only from a TheSportsDB contributor. The private Sports events page renders it as an external, unverified link and never embeds or downloads media. It also creates participant-specific and sport/action-specific YouTube search shortcuts (for example goals, knockouts, shots/swings, wickets, points, overtakes, spikes or breaks). These are search links, not retrieved or verified clips. Invalid direct-link hosts, insecure URLs and URL credentials are rejected. Neither direct nor generated links enter public feed allowlists.
- **Stats/detail scope:** existing local-only football-data and OpenLigaDB football timelines/period scores, baseball innings/hits/errors and CricketData innings summaries remain available. OpenLigaDB scorer teams are derived only from consecutive score snapshots with a single +1 change; ambiguous knockout result labels are not guessed. No extra endpoint was added. API-Sports and Tennis API statistics routes need a separate quota and rights review. TheSportsDB documents a date/sport highlights endpoint with a free result limit of two (50 on Premium); it was not called because that cap cannot provide comprehensive per-action coverage. A linked video does not convey usage rights.
- **Safety:** no provider request, paid call, feed/schema change, HA operation or KIPTV backend access. A provider-supplied YouTube destination is not verified as official, available in-region or licensed; the UI says so and links out only.
- **Validation:** `git diff --check` passed. Tests, Python compilation, provider calls and Home Assistant runtime verification were NOT RUN.
- **Status:** working-tree implementation on the detail branch; review and commit pending.

## 3 December 2026 — sports highlight provider research

- **Findings:** documented provider-supplied TheSportsDB links, ScoreBat's free historical football feed and its paid-only fresh team/competition feeds, official EFL/F1/golf destinations, boxing promoter channels, and YouTube Data API quota/policy constraints in [`SPORTS_HIGHLIGHT_SOURCE_RESEARCH.md`](SPORTS_HIGHLIGHT_SOURCE_RESEARCH.md).
- **Recommendation:** use official outbound destinations and bounded local-only links first. ScoreBat requires a separately provisioned free token and only offers selected older matches on its free endpoint. YouTube Data API requires a Google key and has a policy restriction on aggregating API data across unrelated channel owners; no key or provider call was made.
- **Validation:** documentation review and `git diff --check`; code tests, provider calls, API key provisioning, UI verification and publication rights review: NOT RUN.
- **Status:** research only; no new provider integration or public feed field added.

## 3 December 2026 — curated official video destinations

- **Change:** the local Sports events page now adds a collapsed official video-library list for EFL/Championship football, Formula 1, PGA TOUR/DP World Tour golf, and DAZN, Top Rank, Queensberry and Matchroom boxing. Competition matching narrows EFL/F1 destinations; golf shows tour-specific pages when the event label identifies a tour. Existing participant/action YouTube searches and TheSportsDB-supplied event links remain available.
- **Evidence boundary:** these are outbound publisher destinations, not event-matched clips. The page labels searches/links unverified and leaves providers' own playback, territory restrictions and ads intact. No scraping, video API, downloads, embedding, keys, provider calls, feed changes or public publication.
- **Validation:** documentation/code review and `git diff --check`; tests, Python compilation, Home Assistant UI/runtime, event-to-video match accuracy and rights review: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — highlight panel presentation polish

- **Change:** grouped event-specific video links and participant/action searches inside a collapsed “Find free highlights” panel, separate from the collapsed official library panel. This keeps the event list compact while preserving one-click discovery. Competition context is accepted only when it is a text label, normalized for whitespace and length-bounded before constructing a YouTube query.
- **Validation:** manual source review and `git diff --check`; tests, Python compilation and page rendering: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — fixture, channel, video and detail coverage audit

- **Change:** channel suggestions now show channel-identity confidence separately from fixture-title/session matching, the guide start time relative to the fixture start when both timestamps are comparable, guide sources and the match basis. Added a collapsed local coverage table by sport: event count, guide suggestions, policy-corroborated matches (two independent guide families or the broadcaster's own guide), approved broadcast links, source-bound provider video URLs and structured match detail. Direct TheSportsDB video URLs now use one shared HTTPS/YouTube/source validator for both display and coverage counts.
- **Accuracy boundary:** no matcher threshold was loosened. Guide suggestions remain recommendations, corroboration counts independent guide families, and an external video URL is not treated as an event-verified/free clip. The report uses only the private local event snapshot and does not change feed output.
- **Validation:** manual code/document review and `git diff --check`; tests, Python compilation, live source comparison and Home Assistant UI rendering: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — match identification diagnostics and dated video search

- **Change:** the per-sport match coverage panel now counts explicit no-match gap reasons (unconfirmed time, inactive fixture, unmatched title, unmapped channel, absent/out-of-range guide coverage and no recognised slot), making source-vs-identity problems easier to separate. The fixture highlight search now uses both opponents/event title, competition and the UK event date when available, with a year-only fallback; team-specific and action-specific searches remain.
- **Accuracy/cost boundary:** this adds diagnostic visibility, not fuzzy matching or relaxed channel assignment. No YouTube API request is made; search results remain unverified and free viewing is not guaranteed.
- **Validation:** manual code/document review and `git diff --check`; tests, Python compilation, live guide comparison and UI rendering: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — free-first event video discovery

- **Change:** participant/action YouTube searches now include the event competition and year when available, and request official free clips. The UI labels library links as “free clips only,” warns that mixed-access pages may include paid replays, and tells users not to subscribe or start paid trials. Existing validation still limits provider-supplied video links to HTTPS YouTube domains.
- **Limit:** search terms cannot guarantee an official, event-matched or freely playable result. Users must skip results that require payment; no automatic link ranking or API lookup was added.
- **Validation:** manual code/document review and `git diff --check`; tests, Python compilation and UI/runtime verification: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — free-to-watch highlights rule

- **Decision:** highlights must be free to watch. No paid subscription, paid trial, paid API plan or provider purchase is in scope. Free registration is acceptable only when it does not require payment details or enroll the viewer in a trial.
- **Change:** the local Sports events page now labels these as free destinations and tells viewers to skip paywalls, subscriptions and paid trials. Supplied video links and search results are explicitly marked as having unverified free availability. The research document distinguishes mixed free/paid libraries from guaranteed free clips; the latter have not been asserted without event-level verification.
- **Evidence boundary:** publisher libraries can mix free clips, login-gated material, premium replays and regional restrictions. Linking to the library does not promise that the specific event clip is freely viewable. Paid tiers remain excluded.
- **Validation:** source/document review and `git diff --check`; tests, Python compilation and UI/runtime verification: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — expanded multi-sport highlight destinations

- **Change:** expanded the local collapsed destination list with ICC cricket, ATP/WTA tennis, World Rugby tournament video, NHL highlights, UFC, NBA, PDC, Volleyball World and World Athletics. League/publisher-specific links are gated by recognizable competition names where a broad link could mislead (ICC, World Rugby, NHL, UFC, NBA, PDC, volleyball, athletics); tennis shows both tours only when the provider does not identify one. Other competitions retain participant/action search and provider-supplied links.
- **Provider research:** official pages visibly expose cricket highlights, tennis video libraries, rugby tournament collections, hockey play-by-play clips/recaps, UFC event/athlete videos, darts highlights/replays, volleyball match highlights and athletics highlights. Some pages gate content behind sign-in or subscription; destination presence does not mean the specific event is covered or the clip is free in every territory.
- **Safety:** outbound links only; no scraping, API requests, video embedding/download, feed/schema change, public URL publication, or paid-provider access. Rights to redistribute remain ungranted/unreviewed.
- **Validation:** source/document review and `git diff --check`; tests, Python compilation, UI/runtime verification and event-level link matching: NOT RUN.
- **Status:** working-tree change on `codex/rugby-period-details`; review pending.

## 3 December 2026 — local multi-sport live phase labels

- **Baseline:** isolated worktree from local `origin/main` at `6cff8bc` (0.3.38 release). The regular checkout was one commit behind this locally cached ref; network `git fetch` could not resolve GitHub. Last verified Home Assistant state remains 0.3.37; no deploy or provider calls were made.
- **Changes:** the private Sports events detail now translates recognized live status codes into sport-specific phase labels for football, rugby, handball, ice hockey, basketball, American football, Australian rules, volleyball, baseball and MMA. A label requires both normalized status `live` and the existing freshness-checked `live_state == live`; unknown/stale codes remain unlabeled. This is local rendering only: no provider calls, score changes, feed fields or publication behavior.
- **Validation:** focused tests 4/4; full offline suite 704/704; `compileall`, `bump_version.py --check`, feed fixture generation (21 fixtures) and `git diff --check` passed. `pyflakes` NOT RUN because the module is not installed. All tests use synthetic data; no provider calls, public feed writes or HA changes.
- **Status:** PR [#72](https://github.com/jimmyfazz/SportsLiveInfo/pull/72) open from `codex/rugby-period-details`; CI has not started. No merge, Home Assistant verification or deployment.

## 2 December 2026 — 0.3.37 release and Home Assistant verification

- PR #66 merged as `e2cd459d2b979cfb5264c5d6a80c6b0654e29367`; release CI passed. The candidate passed 697 local tests, compileall, version consistency and fixture regeneration.
- Before update, two app-only backups of 0.3.36 were confirmed (`f2f30efa`, `50d20e5c`); neither was removed. Home Assistant now reports 0.3.37, started, no update pending. Supervisor log: `Ingress HTTP ready on internal port 8099`.
- The authenticated Sports events page shows 3,344 rows from the retained 17:06 UTC snapshot. Combined `api_sports` source and missing venue-capacity filters return 676 events in 13 competition groups. The filter interaction is verified; this is not evidence of a fresh collection.
- No sports refresh or feed publish was triggered. A post-update diagnostics page check was NOT RUN. No TV/device verification was performed.
- Local checkout is consolidated on clean `main` at the release merge commit. Storage audit: SLI retains normalized per-source events and merged events, not raw provider response bodies. Retrospective analysis can verify only fields that survived normalization. Further parser-gap work needs a controlled, quota-aware source sample; do not retain raw provider bodies or publish added detail without rights approval.

## 2 December 2026 — venue artwork rights/design proposal

- Added [`VENUE_ART_RIGHTS_AND_DESIGN_PROPOSAL.md`](VENUE_ART_RIGHTS_AND_DESIGN_PROPOSAL.md), a Stage 5 proposal comparing TheSportsDB with Wikimedia Commons/Wikidata across all 26 SLI taxonomy sports. It records licence and attribution gates, provider tier/key/rate-limit constraints, representative coverage gaps, venue identity risks, visual quality targets, treatment of owner-supplied images, and a proposed Commons → TheSportsDB → receiving-app gradient-fallback order.
- TheSportsDB coverage is described qualitatively from public activity pages and contributor claims; it is not an exhaustive inventory or percentage. Commons examples establish long-tail potential only; each file still needs individual review.
- No implementation, schema, feed, provider configuration, image download, API/provider call, or publication changed. No credentials were used.
- Validation: documentation review and `git diff --check`. Tests, compilation, runtime verification, API calls, and rights clearance for any individual image: **NOT RUN**.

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
- **NOT RUN:** a live API-Sports or football-data.org call, Home Assistant, a deploy; no version bump. The owner must still: read each source's score terms and approve in Ingress; confirm `PEN` semantics (score before the shootout) and API-Sports field shapes on a live match; and decide whether B1G shows scores (the B1 reader has not been changed).
## 20 November 2026 — cross-source duplicate fixtures (branch `fix/event-dedupe-names`)

- **Cause:** `linking.same_team` allowed only generic words to differ; real pairs (Bielefeld, Havelse, Heidenheim 1846, Espanyol, Troyes, Union Berlin Frauen) never merged.
- **Change:** club-form stop tokens, droppable founding years, women spellings, German exonyms, and an anchored contained-name rule within 15 minutes (see CHANGELOG, Unreleased).
- **Results:** compileall and `unittest discover` pass, 343 tests (329 before, 14 new). Negative tests cover Real Madrid/Betis, men v women, Castilla/II/U19/U21, other day, kick-offs 30 minutes apart, different competitions.
- **NOT RUN:** a rerun against the live feed or Home Assistant; no deploy, no version bump. The `RC` prefix is deliberately not a football club form (existing test: RC Lens != Lens in football).
## Unreleased — event titles, status defaults and expected durations (branch `chore/event-titles-and-durations`)

- **Done:** F1 session titles (`<race> — <session>`), F1 status always published (OpenF1 "finished" only with a passed provider `date_end`), missing status defaults to "scheduled", CricketData both-TBC fixtures without participants, TheSportsDB `T00:00:00` day-only sports as `date_only`, expected durations for F1 practice and qualifying (90), handball (120), volleyball (150) and knockout football (150). See [`sportsliveinfo/CHANGELOG.md`](../sportsliveinfo/CHANGELOG.md) "Unreleased".
- **Tests:** compileall clean; `unittest discover` 338 pass (329 baseline plus 9 new). Two old duration assertions updated deliberately.
- **Fixtures:** `tools/generate_feed_fixtures.py` run; only `status_normalized` on one event asset changed.
- **NOT RUN:** the B1 interop fixture copy (`platforms/android/app/src/test/resources/sli-v1-6/`) belongs to the B1 repository and was not touched in this task.
## 20 November 2026 — rights record and status reconciliation (documentation only)

- **Branch:** `docs/rights-record-and-status` from `origin/main` 8da6e83. No code, schema or version change.
- **Added:** [RIGHTS_RECORD.md](RIGHTS_RECORD.md): publication status per source and data kind, kill-switch locations and an owner checklist. The repository records no supplier permission. Provider terms could not be read from the cloud session.
- **Corrected:** [CURRENT_STATUS.md](CURRENT_STATUS.md) validation (329 tests on 0.3.24, not 315); [LICENSING_AND_HOSTING.md](LICENSING_AND_HOSTING.md) and the repository line here said the App repository is private (it is public); API-Sports status in [SOURCE_REGISTRY.md](SOURCE_REGISTRY.md); a stale pointer in CLAUDE.md.
- **Verified:** `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -s tests` gave 329 tests, OK, on 8da6e83 before these edits.
- **Open for the owner:** the RIGHTS_RECORD checklist; feed contract §3 against D8 for broadcast links; the "Codex owns" lines in CLAUDE.md (binding, left unchanged).

## 15 November 2026 — 0.3.21 to 0.3.23, audit, deployment and handover to Mac terminal agents

- **Merged:** PR #32 (0.3.21: API-Sports plan window, TheSportsDB week-ahead per competition), #33 and #34 (documentation status, index, archive), #35 (0.3.22 audit fixes and 0.3.23 feed `sli/1.6`, `main` `f335c4e`).
- **Audit:** [15 November forensic audit](AUDIT_2026-11-15_FORENSIC_SPORTSLIVEINFO.md).
  - **Fixed:** S1, S2, C1, C2, C3, C6 and C9.
  - **Open, prioritised:** C4 and O1 (P1); C5, C7, C8, C10, C11 and O2–O6 (P2).
- **Tests:** 315 pass locally; CI green on #35.
- **Deployed:** 0.3.23 on Home Assistant at 08:59 UTC.
  - **Backup:** `9542a582`, taken before the update.
  - **Start-up:** the App log shows "Ingress HTTP ready".
- **Observed live:** `sli/1.6` publishing since 09:00 UTC. The live lane republishes every 15 minutes; at 10:30 UTC it held 42 events (34 live).
- **NOT RUN:** B1G on a TV or emulator.
- **Handover:** [15 November handover](HANDOVER_2026-11-15_SPORTSLIVEINFO_B1G.md). Work moves from the cloud session to terminal agents on the owner's Mac.

## 14 November 2026 — 0.3.20 channel coverage, guide survey, guide map, B1G spec

- **Local *Channel coverage* page:** M3U/text import that discards URLs; per-channel identity and guide for every genre; recommendations; CSV export.
- **Guide survey:** a background job, at most once a day per guide, that keeps channel indexes only.
- **`guide_map` asset** (feed 1.5).
- **B1G reconciliation spec.**
- **Real results:**
  - The report builds in about 8 s on the owner's 25,700-entry list.
  - Region detection agrees with the research classifier on 92 %; the remaining differences are mostly the provider's "Latin" section, read as Latin America.
- **Region identity fix:** dictionary-identified guide channels keep their region (`France3.fr@Alsace`); one rule (`dictionary.service_identity`) for SLI, the coverage report and B1G.
- **Guide choice reference** (`coverage.choose_guide_channels`) and `guide_map.service_aliases`.
- **Dictionary size:** 8.8 MB → 6.7 MB with every world region on (2.8 → 2.2 MB UK/Europe), measured on the current iptv-org database; assets over B1G's 8 MiB limit are never published.
- **B1G conformance:** the Kotlin ports in B1 (`SliDictionaryResolver`, `SliEventSlots`, `SliGuideMap`) reproduce all 15,794 dictionary, 2,516 slot and 1,200 guide-choice cases (JVM unit tests, local Kotlin compiler; the Android Gradle build is NOT RUN in the cloud session).
- **TV reference and comparison:** `coverage.reconcile_channel` (6,162-channel fixture; the B1G Kotlin port matches every row) and *Compare with B1G* on the coverage page.
- **B1G memory (measured, JVM):** the dictionary is streamed record by record and indexed compactly. UK/Europe dictionary: parses within a 32 MB heap and keeps 11 MB (was 36 MB, failing at 64 MB). All regions: parses within 64 MB and keeps 33 MB (was 109 MB and needed more than 96 MB).
- **Standalone dictionary for B1G:** fixtures for the TV's own build from the iptv-org database (the B1G port reproduces all three region choices exactly).
- **Tests:** 282 pass, including:
  - an end-to-end multipart upload through the real handler;
  - a check that no channel-list text appears in any feed file;
  - CSRF refusal.
- **NOT RUN:** the survey against the live "verify" hosts (blocked in the cloud session; it runs on Home Assistant).

## 14 November 2026 — 0.3.19 import fix and performance

- **Owner's Home Assistant log:** EPGTalk UK had failed at every refresh with "exceeded an import size or record limit": 102,312 programmes against a 100,000 cap. The limit is raised and the real file now imports.
- **Profiling:** `broadcast_candidates` spent 85 % of its time re-normalising names per programme row. With caches, 78.5 s became 9.6 s on the three UK guides, with byte-identical output (checked by comparing the JSON of both runs).
- **Sky (M3UPT) guide:**
  - The service is now read from its iptv-org ids; 111 of 393 UK/IE channels map, up from 52.
  - Foreign feeds are excluded by id country and by feed name.
  - Combined with the current guides: 218 guide-listed live events (196 before) and 44 linked fixtures (42 before).
- **Tests:** 263 pass. NOT RUN: live verification on Home Assistant (after deployment).

## 14 November 2026 — 0.3.18 channel identification and EPG source research

- Full report: [RESEARCH_2026-11-14_CHANNEL_IDENTIFICATION_AND_EPG_SOURCES.md](RESEARCH_2026-11-14_CHANNEL_IDENTIFICATION_AND_EPG_SOURCES.md).
- **Real results:** owner's list (private, 21,250 linear channels), measured with the app's own resolver:
  - UK + Europe 55.4 → 60.4 %; UK + Europe sport channels 57.8 → 64.8 %;
  - whole list 20.0 → 49.1 % with all optional regions.
  - Precision: two hand-checked samples (70 and 85 new matches); the country errors were fixed and one short-brand mismatch remains.
- **New sources** (off by default): eight GitHub-hosted guides were downloaded and parsed by `decode_xmltv` within their limits. 32 EPG Share / IPTV-EPG.org country files are **verify** (hosts blocked from the cloud session: NOT RUN).
- **Source rights:** no source licenses programme data for republication; all are private use only. The iptv-org database is public domain.
- **Second pass (per-channel guide reconciliation):**
  - Sources: 49 GitHub-hosted guide files were downloaded and indexed. Every lineup channel was matched by id (regional feed aware) or by name within its market.
  - Identification: UK + Europe 61.5 %, sport 71.2 %, whole list 49.6 %.
  - Guide found: UK 69.8 %, France 75.4 %, Spain 72.8 %, Italy 72.7 %, Portugal 62.7 %, Germany 56.8 %.
  - 13 more sources added; xz support added.
  - Correction: Turkish beIN 1–4 no longer resolve to the Middle East channels.
  - The private per-channel table stays outside the repository.
- **Third pass:** event-slot parser and matcher (1,483 / 1,500 correct round-trip, 0 wrong); US local stations by network + city (about 380); Latin American country tags (Latin America 59.1 → 69.1 %); whole list 50.1 %.
- **Tests:** 260 passed locally. New `dictionary-cases.json` and matching cases for B1G.
- **Blocked or NOT RUN:** live tests of the verify sources; B1G use; on-device checks.

## 13 November 2026 — 0.3.5 source connections and coverage

Baseline: main at `7253381` (App 0.3.4). Local EPG refreshes reserve space for the remaining scheduled slots before midnight UTC. An exhausted local budget is a deferral. Guide revalidation uses HTTP validators while saved programmes still cover upcoming airings. Sports collection reuses recent future-date results, retries failed dates and backs off after upstream throttling. The tennis connection test checks upcoming ATP, upcoming WTA and the live board. PandaScore is an optional, disabled-by-default private esports fixture source. [PandaScore upcoming matches reference](https://developers.pandascore.co/reference/get_matches_upcoming).

An offline replay of sampled XMLTV files produced these counts. Each count is the number of distinct canonical services recognised in that feed.

| Guide sample | Programmes parsed | 0.3.4 | 0.3.5 |
| --- | ---: | ---: | ---: |
| IPTV-EPG.org GB | 123,236 | 32 | 42 |
| EPG Share US2 | 82,110 | 6 | 11 |
| EPG Share CA2 | 67,277 | 0 | 12 |
| IPTV-EPG.org CA | 122,781 | 0 | 11 |
| EPG Share US SPORTS1 | 102,292 | 0 | 0 |

Python 3.12 compiled the package and passed 154 tests. The mappings match exact channel IDs within each source. The US SPORTS1 sample provided no verified canonical service IDs. Programme and fixture coverage, provider reachability from HAOS and the authenticated PandaScore response still need verification. Dedicated calendars for the remaining sports and event-specific boxing PPV broadcast confirmation remain open. Publication permissions are unchanged. The App uses the existing slug and database with no migration. Roll back through the previous App build or the App backup.

### Upcoming broadcasts and boxing follow-up

The local Sports Events view matches listings across today and the following seven UK dates, where saved guide slots overlap fixture times. It shows the channel, market, guide start and source, and distinguishes unconfirmed times, missing usable guide slots and unmatched programme titles. The windowed matcher reads one saved guide at a time and bounds each lookup by the accepted maximum programme duration. Guide matches remain unverified.

Open Boxing is disabled by default. A live probe of the documented endpoint decoded 14 scheduled world-title bouts, all date-only. Card times, ring walks, non-title bout coverage and event-specific UK broadcaster or PPV evidence remain open. [Open Boxing API](https://www.openboxing.org/api/). The app slug and database schema are unchanged. Home Assistant runtime verification remains pending.

### Source contribution and British racing follow-up

Sports Events counts deduplicated fixtures per source, including how many that source alone supplied. EPG Coverage counts fixture/channel pairs and exclusive matches per guide. Diagnostics shows known quota or throttle retry times in UK time.

The optional British Horseracing Authority adapter uses the calendar download offered by the [official fixture list](https://www.britishhorseracing.com/racing/fixtures/full-year/). The live files produced 1,451 meetings in 2026 and 1,443 in 2027 across 59 venues in each year. Meetings carry dates and session labels. Individual race times and broadcast evidence require separate sources. A successful annual refresh replaces that season only after the calendar passes the structural and date-coverage checks. The source is disabled by default and redistribution still requires review under the existing publication gate. [BHA website terms](https://www.britishhorseracing.com/terms-conditions/).

### Named tournament and session matching

The local guide matcher accepts explicitly live listings for selected named tournaments in golf, snooker, cycling, darts, athletics and horse racing. It requires matching round, stage, day and session details where present, distinguishes women's and other variants, and rejects repeats and highlights. A date-only fixture cannot create a time-based candidate. Match details show the evidence type. Coverage against a live Home Assistant snapshot remains to be measured.

### Guide gap diagnostics

Sports Events and Live Today distinguish no saved programme data, dates outside the saved guide ranges, no usable recognised channel slot, no fixture title match and an exact listing on an unmapped channel. Unmapped listings remain local diagnostics. Matching details show when multiple guides share an upstream family. Diagnostics now renders the quota-reset time for an exhausted local budget.

## 13 November 2026 — 0.3.4 audit integration

The integration combines mobile/coverage head `17786a8` and audit head `95f79d5`, with selected operator-dashboard behaviour and the older indexing branch’s differential tests. It keeps fixture retention for sources of unknown completeness and the source-specific XMLTV declaration allowlist. Removed the unused launcher, superseded architecture and data-contract proposals, and obsolete golden-feed assets. Earlier revisions remain in Git history.

The upgrade uses the existing App slug and database. See [current status](CURRENT_STATUS.md) for open deployment checks and [operator instructions](../sportsliveinfo/DOCS.md) for backup and rollback.

## Collection consistency and EPG matching — 13 November 2026

Baseline: private PR #10 commit `b963f66e5e37c2d08a934df2a42abc4c580d64eb`. SQLite commits the sports, today and EPG dashboard snapshots together. Guide data and its quality report also commit together. A failed combined write leaves the previous dashboard available and records a collector failure. This requires no database migration.

EPG matching parses each fixture time once, skips expired programmes using an end-time index and retains source order for representative matches. Python 3.12.14 compiled the package and passed 98 tests, including a forced SQLite rollback and programme boundary tests. A synthetic run with 457 fixtures and 8,000 programme rows produced identical candidates for 443 fixtures. Runtime was 5.782 seconds before and 1.508 seconds after on this runner. HAOS runtime and live coverage are still unmeasured for this revision. Source rights and the public feed contract are unchanged. Rollback uses the prior App build and existing SQLite schema.

Follow-up on baseline `49e6795ce7df695ed903afdb901fb7e1e5cb1caa`: Overview reads its three related snapshots in one SQLite statement. Feed builds similarly read combined sports and source snapshots together, fetching timestamps only for raw provider snapshots. Provider health can still show newer attempts while a refresh is in progress. The keyed provider form validates first and saves its enable switch and credential together. Python 3.12 compile and 100 tests passed, including byte-identical golden feed fixtures and regression tests for timestamp-only reads and rejected key edits. Live HAOS verification remains pending.

Manual refresh follow-up on `0fbbcc6e430eef914563f465fe94076cfcb52e2e`: Overview offers Sports-only and EPG-only refreshes. Both use the existing worker lock and rebuild the dashboard from last-good inputs. Scoped refreshes call only the selected engine and skip automatic publication. Source cards show the last successful refresh, latest recorded activity and remaining local UTC-day requests. The existing scheduled collection path still refreshes both engines. Python 3.12 compile and all 103 tests passed. No provider, schema or source-rights changes. Live HAOS verification remains pending.

Live Today follow-up on `3f689396dd1282a44985856e514c25561b8afa43`: filter the saved UK-day snapshot by sport, put live fixtures first within each competition and show finished, postponed or cancelled fixtures in collapsed details. The view flags a prior-day snapshot and retains the event list. The ordering uses saved provider statuses. Python 3.12 compiled the package and all 104 tests passed. No extra provider calls, data migration or feed contract changes. Live Ingress verification remains pending.

Distribution note, 13 November: GitHub now reports the App source repository as public. The Home Assistant store identifies a GitHub repository installation by a repository-prefixed slug. The existing `local_sportsliveinfo` installation uses its local App files and retains its own data. To test v0.3.1 while keeping that data, use an in-place local update. A move to the repository-backed App needs a separate migration and verification of the saved data before removing the local App. The public daily data feed remains a separate repository.

## v0.3.1 dashboard maintenance — 12 November 2026

Baseline: private main `56ea1bee0611d1343f4a05f2d7983e146f415606`. The live v0.3.0 HAOS snapshot showed 1,223 sports events and eight EPG guides. This maintenance build fixes the fallback labels, zero rendering and misleading full-coverage rows using existing snapshots. It adds no provider requests, licence changes, schema changes or storage migrations.

Verification: Python 3.12 compile and 95 tests, including regressions for dashboard rendering, collector status, EPG error handling and unconfirmed start times. The golden fixture includes the updated producer version and channel registry. The v0.3.1 Home Assistant update and persistence check are pending. Keep the existing local App installed for an in-place update, take an App backup first, and retain v0.3.0 App files and the backup for rollback.

Follow-up: Overview displays the latest collector activity and live badges are explicitly as of the refresh. EPG diagnostics distinguish upstream HTTP status, network or timeout, size or record limits, local quota and invalid input without logging raw exception text. Events marked time TBC cannot create time-based EPG candidates or estimated live statuses.

The 22:02–22:04 GMT v0.3.0 refresh reproduced generic failures across UK, France, US, Canada and Australia candidates. Both Hong Kong guides returned programmes but recognised zero canonical services. Next priorities are to measure repeat failure reasons using the new diagnostics, then add region-specific aliases against captured channel names and variants. Compare the clustered midnight starts against provider timestamps and schedules before treating them as missing times.

Source setup now has separate bulk selections for keyless sports providers and private EPG guides. Tick all only changes the checkboxes; each group is saved independently in one transaction. Save leaves API keys, keyed provider switches and the other group intact. Provider tests remain individual and Save makes no network requests.

Source research, 12 November: [dp247's Freeview file](https://github.com/dp247/Freeview-EPG/blob/master/epg.xml) is listed at 20.7 MB, beyond the former 14 MB download cap. [XML TV Fr](https://xmltvfr.fr/xmltv/) lists the France-only guide at about 70 MiB expanded, beyond the former 65 MB cap. Targeted limits are now 30 MB download and 85 MB expanded, respectively. Parser and record safeguards remain enabled. Retest both on HAOS before claiming a successful import. The same publisher lists a smaller France TNT candidate for further testing.

[EPGTalk](https://github.com/acidjesuz/EPGTalk) lists both configured filenames; keep them pending the new diagnostics. [iptv-org](https://github.com/iptv-org/epg) documents locally generated guides; the failing static Sky, French and Foxtel URLs remain unverified. Matt Huisman's [Foxtel](https://i.mjh.nz/Foxtel/) and [Kayo](https://i.mjh.nz/Kayo/) indexes list guide files but their forward coverage needs measuring before use. No new feed endpoints or redistribution permissions were added.

Hong Kong channel identity: added 25 distinct Now Sports and beIN services from the [Hong Kong Communications Authority Now TV lineup](https://www.coms-auth.hk/filemanager/en/content_1788/info_doc.pdf) (December 2025). Numbered Premier League and 4K services stay distinct. Conflicting explicit geographic prefixes are rejected for market-scoped name matches; exact source ID crosswalks retain precedence. The additive channel registry and synthetic golden manifest were regenerated. Actual recognition counts on the two HAOS guides and B1G reader acceptance remain pending. No live guide or event records were added to GitHub.

## Code audit and fixes — 13 November 2026 (v0.3.1)

**Branch:** `claude/sportsliveinfo-b1g-android-syyo8j` (merged `main` `56ea1be`). **Status:** SOURCE IMPLEMENTED + LOCAL TESTED, **118/118** tests (Python 3.12.3 and 3.13). Report: [CODE_AUDIT_AND_FIXES_2026-11-13.md](archive/CODE_AUDIT_AND_FIXES_2026-11-13.md).

**Fixed:**
- server/GUI S1–S9 and GUI-1 to GUI-9;
- engine E-01 to E-05, E-08 and E-10;
- feed/publisher FA-01 to FA-08 and FEED-1;
- matching D1–D14;
- new icon/logo.

**Open:**
- E-06/TF-14: EPG storage memory and lock contention;
- a self-hosted guide (local-source) exception;
- background jobs for long UI actions;
- packaging hardening (pinned base image, CI docker build, secret scan);
- post-publish anonymous verification.

**Ownership note:** Codex-owned engine/feed/adapter files were edited at the owner's direct request; Codex cross-review requested before merge. **NOT RUN:** live provider requests, Docker build, HAOS Supervisor/Ingress, B1G devices.

## Current documentation reconciliation — 12 November 2026

**Baseline:** `main` at `579541fa9a8f7f0108e454f654221c01049b6e76`; documentation branch `docs/current-documentation-20261112`. This baseline already contains the v0.3.0 expansion, forensic hardening, token onboarding and packaging source. Older branch-specific sections below are historical receipts, not unmerged-work or current-green claims.

**Work:** reconcile every Markdown document, add [current status](CURRENT_STATUS.md) and [document index](DOCUMENTATION_INDEX.md), correct installation and repository roles, current source counts, feed limits and acceptance gates; repair deterministic feed-test inputs and make ingress tests exercise the real handler/parser under socket-restricted runners. Production runtime, schemas/golden fixtures, HA settings and visibility unchanged.

**Verification:** the original documentation pass recorded a failing 86-test baseline; the follow-up correction now passes **88/88 tests** on Python 3.12.15 and compileall passes. Rights-test events now use taxonomy classification and a pinned clock. Ingress tests share a fallback that invokes the real handler/parser in memory when loopback binds are denied. Golden fixture/hash tests pass unchanged. The local runner denied socket binds, so real loopback and GitHub Actions require separate evidence; details are in CURRENT_STATUS.

**Owner-confirmed roles:** SportsLiveInfo is PRIVATE source/installation; LiveSports-EPG is PUBLIC daily feed, checked README-only. No rights-approved feed or device deployment established. HA connector in this session exposed no Supervisor/App tools; no exposed SportsLiveInfo entity was found, which does not establish installation absence. Existing owner authenticated remote administration is separate from the project's no-new-public-App-endpoint requirement.

**Coverage/rights:** source counts are 16 sports entries (10 API-Sports), 27 EPG candidates across 15 markets, 24 taxonomy sports / 127 competitions, service tables in 8 markets / 41 families. Live completeness and terms were not reverified. Local programme suggestions exist; public `epg_supplements` contract and TV rendering do not.

**Next:** confirm current GitHub Actions evidence and real-loopback behavior, then validate private HAOS and live source/rights. **Rollback:** revert this documentation/test commit; no runtime migration. **Review:** PR #9 contains the documentation and test corrections.

## Historical implementation receipts

The following sections preserve what their original revisions reported. Statements such as “no public feed repo created”, “not executed” and “55 tests pass” must be read against that section's revision; current facts and results are above and in CURRENT_STATUS.

## Source expansion and sports sub-categories — v0.3.0, 12 November 2026

**Branch:** `claude/sportsliveinfo-b1g-android-syyo8j`. **Status:** SOURCE IMPLEMENTED + LOCAL TESTED (43/43). Live provider calls, Docker build and HAOS install **NOT RUN** (provider hosts unreachable from the build environment). Full detail: [SOURCE_EXPANSION_SPORTS_TAXONOMY_AND_B1G_LINEUP_2026-11-12.md](archive/SOURCE_EXPANSION_SPORTS_TAXONOMY_AND_B1G_LINEUP_2026-11-12.md).

| Workstream | New runnable work | Remaining gate |
|---|---|---|
| Sports | 16 sources, 24 sports, 127 competition rows (England internationals, PL, UCL, UEL, UECL, FA Cup, EFL Cup…), fusion/corroboration, Live today page | Per-source Test connection on HAOS; verify API-Sports league ids; recall benchmark |
| EPG | 27 private feeds across 15 markets, richer XMLTV fields, 8-market service tables, farleyflex tvg-id crosswalk, 41 lineup families | Fetch the "verify" feeds; memory test on UK1/US1; streamed programme table |
| Linking | Unverified EPG broadcast candidates with hard negatives; never sets `broadcast_verified` | Owner sign-off on the verification rule (LINK-002) |
| Ownership note | Sports adapters/engine are Codex-owned in the collaboration plan; changed at the owner's direct request with no concurrent Codex branch present | Codex cross-review before merge |

**B1G feed (sli/1):** implemented and fixture-tested (`feed.py`, `schemas/`, `docs/FEED_CONTRACT_SLI_V1.md`); atomic Git Data API publisher, retention 10, preview, optional auto-publish. **Public repository `jimmyfazz/LiveSports-EPG` exists but no feed JSON has been published** (no configured publishing token or approved sources). B1G reader design: B1 repo `docs/SPORTSLIVEINFO_FEED_READER_IMPLEMENTATION_2026-11-12.md` (not implemented). Local tests: 55/55.

**API keys needed:** three, all free and optional — API-Sports (shared by the 10 API-Sports adapter entries in the reviewed source), football-data.org, CricketData.org. Jolpica, OpenF1, OpenLigaDB, TheSportsDB (public key) and all EPG feeds need none. A GitHub token is only for optional publishing.

## New functional implementation — v0.2.0, 12 November 2026

**PR:** [#2](https://github.com/jimmyfazz/SportsLiveInfo/pull/2); initial branch commit `71d74058da751611283597e52e7eaaea369dc2b7`. **Status:** SOURCE IMPLEMENTED + LOCAL TESTED; actual Home Assistant OS installation and live source accuracy NOT VERIFIED.

| Workstream | New runnable work | Evidence | Remaining release gate |
|---|---|---|---|
| International EPG | Private source-aware UK/FR identity hints and 24/72/168-hour per-channel schedule-coverage metrics, generic title counts, EPG Coverage Ingress page, last-good preservation for stale/no-current guide | `guide.py`, `engine.py`, `server.py`; interval and hard-negative tests | Canonical international service crosswalk, real subscription inventory/FR source validation, generic-to-specific verified correction and legally redistributable public EPG |
| Sporting events | Optional no-key OpenLigaDB Bundesliga, Jolpica SprintShootout, defensive football-data/API-Sports response/partial-page errors, Sports Events page with UK times and explicit unverified channel | `providers.py`, `engine.py`, HTTP viewer and adapter tests | Rugby, cricket, boxing, tennis, other motorsport; independent event→programme→verified broadcaster |
| Source operations | One-API-request-per-provider Test Connection, optional full-EPG parser test, day-count-aware API-Sports fetching, quota reservations, no duplicate concurrent refresh, v0.1 user-key/source migration | 19 local test cases, manual HTTP/CSRF smoke | HAOS/actual provider quotas, source-specific backoff and ongoing health notifications |
| Home Assistant package | `version: 0.2.0`, `stage: experimental`, local source docs and changelog; CI trigger on main pushes | YAML layout and Python compile/local tests | Real Supervisor Apps custom-repo installation, ingress, Docker image build, storage restore |

**Actual local test commands and result:**

```bash
PYTHONPATH=sportsliveinfo/src python -m compileall -q sportsliveinfo/src
PYTHONPATH=sportsliveinfo/src python -m unittest discover -s tests -v
# Ran 19 tests in under 1 second — OK
```

The 19 tests include a real loopback HTTP server exercising Ingress pages and CSRF rejection/acceptance, source-poll quota, source errors and stale EPG, conservative UK/France names, source completeness, SprintShootout and optional Bundesliga. The GitHub Actions test check on PR #2 reports **failure without populated job steps; job logs unavailable (404 BlobNotFound)**. Its cause cannot be independently diagnosed from the available CI result. **This is not a successful CI or device test**, despite passing offline/local checks.

**Do not conflate** the separate SportsLiveInfo private source repository and a public data-feed repository; no public feed or write token has been created. Home Assistant remains local/Ingress-only; TVs read-only; user TMDB/OMDb/artwork remain B1G-local.

**Immediate follow-on:** test the app on a real HAOS installation before calling it install-accepted, then build UK/FR source-validation and verified event/broadcaster intelligence with licence gating, and finally the separate static publication/B1G reader.

## Verified status after v0.1.0 first implementation

| Area | Source code | Test state | Live HAOS/device state |
|---|---|---|---|
| Home Assistant Apps repository discovery | `repository.yaml`, `sportsliveinfo/config.yaml`, Dockerfile, README/DOCS, 128px icon, 250×100 logo | Parsed YAML and checked files exist | **Not yet added to an actual HAOS Apps store** |
| Python app runtime and persistent SQLite | `sportsliveinfo/src/sportsliveinfo/{__main__,storage}.py` | SQLite, credentials, UTC budget unit tests PASS | **No HAOS persistence/backup restore acceptance** |
| Ingress UI and first-run setup | `server.py`, CSS, per-provider key Save and source enable, scheduler and GitHub settings | Local HTTP GET/POST, first-run completion, masked keys and scheduler save PASS | **Not yet verified behind actual Supervisor Ingress** |
| Independent sporting engine | `providers.py` and `engine.py`: Jolpica F1 calendar, football-data.org & API-Sports optional keys | F1 event model, no fabricated broadcast, quota/failure tests PASS | **No live provider request benchmark or competition coverage proof** |
| International EPG engine | Opt-in UK farleyflex and three French XMLTV sources, gzip/time offsets, private last-good | XMLTV UK/France time conversion/DTD rejection and source failure tests PASS | **Not yet full-channel multi-country coverage or legal public redistribution** |
| Source/channel identity and event-broadcast matching | Models for source ID, event and no verified broadcast | Unverified channel deliberately omitted | **Not yet implemented for full B1G consumption** |
| GitHub feed publisher | Code for immutable sports asset then manifest, default disabled and rights gate | Public export with no approval rejected in unit test | **No feed target created; no public output or publication licence cleared** |
| Home Assistant persistent notifications | Local dashboard job history works | No HA Core API permissions granted | **Not yet implemented; avoid broad privilege until reviewed** |
| B1G Android read-only consumer | Detailed handover in `jimmyfazz/B1` docs | No central-feed Android tests | **Not implemented** |

## Executed tests — actual receipts

Local container environment, Python 3.13.5, 12 November 2026:

```bash
PYTHONPATH=sportsliveinfo/src python -m unittest discover -s tests -v
# Ran 7 tests ... OK
```

Tested independent key persistence, safe HTTPS source-host check, XMLTV explicit offset and DTD refusal, Jolpica F1 session shape, per-source budget accounting, source failure last-good retention and public licence-deny default.

Additional localhost HTTP smoke (port 18199, temporary SQLite): GET initial setup, POST football-data key, POST 04:00/12:00/17:00 scheduler, Finish setup, GET dashboard, verify plaintext API key **does not appear in HTML** — PASS. Installed-app YAML parsed with PyYAML and checked `slug`, Ingress, `ingress_port`, arch list, no exposed host `ports` — PASS. Actual Docker build and actual HAOS Supervisor App install were **not run** in this environment (no Docker daemon/HAOS runtime).

## Immediate next PRs

1. **HA-01** — install from custom repository on actual HAOS mini PC (amd64/aarch64), test start/stop/reboot, Ingress proxy path/auth and last-good retention; correct issues found in real deployment before declaring install accepted.
2. **EPG-01** — source right-to-use/licence register, full canonical UK+France channel catalogue, multi-source programme coverage, regional variant guards, safe generic-to-specific schedule overlay.
3. **SPORT-01** — broader rugby/tennis/cricket/boxing/motorsport sources, audited quotas, actual verified UK/FR broadcasting evidence and per-competition daily completeness.
4. **PUB-01** — legally allowed separate public static GitHub feed destination, deploy verification and robust multi-file publish; **no** Home Assistant public ingress.
5. **HA-02** — Home Assistant persistent notifications with least privilege and dedupe; better per-source Save/Test; access-controlled inventory import.
6. **B1-01** — read-only Android client only after versioned feed schema and rights gates; preserve per-device manual mappings/hidden channels/stream IDs.

## Operational constraints

Never make Home Assistant publicly accessible or forward router ports. TV clients must never write GitHub or carry publishing/provider credentials. TMDB/OMDb/film/series artwork APIs remain local to B1G. No one may claim that an installable app skeleton equals worldwide EPG/sports completeness or a verified live source. Update this page with actual new commit SHA, tests, coverage and device receipts after every PR.

## GitHub token onboarding and source-to-manifest audit (12 November 2026)

- In this follow-up development branch, the Home Assistant Publishing screen gains a direct GitHub fine-grained token creation walkthrough, explicit owner/repository selection, Content write permission explanation and a **separate read-only Test Connection** action. It never commits data, enables publishing, discloses the stored token or grants data-source rights. A GitHub API redirect with a publishing credential is rejected.
- Full source-to-manifest audit: [findings and 32-task backlog](archive/FORENSIC_AUDIT_TOKEN_SETUP_EPG_SPORTS_MANIFEST_2026-11-12.md). Most important pending gap: public `sli/1` is a sports-event/channel-identity feed, **not a full rights-cleared EPG programme supplement**. Proposed `epg_supplements/1` is not implemented; do not imply full Guide parity.
- Added mocked GitHub onboarding/connection tests. **The exact combined suite has not been executed from this branch, CI has been failing and actual Home Assistant device install remains unverified.** The current stage is still experimental; publication is still disabled by default.

## Claude v0.3.0 integration and independent forensic hardening — 12 November 2026

Claude's previously unmerged branch was located and examined across all five repository branches, then integrated on a separate repair branch without deleting its original commits. Scope includes 16 candidate sports adapters, 27 EPG candidates, 24-sport taxonomy, sli/1 JSON feed schemas/fixtures, source lineage and provisional event-to-broadcast matching. **Candidate providers are disabled by default and not live-verified.**

Implemented in the integration repair branch: atomic multi-connection API quota ledger; durable scheduler claims; bounded streaming XMLTV parser and cross-origin credential redirect block; non-destructive generic-to-specific EPG supplement suggestions; actual failed/degraded refresh reporting; protection from partial fixtures and large EPG collapses; quota-aware API-Sports pagination; mixed-origin licence gate; proof-gated broadcast publication; input type validation and regression tests.

**TEST STATUS:** Claude recorded 55 passing offline tests on its original branch. New integrated hardening tests and the combined branch have **not** been executed in a complete local checkout here. Existing GitHub Actions returned failures without readable logs. Do not mark this branch green, deployable or HAOS-accepted until the full source test suite and actual App installation pass.

See [forensic integration and corrections](archive/FORENSIC_INTEGRATION_AND_CORRECTIONS_2026-11-12.md) for per-module findings, code fixes and blocking tasks. B1G provider EPG remains primary; the new programme overlay is an opt-in verified *suggestion*, never an unconditional replacement.


## EPG coverage repairs — 13 November 2026

The Home Assistant 0.3.1 baseline (4045f46) imported 9 of 19 enabled guides. The EPG Share index and downloaded XMLTV samples confirmed US2 and CA2 as replacements for the endpoints returning 404. The Sky UK and Foxtel iptv-org URLs, the two French iptv-org URLs and the Matt Huisman Sky UK redirect destination also returned 404.

| Feed | Channel entries | Full 24h | Full 168h |
| --- | ---: | ---: | ---: |
| EPG Share CA2 | 696 | 695 | 0 |
| EPG Share US2 | 792 | 771 | 0 |
| EPG Share US SPORTS1 | 299 | 299 | 245 |
| IPTV-EPG.org GB | 932 | 899 | 426 |
| IPTV-EPG.org AU | 490 | 483 | 210 |
| XML TV Fr | 401 | 352 | 206 |
| EPGTalk UK | 560 | 560 | 0 |

The UK IPTV-EPG.org sample included 18 Sky Sports, 13 TNT Sports and five Premier Sports entries with full 24-hour schedules. EPGTalk Sports parsed but its long programme blocks need quality review. Source counts include variants. They do not establish unique services, stream matches or redistribution rights.

Only the fixed external XMLTV marker is removed from the known prologues. Other DTDs and entity declarations are rejected. New sources default to disabled. This preserves the existing App slug, SQLite volume and saved provider settings. Retain a scoped backup for rollback. Home Assistant deployment and post-update verification are pending.

## EPG and fixture coverage follow-up — 13 November 2026

Baseline: 6471322, the checked v0.3.2 EPG repair branch.

Downloaded guides from [IPTV-EPG.org](https://iptv-epg.org/guides) and analysed them with the app parser on 13 November at 08:45 GMT. Counts include regional and quality variants.

| Market | Entries | Full 24h | Full 7 days |
| --- | ---: | ---: | ---: |
| Germany | 438 | 410 | 25 |
| Italy | 306 | 289 | 123 |
| Spain | 300 | 297 | 20 |
| Netherlands | 184 | 183 | 0 |
| Canada backup | 808 | 802 | 173 |

Each of these samples had specific programme titles for every entry that met the 24-hour threshold. The dashboard now exposes generic-title gaps separately. That measure detects known placeholder titles and does not establish schedule accuracy. The five new guides are optional and for private collection.

[OpenLigaDB](https://www.openligadb.de/) returned 56 DFB-Pokal, 182 Frauen-Bundesliga, 144 Champions League and 380 La Liga records for season 2026. For 13–20 November UTC the downloads contained 0, 8, 0 and 1 matches respectively. The Nations League endpoint returned an empty list and was left out. OpenLigaDB provides fixtures and results with ODbL attribution/share-alike. Existing selected leagues are retained.

[Tennis API](https://docs.tennis-api.com/live-event-and-odds) documents a live singles board and upcoming ATP and WTA pages. The optional RapidAPI adapter makes three calls per refresh and uses a local cap of 40 against the documented free allowance of 50 per day. Upcoming coverage is capped at the first 50 per tour. Live state expires after 45 minutes and clears when a successful live-board refresh omits the match. The adapter was tested against synthetic payloads derived from the documented schema. A saved key is needed for an authenticated smoke test. ESPN's terms restrict automated extraction, so its undocumented scoreboard is not integrated. No odds or broadcaster claims are derived from the tennis data.

HAOS deployment is pending. Roll back by restoring the prior app version and scoped backup. No SQLite schema changes.

## Additional sport coverage — 13 November 2026

TheSportsDB daily API samples returned athletics, esports, golf, darts and snooker records. The esports sample included an event with an inconsistent year in its title, so this source remains optional and its entries are provider reports. Bowling and Boxing returned no records in the 14 November sample. Cycling and horse racing were also empty that day. Several subsequent requests returned HTTP 429. Existing F1 sources are Jolpica and OpenF1. Motorcycle coverage uses the existing Motorsport filter, with additional Moto2, Moto3 and superbike classification when supplied.

Added optional Athletics, Bowling, eSports and Boxing filters. Boxing distinguishes explicit PPV and premium labels, and a mixed Fighting record with explicit boxing wording routes to Boxing. No broadcast or access entitlement is inferred. Independent boxing card, ring-walk, regional PPV and bowling sources remain open.

## Event-to-channel matcher benchmark — 13 November 2026

Work branch: `codex/event-channel-matcher-2026-11-13`, based on deployed main `c71b954`.

Implemented stricter event/team matching (distinctive team tokens and exact aliases; generic directional tokens do not identify a side), competition-age/gender variant checks, sport-appropriate channel filtering, radio/shopping rejection, and stable channel resolution through the broadcaster registry, optional public iptv-org dictionary and curated identity graph. No guide text or private channel inventory is stored in this repository.

Reproduced the requested inputs: `LiveSports-EPG` revision `1fe6052e6bcaa722b30d` (14 and 15 November event assets) and the three supplied public XMLTV guides. Parsing used `providers.decode_xmltv()` with a 160,000-programme cap; the largest guide parsed 101,618 rows. The event assets contain 2,521 records; the measured high-priority team-fixture cohort is 172 records (two or more participants, taxonomy priority ≤20). This cohort definition is explicit and is **not** the handover's 38-fixture denominator, whose selection rule was not supplied; therefore the earlier “1 of 38” baseline is not directly comparable and is not claimed as reproduced.

On this cohort, 6 fixtures had strict team-title guide hits and all 6 resolve to stable channel ids after the change (10 candidate channel links; 5 via registry and 5 via public dictionary). The prior run on the same downloaded inputs found the same 6 title hits but only 1 mapped fixture and 5 `matching_channel_unmapped`; the new mapping path recovers those five. No emitted candidate used a radio/shopping channel or a channel with an incompatible sport family. Synthetic tests cover these hard negatives, generic “North/West” names, age/gender variants, dictionary identity and curated identity mapping.

Measured proxy precision is 6/6 fixture-title hits meeting the strict team/title and channel-sport eligibility rules, and 10/10 emitted channel candidates have a stable registry/dictionary mapping. This is **not independently verified broadcaster/stream precision**: XMLTV proves only that a guide lists the event on a channel, not that the provider's stream carries it. The observed cohort hit rate is 6/172 (3.5%), but most cohort fixtures may not appear in these guides; it must not be described as guide-present recall. Of the six observed title hits, the matcher maps all six (6/6 guide-title-hit mapping recall). No false positive was observed in this sample; sample size is small.

Validation: `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -s tests -v` — 205 tests passed; `PYTHONPATH=sportsliveinfo/src python3 -m compileall -q sportsliveinfo/src tests` — passed. The raw feeds, guide names/programme text and benchmark script were kept outside the repository.

### Review fixes — 13 November 2026 (Claude, on the same branch)

The review found four defects on real guides, plus two recall gaps found while measuring. All are fixed, with synthetic regression tests (each new test was confirmed to fail on the original PR code):

| Defect | Effect before | Fix |
|---|---|---|
| Timeshift collapse | "ITV1 +1" etc. resolved through the dictionary to the base channel id, so a +1 channel could be offered as the live broadcast | `+1/+2` channels are never sport-eligible; a dictionary hit on a timeshift name or feed is discarded |
| Two ids for one service | The same ITV1 broadcast appeared as both `gb.itv.one` (registry) and `ITV1.uk` (dictionary) | When a guide channel has both a registry id and a unique dictionary id, every channel resolving to that dictionary id is reported under the registry id |
| Guide decorations | "Brighton & Hove Albion v Liverpool 14.11", "[NEW]" and "⚽ [EPL] Chelsea" never matched | Trailing dates, bracket tags and pictogram league badges are dropped before matching |
| Women-only competitions | "Live WSL: Tottenham Hotspur v Everton" was rejected for a women's fixture (no women marker in the title) | WSL, NWSL, SWPL, WBBL and AFLW imply the women's variant; the team key ignores the feed's "W" (checked separately) |
| Club suffix added by the guide | "Exeter City v Cheltenham **Town**" did not match the feed's "Cheltenham" | A guide side may add generic suffixes (Town, Rovers, Hove Albion) only when the feed's own suffix words are present, so "Manchester City" never matches "Manchester United" |

**Re-measured** on the same three public UK guides with `LiveSports-EPG` revision `1a30246` (14–15 November events), dictionary built from the public iptv-org CSVs:

- **Labelled real broadcasts:** 14 of 14 matched (before the fixes: 6). The set is 2 EFL League Two matches on Sky Sports, 4 WSL matches on Sky Sports and BBC One, 2 internationals on BBC Two, 4 rugby internationals on ITV1, EFL League One on Sky Sports+, and Scottish League One on BBC Alba.
- **Precision:** 19 events with 22 channel candidates. Every candidate was checked by hand against a live guide listing; all 22 are correct. The unlabelled finds are 3 A-League Women matches, a Women's FA Cup tie and an NWSL match on TNT Sports.
- **Hard negatives:** no radio, shopping or +1 candidates, and no event listed under two ids for one service.
- **Known remaining miss:** UFC 334. The feed gives a start time 8 h before the guide listing, and the time window was deliberately not loosened.
- **Reverse check:** most live fixtures listed on UK channels that remain unmatched have no feed event at all (WSL 15 Nov, Big Bash, Abu Dhabi T10, the ODIs, the Rugby League World Cup). Those are event-coverage gaps, not matcher gaps.

The same caveat applies: a guide listing is not stream verification.

Validation: `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -s tests` passed 210 tests; `compileall` passed. The benchmark inputs and script stay outside the repository.

### Regional channel allocation — 13 November 2026 (0.3.11)

An allocation audit on the same three public UK guides found that event-to-channel candidates could name the wrong channel for some viewers:

- Nations' versions of BBC One/Two (Scotland, Wales, NI) were unrecognised, so a fixture shown on one nation only could fall back to the dictionary and be allocated to national BBC One. Real case, 17 November: Wales v Portugal on BBC One Wales only (BBC One England had The One Show) was allocated to `gb.bbc.one` by 0.3.10.
- ITV1 regions were always collapsed to `gb.itv.one`, including ITV1 Wales and UTV, and several real guide spellings were unrecognised ("ITV1 Anglia (West)", "ITV HD Yorkshire west", "BBC One Scotlad").
- Sky Sports+ (its usual spelling), BBC Alba, STV and Irish channels in UK guides had no registry id.

0.3.11 models nations as separate services with a parent and allocates each event per region (network only when every observed nation carries it or simulcasts it; opted-out nations in `not_on`; nation-only events as `coverage: regional`). Results on the same inputs:

| Check | 0.3.10 | 0.3.11 |
|---|---|---|
| Labelled live broadcasts matched | 14/14 | 14/14 |
| Channel candidates, hand-checked correct | 22/22 | 24/24 (S4C added for two Wales matches) |
| Candidates with a non-registry id | 2 (Sky Sports+, BBC Alba) | 0 |
| Wales v Portugal, 17 Nov | `gb.bbc.one` (wrong in England) | `gb.bbc.one.wales` (regional), `gb.bbc.two` (network, not on BBC Two Wales/NI), `gb.s4c` |
| Hungary v Northern Ireland, 17 Nov | `gb.bbc.three` only | `gb.bbc.one.ni` (regional), `gb.bbc.three` |

The two 17 November fixtures are not yet in the feed's event data (an event-coverage gap), so they were checked with constructed events against the real guides. Synthetic regression tests cover each allocation path and fail on 0.3.10.

### Live-action allocation from the guides — 13 November 2026 (0.3.12)

The owner reported very few live events allocated to channels. A funnel over every live sports listing on UK channels in the three public UK guides for 14–20 November (251 listings) found only 25 allocated. The losses: no feed event for 200 (65 fixtures, 135 sessions such as tennis, golf, darts, snooker, NFL and racing), a feed event the strict matcher missed for 12, an unrecognised channel for 14. The published health asset shows why events were missing: every API-Sports product and TheSportsDB were "partial", and the feed held API-Sports events only for 13–14 November, consistent with the free plan's yesterday/today/tomorrow date window. Missing included Spain v England (ITV1), Switzerland v Scotland (BBC Two/BBC Scotland), Sunday's WSL matches and the cricket.

0.3.12 turns unmatched live listings on recognised channels into private guide-listed events (merged across guides and simulcast channels, regional allocation applied, attached to a feed event when the names differ only in form). Result on the same inputs: 234 of 244 live broadcasts allocated (96 %). The rest: three listings on channels without registry ids and four session slots the funnel counts separately from the event they belong to. Guide-listed events are never published (excluded in the feed and not approvable).

Not measured: the owner's 32 Home Assistant guides (only GitHub-hosted guides are reachable from the cloud session).

### France and Europe channel identification — 14 November 2026 (0.3.15)

Measured on the owner's private channel list (7,701 UK/European linear entries) with the production resolver, plus guide channel names from the published identity asset (clusters from the owner's 32 Home Assistant guides). French misses were dominated by spelling variants of names the guides already carry (Nickelodeon Junior, National Geographic, TF1 Séries Films for HD1, RMC Sport, Automoto la chaîne, LCI), UHD/4K markers, closed channels (C8, NRJ 12, J-One, Game One, MCM, OCS), numbered event slots (À La Carte, Canal Play) and Molotov virtual channels. Across Europe the largest miss class is international brands whose local version the public-domain database does not hold (Nat Geo Wild Portugal, Disney XD Sweden), which only guide-name matching in B1G can cover.

| Market | Linear | Resolved before | Resolved 0.3.15 | Guide name or dictionary |
|---|---|---|---|---|
| France | 777 | 60.2 % | 65.5 % | 68.9 % |
| Germany | 972 | 47.8 % | 49.7 % | 50.0 % |
| Poland | 619 | 66.2 % | 68.2 % | 73.8 % |
| Portugal | 598 | 49.3 % | 52.3 % | 52.3 % |
| Spain | 526 | 58.6 % | 60.1 % | 60.1 % |
| Netherlands | 108 | 73.1 % | 77.8 % | 77.8 % |
| UK + Europe | 7,701 | 53.4 % | 55.3 % | — |

French breakdown after 0.3.15: 509 resolved, 46 closed channels (now explained with closure date and replacement), 71 event slots or Molotov virtual channels, 151 unresolved. All new fallback matches were reviewed; a too-loose language-variant rule (stripping "TV" as a market code; guessing CNN → CNN Portugal) was tightened before release. French/German/Spanish/Italian sport vocabulary for guide-listed live sport is unit-tested but not yet measured on real French guide listings (not reachable from the cloud session); the owner should check French live events on Home Assistant.

**Pending owner decision D8:** whether the public feed may carry these guide-listed but unverified event→channel links as canonical ids plus confidence (never programme text), or whether they must remain private on Home Assistant. No links have been published. HA backup and deployment have not been performed.

## Mobile Overview

The Overview now puts refresh status and controls ahead of four linked metrics, separates provider-reported and estimated live counts, and uses readable source rows with the latest collection outcome and saved import time. The mobile navigation has three main tabs and a More menu. Desktop retains the full navigation. API usage remains in Diagnostics.

## Matt Huisman XMLTV source repair — 13 November 2026

Branch `fix/mjh-guide-source-urls` starts at main `c71b9549bb6eee2d1f1067bd6635c8aa7a94c1b7`.

**Diagnosis:** all three configured `https://i.mjh.nz/...` URLs return HTTP 302 to `raw.githubusercontent.com`; the collector correctly blocks cross-origin redirects. The configured UK path then returns 404 at its redirect target. The current publisher root listing has no `SkyUK/` folder. Its `SkyGo/` guide is explicitly the New Zealand Sky Go service, so it is not a UK replacement ([Matt Huisman Sky Go NZ description](https://www.matthuisman.nz/2021/05/sky-go-nz-kodi-add-on.html)). The UK-specific source is retired from the selectable EPG catalogue and size overrides; `COUNTRY_BY_SOURCE["mjh_sky_uk"]` and source identity rules remain for existing snapshots and historical mappings.

**Current source paths:**

| Source | Direct URL status | Current compressed size | Parsed channels | Parsed programmes | Furthest programme end from check time |
| --- | --- | ---: | ---: | ---: | ---: |
| NZ | 200 | 1,237,696 bytes | 44 | 9,756 | 691.2 h |
| AU Sydney | 200 | 729,267 bytes | 174 | 13,788 | 386.2 h |
| UK Sky | retired | former path's final target is 404 | — | — | — |

The New Zealand and Sydney raw GitHub files decompress to 12,434,405 and 7,221,703 bytes. Both fit the existing defaults (14,000,000 compressed bytes, 100,000 programme rows, 65,000,000 expanded bytes). The unrelated `SkyGo/` candidate is a NZ source; it is 6,857,631 compressed / 69,519,612 expanded bytes and exceeds the default expanded limit, so it is not added or used as UK coverage.

The collector now points NZ and Sydney directly at their final raw GitHub URLs. This avoids redirects without weakening `RedirectGuard`. Known cross-origin redirect and unapproved HTTPS source failures now have explicit messages. The per-source limits are now 5 MB compressed / 50,000 programmes / 25 MB expanded for NZ and 5 MB / 50,000 / 15 MB for Sydney. The golden `sli/1` fixtures were regenerated after removing the retired guide from the catalogue.

Validation commands/results:

```text
curl -sSIL --max-time 30 https://i.mjh.nz/SkyUK/epg.xml.gz
HTTP/2 302
location: https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/SkyUK/epg.xml.gz
HTTP/2 404

curl -sSIL --max-time 30 https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/nz/epg.xml.gz
HTTP/2 200
content-length: 1237696

curl -sSIL --max-time 30 https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/au/Sydney/epg.xml.gz
HTTP/2 200
content-length: 729267
```

App-parser checks used `providers.decode_xmltv(..., max_programmes=400000)` and confirmed the counts/horizons in the table. Three new synthetic tests cover direct source URLs, retirement/market retention, redirect rejection and diagnostic text. Golden fixtures were regenerated with `PYTHONPATH=sportsliveinfo/src python3 tools/generate_feed_fixtures.py` (14 assets). `PYTHONPATH=sportsliveinfo/src python3 -m compileall -q sportsliveinfo/src tests` and `git diff --check` passed. `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -s tests -v` completed with **202 tests, OK**.

**Home Assistant acceptance:** NOT RUN at this documentation point. Before merging, create the required Home Assistant backup. After merge, verify version 0.3.9 is offered/installed, run “Collect now,” then check the app Diagnostics/logs for nonzero NZ and Sydney imports and the retired UK source no longer being selected. Do not claim live HA verification until those steps complete.

## 20 Nov 2026: live-lane expiry, manifest live_lane, publish regression gate (branch fix/live-lane-expiry)

Diagnosed: the live asset kept rows after `live_until_utc`, and stored `live` observations were only downgraded when the event left a live-board response. Changes: expired rows dropped at build time; stale `live` (older than 45 min) downgraded to `unknown` without an API call and republished; manifest gains `refresh.live_stale_after_minutes` and `refresh.live_lane`; automatic publication refuses a more than 20% drop in events or guide-corroborated bindings (manual overrides).

Results: `python3 -m compileall -q sportsliveinfo/src tests` and `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests` pass (335 tests; 6 new in `tests/test_live_tiers_corroboration.py`). Golden manifest fixture regenerated. Version files not bumped (owner releases).

NOT RUN: Home Assistant deployment, a real GitHub commit, and any check against the live 20 Nov manifest. The cause of the 04:00 UK publication stall is not proven; see the hand-off report for the code paths that can skip publishing.
## Settle pass (branch `feat/settle-pass`, from `origin/main` 8da6e83)

Root cause: events never left `scheduled`/`unknown` after ending (collection `date>=today` at 12:00/17:00; live lane watches start..end+30 min only). Added `Engine.settle_pass` (engine.py, new functions and constants only; `live_lane` untouched) called after the live lane by its scheduler worker: one `date=` call per product per hour, `settle:<product>` counter capped at 4 a day, live reserve, back-off and plan-window checks, existing decoders, explicit final statuses only, stored as `live_observations`. Counters on the Live status lane card.

- `python3 -m compileall -q sportsliveinfo/src tests`: passed.
- `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests`: 340 tests pass (329 + 11 new; the MemoryError line is the expected mock output).
- Golden fixtures: not regenerated (wire output unchanged).
- NOT RUN: real API-Sports date calls for finished fixtures, a Home Assistant deploy, a publish to the feed repo, B1G acceptance of `finished` rows. Version not bumped.

## Team crest references (branch feat/crest-refs, off `main` 8da6e83)

Decision (advisor): model (i), SportsLiveInfo publishes references, TVs hotlink, monogram fallback, no image mirroring. Implemented: API-Sports decoders carry team ids (`providers.API_SPORTS_CREST_PRODUCT`); `linking.merge_events` aligns `participant_crests` to the merged participants with `same_team` (swap-aware, null on conflict or ambiguity); `feed.py` adds the `participant_crests` event field, the always-present `rights.crests` block and the `team_crests` capability, gated by config `publish_crest_refs` (default false) plus an API-Sports source in `publication_approvals`; schemas updated; golden manifest regenerated (events and revision unchanged while off). Tests: 15 new in `tests/test_crest_refs.py`. **Owner to verify:** API-Sports terms for crest/logo use (identification only, private household use is the working assumption, unverified) before setting `publish_crest_refs`. B1G reader change (hotlink, cache, monogram) NOT DONE. Home Assistant acceptance NOT RUN.
## Stall alerting and `/healthz` (branch `feat/health-sensors-and-stall-alert`, 20 Nov 2026)

Trigger: the manifest stayed at 03:42Z for 3.5+ hours on 20 Nov with no alert. Added `sportsliveinfo/src/sportsliveinfo/health.py` (report, hysteresis latch, de-duplicated Supervisor persistent notifications), hooks in `engine.py` (scheduler loop, GitHub token-expiry header) and `server.py` (`/healthz` 200/503, `?scope=liveness`, Diagnostics card, banner), and `config.yaml` (HTTP watchdog on `/healthz?scope=liveness`, `homeassistant_api: true`, option `stall_threshold_hours`). Sensors via the REST states API deliberately skipped (lost on HA restart, no unique id).

Gate: `python3 -m compileall -q sportsliveinfo/src tests` and `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests` passed, 354 tests (25 new in `tests/test_health_alerts.py`: thresholds including the 20 Nov timeline, hysteresis, dedupe, recovery dismiss, notify failure swallowed without secrets, healthz codes).

**Home Assistant verification: NOT RUN.** After the owner merges and updates: confirm the watchdog request from the Supervisor is accepted by the Ingress address check (`/healthz?scope=liveness` returns 200, no restart loop); approve the new Home Assistant API permission; check that `persistent_notification.create` through `http://supervisor/core/api` works (for example stop publishing by revoking the token, or set a tiny `stall_threshold_hours` and wait past a slot) and that the notification dismisses on recovery; confirm the token-expiry header appears for the fine-grained token.


## Yesterday history and display state (branch `s2-history`, feature `feat/history-display-state`, 20 Nov 2026)

Design (advisor-approved, owner: rights permitted, nothing may break B1G): additive only, readers ignore unknown fields, `min_reader_minor` unchanged, `format` stays `sli/1.6`. Implemented: `engine.py` (`HISTORY_DAYS`, `SNAPSHOT_RETENTION_DAYS` 3, yesterday in the first full API-Sports discovery of each London day, football-data `dateFrom=yesterday`, window yesterday..today+7, past-day scopes cached like future ones); `feed.py` (`window.history_from`, optional `events:<yesterday>` asset, `display_state` / `state_until_utc` / `finished_at_utc` on events and live rows, `competition_id` catch-all, `expected_end_utc` for every event, London-midnight start for date-only and time-tbc, manifest `display_state_rule`, `history_rule`, `time_precision_rule`, `starting_soon_minutes`, capabilities `event_history` and `display_state`); contract 4.5; schemas; golden fixtures regenerated; `tests/test_history_display_state.py` (22 tests) and five existing tests updated for the extra request and the new fields.

Quota impact: +1 request per enabled API-Sports product at the first full discovery each London day (up to 10 products, each with its own 80-call daily budget); football-data and the live and settle lanes unchanged. Not run: a real provider call for yesterday (free plans should allow yesterday, today and tomorrow; the learned plan window handles a refusal), and B1G reader acceptance of the extra `events:<date>` asset.

## 20 Nov 2026 — League standings asset (branch `s2-standings`, push `feat/standings-asset`)

Owner statement: rights permitted for this app's use; B1G must be able to drop its Highlightly, ESPN and Pulselive standings clients. Implemented the optional asset kind `standings:<competition_id>` (`sli.standings/1`, capability `standings`, contract §4.6) in the new module `sportsliveinfo/src/sportsliveinfo/standings.py`, with small hooks in `engine.py` (`_collect_standings`, after the sports lanes of a `both` or `sports` collection), `feed.py` (assets, capability, `compatibility.standings`, `rights.standings`), `storage.py` (config `publish_standings` default true, `standings_api_sports` default false), `server.py` (Scheduler card with the kill switch) and `health.py` (job `standings` is not a source). Competitions: the six B1G leagues (from `SportsLeagueTable.kt`, with its `expectedTeams` 36/20/20/20/18/18) plus Championship, Eredivisie and Primeira Liga, mapped to the taxonomy ids. Budgets: football-data.org 12 calls a day in own counter `standings:football_data` (nine used) and never the last 10 of its 45; optional API-Sports 4 a day in `standings:api_sports`, never the live-lane reserve of 20, only for competitions football-data.org could not complete. Estimated cost: about 9 football-data.org calls a day for standings plus about 3 for the fixture lane (3 scheduled refreshes), roughly 12 of 45; 0 API-Sports calls by default.

Gate: `python3 -m compileall -q sportsliveinfo/src tests` and `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests` passed, 469 tests (27 new in `tests/test_standings.py`: decoders for both sources with stub payloads, completeness, cup groups, rejection of other competitions, own budget, reserve, 429 backoff, plan refusal skip, last-good retention, once a day, kill switch, age limit, revision stability, Ingress switch). Fixtures regenerated.

**NOT VERIFIED:** the football-data.org `standings` and API-Sports `standings` payload shapes were written from the public documentation, not checked against a live response (the cloud session has no key). **NOT RUN:** Home Assistant, the B1G reader change and copying the regenerated golden feed to B1's `sli-v1-6` test resources. Owner to read and record the football-data.org terms (RIGHTS_RECORD checklist item 3) and the attribution wording.

## Narrow binds, channel hints, link coverage (branch `feat/channel-hints-and-binds`, from integration/all 13a8994, 20 Nov 2026)

Root cause (binds): the 0.3.24 rule bound any link whose identity confidence was "high", but "high" only says the guide channel was identified well, so a single foreign guide listing (NBCUniverso.us, hk.bein.*, nz.sky.sport.*) could name the channel for a German or European fixture. Root cause (coverage): the per-event gap reasons existed only in the Home Assistant snapshot, and guide-title matching required every distinctive feed token, so "1. FC Koeln" vs "Köln", "Bayer 04 Leverkusen" vs "Leverkusen" or "Borussia Dortmund" vs "Dortmund" never linked.

Changes: `linking.py` (`link_binds`, `event_home_markets`, `corroboration_rule`/own-EPG, name aliases and `_CLUB_NUMBER`), `feed.py` (`LinkPolicy`, `home_market`, `slot_hint`, `channel_hints` asset, health additions, `compatibility.binds_rule`), `storage.py` (`binds_rule`, `own_epg_corroboration`, `rights_holder_prior`), new `hints.py`, `link_report.py`, `tools/link_report.py`, schemas, contract §4.3.

Measured (labelled fixtures, `tests/test_binds_hints_coverage.py`):
- Dry run on a stored synthetic snapshot of the report's cases: 8 links, binds legacy 8 -> narrow 3, demoted 5 (hk 2, ie 1, nz 1, us 1; 4 foreign_market, 1 not_curated_channel), false->true 0. Golden feed fixture: 1 link, 0 demoted, corroborated count unchanged (1).
- Guide-title name cases: 10/23 correct before, 23/23 after (13 gaps closed, 9 must-not-match cases still unlinked).
- Gate: `python3 -m compileall -q sportsliveinfo/src tests` and `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests`: 472 tests pass (442 + 30 new). Golden fixtures regenerated.

NOT RUN: the dry run and gap histogram on the real Home Assistant snapshot (run `tools/link_report.py --db <App sqlite>` there; the real 11/121 reasons are unknown until then), copying the regenerated `schemas/fixtures/sli-v1` into B1's `sli-v1-6` test resources, any B1G reader change (it ignores `home_market`, `slot_hint`, `channel_hints`; it already uses `binds` as published), a deploy or publish. Version not bumped. `rights_holder_prior` ships OFF.

## Operations hardening (branch `fix/ops-hardening`, from `integration/all` 13a8994, 20 Nov 2026)

Audit O1, O3, C4, C10 plus CI and release mechanics; owner steps in [OPERATIONS_HARDENING.md](OPERATIONS_HARDENING.md). Done: request/source/collection wall-clock deadlines and a `stuck` collector state in health; a global XMLTV parse gate and one-guide-at-a-time slim linking; dictionary and guide map published as regional parts under 8 MiB with an 80% alert; a feed-growth ledger, budget and health alert with the squash procedure; CI (pyflakes, schemas parse, version agreement, fixture drift); `tools/bump_version.py`; the LiveSports-EPG dead-man workflow as an uninstalled example.

Gate: `python3 -m compileall -q sportsliveinfo/src tests` and `PYTHONPATH=sportsliveinfo/src python3 -m unittest discover -q -s tests` pass, 481 tests (442 baseline plus 39 new; the MemoryError line is mock output). `tools/generate_feed_fixtures.py` leaves the committed fixtures unchanged. pyflakes clean.

NOT RUN: Home Assistant deployment, a real GitHub commit or squash, the dead-man workflow on GitHub, any run against real 11 to 33 MB dictionaries, a live slow upstream. The header phase of a request is not bound by the wall-clock deadline (documented). B1G reading `dictionary:*`/`guide_map:*` parts is NOT DONE: it needs the separate B1G change; until then TVs that read only `dictionary` receive the UK/Europe part when it fits alone, and nothing for a dictionary over the cap (as before, but now announced in `notices`).

## 20 Nov 2026 audit follow-ups (branch s4-auditfix, from origin/main ee2752d, 0.3.26; no version bump)

CA-08 F1 session merge, CA-06 `collected_at`, CA-07 rollback runbook and `tools/republish_revision.py`, CA-03 size budget test, CA-12 crest preview on the Publishing page, CA-24 docs. Details in the CHANGELOG "Audit 20 Nov follow-ups". Gate: compileall clean; `unittest discover` passes (611 before, 633 after). NOT RUN: Home Assistant, B1G, a real rollback against LiveSports-EPG.

## SportsLiveInfo — 20 Nov 2026 handover (release/20nov, merged to main)

Written so Claude or ChatGPT can resume. Nothing was deployed and no version file was bumped; the owner updates Home Assistant.

**Branch map (all merged into `release/20nov`, in this order):** `integration/all` (live-lane expiry and publish regression gate, cross-source dedupe, settle pass, F1 and cricket fixes, crest refs, scores, health alerts, rights docs) → `feat/history-display-state` (yesterday asset `events:<history_from>`, `display_state`, `state_until_utc`, `finished_at_utc`, guaranteed `competition_id`; contract 4.5) → `feat/event-metadata-ranking` (icons, short names, participant ids, competition logos, `feature_rank`, PPV, F1 weekends; contract 4.3) → `feat/standings-asset` (optional `standings:<competition_id>` assets; contract 4.6, kill switch `publish_standings`) → `chore/defaults-owner-assertion` (fresh-install defaults: scores for `api_sports` and `football_data`, crest refs on) → `docs/runbook-and-consolidation` (`docs/RUNBOOK.md`) → `feat/channel-hints-and-binds` (`channel_hints` asset, narrow `binds` rule with `binds_rule: legacy` kill switch, link coverage and binds dry run in health) → `fix/ops-hardening` (collection deadline, asset size budget with 80% alert, dictionary and guide-map parts above the 8 MiB reader cap).

**Open items (owner or next agent):**
- Defaults: crest refs, scores, standings and the narrow binds rule are on for fresh installs; existing installs keep their saved values. `publication_approvals` is still empty, so nothing is public until the owner ticks a source and attests. Rights rest on the owner's statement only (`docs/RIGHTS_RECORD.md`); supplier terms were not read.
- Standings (football-data.org, API-Sports) and several score payload shapes follow public documentation and are NOT verified against a live response.
- Home Assistant verification NOT RUN: the Supervisor watchdog request may be refused by the Ingress address check (403 risk, restart loop); check `/healthz?scope=liveness`.
- Rollback is unsupported by the App (manual git procedure in the runbook).
- A regression-gate refusal is recorded as publisher state `blocked` and is silent: no notification, no stall count.
- Dictionary and guide-map parts (`dictionary:*`, `guide_map:<n>`, capabilities `channel_dictionary_parts`, `guide_map_parts`) are not read by B1G yet; the plain `dictionary` kind is kept as an alias of the UK/Europe part.
- B1G reader changes for history, display state, metadata, standings, hints and binds are not done; B1G device acceptance not run.
- Release gate result: compileall clean; `unittest discover` 597 tests pass at the final merge (MemoryError line from a mock is expected).

## 20 Nov 2026 — owner decisions on CA-09, CA-16, CA-17, CA-18 (branch `s5-owner-calls`, no version bump)

Decisions: CA-09 no change; CA-18 live refresh 15 minutes; CA-16 wrestling and sumo removed (not moved to extra); CA-17 tennis rows without a final status dropped after expected end + 30 minutes and minor tours moved to the extra tier. Implementation and rationale are in the CHANGELOG "Unreleased" entry. Live-commit budget decision: live-lane commits are marked in the growth ledger and counted against their own 60-a-day budget, exempt from the 8-a-day budget (OPERATIONS_HARDENING section 4). Results: compileall clean; `unittest discover` passes (646 tests: 633 plus 13 in `tests/test_owner_calls_20nov.py`; MemoryError line from a mock is expected). Not verified in production: live commit volume on a Saturday, and the regression gate on the first publish after the upgrade.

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

## 2 December 2026 — 0.3.38 release candidate: local baseball match detail

- PR #68 merged as `4f9de67c69da3468ed448c703d1465aa7de06d8c`. API-Sports Baseball games responses already contain inning runs and team hits/errors; SLI previously kept only aggregate scores.
- The parser now bounds and preserves innings/stats, event fusion retains the exact source detail, and the private Sports events page renders it and counts coverage by sport/source. Null/unknown values remain unknown. The detail is excluded from both feed variants. No new provider calls or quota use.
- Version 0.3.38 candidate is prepared. Validation: 700 offline tests, `compileall`, version consistency, all 21 fixtures, local `git diff --check`, and PR CI passed; local `pyflakes` unavailable (CI lint passed).
- Home Assistant still runs 0.3.37. Baseball provider coverage and Home Assistant UI verification: NOT RUN; wait for the versioned update and next collection before claiming live availability.
- Source: [API-Sports Baseball games documentation](https://api-sports.io/documentation/baseball/v1).

## 2 December 2026 — KIPTV sports reader foundation and browse parity (offline)

- **Baseline:** `origin/main` `6cff8bccd8739ec6701d10aa9d79469be02df7a8` (0.3.38); merged into this branch before implementation. The release's baseball inning detail did not alter the readiness audit's Stage 1–2 findings.
- **Changes:** added fixture-backed Stage 1–2 producer mapping for browse identities/catalogue, all-candidate selected-day grouping and deterministic ordering, and conservative coverage states. Existing time/status/live, scores, broadcast and standings semantics remain represented by fixture assertions. Candidate identity stays exact-label/feed-local; aliases, team type and country are not inferred.
- **Compatibility gate:** `publish_sports_browse` defaults false. Only synthetic fixtures enable the optional `sli/1.8` catalogue/day-index assets and event IDs. Normal output remains on the established `sli/1.6`/`sli/1.7` contract. No live provider calls, external feed writes, publishing, or receiver changes.
- **Validation:** full offline suite passed **704/704** (`PYTHONPATH=.:sportsliveinfo/src python3 -m unittest discover -q -s tests`); focused feed/score/history suites passed **72/72**; `python3 -m compileall -q sportsliveinfo/src tools tests`, fixture regeneration (`tools/generate_feed_fixtures.py`) and `git diff --check` passed. Tests ran with Python 3.15.2. The suite emits expected mocked failure-path logs; `pyflakes` was unavailable (`No module named pyflakes`).
- **NOT RUN:** current KIPTV reader compatibility or device tests, live provider calls/completeness, Home Assistant UI/runtime verification, public feed publication/deployment. Thus Stage 1–2 producer fixtures exist, but the readiness plan's receiving-reader acceptance and public release gates remain open.
- **Status:** implementation on `codex/kiptv-reader-foundation-stage1-2`; not committed, pushed or merged at the time of this entry.

## 3 December 2026 — Stage 1–2 browse foundation refreshed against 0.3.39

- **Baseline:** latest locally available `origin/main` `79c686572a28f0f323cad21bab4ab7ae3a46e56` (0.3.39). `git fetch origin` failed because DNS could not resolve `github.com`; PR status was checked through the GitHub connector. PR #71 remains open at head `6991c18` and was reported non-mergeable; this refresh is a separate local branch, not a pushed PR update.
- **Rebase:** replayed the Stage 1–2 browse change on the 0.3.39 baseline. Dropped its 0.3.38 release-mirror commit because current main already contains later release metadata. Preserved both the 0.3.39 changelog and the browse entry; placed the unreleased browse heading before the latest release so the repository version-bump tool handles it.
- **Fixture refresh:** regenerated the synthetic browse manifest to carry the current 0.3.39 app version. `publish_sports_browse` remains false by default; no provider calls, live feed writes or public publication occurred.
- **Validation:** `python3.12 -m compileall -q sportsliveinfo/src tools tests`, `PYTHONPATH=sportsliveinfo/src python3.12 -m unittest discover -q -s tests` (**708 passed**), `PYTHONPATH=sportsliveinfo/src python3.12 tools/generate_feed_fixtures.py`, `python3.12 tools/bump_version.py --check`, and `git diff --check` passed. The first test run exposed a stale 0.3.38 browse fixture and misplaced unreleased heading; both were corrected before the passing rerun. `pyflakes` was NOT RUN because the module is unavailable.
- **Receiver evidence:** the KIPTV rebuild's separate local reader suite previously passed 16/16 SLI reader tests within its 158-test run against its copied browse fixture subset. The producer and KIPTV fixture trees differ, so direct interop against this refreshed full producer fixture, live-feed and on-device receiver acceptance remain NOT RUN. The KIPTV recovery project was not modified.
- **Status:** local branch `codex/kiptv-reader-foundation-refresh`, based on `79c6865`; refresh validated locally, not pushed or merged. Public `sli/1.8` browse assets remain opt-in/off pending receiver and owner acceptance.

## 4 December 2026 — combined browse and WWE fixture integration

- **Baseline:** disposable local integration worktree combines refreshed browse candidate `1262839` and WWE PR head `3ec5a0d` on `origin/main` `79c6865`. At validation time PR #71 remained at remote head `6991c18`; PR #74 was subsequently squash-merged as `4f73fa5`. `git fetch origin` was unavailable due host DNS, so the merged main tip was verified through GitHub's PR/commit connector.
- **Change:** regenerated the synthetic browse taxonomy/manifest against App 0.3.40 and WWE's explicit `wrestling` category; no provider data, source calls, live public feed, or publishing configuration changed. `publish_sports_browse` remains false.
- **Validation:** `PYTHONPATH=sportsliveinfo/src python3.12 tools/generate_feed_fixtures.py`, `python3.12 -m compileall -q sportsliveinfo/src tools tests`, `python3.12 tools/bump_version.py --check`, `git diff --check`, and `PYTHONPATH=sportsliveinfo/src python3.12 -m unittest discover -q -s tests` (**709 passed**). `pyflakes` remains NOT RUN because the module is unavailable.
- **Limits:** no direct KIPTV reader test against the regenerated full producer fixture, no live provider calls/feed publication, no HA/device check. Existing KIPTV recovery sources were read-only and untouched.
- **Status:** local integration merge commit `17a1cb1` plus the generated fixture/doc refresh documents the cross-PR validation. It is not a separate release candidate; the browse feature remains opt-in/off until reader acceptance and owner publication approval.
