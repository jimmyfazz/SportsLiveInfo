# KIPTV rebuild — Sports page layout & UX improvements

**Date:** 2026-12-21 · **Status:** design proposal (TV-side). No code changed. · **Companions:** `KIPTV_REBUILD_EPG_AND_SPORTS_SLI_ENHANCEMENTS.md` (feed `S#` ids), `KIPTV_REBUILD_PARITY_GAPS_AND_IMPROVEMENTS.md`, and the rebuild's own `B1-KIPTV/source-rebuild/docs/SPORTS_PAGE_REDESIGN_SPEC.md`.

Kept in the SLI repo at the owner's request. **This is TV-side UX** — it needs no feed change except where tagged **[needs S#]** (a feed field from the enhancements doc). **Honesty gate (non-negotiable):** every element shows only what the feed actually supplies; missing = an honest state, never a fabricated value. **Trade dress:** take structure/ideas only; first-party colours, accent, type and assets — never a pixel clone of any reference launcher.

---

## 0. What's weak today (from the rebuild's screenshots + code)
Live/upcoming not separated from results; "Other leagues — 18" hides every competition behind one chip; a horizontal **sport chip row** competes with the day strip for the top; the **channel match is a faint line**, not scannable; stats/highlights/table are buried in the detail dialog; the **hero** has no description beyond league/venue and a gradient unless venue art exists.

Guiding principle: the page should answer **"what can I watch right now, and on which of my channels"** in the first screen.

---

## 1. General sports-page layout

**Proposed frame (top → bottom):**
```
[ day strip: Yesterday · TODAY · Tomorrow · More days ]        [collapsing sport rail, left edge]
┌───────────────────────────────────────────────────────────┐
│ HERO — focused/featured match, venue-art backdrop           │
│  Competition · Round · LIVE 34'                 On Sky ✓    │
│  Napoli 1 — 0 Club Brugge     (scorers if present)          │
│  Today · <venue>            [Watch] [Details] [Remind me]   │
└───────────────────────────────────────────────────────────┘
 Live now (n)             → tiles · LIVE chip · channel line
 Starting soon (next 3h)  → tiles · countdown · Remind
 My teams                 → tiles
 Match highlights         → tiles with play marker
 <League> rails           → one rail per competition (replaces the chip row; collapse after top N)
 Results                  → finished, spoiler-aware
```

Recommendations:
1. **Lead with "Live now (n)" then "Starting soon", then "My teams"** — results go last. A small **"n live · m channels" count** in the header (compute from `live` + matched channels). Pure layout; `live` asset already read.
2. **Replace the "Other leagues (18)" single chip** with always-visible **per-league rails**, collapsed after the top N, revealed on scroll. More content, less hunting. (Owner decision: rails vs keep-collapsed.)
3. **Move sport/competition choice off the top** into a **collapsing left rail** (see §3) so the day strip + hero own the top band.
4. **Stable rail order** via the existing pure `SportsPagePlanner` (Live now → Starting soon → My teams → Highlights → league rails → Results), so grouping/order is testable and consistent.
5. **Honest page states** (`ScreenState`): LOADING / FAILED / NO_MATCHES / LIST — each with the real next action (feed off → how to enable; no live → "nothing live right now"; no channel matches → why). Keep the rebuild's no-fabrication discipline.

---

## 2. Card (tile) arrangement

**Tile content (keep 208×117dp):**
- **Top-right status chip**, colour + word: `LIVE 34'` (accent; minute **[needs S1]**, else just `LIVE`), `FT`, `17:30`, `TOMORROW`.
- **Two rows**: crest + team name + score (score **spoiler-gated**). Render the **crest attribution** that the feed already carries (parity gap SP-18 — currently dropped).
- **Bottom channel line**: `On Sky Sport Arena ✓` when a link **binds**; dim `Not on your channels` + a **Remind** bell otherwise; `May be on …` for unverified `slot_hint` candidates **[needs S2]**. Resolve the canonical id against the user's lineup before enabling Play.
- **In-play progress** sliver along the bottom; a small **followed-team** marker.

