# SLI enhancements for the KIPTV rebuild — EPG & Sports page

**Date:** 2026-12-21 · **Status:** proposal / design only. Nothing here is a licence, an approval, or built. · **Scope:** improvements to the **SLI feed** that make the KIPTV-rebuild Android app's **Sports page** and **EPG/Guide** more complete and honest.

This document lives in the SLI repo as its own actionable record. It synthesises the rebuild's own design work (`B1-KIPTV/source-rebuild/docs/`: `SPORTS_PAGE_REDESIGN_SPEC.md`, `EPG_AND_SLI_IMPROVEMENT_PLAN.md`, and `audit-2026-12-20/round10/R10A/R10B/R10D`) against the **current live feed** (`sli/1.7`, publisher baseline 0.3.38, `FORMAT_MINOR=6`, scores at 7, browse at 8). It complements, and does not replace, the existing SLI records: `KIPTV_SPORTS_FEED_READINESS.md`, `KIPTV_SPORTS_FEED_AUDIT_2026-11-30.md`, `SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`, `SPORTS_HIGHLIGHT_SOURCE_RESEARCH.md`.

## Correction & re-scope (2026-12-21, after a feed-code feasibility review against `main` @ 0.3.43)
This doc's first draft was written against the **stale dev branch (0.3.34)**; SLI `main` is **0.3.43** (PR #79) and already contains work I had framed as new. Corrections, authoritative over the tables below:
- **`broadcast_candidates` is published**, not withheld: under owner decision **D8** the feed emits `channel_links_published_unverified` (canonical ids + confidence only, no programme text). The §Rights-boundary line is corrected accordingly.
- **Already built on `main` — re-scope, don't propose as new:** **S7** (private `highlightly_detail`/`boxing_detail`, inline), **S8** (venue art: `venue_art.py`, `venue_art_catalog`, `venue_details`), **S16** (window is already 8 days; *measure per-day coverage first*), **S10** (Bundesliga already via football-data/API-Sports), **S9** (base→+1 timeshifts already published). The remaining work on S7 is *exposing/splitting to on-demand assets* + reader consumption, not new collection.
- **Effort corrections:** **S1** live-minute is **M not S** and risks a stale minute (`LIVE_INTERVAL`=30 min) — label "as of" or drop; **S2** `slot_hint` ungating is genuinely **S**, but **`channel_scope` is M** and behaves like a rights-prior (no broadcaster→ordered-channel table exists, GB-only); **S3** identity_index is **L not M** (no curated↔iptv-org crosswalk yet; dictionary off by default; 1 MiB GB cap unproven); **S6** is **M** and can duplicate/break readers — **fold into S3**.
- **Consumer gate (decisive):** the rebuild's `SliFeedReader` **parses `slot_hint` but never shows it** and reads **none** of `channels`/`identity`/`dictionary`/`channel_hints`/`health`/`today`. So **S1/S2/S3 have no visible effect until reader/UI work ships** — sequence reader work *with or before* these feed changes.
- **Genuine phase-1 ship list (small, additive, verified feasible):** **S5** (event-half `broadcast_gap`, add a loose-match code), **S2** (`slot_hint` only), **S14** (evidence codes), **S13** (`head.json` only — do *not* move `coverage`, the publish gate reads it).
- Anyone implementing should re-read S7/S8/S16 against `main`, not this branch.

## Rights boundary (unchanged, governs everything below)
- `rights.epg_programmes: not_published` stands — SLI never publishes third-party programme text; the playlist's own EPG stays the primary Guide. **`broadcast_candidates`/channel links ARE published** as ids+confidence only under D8 (see Correction above). SLI's job is **identification + sport enrichment**, not a schedule source.
- Match **detail** (timeline, scorers, stats, line-ups, H2H, officials, highlights clips) is **private same-app feed only**, and only for the sources whose terms allow display in the owner's own product (Highlightly, Open Boxing). Everything else stays local-HA-only pending written redistribution rights.
- Each proposal names its rights gate. Where a right is "NOT RECORDED", treat it as **not granted**.

---

## 1. Where the two pages stand against the live feed

Measured on the 2026-12-20 snapshot (single fetch; counts move):

