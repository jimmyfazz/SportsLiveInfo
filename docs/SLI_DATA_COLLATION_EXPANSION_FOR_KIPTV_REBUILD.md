# What further information SLI can collate & provide — whole-app view

**Date:** 2026-12-21 · **Status:** proposal, not a licence. "Legitimate now" = the repo records no blocker; it does **not** mean terms were re-verified. · **Companions:** `KIPTV_REBUILD_EPG_AND_SPORTS_SLI_ENHANCEMENTS.md` (`S#` ids), `SLI_SPORT_DETAIL_ADAPTER_MATRIX.md`, `RIGHTS_RECORD.md`, `SOURCE_REGISTRY.md`.

Broadens the earlier sports/EPG enhancements doc to the **whole rebuild app** — what SLI could legitimately collate beyond today's feed.

## Baseline & boundaries (read first)
- **Branch note:** SLI `main` is **0.3.43**; this repo's dev branch is 0.3.34-era. This doc describes `main` (read via `git show origin/main:…`). The dev branch should be **reconciled with `main`** before any implementation, or work will duplicate 0.3.35–0.3.43.
- **VOD film/series metadata is B1G's job** (TMDB/OMDb/artwork/subtitles) — SLI never collates it.
- **No third-party programme text** (`epg_programmes: not_published`); playlist Guide stays primary.
- **Match detail is private same-app feed only.** **No account data** (URLs, credentials, lineups, hidden state) ever reaches SLI.
- **Decisive sequencing truth:** the rebuild's `SliFeedReader` today reads none of `channels/identity/dictionary/channel_hints/health` and **ignores `slot_hint`**. **Every feed addition below is inert until the reader consumes it** — pair each with reader work.

## A. Legitimate now (no new rights needed)
| Category | Source / rights | Asset shape | Size | Unblocks |
|---|---|---|---|---|
| Channel identity + tvg-id crosswalk + market index (S3/S6) | iptv-org (Unlicense) + SLI curated registry | `identity_index:<market>` | GB+IE ≈0.2 MB | Guide matching, channel line, Search |
| +1 / timeshift links (S9) | iptv-org feed names + curated ids only | `ts` inside the index | small | +1 borrowing of the playlist's own listings |
| **Match-rules pack (NEW)** — SLI-authored; do **not** copy KIPTV's word lists/code | SLI's own facts | `match_rules`: strong/weak aliases, sport/replay/youth/studio words, F1 sessions, time windows, quality words, per-channel TZ | ≤100 KB | On-device matching of the user's own EPG; fewer false matches |
| `slot_hint` on all events + gap reasons + evidence codes (S2/S5/S14) | own facts | event fields | small | channel line, honest empty states |
| SLI-written sport `guide_text` + genre + series keys (S4) | approved event sources | event fields | grows day assets | generic sport slots in the Guide |
| UK rights-holder priors w/ `as_of` (S15 part) | SLI-authored, `binds:false` | `channel_hints.competition_rights` | tiny | "May be on" |
| **Reader-enable the 1.8 `sports_catalog`/`browse` (NEW use)** | already-published rows (behind `publish_sports_browse=false`) | existing assets | ≤1 MB | Follows, Search, team-hub shell (ids are name-derived — not durable favourite keys yet) |
| Knockout **bracket (NEW)** from published round/stage | derived from approved rows | `bracket:<competition>` | small | bracket view (partial while window is 8d) |
| Sport/session metadata SLI authors (durations, weekend grouping, colours, icons) | SLI-authored | `taxonomy` | tiny | cards, countdowns, gradients |

