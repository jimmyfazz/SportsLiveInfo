# KIPTV rebuild — parity gaps & improvement opportunities (register)

**Date:** 2026-12-21 · **Status:** read-only findings, mined from the rebuild's own audit/roadmap docs (`B1-KIPTV/source-rebuild/docs/`). Nothing here is built or verified by this pass. · **Companion:** feed-side work is in `KIPTV_REBUILD_EPG_AND_SPORTS_SLI_ENHANCEMENTS.md` (the `S#` ids referenced below).

This register is kept in the SLI repo at the owner's request so the feed and app roadmaps sit together. **Most items are TV-side (rebuild app) work, not SLI feed changes** — they are recorded here for the owner's single view. Items the SLI feed can unblock or improve are tagged **[SLI → S#]**.

**Currency caveat (important):** findings come from audits dated 2026-12-06 → 2026-12-21. The rebuild's own rule is "the MASTER OUTSTANDING REGISTER wins" where an older audit disagrees. Several 2026-12-06/-10 gaps are since fixed. Verify each against `OUTSTANDING_IMPROVEMENTS_AND_ROADMAP.md` + `CURRENT_STATE` before acting. All underlying detail is unverified model output until a person reads the cited code.

---

## List 1 — Parity gaps (present in original KIPTV / real B1G; missing or partial in the rebuild)

### Sports
1. **Match events / stats / highlights in match detail** — renderer built (`HighlightlyDetail.kt`, `SportsMatchDetail.kt`) but the **public feed supplies no such fields**, so it always falls back to honest "not published". **[SLI → S7 private `detail_ref`; S11 highlight destinations]**
2. **Full/context standings + "Full table ›" expand** — context-window table rebuilt; the expand to a team-hub page is **not built**; only rights-enabled competitions populate. **[SLI → S10 standings breadth]**
3. **Team-hub / league profile pages** — missing (large): crest, Follow, per-team No-spoilers, Matches/Table/Squad/About tabs, form strip, club bio.
4. **`No spoilers` / results-delay setting unwired** — prefs exist (`SportsSettingsPreferences`) but are never read where scores render.
5. **Sports catch-up / replay** — `CatchupPolicy`/`ReplayPanelState` exist but unused by Sports.
6. **Feed venue-art on match-detail backdrop** — detail uses bundled CGI only; feed page already prefers a feed photo → they can disagree; public feed omits venue art. **[SLI → S8 venue-art refs (private)]**
7. **Richer sports entities** — bracket/knockout tree, H2H, past winners, milestones (MOTM/hat-trick/fastest lap), motorsport constructor/driver standings + GP weekend hub, Sports in Search, Sports onboarding. **[SLI → S7/S16 partly]**
8. **Venue maps narrow** — 136 CGI venue renders but only 3 schematic maps.
9. *(resolved)* Sports failed to load end-to-end (SP-1/2) — fixed K82 (missing `sli.feed.baseUrl` + focus/log bugs).

### EPG / Guide / Live
10. **Guide grid blank / wrong time origin** — logic bugs fixed (#83, G-04/05 device-verified); tiling/empty-lane work remains (M-L05).
11. **EPG programme model is wall-clock, not epoch-ms** — prerequisite (M-C01/M-L09); tomorrow-side taps no-op, wrong date labels. *(programme listings come from the provider Guide, not SLI)*
12. **Guide channel-logo column / info header / now-line / quality chips** — rebuild shows channel names only.
13. **EPG limited to a rotating ~20-channel sample** — no on-demand short-EPG for visible channels (M-L11, M-C04).
14. **Live pause / rewind / client-side DVR buffer** (distinct from provider catch-up) — missing.
15. **In-player live zapping / channel carousel / number entry / zap banner / quick menu / favourites / sleep timer / PiP** — missing (M-L01–L04).
16. **Guide tab not independently hideable** — "Manage tabs" covers Movies/Series/Live only.
17. **Catch-up full-archive browsing in 4-hour timezone blocks** — likely narrower than original.
18. **Reminder missed while box off is silently dropped** — `pruneExpired` timing + dialog ignores passed return (M-C11).
19. **Live category-rail search field** — missing (`liveCategorySearch`).

### Home
20. **Movies/Series hero backdrop photo not rendering** (M-1/S-1) — metadata renders, the panoramic image is black (shared hero composable not passed the backdrop URL).
21. **Continue-Watching landscape cards: remaining-time label** — UIR-01 open (M-U01).
22. *(largely fixed)* Trending top-20 + rank numerals — now reaches rank 20; residual owner decision on placement (H-2).
23. **Live-channel hero shows only logo + category** (H-3) — no now/next programme text.

### Player
24. **Nav bar overlaps the video** — `"player"` missing from `showTopNavigation` exclusion (was top-priority; confirm fixed in CURRENT_STATE).
25. **Display refresh-rate / frame-rate matching** — missing (M-B05).
26. **Alternate playback engines (MPV/VLC)** — only the decision tree exists (`PlayerEngineSelector`); no engine instantiated (M-B02).
27. **In-player companion tabs, scrub-preview thumbnails, sleep timer, aspect-ratio control, in-app trailer playback** — missing (trailers open YouTube externally).
28. **FFmpeg / extra audio decoders (MP2/AC-3/DTS), decoder fallback, external subtitle files, subtitle delay** — missing (M-B04/B09/B12).

### Search
29. **No initial D-pad focus on Search entry** (SE-1) — `FocusRequester` never `.requestFocus()`.
30. **Search visual/behaviour parity** — rectangular field, auto-opens keyboard, text-only genre tiles vs original's rounded field / no-keyboard-on-blank / 16:9 image tiles.
31. **Cross-language / same-saga result dedup** — missing (`searchSagaFolders`).

### Settings / content management / platform
32. **"Hidden & locked content" review-and-restore screen** — recovery screen later built; verify scope (L1738).
33. **Keyword auto-hide; per-category/item PIN Lock distinct from Hide** — only a single global device PIN today.
34. **Repeatable guided-setup wizard** (prefs, distinct from first-run credentials) — missing.
35. **"Copy settings from another playlist"** — inert placeholder vs real diff/merge screen.
36. **Kids playlist (age-filtered, PIN-gated)** — missing (new feature).
37. **Your stats / Showreel / Pick-for-me** — partial/missing (needs session tracking).
38. **Movie-collection "Create 24/7 channel"** — missing (series version exists).
39. **Series detail D-pad/layout roughness** (SD-1) — nav-bar Up unwired; Cast→Episodes dead zone.
40. **Android-TV native integration** — Home-Screen Channels/Leanback rows, auto-start on power-on, sideload self-update, low-storage warning (M-G03/G04/G08).
41. **Trivia during slow loads** — ~1,700-entry set in original; none in rebuild.
42. **First-party "Send feedback" form** — missing (buildable via share-sheet/mailto).
43. **Emby/Jellyfin/Plex playback** — modelled (`PlaylistKind`) but not implemented (M-F04).
44. **Self-correcting Xtream address; paste-URL auto-fill user/pass; quick playlist switch from avatar menu** — missing.

---

## List 2 — Improvement opportunities (rebuild could exceed original, or an original weakness not worth replicating)

A. **Per-variant live stream health-probing** (original `liveTrueQuality`) — original shows *measured* quality per variant and flags off-air variants; rebuild only checks reachability. *(This is exactly the `b1g-core::probe` work already started.)* **[SLI-adjacent for sports channel matching]**
B. **Hero decoupled from the "Other leagues" selector** — rebuild bug (now fixed, `openLeagueId=null`); keep the independent hero priority as a standard.
C. **Boxing priority too broad** — any non-cancelled boxing event outranks `feature_rank`; should be verified active heavyweight PPV → focus/live/follow → then rank all by `feature_rank`; never infer PPV from a title. **[SLI → explicit `ppv`/title-bout fields; private boxing detail (S7)]**
D. **Live sports data stale for whole route session** — `loadDay()` serves cache; 5-min refresh (PR #20) not soak-tested + benign write race; cadence should derive from feed `refresh.reader_poll_minutes`, keep last-good. **[SLI → S13/contract cadence]**
E. **Derived "Momentum" graph, disclosed as an estimate** — good honest-enrichment model; needs private detail input. **[SLI → S7 input]**
F. **Event-time (not just "on now") playlist channel matching** — `SportsEpgMatcher` matches only the current minute and requires all tokens; add a kickoff-window search over the user's own loaded EPG, show the user's real channel name, label canonical SLI id as a candidate only. **[SLI → S2 `slot_hint.channel_scope`, S3 identity]**
G. **"All the games on one channel" multi-match switcher** — when ≥2 followed matches overlap and one of the user's channels carries both, surface that tune target (honest "if you have it"). **[SLI → S2/S3 + local EPG]**
H. **"One big tile + thumbnail strip" multiview** — smaller scope than N-way grid; may fit the single-persistent-player architecture; re-scope from "out of reach".
I. **Cheap sports wins reusing existing infra** — kickoff countdown, hero Remind/Preview actions, aggregate "N Live · N Ch" Home tile, confirmed-channel iconography (`startUtc`, EPG reminders, `SportsDayResult`, `localGuideMatch` already exist).
J. **Bitmap downscale cap on feed venue art** — `VenueArtIndex.load()` has no cap (OOM risk) unlike the 2048px bundled loader. **[SLI → S8 path]**
K. **`FocusableRow` index bug** — `items.indexOf(item)` is O(n) (caused 37,914 ms frames) and `-1` corrupts Trending rank numeral + edge-cancel; pass the index Compose already computes (M-I04).
L. **Security hardening** — (1) Xtream `username`/`password` in plain `SharedPreferences` while `SliAccessTokenStore` correctly uses Keystore AES/GCM; (2) parental PIN uses a **fixed hardcoded salt shared across installs** — precomputable for a 4-digit space; needs per-install `SecureRandom` salt (M-C09).
M. **SLI "Test connection" / diagnostics** — add an explicit user-triggered token/config validation state without opening a stream; don't call while SLI is disabled (Task #95). **[SLI → health signals]**
N. **Honest-absence over fabrication; EPG fanart fallback** — distinguish genuinely-absent provider metadata from UI omissions; consider provider EPG programme images as a hero fallback before TMDB (`epgShowEpgFanartOn`). **[SLI-adjacent / provider EPG]**
O. **Keep the rebuild's no-fabrication discipline** — honest empty states ("Couldn't load extra details" + Retry, "No episodes listed") are *better* than replicating original B1G's placeholder-cover ("K logo") / alt-title weakness. Do not replicate the original's weaker behaviour.
P. **Replace/gate simulated Settings actions** — several rows show success-looking simulation for external operations (billing/social links, tracking linking, category management, copy settings); keep honest, implement only where a real local capability exists.
Q. **Shared `PosterCard` enrichments** — poster progress bars + "in My List" badges on all grids, Recently-Added dedup with count badge, age-rating pictograms + advisory descriptors (richer than one generic age number).
R. **Screensaver** — confirmed a polished, honest baseline (Ken Burns, real titles only); minor SCR-2 (touch tap doesn't dismiss) low severity on remote-only boxes.

---

## SLI-feed-dependent summary (links to the enhancements doc)
Items the **SLI feed** gates or can improve (everything else is TV-side):
- Match events / stats / highlights, momentum input → **S7** (private `detail_ref`), **S11** (public highlight destinations, owner-gated).
- Which competitions get populated standings → **S10**.
- Venue-art on detail → **S8** (+ app bitmap cap, J).
- Boxing/PPV priority needs explicit `ppv`/title-bout fields → **S7** + existing `ppv`/`ppv_label`.
- Live refresh cadence from `refresh.reader_poll_minutes` → **S13**/reader contract.
- Event-time channel matching & "all games on one channel" → **S2** (`slot_hint.channel_scope`), **S3** (identity_index).
- Connection diagnostics → SLI `health` signals (**S5**).
- Standing fact: the public feed carries **no EPG programme listings** (rights) → the provider Guide stays primary (gaps 11–13, N are provider-EPG, not SLI).

## Caveats
Audit dates span 2026-12-06 → 12-21; the OUTSTANDING register is authoritative where they disagree, and several older gaps are fixed. The private-detail path is **NOT RUN** end-to-end. Treat every item as a pointer to code a person should read, not a verified defect.