**Arrangement rules:**
6. **De-dupe across rails with identity keys** — a match in "Live now" shouldn't silently re-appear in its league rail (or mark it "also above"). The spec flags duplicate risk explicitly.
7. **One tile style** across every rail; **clean minimal focus** (scale/elevation or a thin accent ring — *not* the Sky hairline), consistent with the KIPTV-family restyle.
8. **Spoiler policy wired everywhere** scores render (tile, hero, detail): honour `noSpoilers`/`resultsDelaySeconds` (parity gap #4 — prefs exist but are unread). Hidden score → show status only (`FT` without the number).
9. **Tabular-numeral font** for scores/clock so digits don't jitter as they change.
10. **Card media**: venue/competition art only when the feed supplies it; gradient-from-crest-colours fallback, never a fake photo. Cap decoded bitmap size (OOM guard, parity item J) **[needs S8 for feed venue art]**.

---

## 3. Selection options

11. **Collapsing left sport/competition rail**, identical interaction to Movies/Series (`categoriesExpanded`): hidden until **Left** from the leftmost tile; entries `All`, `Live now (n)`, `My teams`, then each sport with a **live-count dot**; **Back/Right** collapses. (`SportsSportRail` is already built; needs the on-device focus/Back pass.)
12. **Day strip** `Yesterday · Today · Tomorrow · More days`; "More days" opens the forward horizon **[needs S16 forward-day events]**. Mark days where a **followed team** plays.
13. **Competition selector**: either the per-league rails (§1.2) or a competitions panel reachable from the sport rail — not a lone "+18" chip.
14. **Optional list mode + side detail panel** (phase 4; owner decision 1C): row-per-match list (minute · home · score · away · channel) beside a right **detail panel** with tabs *Channels / Overview / Stats / Line-ups / Events / Form / H2H* — most tabs are **[needs S7 private detail]**; show only the tabs the data supports, hide the rest (don't show empty tabs).
15. **Filters worth adding**: "On my channels only" (uses binds/slot_hint), sport filter, followed-leagues ordering (already modelled in `SportsData.followedLeagues`).
16. **Parity-vs-improvement scope** (owner picks the level): **A** additive rails + status chips + channel line; **B** A + collapsing sport rail + new hero actions; **C** B + list mode/side panel.

---

## 4. UI & UX detail

17. **Hero actions are real or absent — no dead buttons.** `Watch` only when a verified/local channel exists; `Remind me` only for a future, exact-precision match; `Details` always. For upcoming exact-time matches show a **countdown**; for date-only/TBC never a countdown (precision honesty).
18. **Hero content** from present fields only: competition · round/stage · venue · day; **scorers** when present **[needs S7]**; **live minute** when present **[needs S1]**. Venue-art backdrop with gradient fallback **[needs S8]**.
19. **Channel-line iconography**: tick = confirmed (binds), bell = remind (not carried), faint "may be on" = unverified. Never imply certainty the feed didn't give (`match:"tournament"` ≠ a specific match).
20. **Match detail** stays a single page (KIPTV parity) + a **sticky mini-header**; group order **Overview/Channels → Events + Stats side-by-side → Highlights → Table → Venue**; each section renders only when its data exists, with an honest "not available" otherwise. Table **[needs S10]**, Events/Stats/Highlights **[needs S7]**, Venue art **[needs S8]**.
21. **Focus / D-pad**: set **initial focus** on the hero or first Live tile (avoid the "no initial focus" class bug SE-1/SP-2); one rail/Back model; no focus traps (FB-02); Left opens the sport rail, Back/Right collapses it; predictable vertical travel between rails.
22. **Motion & visual**: KIPTV-family **dark + single accent**; rounded tiles; crisp focus transitions; restrained animation; a live-count pulse only on the `LIVE` chip. Keep the honest screensaver conventions.
23. **Freshness UX**: auto-refresh the day in view on a cadence from `refresh.reader_poll_minutes`, keep last-good on transient errors, and show a subtle "updated HH:MM / stale" marker rather than silently serving cache (improvement D).
24. **Cheap high-value wins** (existing infra): kickoff **countdown**, hero **Remind/Preview**, a Home **"N live · N channels"** tile, confirmed-channel iconography — all reuse `startUtc`, EPG reminders, `SportsDayResult`, `localGuideMatch`.

---

## 5. Priority & phasing (each shippable; JVM tests for planner logic, device pass for focus/look)

| Phase | Items | Data |
|---|---|---|
| **P1 — layout wins** | §1.1/1.4/1.5 rails + planner, §2.6–2.9 tiles + spoiler wiring + crest attribution, §3.11 sport rail, §4.17/4.19/4.21 hero actions + channel-line icons + initial focus | pure layout; uses fields already read |
| **P2 — hero & selection** | §1.2 league rails, §3.12 day strip + More days, §4.18 countdown/description, §4.23 freshness | mostly pure; More-days **[S16]** |
| **P3 — detail & list mode** | §3.14 list mode + side panel, §4.20 detail groups | **[S7/S10/S8]** data-gated; show only supported tabs |
| **Polish** | §2.10 bitmap cap, §4.22 motion/accent, §4.24 Home live tile | mixed |

Risks: focus traps (FB-02 lessons), tile duplication across rails (identity keys), ~3,080 lines already in `ui/sports/`, and the feed being off in clean builds — every surface needs an honest empty state.

## 6. Boundary & caveats
Structure and interaction ideas only; first-party colours, accent, typography, icons and copy. Data-gated items (`[needs S#]`) stay honest "not available" until the feed supplies the field and the owner clears its rights gate. Current-state claims come from the rebuild's 2026-12 audits — verify against `OUTSTANDING_IMPROVEMENTS_AND_ROADMAP.md`/`CURRENT_STATE` before building.