## B. Owner-decision / rights-gated
| Category | Candidate + recorded posture | Shape | Unblocks / gate |
|---|---|---|---|
| **Channel logos** (S12) | Wikidata P154 + Commons (keep only PD/CC0/CC-BY(-SA)); or iptv-org `logos.csv` (data Unlicense, **image rights NOT RECORDED**). `tv-logo/tv-logos` status **unclear/unverified** | `channel_logos:<market>` = `{url,licence,attribution,source}`, refs only | Guide logo column, hero; playlist `tvg-logo` stays first; default off |
| **Venue reference (NEW)** | Wikidata CC0 / OSM ODbL / Sport England CC-BY / Historic England OGL — **none has a registry row yet** | `venues`: roster id, city, coords, capacity, QID, provenance | Venue tab; needs reviewed id mapping, not fuzzy names |
| **Venue art** (S8) | owner-created, granted private same-app (6 Dec) — **already built on main** | existing `venue_art_catalog` | hero backdrop; 34/200 venues lack art, only 11 events resolved → **aliases are the cheap win** |
| **Winners/history + H2H (NEW)** | openfootball (CC0), Wikidata (CC0), Cricsheet (ODC-By/CC-BY) — **new registry rows + sampling** | `winners:<competition>`, `h2h:<pair>` on demand, ≤100 KB each | Winners/H2H tabs |
| **Team / person profiles (NEW)** | Wikidata (colours, home ground, aliases, basic facts) | `team:<id>`, `player:<id>` lazy | team hub; privacy/rights review; **no social handles/photos** |
| Days 3–8 fixtures (S16) | sources already used — **window is already 8d; measure per-day coverage first** | day assets | "Starting soon"/7-day |
| Live minute (S1) | same live-score approval; **stale-minute risk (30-min cadence)** | `live` row | hero clock; label "as of" |
| Owner-entered TV picks (S15) | owner's own facts | `owner_entered` links | UK channel accuracy |
| Public highlight **destination** links (S11) | official pages; research says keep local pending review | `watch_more` by competition | highlights tab, labelled unverified |
| API-Sports standings / F1 tables | API-Sports (NOT RECORDED); Jolpica CC-BY-NC-SA; OpenF1 non-commercial | `standings:*`, results | wider tables / race hub (NC terms block wide distribution) |
| Guide-id identity links | per-guide metadata approval still open (audit O4) | `identity` | wider matching |

## C. Blocked, or not SLI's job
- **Catch-up source maps — NOT SLI's.** `tv_archive`/`catchup-source`/server-TZ are **per account** and URL templates can carry credentials. The **device** models `has_archive` and the M3U catch-up tags; SLI's only contribution is identity, +1 links and match timing.
- **Public programme text/titles/times** (incl. looser guide matching) — blocked without written permission.
- **Public lineups/stats/timelines** from API-Sports / football-data / CricketData / Highlightly — blocked (private same-app only, football-only, capped).
- **Paid/NC sources** (StatsBomb, Sackmann, Sportmonks, DataGolf, Sportradar, FIBA GDAP, bulk NBA/Sports-Reference) — blocked/paid.
- **Scraping** broadcaster / "where's the match" / ESPN unofficial, or **any KIPTV endpoint/asset/word-list** — do not.
- **VOD metadata/ratings/artwork/subtitles** — B1G or app side.

## Sports depth — public vs private (unchanged rights)
| Depth | Private same-app | Public |
|---|---|---|
| Football timeline/stats/lineups/shots/top-players | Highlightly §6.1, 8 calls/day | **blocked** |
| Cricket/rugby/basketball detail | venue only until mappers exist | **blocked** |
| Highlight clips | Highlightly — collected for **Championship football + cricket + rugby** (not PL/UCL/FA Cup; basketball excluded) | **blocked** |
| Boxing card/titles/history | Open Boxing (owner-directed) | **blocked** |
| football-data/cricket/tennis/API-Sports detail | local-HA only; private move needs a recorded owner decision | **blocked** |
Shape: `event_detail:<id>` via `detail_ref` (S7), provenance + size cap, fetched on open. **Private detail is now partly populated** on main (≈11 `highlightly_detail` rows measured 2026-12-21) — the earlier "NOT RUN end-to-end" should be re-checked.

## New sources to onboard (each: SOURCE_REGISTRY row + rights review + coverage sample, before reliance)
Wikidata (CC0) · openfootball (CC0) · Cricsheet (ODC-By/CC-BY) · OSM (ODbL) · (logos) Wikimedia Commons per-file. **Cricsheet is NOT integrated** despite a rebuild doc saying so — treat as new.

## Suggested order (advisor)
1. **Identity first:** `identity_index:<market>` → +1 links → the match-rules pack (helps Guide, Live, Search, Sports at once) — **with reader work**, or it's inert.
2. **Cheap coverage:** `slot_hint`-everywhere + gap reasons + evidence codes; venue-art **aliases**; reader-enable the 1.8 `sports_catalog`.
3. **One onboarding decision** for Wikidata + openfootball + Cricsheet (covers venues, winners, H2H, team data).
4. **Owner decisions:** logos; highlight destinations; private `detail_ref` split.

## Caveats
Postures are what the repo records, not re-verified terms. Dictionary is 7.08 MB/8 MiB — **add no new per-channel fields to it** (use the index). Private feed's approved sources (CricketData/TheSportsDB/Highlightly) are restrictive/unrecorded and scoped `personal_use_private_repository`; wider app distribution changes the non-commercial position.
