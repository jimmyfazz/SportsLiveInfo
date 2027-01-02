# Rights record: what each source and data kind may be published as

**Recorded 20 November 2026 · documentation only (branch `docs/rights-record-and-status`, from `origin/main` 8da6e83).**

This page records what the repository already says about each source and data kind, and marks every gap. **It grants no permission itself.** The owner's statement of 20 November 2026 is recorded in its own section below and is not a supplier permission. A row says "NOT RECORDED" unless the repository itself records an approval. Read it with [CURRENT_STATUS.md](CURRENT_STATUS.md), [SOURCE_REGISTRY.md](SOURCE_REGISTRY.md), [LICENSING_AND_HOSTING.md](LICENSING_AND_HOSTING.md) and [FEED_CONTRACTS_AND_PUBLICATION.md](FEED_CONTRACTS_AND_PUBLICATION.md) §5 and §6.1.

> **Historic note:** the 20 November review could not read provider terms in its cloud session. A focused 2 December 2026 official-source review updates only the named rows below; this is research, not an owner licence or publication approval. Other rows and checklist decisions remain open.

## Owner statement 20 November 2026

**Recorded:** 20 November 2026, branch `chore/defaults-owner-assertion`.

**What the owner stated.** The owner stated that all rights are permitted for what this application does: publication of fixtures, live status, scores, team crest references, broadcast links, standings, and guide-listed links to the feed.

**What this section does not establish.**
- Supplier terms were **not** independently read or verified from the cloud session. No row in sections 1 to 8 is changed by this statement. "NOT RECORDED" still means no supplier permission and no approval in the repository.
- No permission wording, licence text or URL has been added. The statement is recorded as the owner gave it.
- The statement is general, not per source. It adds no feature: standings are still not implemented (section 7).
- Guide programme text is still not published. The code never publishes `origin: guide_listing` events (section 4), and this statement does not change that gate.

**Defaults changed in code on this date (fresh installs only).**
- `score_approvals` defaults to `["api_sports", "football_data"]`, the two eligible football sources. Other API-Sports products stay off unless ticked. Eligibility validation is unchanged.
- `publish_crest_refs` defaults to `true`.
- A stored configuration saved before either key existed keeps the legacy value (`[]` and `false`, `storage.LEGACY_ABSENT_DEFAULTS`), so an upgrade changes nothing the owner has not chosen. A configuration that saved either key keeps the saved value.
- `publication_approvals` is unchanged and stays empty by default. Nothing reaches the public feed until the owner ticks a source.

**What the owner must do before anything is public (the owner's acts, not the agent's):**
1. Publishing, Publication rights register: tick each source whose fixtures, live status and linked events may be public, tick the attestation and save. The approval history is kept in `approval_log` on the Home Assistant App, not in this repository.
2. Publishing, Score approvals: the two football sources are ticked on a fresh install. Saving the form requires the attestation tick. Untick a source to stop its scores.
3. Crest references need no separate tick. They are published only for events from an API-Sports source ticked in step 1, and only while `publish_crest_refs` is true.

**Kill switches (config keys):**