- **Sports page** reads: manifest, events (core+extra), `live`, `taxonomy`, `standings`, crest/venue-art refs, `broadcast_links`, `slot_hint`, `score`, `venue`. It does **not** read `channels`/`channel_hints`/`identity`/`dictionary`/`guide_map`/`health`.
- **Channel line** ("which of my channels carries this") is the weakest point: `broadcast_links` on **36 of 156** core events (23%); the rest fall back to a title matcher and stay "guide-listed, unverified".
- **Hero / match detail** want live minute, scorers, stats, momentum, highlights — **none are in the public feed**; the rendering code exists in the rebuild but the fields only arrive on the **private** path (`highlightly_detail`, `highlightly_highlights`, `boxing_detail`), which is **unverified / NOT RUN** end-to-end.
- **EPG/Guide** gets nothing from SLI as a schedule and cannot (rights). It wants SLI for **channel identity** (map a provider channel to the right id; refuse +1/regional/market mismatches), **+1/timeshift** borrowing, and **sport enrichment** of generic slots — none of which the rebuild consumes yet.
- **Dictionary** is 7.1 MB (84% of the 8 MiB reader cap) with **0 logos** — too heavy for a Fire TV to read per refresh; no GB slice published.

---

## 2. Sports page — UI element → SLI field → proposed change

| Sports-page element | SLI today | Status | Proposed SLI change (ID) |
|---|---|---|---|
| Hero status + **live minute** ("LIVE 34'") | `status_normalized`, `score` (no minute) | **GAP** | **S1** add optional `minute`/`clock` to the public `live` lane + `score`, gated like live scores |
| Hero scorers | — (private `highlightly_detail.events`) | **GAP (private only)** | **S7** private `detail_ref` (timeline/events) |
| Channel line "On <channel> ✓" | `broadcast_links[]` (23% coverage), `slot_hint` (linked events only) | **PARTIAL** | **S2** `slot_hint` + `channel_scope` on *every* timed event |
| "Not on your channels" honesty | health counts only | **GAP** | **S5** per-event `broadcast_gap` reason |
| Live-now / Starting-soon / countdown | `live`, `start_utc`, `start_precision`, `display_state` | **EXISTS** | — (app-side) |
| My teams | participants + local follow list | **EXISTS** | — |
| Status chip / spoiler gating | `status_normalized`, `score` (gated) | **EXISTS** | — (app spoiler-pref bug → Doc B) |
| Stats panel (possession/shots/…) | — (private `highlightly_detail.statistics`) | **GAP (private only)** | **S7** private `detail_ref` (stats) |
| Momentum graph | derived from private events/shots | **GAP (derived, private)** | **S7** (data) |
| Highlights rail | — (private `highlightly_highlights.clips`) | **GAP (private only)** | **S7** (clips, private) + **S11** public "find highlights" destinations (owner-gated) |
| Competition table | `standings:<id>` (9 comps, `form`) | **EXISTS** | **S10** standings breadth (OpenLigaDB etc.) |
| Venue-art backdrop | `venue` string; art on private contract | **PARTIAL** | **S8** consistent venue-art refs in the private feed |
| Team crests | crest refs (gated) | **EXISTS** | — (attribution-render bug is app-side → Doc B) |

## 3. EPG / Guide — need → proposed change

| Guide need | SLI today | Status | Proposed SLI change (ID) |
|---|---|---|---|
| Programme schedule (title/time, all channels) | `epg_programmes: not_published` | **GAP by design (rights)** | none — playlist EPG stays primary; a licensed supplier is an owner contract decision |
| Channel identity (provider channel → right id; refuse +1/regional/market) | `channels`/`identity`/`dictionary` exist, 7.1 MB, not read | **GAP (unconsumed + too heavy)** | **S3** compact per-market `identity_index` |
| tvg-id crosswalk | `source_crosswalk` (few guides) | **PARTIAL** | **S3** (iptv-org-id ↔ canonical/alias tables, Unlicense) |
| +1 / timeshift borrowing | `identity.timeshifts` (1,172), third-party-keyed | **GAP** | **S3**+**S9** re-key to iptv-org/curated ids |
| Sport enrichment of generic slots | event facts, but no guide-ready text | **GAP** | **S4** SLI-authored `guide_text` + genre/series keys |
| "Why no guide/channel" honesty | health counts only | **GAP** | **S5** `broadcast_gap` + per-channel `why` |
| Channel logos | 0 in feed | **GAP** | **S12** logo refs (owner-gated) |
| Smaller cold start / cheap polling | 13.2 MB whole feed | **heavy** | **S6** market-sliced dictionary; **S13** `head.json`/ETag |

---

## 4. Prioritised SLI backlog (target bundle `sli/1.9`, `min_reader_minor` stays 0)

All additive; nothing renamed/removed; every new asset ≤ 8 MiB, TV-facing assets self-capped ≤ 1 MiB. Effort: S ≤ 1 day, M 2–4 days, L 1–2 weeks. These extend R10B's I-1…I-15 (in `B1-KIPTV`) and the existing `SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`.

| ID | Change | Pages helped | Value | Effort | Rights gate |
|---|---|---|---|---|---|
| **S2** | `slot_hint` on **every** timed event + ordered `channel_scope` (lift the `if links:` gate in `feed._event_public`; scope from links → `channel_hints.broadcaster_rank[sport]` → event home markets, cap 8) | Sports channel line; Guide match | ★★★★★ | S | none (event's own start; no guide data) |
| **S5** | Per-event `broadcast_gap` reason (+ `search_playlist`, `not_televised_known` from owner picks only) and per-channel `why` codes; coverage in `health` | Both — honest empty states | ★★★★ | S | none |
| **S1** | Optional **live minute/clock** on the public `live` lane and `score.minute` (same approval gate as live scores; omit when unknown, never 0) | Sports hero/status "LIVE 34'" | ★★★★ | S | live-score approval (already a gate) |
| **S6** | Always market-slice the dictionary (`dictionary:<group>` with `markets:[…]` in manifest) so a TV reads only its market (GB+IE ≈ 0.2 MB vs 7.1 MB) | Guide identity; cold start | ★★★★ | S | none (iptv-org Unlicense) |
| **S13** | `v1/head.json` (~200 B) + ETag polling; move bulky `coverage.*` detail to `health` | Both — cheap refresh | ★★★ | S | none |
| **S14** | `evidence[]` codes (+ optional display-only `score`) on each `broadcast_link` | Sports channel-line trust | ★★★ | S | none |
| **S3** | Compact per-market **`identity_index:<market>`** (tvg-id forms → canonical, unique names, `ts`, `closed→successor`, `cls`, `sport_prior`) — replaces the dictionary/identity/guide_map read on the TV | Guide identity; Sports channel scope | ★★★★★ | M | none (iptv-org Unlicense) |
| **S4** | SLI-authored **`guide_text`** (title/subtitle/description from facts only) + `taxonomy` DVB/XMLTV **genre** + `series_key`/`episode_key` | Guide sport enrichment; Sports labels | ★★★★★ | M | event-source approvals (own facts) |
| **S9** | Timeshift links re-keyed to iptv-org/curated ids inside `identity_index.ts`, base→+1 only | Guide +1 borrowing | ★★★ | S | none |
| **S7** | Private **`detail_ref`** → `event_detail:<id>` in the private feed (timeline, scorers, stats, line-ups, momentum inputs, boxing card) from Highlightly / Open Boxing; keeps day assets small | Sports hero/stats/momentum/detail | ★★★★ (private) | L | **private same-app only**; public blocked |
| **S8** | Consistent **venue-art refs** in the private feed (align with `VENUE_ART_PRIVATE_CONTRACT.md`); public stays `venue` string | Sports hero backdrop | ★★★ | S–M | private contract (owner-granted 6 Dec) |
| **S15** | Owner-entered TV picks + reviewed rights-holder priors (`status:"owner_entered"`/`rights_holder_prior`, never auto-bind) | Sports channel line (UK accuracy) | ★★★★ | M | owner |
| **S16** | Forward horizon days 3–8 from sources already in use (football-data, OpenLigaDB, Jolpica, API-Sports core), marked `fixture_confidence: reported` | Sports "Starting soon"/7-day | ★★★★ | M | per-source terms |
| **S10** | Standings breadth (Bundesliga via OpenLigaDB ODbL; API-Sports behind its switch) | Sports table | ★★ | S | ODbL / owner |
| **S12** | Channel logo refs with per-entry licence (Wikimedia free files, or iptv-org hotlink "identification only") — default off | Guide/Sports logos | ★★★ | M | **owner** |
| **S11** | Public "find highlights" destination links per competition (official pages only, labelled; not verified clips) — default off | Sports highlights | ★★★ | S–M | **owner** |

**Explicitly not recommended** (carried from R10B): more third-party guides to raise link counts; publishing the loose guide matcher; any public programme text; public TheSportsDB video/artwork; scraping broadcaster/where's-the-match sites.

## 5. Reader/consumer contract (summary; full version R10B §4)
Poll `head.json`→manifest with ETag (≥10 min, back off); validate `format_major==1`, `min_reader_minor≤reader`, freshness; download content-addressed assets, verify `bytes`/sha256/`schema`/≤8 MiB, cache by sha, keep last-good. Cold-start target ≤ 1 MB raw for a GB/IE household: read `taxonomy`, `events:today/+1/+2` core, `live`, `channel_hints`, `identity_index:<market>`, `standings` on demand, `health` for honest reasons; **do not read** `guide_map`, `guide_catalogue` URLs, any `epg.xml`. Private feed (token): adds `detail_ref`, venue art, Highlightly/Open Boxing fields.

## 6. Phasing (mirrors R10B §5, SLI-side)
- **P1 `sli/1.9-a`** (quick wins): S2, S5, S1, S6, S13, S14 — schema + golden fixtures; feed size ≤ today + 100 KB; B1G conformance + rebuild `SliFeedReaderTest` ignore/parse new fields.
- **P2 `sli/1.9-b`** (TV identity): S3 (+S9); rebuild starts reading `identity_index`/`channel_hints`/`health`; cold start ≤ 1 MB.
- **P3** (sport detail): S4 `guide_text`/genre, S16 horizon, S15 owner picks/priors; ≥90% of timed core events carry `slot_hint`+`guide_text`.
- **P4** (gated): S12 logos, S11 watch-more, S10 standings — each behind a default-off kill-switch with a rights row.
- **P5** (private): S7 `detail_ref`, S8 venue art — public build provably carries no detail.

## 7. Owner decisions that gate the above
Carried from R10B §6 / the adapter matrix: (1) licensed EPG supplier or playlist-only for non-sport; (2) TVmaze as labelled secondary metadata or SLI stays sport-only; (3) logo route (Wikimedia / iptv-org hotlink / none); (4) owner TV picks + rights-holder "probably on" priors; (5) publish guide-match statistics (counts only); (6) public highlight destinations or private-only; (7) re-confirm the public source approvals (CricketData, Jolpica, OpenF1, TheSportsDB, Open Boxing) and API-Sports standings; (8) does D8 (host-side guide matching, ids-only republish) still stand. **Each stays OFF until the owner records a decision in `RIGHTS_RECORD.md`.**

## 8. Caveats
Field-presence and size figures are from one 2026-12-20 fetch and will change; use `coverage.published_window` for like-for-like. The private-detail schemas (`sli-sports-detail-handoff`) are **NOT RUN** end-to-end — treat as a handoff, not a verified live payload. Everything here is a proposal pending the owner's rights decisions.

## 9. Engine-confirmed change points & one new SLI gap (2026-12-22)
A read of `main` @ 0.3.43 confirms the phase-1 items are small and located as follows, with caveats:
- **S5 `broadcast_gap`** — reason already computed/stored (`linking.py` ~1354–1448, `engine.py` ~1501) but not published; add in `feed._event_public` (~`feed.py:749`), extend the events-day schema + `tests/test_feed.py` allowed-field set + fixtures. **Caveats:** suppress it on `finished` events; a public loose-match event has links suppressed *and* no gap → needs a new code; and **do not word `fixture_title_unmatched` as "not on your channels"** — it only means some recognised channel had *any* programme in the slot. `search_playlist`/`not_televised_known` don't exist yet.
- **S2 `slot_hint`** — move `feed.py:752–754` out of `if links:` and skip `finished`; update schema desc, contract line, and the `assertNotIn` test (`test_binds_hints_coverage.py:351`). `channel_scope` remains M (no broadcaster→ordered-channel table; GB-only).
- **S14 evidence codes** — `feed._broadcast_links` (~789–812); inputs already on each candidate. **Confidence is almost always `high`** (every strict identity path returns high), so evidence codes carry the real signal. `match_basis`/`epg_live_flag` are **guide-derived → D8 owner confirm** before publishing.
- **S13 `head.json`** — add to `uploads` (not `files`, which are path-deduped) in `engine._commit_feed` (~2578); amend contract line "manifest.json is the only mutable path"; **do not move `coverage`** (the publish gate reads it). A **`sli/1.9` label needs an explicit `format_minor` bump** (`feed.py:1400`).
- **Standings and approvals (not a gap; owner decision):** public league tables need only `publish_standings`, not a `publication_approvals` entry, by the owner's statement of 20 Nov 2026 (`RIGHTS_RECORD.md` §7, contract §5), confirmed 22 Dec 2026. An earlier version of this note called it a rights gap; #81 added an approval check on that basis and it was reverted. Separately, `broadcast_verified`/`approved_v1` are **never set anywhere** (that verified-broadcast lane is dormant).