| Config key | Value that stops it | Stops | Where on the App |
|---|---|---|---|
| `publication_approvals` | `[]` (or untick the source) | Public fixtures, events, crest references and `guide_map` | Publishing, Publication rights register |
| `score_approvals` | `[]` (or untick the source) | All scores in the feed | Publishing, Score approvals |
| `publish_crest_refs` | `false` | Crest references (`participant_crests`, `team_crests`) | Config (no form control in the repository's UI) |
| `crest_device_lookup_thesportsdb` | `false` | TheSportsDB crest device lookup | Config |
| `live_status` | `false` | The live-status lane | Scheduler tab, Live status toggle |
| `github.enabled` / `github.auto_publish` | `false` | Publishing to LiveSports-EPG, and automatic publishing | Publishing |
| `private_feed.enabled` | `false` | The owner's private feed | Publishing |
| `sports.<source>` / `epg.<guide>` | `false` | Collection from that source or guide | Sources and API keys |
| `keys` (remove the saved key) | no key | Collection from that provider | Sources and API keys |

**Withdrawal.** The owner remains the only person who can withdraw this statement. An agent, a session or a code change does not withdraw it. The owner withdraws it by setting the kill switches above, or by a dated note here made at the owner's instruction.

## Owner statement 6 December 2026 — created sports venue artwork

The owner confirms that rights are permitted for all sports venue artwork and maps created for this project, including use within the owner's SLI/KIPTV application. This is an owner authorization for those project-created assets; it is not a blanket permission for third-party photographs, unrelated provider imagery, or redistribution to other parties.

This clears the rights gate for private same-app use. The 11 December 2026 intake now maps all 200 PNG files to stable roster IDs, records hashes/dimensions and groups 34 alternate renders for reader rotation; 34 of 200 venue identities still have no image. The private feed builder includes only the catalog and references; KIPTV must bundle the image bytes locally. Factual review, crop/focal metadata and track-map classification (schematic versus verified geometry) remain open. This owner statement does not grant rights for third-party provider data such as Highlightly or Open Boxing.

---

## Owner statement 1 January 2027 — guide listings on the owner's own TVs

The owner decided that programme listings from the free guides SportsLiveInfo already reads may be put in the **private** feed, for private family use on the owner's own TVs, to fill gaps in their guide. This is the owner's decision. It is **not a licence** from any publisher or broadcaster, and it does not allow public republication. Guides whose terms forbid passing listings on are left out (§4a).

---

## Legend

- **Public feed**: world-readable `LiveSports-EPG` (`sli/1.x`). Events reach it only from sources in `publication_approvals`.
- **Private feed**: `LiveSports-EPG-private`, the owner's own TVs only (personal use).
- **Local only**: the Home Assistant App database and Ingress pages. Never uploaded.
- **Not published**: no code path puts the data in any feed.
- **Recorded permission**: `NOT RECORDED` means no supplier permission, and no approval in this repository. "Owner decision" means a design decision recorded in the repository; it is not a supplier licence.
- **Kill-switch**: the Home Assistant Ingress control that stops the data. Tabs are named as on the Ingress page.

## Gate that already exists in code

- `publication_approvals` is empty by default (`storage` defaults). An event reaches the public feed only when its primary source and every fused contributor are approved (contract §5). Since 0.3.23 the public feed is built from approved-source records only (audit C1).
- The Publishing tab's approval form requires an attestation tick ("Confirm you have reviewed each selected source's redistribution terms"). That tick is an attestation by the person saving it. It is **not** a licence record. The approval history is kept on the Home Assistant App (`approval_log`), **not in this repository**. The owner must check it on the App.
- `score_approvals` and `publish_crest_refs` default on for a fresh install (owner statement 20 Nov 2026, above). Their kill switches are listed there.
- "Enable publishing" and "Publish automatically" both default OFF (Publishing tab).

---

## 1. Fixtures and event facts (sports adapters)

Fixtures are collected for the private feed for personal use. They reach the public feed only when approved.

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| API-Sports (ten products: football, rugby, basketball, ice hockey, NFL, baseball, handball, volleyball, AFL, MMA) | Fixture rows (title, participants, start, status, competition, venue) | Private feed always; public feed only if `api_sports` approved. Approval in repo: **none** | No provider publication licence. Terms assign the user responsibility to obtain rights-holder authorizations; no commercial rights are granted for competitions. | https://api-sports.io/terms | Official terms checked 2 Dec 2026 and supplied in full by the owner on 23 Dec 2026: accounts are individual and several accounts to raise the free limit are forbidden, so one key only; no licence to publish is given | Rights-holder authorization is still required for public use; the app's approval tick cannot grant it. Review local/private display and media rights for the account plan, including parsed fixture score-period detail. | Sources & API keys: untick Enabled per product, or remove saved key. Publishing: approvals. |
| football-data.org | Fixture rows (PL, CL, Championship, top European leagues) | Private feed always; public only if `football_data` approved | NOT RECORDED. Terms require visible attribution; public redistribution/caching scope still needs owner confirmation. | https://www.football-data.org/about ; https://www.football-data.org/coverage ; https://www.football-data.org/pricing | Official API/pricing/terms checked 2 Dec 2026; terms page lists 1 Jun 2018 as last updated | Confirm the current subscription and terms for public distribution and caching. Optional timeline, lineup and score-period details parsed from existing responses are local-only and never enter feed assets. | Sources & API keys: untick Enabled. Publishing: approvals. |
| TheSportsDB (free public key `123`) | Multi-sport fixture rows (eventsday, league week) | Private feed always; public only if `thesportsdb` approved | NOT RECORDED | https://api.thesportsdb.com/docs_terms_of_use.php | Repo text 20 Nov 2026; terms NOT READ | Repo note: the free API is development-oriented; app-store publication requires a paid subscriber; third-party content and image rights apply separately. Decide before any public use. | Sources & API keys: untick Enabled. Publishing: approvals. |
| OpenLigaDB | Bundesliga and other German football rows | Private feed always; public only if `openligadb` approved | NOT RECORDED. Licence stated in code: ODbL 1.0 (attribution text only) | None in repo | Repo text 20 Nov 2026 | Confirm ODbL attribution and share-alike duties if public. | Sources & API keys: untick Enabled. Publishing: approvals. |
| Jolpica-F1 (Ergast-compatible) | F1 calendar, sessions, results rows | Private feed always; public only if `jolpica` approved | NOT RECORDED. Licence in repo: CC BY-NC-SA 4.0 (non-commercial, share-alike) | https://github.com/jolpica/jolpica-f1/blob/main/TERMS.md | Repo text 20 Nov 2026; terms NOT READ | **Owner decision needed.** A public feed republishes this data. The repo says "private prototype only pending downstream licence" (SOURCE_REGISTRY). | Sources & API keys: untick Enabled. Publishing: approvals. |
| OpenF1 | F1 sessions | Private feed; public only if `openf1` approved | Provider describes service for educational, personal learning/research and non-commercial fan engagement; public-use rights remain unapproved. | https://openf1.org/ ; https://openf1.org/docs/ | Official access/docs checked 2 Dec 2026 | Confirm intended use before new endpoint collection or publication. Historical data is available from 2023; live access is a paid supporter tier. | Sources & API keys: untick Enabled. |
| CricketData.org (CricAPI) | Cricket matches | Private feed; public only if `cricketdata` approved | Terms restrict materials to personal, non-commercial use and prohibit copying/distribution absent prior written consent. | https://cricketdata.org/terms-of-use/ ; https://cricketdata.org/pricing/ | Official terms/pricing checked 2 Dec 2026 | Keep detailed data local; no public/private-feed scorecard or new detail endpoint absent written permission. | Sources & API keys: untick Enabled, or remove key. |
| Tennis API (RapidAPI) | ATP/WTA events; optional live score/tournament detail is parsed locally from the existing live-board response only | Private feed; public only if `tennis_api` approved | NOT RECORDED. Live set/game detail is local-only and excluded from feed assets. | https://docs.tennis-api.com/getting-started ; https://docs.tennis-api.com/live-event-and-odds | API docs checked 2 Dec 2026; terms NOT READ | Confirm score/detail display and redistribution terms before any feed publication or additional detail endpoint. | Sources & API keys: untick Enabled, or remove key. |
| British Horseracing Authority (ICS feed) | Racing fixtures | Private feed; public only if `bha_racing` approved | NOT RECORDED | None in repo (endpoint `crate.horseracing.software` in code) | Repo text 20 Nov 2026 | Find and read the feed's terms. | Sources & API keys: untick Enabled. |
| Open Boxing (scheduled and champion history API) | Scheduled world-title bouts; retaining rounds, weight limit, titles, venue and known champion IDs; at most 2 cache-first profile calls/day (within 4 total) add last-five world-title bouts/reigns when returned | Private SLI-to-KIPTV path may carry `boxing_detail` as an internal component of the same owner app; public output is denied unless both `openboxing_feed_delivery_approved=true` and `openboxing` is source-approved | API documentation describes world-title data but states no data licence or upstream permission. The owner uses this within their own app; no public redistribution permission is inferred. Champion profile links point to the source. | https://openboxing.org/api/ ; https://openboxing.org/data/ ; https://github.com/edhwright/open-boxing/issues/4 | API/data pages and visible GitHub issue checked 6 Dec 2026; no live new API calls or provider response | Private same-app use as owner-directed; public/third-party distribution remains disabled pending rights clarification. Scheduled date precision remains date-only; no PPV/broadcaster assumptions; profile record is world-title bouts only, not a complete professional record. | Disable `openboxing` under Sources; public gate `openboxing_feed_delivery_approved` defaults false. |
| Highlightly All Sports (RapidAPI) | Football, cricket, rugby and basketball fixtures; football detail plus venue-only match detail for those four configured sports; eligible free-tier clip links. Detail and clip collectors are each capped at 8 calls/day under the shared SLI quota. | Private SLI-to-KIPTV path carries these fields as an internal component of the same owner app when configured; public output remains denied while `highlightly_feed_delivery_approved=false` and also requires separate source approval. | Highlightly terms §6.1 permit display inside the user's own products and restrict supply to third parties. The owner confirms SLI is an internal component of their KIPTV app; the private same-app path is the configured target. | https://highlightly.net/terms/ ; https://highlightly.net/sport-api/documentation/ ; https://highlightly.net/football-api/documentation/highlights/ ; https://rapidapi.com/highlightly-api-highlightly-api-default/api/sport-highlights-api/pricing | Official terms/docs/pricing reviewed 5–6 Dec 2026; terms of 3 Nov 2026 supplied in full by the owner on 23 Dec 2026: storing and displaying in one's own product is allowed (§6.1), supplying the data to third parties, including by feed, needs written permission, and circumventing usage limits is prohibited (§7), so one key only. Live answers checked 23 Dec 2026 | Source remains disabled by default; owner supplies one key and enables it. Public/third-party feed stays gated behind `highlightly_feed_delivery_approved` and separate source approval. No F1 or boxing prefix. Free highlights are restricted to listed leagues, including Championship but excluding Premier League, Champions League and FA Cup; free geo-restriction metadata is unavailable. | Sources & API keys: untick Enabled/remove key. Public-feed gate: `highlightly_feed_delivery_approved` (default false). |
| PandaScore | Esports matches | Private feed; public only if `pandascore` approved | NOT RECORDED | None in repo (endpoint `api.pandascore.co` in code) | Repo text 20 Nov 2026 | Find and read terms. | Sources & API keys: untick Enabled, or remove key. |

Not implemented, so not published: SportsAPI, SportAPI.ai, Boxerbook (repo: "personal/non-commercial/testing; commercial app needs paid agreement"), BoxingAPI, Sportmonks, DataGolf and Sportradar. The latter three were researched on 2 Dec 2026; see [SLI_SPORT_DETAIL_ADAPTER_MATRIX.md](SLI_SPORT_DETAIL_ADAPTER_MATRIX.md). Sportmonks terms prohibit data storage/reproduction/redistribution without prior written consent; DataGolf's API-access page does not settle downstream rights; Sportradar is B2B with quote-based product access. Do not add a provider account or subscription without owner approval.

---

## 2. Live status

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| API-Sports live boards (`fixtures?live=all`, `games?live=all`; not MMA) | Status and `status_observed_at` per event, and the `live` asset (ids, statuses and times only; no scores, per `feed.py`) | Public feed as `live` asset when the API-Sports events are published; private feed | NOT RECORDED. The live lane reads API-Sports under the same unrecorded terms as section 1 | https://api-sports.io/ (homepage only) | Repo text 20 Nov 2026; terms NOT READ | Same as API-Sports fixtures. The lane uses at most 40 calls a day per product (contract §2). | Scheduler tab: **Live status** toggle (config `live_status`). Sources & API keys: remove the API-Sports key. |

---

## 3. Broadcast links (channel for an event)

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| Event fixtures from approved sources, matched to EPG guide listings (`broadcast_links`) | Only SportsLiveInfo canonical channel ids, coverage, confidence, status `guide_listed_unverified` (D8). Public feed: **no** guide channel names, programme titles or times. | Public feed (`sli/1.3`+, for events from approved sources only). Private feed additionally carries guide channel names and times. | **Owner decision D8** (13 Nov 2026, [FEED_CONTRACTS_AND_PUBLICATION.md §6.1](FEED_CONTRACTS_AND_PUBLICATION.md#61-owner-decision-d8-approved-13-november-2026-guide-listed-channel-links)). This is the owner's design approval, **not** a licence from the guide providers | None in repo for the guide sources (see section 4) | Repo text 20 Nov 2026 | Confirm D8 still stands given the guide-source terms in section 4. Note: [FEED_CONTRACT_SLI_V1.md](FEED_CONTRACT_SLI_V1.md) §3 says `broadcast_candidates: not_published` in the general rights line; the code publishes `channel_links_published_unverified` (D8). See section 6. | Publishing tab: approvals (no approved source means no public links). Private feed toggle on Publishing. |

---

## 4. EPG guide listings (programme rows)

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| EPG programme rows (`providers.EPG`, 27 candidate guides across about 15 markets, all disabled by default) | **Programme text: not published.** Manifest says `epg_programmes: not_published`. Guide-listed events (`origin: guide_listing`) are built from programme text. | Public: **not published**. Private feed: guide-listed events (personal use) and, since 0.3.70, the guide files of §4a. | NOT RECORDED. The repo's own notes: EPGTalk is "personal use only, no republishing without written permission" (FEED_CONTRACTS §6.1). Other guides are "rights unverified" (SOURCE_REGISTRY) | farleyflex: https://github.com/farleyflex/epg-guide (repo states GPLv3 code, not a licence for programme data) · Freeview-EPG (dp247): https://github.com/dp247/Freeview-EPG (personal-use reference) · Matt Huisman i.mjh.nz: data URL only, no terms in repo · EPG Share, EPGTalk, iptv-epg.org, XMLTV France: **none in repo** | Repo text 20 Nov 2026; terms NOT READ | Owner to decide the private-feed use for each guide. No public programme text without written permission. | EPG sources on Sources & API keys: each guide is off until ticked. Private feed toggle on Publishing. |

---

### 4a. Guide files for the owner's TVs (private feed only, since 0.3.70)

Terms read on 1 January 2027. "Nothing found" is not permission. A guide that is not listed here is not used.

| Guide | What its publisher says | Used in the private files |
|---|---|---|
| EPGTalk (all files) | "Personal use is free"; republishing is not permitted without written permission | **No** |
| EPG Share | Free EPG "for LEGAL use only"; nothing found on passing listings on | Yes, except Spain and France (unreliable times) |
| Freeview-EPG (dp247) | GPLv3 code; describes personal use; nothing found against it | Yes |
| M3UPT | MIT licence for its code; nothing about listings | Yes |
| farleyflex, dobleM | Nothing found | Yes |
| i.mjh.nz, the French and Arabic grab, iptv-epg.org | No terms to read at the data address | Yes, except iptv-epg.org Spain and France. The Pluto TV, Samsung TV Plus, Plex and Roku files are left out: they list the platform's own channels, and on 2 January 2027 the platforms mostly ran different programmes under one name. One exception since 0.3.74: Sky Sports Stories, which exists only on Samsung TV Plus |

America's local stations (since 0.3.74) come from one more file of EPG Share, `epg_ripper_US_LOCALS1`, whose site was read again on 2 January 2027: same publisher, same wording, same owner decision (private family use, not a licence). EPGTalk also has local stations and stays unused. Its own switch is `publish_us_stations`.

The file of adult stations (`guide_supplement:ADULT`, since 0.3.71) uses the same guides under the same owner decision: private family use, not a licence. No source was added for it. Its own switch is `publish_adult_guide`.

Kill switch: "Fill gaps in the TVs' guide" on Scheduler (`publish_guide_supplement`), or the private feed's own switch.

---

## 5. Scores

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| All sports sources | **Not yet published.** The published event schema has no score field (`feed.EVENT_FIELDS`), and the live asset carries no scores (`feed.py`). | Not published | Not applicable | Not applicable | 20 Nov 2026 (code check) | Before any score is added, record the source's display and redistribution terms in this file, and add a row here. | Not applicable (no code path). |

---

## 6. Team crest references

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| TheSportsDB (crests, used by B1G today) | **Not yet published by SportsLiveInfo.** No crest or badge field exists in the feed. B1G caches crests on each device (SOURCE_REGISTRY, B1G table). | Not published | NOT RECORDED. Repo says "do not redistribute artwork" | https://api.thesportsdb.com/docs_terms_of_use.php | Repo text 20 Nov 2026; terms NOT READ | Read artwork terms before any crest reference is published. | Not applicable in SportsLiveInfo. |
| API-Sports (crest and competition logo ids) | References only (`<product>/teams/<id>`, `<product>/leagues/<id>`); the TV fetches the picture. Since 0.3.53 also from a table of ids this feed already published (`crest_seed.json`) | Public and private | Owner statement of 20 Nov 2026. API-Sports' terms (sent by the owner on 23 Dec 2026): logos are "provided solely for identification and descriptive purposes"; it owns none of them and other rights may apply | https://api-sports.io/terms | 23 Dec 2026 | None for the owner's own TVs. | `publish_crest_refs` |

**Cricket franchises (Big Bash, The Hundred, IPL): owner to decide, nothing is published (24 Dec 2026).** API-Sports has no cricket. Two sources already in use might give a badge reference: **TheSportsDB** names a team badge in its team and event answers; its terms are not read, and the repository says "do not redistribute artwork". **CricketData.org** may offer a team image (not checked); its terms limit the material to personal, non-commercial use and forbid copying or distribution without written consent (checked 2 Dec 2026). Neither was requested or tested for this. The least risky choice is TheSportsDB, in the private feed only, after its artwork terms are read.

---

## 7. Standings

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| football-data.org (standings, 9 competitions) | League tables as the optional `standings:<competition_id>` assets (`sli.standings/1`): positions, team names, played/won/drawn/lost, goals, points, form. Contract §4.6. | Public feed and private feed, on by default (config `publish_standings`) | **Owner statement, 20 Nov 2026: rights are permitted for this app's use** (instruction to the implementing agent; not a supplier licence and not a written terms record). Terms themselves NOT READ | https://www.football-data.org/coverage and https://www.football-data.org/pricing | Code check 20 Nov 2026; terms NOT READ | Read and record the display and redistribution terms (checklist item 3) and confirm the attribution wording the feed carries: "Football data provided by the Football-Data.org API". | Ingress → Scheduler → League tables (**Publish league tables**), or config `publish_standings` false. The next feed has no standings assets, capability or `rights.standings`. |
| API-Sports standings | The same asset, only for a competition football-data.org could not supply completely | Same as above, only when `standings_api_sports` is true (**off by default**) | NOT RECORDED. Same unrecorded API-Sports terms as section 1. The owner statement above covers this app's use, but the API-Sports switch stays off until the owner turns it on | https://api-sports.io/ (homepage only) | Code check 20 Nov 2026; terms NOT READ | Read the API-Sports terms first (checklist item 1). | Ingress → Scheduler → League tables (**Also use API-Sports**), or config `standings_api_sports` false. |
| TheSportsDB, ESPN, Pulselive, Highlightly (B1G on-device standings) | **Never published by SportsLiveInfo.** B1G reads these on the device today; the goal is to replace them with the feed's standings. | Not published | NOT RECORDED | https://api.thesportsdb.com/docs_terms_of_use.php | Repo text 20 Nov 2026; terms NOT READ | None for SportsLiveInfo. | Not applicable. |

---

## 8. Channel identity metadata (published today)

Not on the list in the brief, but it is published now, so it belongs here.

| Source | What we publish | Publication channel | Recorded permission | Terms URL (in repo) | Date checked | Owner action needed | Kill-switch location |
|---|---|---|---|---|---|---|---|
| Channel dictionary (iptv-org database) and `guide_map` (what each guide channel is) | Canonical channel ids, aliases and `guide_map` (`sli.guide-map/1`). Published once any sport is approved (audit O4, not yet fixed). | Public feed (when any source is approved). Private feed. | Licence stated in code: "Channel dictionary from the iptv-org database", Unlicense (public domain). This is a licence statement, not a permission from the guides | None in repo for iptv-org | Repo text 20 Nov 2026 | Confirm `guide_map` carries no guide channel names or programme text. Audit O4 asks for a per-guide public-metadata approval. | Publishing tab: approvals (no approvals means no `guide_map`). |

---

## Owner checklist (read the terms; record each decision)

The cloud session could not read these. Read each page, then fill in the decision. Do not publish any row above as "Public feed" until its decision is recorded.

| # | Item | What to read | Questions to answer | Decision (owner) | Date |
|---|---|---|---|---|---|
| 1 | API-Sports | https://api-sports.io/ and the account terms (the repo has no terms page) | Display in an app; caching duration; redistribution of data; redistribution of media (logos and images); free-plan limits | | |
| 2 | TheSportsDB | https://api.thesportsdb.com/docs_terms_of_use.php | Repo note: app-store publication requires a paid subscriber; does a public feed or a shipped app need a paid key? Artwork rights. | | |
| 3 | football-data.org | https://www.football-data.org/coverage and https://www.football-data.org/pricing | Display and redistribution; attribution wording; free-plan delay | | |
| 4 | Jolpica-F1 (CC BY-NC-SA 4.0) | https://github.com/jolpica/jolpica-f1/blob/main/TERMS.md | Non-commercial and share-alike: is a public feed in scope? | | |
| 5 | EPG guides | Section 4 URLs; EPGTalk, EPG Share, iptv-epg.org, XMLTV France have no terms in repo | Private-feed personal use only? Any guide that permits neither | | |
| 6 | Publication approvals | Home Assistant App, Publishing tab, `approval_log` | Which sources are approved today, and does a written record exist outside this repo? | | |

**Decision record (fill in):** Approved for public feed: ____ · Approved for private feed only: ____ · Not approved: ____ · Recorded by: ____ · Date: ____

---

## 6a. Conflicts found in the repository (not changed here)

- **Broadcast candidates.** [FEED_CONTRACT_SLI_V1.md](FEED_CONTRACT_SLI_V1.md) §3 says `rights.broadcast_candidates: not_published`. `feed.py` publishes `channel_links_published_unverified` in the public manifest (D8). The feed contract and code disagree; the owner should decide which is correct.
- **Repository visibility.** [LICENSING_AND_HOSTING.md](LICENSING_AND_HOSTING.md) describes Actions-minutes billing for a private repository. The App source repository is public (see [CLAUDE.md](../CLAUDE.md)), so that billing note needs an owner check.
- **Ownership split.** [CLAUDE.md](../CLAUDE.md) "Your workstream" still assigns work to Codex. This was not changed here because it is a binding working rule.
- **Jolpica.** The public manifest attributes CC BY-NC-SA 4.0 data when `jolpica` is approved (`feed.ATTRIBUTION`). See item 4 above.

## What this page does not do

- It changes no publication setting, approval, key or feed.
- It does not decide any licence question. Those decisions belong to the owner.
- It does not replace the provider terms.
