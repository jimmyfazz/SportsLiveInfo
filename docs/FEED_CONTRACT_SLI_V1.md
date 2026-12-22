# SportsLiveInfo public feed contract — format `sli/1`

> **Current documentation context — reviewed 21 November 2026.** SportsLiveInfo 0.3.28 (657 tests pass) implements this contract. Current source/test evidence and open deployment gates are centralized in CURRENT_STATUS; historical version receipts elsewhere are not current pass claims.
> **Repository roles:** [SportsLiveInfo](https://github.com/jimmyfazz/SportsLiveInfo) is the public App source and installation repository; [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is PUBLIC daily data only. [Current status and evidence](CURRENT_STATUS.md).

**Status:** 0.3.38 (`sli/1.7` with scores; `sli/1.6` without) is the released source baseline. This branch adds an opt-in browse foundation as `sli/1.8`; `publish_sports_browse` defaults false pending receiver compatibility acceptance. It is not a release or deployment. KIPTV/B1G device acceptance remains unverified.
**Current minor version: `sli/1.8` when browse publication is explicitly enabled; otherwise `sli/1.7` with score sources approved, or `sli/1.6` without scores.** 1.6 added honest live state, an optional `live` asset, tiered day assets and guide-corroborated broadcast links (§4.2); 1.7 adds scores (§4.4); 1.8 adds the optional sports catalogue and all-candidate day browse assets (§4.7). Later additive fields without a minor bump: history and display state (§4.5), standings, channel hints, event metadata and `feature_rank`, asset parts (§2.1), `refresh.collected_at` (§3), and published-window/detail coverage (§3). Browse capabilities/assets and participant/competition IDs appear only when `publish_sports_browse` is enabled.
**Supersedes** the proposed layout in `FEED_CONTRACTS_AND_PUBLICATION.md` §3 for asset paths and versioning. The rights, state-machine and safety rules there remain in force.

---

## 1. Goal

**Design goal:** a compatible data-driven B1G reader should receive added events, taxonomy entries and identity metadata without a new release. New capabilities, programme-supplement rendering, unsupported rules and breaking changes can require reader updates. This is a contract goal, not tested device behavior:

1. **Everything a TV needs to classify, label, order and match is data in the feed**, not code in B1G. That covers sports, competitions, national rows, tags, live-state rules, priority groups, the channel registry, normalisation rules, families, the guide catalogue and the display policy.
2. **Compatibility rules are strict.** Minor versions only add things; readers ignore what they don't know and fall back safely for unknown values.
3. **Time-relative state is computed on the TV.** A cached schedule can support an explicitly qualified time estimate later; stale provider live status is not proof of actual play.
4. **Assets are content-addressed.** Unchanged assets keep their URL, so TVs download only what changed and can cache immutably.
5. **Publication is atomic.** One Git commit adds all new assets plus the manifest, so the Git tree changes consistently. Raw/Pages caching may still delay individual files; readers must verify every asset and retain last-good.

## 2. Layout (feed repository, served via GitHub Pages or raw)

```
v1/head.json                          tiny always-current pointer {feed, format, revision, generated_at, manifest}; poll/ETag this, then fetch the manifest only when revision changes (optional, additive)
v1/manifest.json                      latest manifest (mutable; the authoritative pointer — poll this if not using head.json)
v1/manifests/<revision>.json          last 10 manifests (history, rollback, slow TVs)
v1/assets/<kind>/<sha256[:24]>.json   immutable, content-addressed assets
```

`v1/head.json` and `v1/manifest.json` are the two mutable paths; everything under `v1/manifests/` and `v1/assets/` is immutable. `head.json` is a convenience pointer only — it lists no assets and carries no data; a reader may ignore it and poll the manifest directly.

| Asset kind | Schema | Required | Purpose |
|---|---|---|---|
| `taxonomy` | `sli.taxonomy/1` | yes | Sports (label, order, typical minutes, B1G priority group), 127+ competitions, national rows (England, England Women, home nations, U21), tags, live states, precisions, live-state rule |
| `channels` | `sli.channels/1` | yes | Canonical services per market with names, exact source tvg-id crosswalk (farleyflex), normalisation spec, 41+ lineup families, matching precedence and gates, guide catalogue (URLs, market, upstream family, verified flag) |
| `events:YYYY-MM-DD` ×8 | `sli.events-day/1` | today yes, others no | De-duplicated, classified events for each Europe/London day (today + 7), field whitelist. Since 1.6 only tier `core` |
| `events:<window.history_from>` (optional, since SportsLiveInfo 0.3.25, capability `event_history`) | `sli.events-day/1` | no | Yesterday (the London day before `window.from`): that day's core events with their last known status (finished, final score when approved and known) and channel links, for replay detection. Never part of `today`. Manifest entry carries `history: true` (§4.5) |
| `events_extra:YYYY-MM-DD` (since 1.6, capability `event_tiers`) | `sli.events-day/1` | no | The long tail (tier `extra`, mostly low-tier football abroad) for days that have any. Readers that ignore unknown kinds simply do not show it |
| `live` (since 1.6, capability `live_status`) | `sli.live/1` | no | Status observations from the live-status lane since the last full feed: `{id, status_normalized, status_observed_at}` per event. Present only when there are such observations |
| `today` | `sli.today/1` | yes | Default grouping (sport → competition → event ids), featured ids for today (since 1.6: core events only; now the top 10 by `feature_rank`, §4.3), `ordered_event_ids`, `today_extra_ids` |
| `standings:<competition_id>` (optional, capability `standings`, §4.6) | `sli.standings/1` | no | The current league table of one competition (six B1G leagues plus Championship, Eredivisie, Primeira Liga): season, groups of rows, `table_complete`, `expected_teams`, `observed_at`, `source`. One small asset per competition (about 4.5 KB for 20 teams). Present only while `publish_standings` is on and a table was read within 7 days |
| `health` | `sli.health/1` | no | Source states and guide coverage per family, measured on the HA host. Optional `asset_budget` while an asset is at 80% of the size cap (§2.1) |
| `channel_hints` (S2, capability `channel_hints`) | `sli.channel-hints/1` | no | Channel sports class and tier, per-sport broadcaster order and competition rights-holder prior (§4.3). Replaces B1G's keyword tiers when present |
| `identity` (since 1.1, capability `channel_identity`) | `sli.identity/1` | no | **Channel identity graph.** Guide channels linked across guides because they show the same programmes at the same times and their names agree apart from decoration. Members `{source_id, channel_id}` per service; `timeshifts` (+1/+2 channels with their base channel); `sources` with guide URLs. Channel ids and names only, never programme data. Generated `<mk>.auto.*` ids are join keys valid within one revision; curated ids are stable |

JSON is UTF-8, compact, keys sorted. The SHA-256 in the manifest covers the exact bytes. No asset exceeds 8 MiB (B1G's `MAX_ASSET_BYTES`; deployed TVs refuse anything larger, so SportsLiveInfo stays under it even if a newer B1G accepts more). A required asset above the cap stops the build. The two big optional documents are published as parts instead of being dropped, see §2.1. Any other optional asset above the cap is left out and named in `notices`.

### 2.1 Size budget and asset parts (since the 0.3.25 line, additive)

- **Alert at 80%.** When any asset reaches 80% of the 8 MiB cap the manifest `notices` say so ("Asset dictionary is 87% of the 8 MiB reader limit"), the `health` asset gains an optional `asset_budget` object, and the App raises a Home Assistant notification. Nothing is dropped at that point.
- **Dictionary.** While `dictionary` fits in one asset it is published exactly as before (kind `dictionary`). When it does not (the owner switched on world regions: 11 to 33 MB), it is published as parts, each a complete `sli.dictionary/1` document (same rules, aliases and tables) whose `channels` are one slice, each under the cap and cut at 75% of it: `dictionary:uk-eu` (UK, Europe and any home country outside the opted-in regions), `dictionary:world-<region>` for each opted-in region (`north_america`, `latin_america_caribbean`, `middle_east_north_africa`, `south_asia`, `africa`, `asia_pacific`), and `-2`, `-3` ... for a group that needs more than one part. Each manifest asset entry carries `part` (`id`, `index`, `of`, `merge`) and each document a `part` object. Capability `channel_dictionary_parts`. **A reader concatenates the `channels` of every `dictionary` or `dictionary:*` asset.** When the UK/Europe group fits in one part, the old kind `dictionary` is also listed and points to the same file (same sha256 and path, no extra storage), so a deployed TV that knows only `dictionary` keeps the UK/Europe dictionary it had.
- **Guide map.** Same rule for `guide_map` over the cap: `guide_map:<n>` parts (guides are never split); a reader unions `guides` and `service_aliases` across parts. Capability `guide_map_parts`.
- Readers that ignore unknown kinds see no change; a part never exceeds 8 MiB, so no deployed TV needs an update.

## 3. Manifest essentials

- `format_major` / `format_minor`, and `compatibility`: `reader_major`, `unknown_fields: ignore`, `unknown_assets: ignore`, `unknown_enum_fallback`, `on_major_mismatch`.
- `revision` is a hash of the asset hashes, so it is stable when data is unchanged. `previous_revision` is also given.
- `refresh`: `reader_poll_minutes` (30), `stale_after_hours` (30), `expires_at` (+48 h), `expected_interval_minutes` (from the HA schedule).
- `refresh.collected_at` (optional, since 0.3.26) and `refresh.collected_at_expected` (text): when the sports collection behind the day assets last completed. `generated_at` and `expires_at` are renewed by every publish, including a live-lane publish that changes only statuses, so a stalled collection looks fresh by them. `collected_at` is not renewed by a live-lane publish and is not changed by a rollback. A reader may show "collection stale" when `collected_at` is older than `expected_interval_minutes` plus a grace (suggested 2 h); absent means unknown, so fall back to `generated_at`. The `health` asset carries the same value as `collected_at`. B1G does not read it yet.
- `capabilities`: readers may only rely on features listed here. New features add a capability string.
- `coverage`: legacy `events`, `by_sport` and `tiers` keep selected-snapshot scope. Since capability `published_window_coverage`, `coverage.published_window` separately counts rows in listed daily core/extra event assets for the manifest window, plus history rows separately, per-day counts, and standings competition IDs. It excludes the `today` ID index and live overlay. This is the count to use when comparing what a reader can actually load.
- Since capability `standings_summary`, `coverage.published_window.standings_tables` lists compact metadata for each standings asset (season, source, observed time, row/expected team counts, completeness and group count). The actual table rows remain in `standings:<competition_id>` assets; the summary does not duplicate them.
- Since capability `event_detail_coverage`, `coverage.published_window.details_by_sport` counts published event rows carrying each non-empty detail field (participants, participant IDs/crests, competition logo, score, venue, round/stage, broadcast links, PPV and session), plus live and live-score rows. A zero is an absence from the published event rows only; it does **not** establish upstream unavailability. These are coverage measurements, not detailed event payloads.
- Since capability `event_source_coverage`, `coverage.published_window.source_rows` counts published row appearances per contributing source and sport, and `multi_source_rows` counts merged rows with multiple contributors. Source counts are non-additive because a merged event appears under each contributor. They indicate event contribution only; they do not claim that merged detail fields came from each listed source.
- Existing `coverage` counts also include `today` (core), corroborated fixtures, verified broadcasts, and known sports/competitions/services/families. Since 1.6 it includes `tiers` (`core`, `extra`), `today_extra` and `guide_corroborated_broadcasts`.
- Since 1.6, `compatibility` also carries `live_state_rule`, `live_overlay_rule` and `tier_rule` (§4.2).
- `compatibility.published_window_coverage_rule`, `event_detail_coverage_rule`, `event_source_coverage_rule` and `standings_coverage_rule` define the optional coverage scope and the meaning of field/source appearance counts; readers that do not recognize them ignore them.
- Since 1.7 (only while a source is approved for scores) the manifest also carries `capabilities: scores`, `compatibility.scores` and `rights.scores.approved_sources` (§4.4).
- Optional `standings` assets add the capability `standings`, `compatibility.standings` and `rights.standings` (§4.6); the format minor does not change.
- `rights`: approved and omitted sources, `epg_programmes: not_published`, `broadcast_candidates: not_published`, and the attribution lines the TV must display (ODbL, CC BY-NC-SA…).
- Since 0.3.25 `window.history_from`, `compatibility.display_state_rule`, `history_rule`, `time_precision_rule`, `starting_soon_minutes`, and capabilities `event_history` and `display_state` (§4.5). All optional; `min_reader_minor` is unchanged.
- `display_policy`: default 10 body cards plus a pinned PPV card, featured tags. User settings on the TV always override.

## 4. Compatibility rules (binding on both sides)

| Change in SportsLiveInfo | Version impact | B1G reader behaviour |
|---|---|---|
| New events, sources, days of data, corrections | none (new revision) | Automatic |
| New sport / competition / national row / tag | none (taxonomy data) | Automatic. Shown with feed labels and order; new `b1g_priority_group` appended to the user's sport order |
| New channel service, name variant, market, crosswalk id, family | none (channels data) | Automatic for matching suggestions; user manual mappings and hidden channels still win |
| New guide in the catalogue | none | Automatic. Listed as user-selectable with HA-measured coverage; never auto-loaded (`automatic_fallback: false`) |
| New optional field on an existing object | minor +1 | Ignored by old readers; used by readers that know it |
| New asset kind | minor +1 + capability | Ignored by old readers |
| New enum value (status, precision, live state) | minor +1 | Old readers use `unknown_enum_fallback` |
| Removing or renaming a field, or changing meaning or units | **major +1** | Old readers keep the last good feed and show "update B1G"; publish v1 and v2 in parallel during migration |

SportsLiveInfo **must not** make a breaking change inside `v1/`. A future `v2/` lives beside `v1/` until all TVs are updated.

| `dictionary` (since 1.2, capability `channel_dictionary`) | `sli.dictionary/1` | no | **UK and Europe channel dictionary** from the public-domain iptv-org database (when the owner enables it), plus any **optional world regions** the owner switched on (`regions`, since 0.3.18): channel id, name, alternative names, country, network, owners, categories, website, launched, closed/replaced_by, and feeds (regional/HD/+1) with broadcast-area countries. Includes `market_countries`, `bare_market_codes`, `group_markets`, `country_tags`, `aliases`, `language_variants` and lookup `rules` |

| `guide_map` (since 1.5, capability `guide_map`) | `sli.guide-map/1` | no | For every guide enabled on the SLI host: each guide channel's `id`, `name`, the `service` it is (SLI service id or dictionary id) with `method`, and `programmes_7d`. Ids, names and counts only. Optional `service_aliases` (dictionary id → SLI service id). B1G uses it to pick the guide channel for an identified provider channel (reference: `coverage.choose_guide_channels`). |

**The complete order of work for B1G is in [B1G channel and guide reconciliation — authoritative specification](B1G_CHANNEL_AND_GUIDE_RECONCILIATION_SPEC.md).**

### 4.0 Using the dictionary (B1G reader)

1. Determine the channel's market from the provider category (e.g. "UK |" → GB, "INT \| France" → FR) or from its name prefix ("|NO|" → NO). World markets (only present when the owner enabled the region): US, CA, AU, NZ, IN, PK, BD, NP, IR, VN, PH, and the multi-country **group markets** MENA, AFRICA, CARIB, LATAM, KU (Kurdish) for provider sections that mix countries.
2. Compute `market_key(name, market)`: the published normalisation after removing, once, a bare code equal to the market ("US Example", "Carib (FLOW) Example"), leading provider market/platform tags ("|SENEGAL| ", "IN-TM | ", "EG: ", "JOYN DE: ", "DE ||VIP| ", "Shahid | "), leading bracket tags in world markets ("(MX) (IZ) "), the LATAM platform word "Claro " and trailing platform marks ("(FL)", "(C)", "|TN|"). Bare codes of *other* markets are never removed ("Al Jazeera" in an Albanian list).
3. **Group markets:** a leading tag naming a country (`country_tags`, or a two-letter code in `market_countries[market]`) restricts every step to that country ("|NIGERIA| AIT" is Nigeria's AIT). Without a tag, each lookup method pools all the market's countries, so a name found in two countries is ambiguous.
4. Look up, in order:
   - exact normalised name, alternative name, or "base + feed" name of a channel in `market_countries[market]`, in list order (own country first), allowing a no-spaces fallback;
   - then decoration-only equality;
   - then channels whose feeds broadcast into those countries.
   Cyrillic and Greek names and alternative names are also indexed in Latin script (published transliteration: Cyrillic per-letter with ya/ia, yu/iu, kh/h variants; Greek both look-alike letters "EPT" and sound "ERT").
5. Only when nothing is found, the fallbacks in `rules.fallbacks`, in order:
   - aliases;
   - singular/plural;
   - the sport word in its other spellings (sport/sports/spor);
   - language variant;
   - the market's own numbered channel ("beIN Sports 1" → "beIN Sports 1 Turk" in TR). This is also preferred whenever a numbered name is otherwise found only as a foreign channel broadcasting into the market;
   - a closed channel's live successor (below);
   - a trailing code of the channel's own market ("ZDF HD DE");
   - an implied first number ("Diema Sport 1" = "Diema Sport" when "Diema Sport 2" exists).

   When candidates differ only by a 4K/UHD version and the provider name has no 4K/UHD marker, the plain channel is chosen. In US/CA/CARIB a **station callsign** in brackets ("NBC 5 (KXXX) City") matches feeds named after it; when several networks share the callsign, the one named in the provider name wins (`rules.callsign`).
6. One channel id is **high** confidence. Several ids are **ambiguous**: never apply them automatically.
7. Precedence: below user manual mappings, provider tvg-id exact and `channels.source_crosswalk`.
8. A resolved id may select a guide whose channel id equals it (many guides use these ids), or link through `identity` members.
9. **Closed channels** never supply their own guide. Since 0.3.18 a name whose closed channel(s) all name the same live successor (`replaced_by`, followed up to three times) resolves to that successor with method `replaced_by` ("FOX" in a Turkish list → NOW; "C More Hits" → TV4 Hits): the provider stream now carries it. Closures without a live successor are only explained.
10. For channels without any guide, `name`, `network`, `categories` and `website` may be shown as an information card.
11. Attribution "Channel dictionary from the iptv-org database" (Unlicense) is listed in `rights.attribution`.

### 4.0a US/Canadian local stations (B1G guide-name fallback)

A local station with no id match uses `guide.local_station_key`:
- the lineup name ("US NBC 5 (KXYZ) City") gives (network, city);
- it matches a guide channel named "NETWORK City" or "US - NETWORK City" (EPGTalk US local and US guides).

"News" streams ("US - ABC News City") are different channels and never match. Only one guide channel per (network, city) counts. Measured: about 380 of the owner's 1,847 otherwise guideless local stations.

### 4.0b Event-slot channels (B1G, on the TV only)

Numbered event channels whose name announces the programme are matched on the TV; their names are local lineup data and are never uploaded. Examples: "EPL 05 | Home vs Away (Sat 17:30 UK)", "DAZN 52: League| Home vs. Away| Sat 18 Oct 12:30 PM", "NFL 01: 8:15PM Away @ Home".

The reference is `sportsliveinfo/src/sportsliveinfo/event_slots.py`. B1G must reproduce `schemas/fixtures/sli-v1/slot-cases.json` exactly.

1. **`parse_slot(name, now, default_tz)`** reads, in order:
   - the slot label, leading ("EPL 05 |") or trailing (":NBA  04");
   - the start time;
   - the fixture ("vs", "v", "@", lower-case "x");
   - the competition text.

   Time formats, in order:
   - ISO, including `start:`… which is UTC;
   - day + date + month;
   - month + day;
   - numeric date (UK "21/07" is understood);
   - weekday + time;
   - time alone.

   Time zones:
   - A zone word sets the zone (UK, GMT, ET, CET…), including "// UK Sat …" before a second "// ET …" copy, which is ignored.
   - Otherwise the section's default applies: US/CA sections America/New_York, all others Europe/London.

   Names that are channels, not fixtures, give no result: "V Sport 1", "X Premium", "CA V Montreal".
2. **`match_slot(parsed, events, now)`** links the slot to exactly one SportsLiveInfo event:
   - Both sides must match (either order), ignoring bracketed country codes.
   - With a full date and time, the start must be within 3 hours.
   - With a clock time alone, it must be the same time of day (±30 min) between 4 hours ago and 36 hours ahead. Two meetings of the same teams then stay unresolved.
   - Without a time, the event must fall in that window.
   - Otherwise, no link.
3. **What the TV shows for a slot channel:**
   - With a link: one guide entry, the event's title and time, plus its sport and competition from the feed.
   - Without a link: the parsed fixture and time, marked "from the channel name".
   - Never a "Live" state from the name alone.

### 4.1 Using the identity graph (B1G reader)

The identity graph lets a provider tvg-id from one guide family use another guide's rows for the same channel:
1. Precedence is unchanged: user manual mapping, then the provider tvg-id in the source being read, then `channels.source_crosswalk`.
2. **New step after these:** if the provider tvg-id (or the curated id resolved for the channel) is a member `channel_id` of an `identity.channels[]` entry, any other member in a loaded guide may supply rows. The reader picks the member whose guide has rows in the window, in the user's source order.
3. `timeshifts[]`: a channel listed here may show its `base` channel's rows shifted by `offset_minutes`, labelled as timeshifted. Never the reverse.
4. Never use a generated `*.auto.*` id as a stored key, because it may change between revisions. Store the provider tvg-id and source instead.

The merge rules are published inside the asset (`rules`): identity tokens (+1/+2, plus/Sports+, numbers, regions including ROI and Channel Islands, languages) must be equal, names must agree apart from decoration, and schedules must agree for at least 50 % of comparable slots. Pairs whose schedules agree but whose names differ are **never** published; they wait for owner review in the Home Assistant app.

### 4.2 Format 1.6: live state, tiers and corroborated links (since SportsLiveInfo 0.3.23)

**Honest live state.** Every event has `status_observed_at` (ISO-8601 UTC ending in `Z`): when its `status_normalized` was last read from its source(s). Events with a start time that is not date-only also have `expected_end_utc`: the start plus the typical duration (football and rugby 2 h, tennis 3 h, cricket T20 4 h / ODI 8 h / Test day 7 h 30, F1 race 2 h 30, golf round 6 h, darts and snooker session 4 h, boxing card 4 h, basketball 2 h 30, ice hockey 2 h 45, NFL and baseball 3 h 30, otherwise 3 h). When a source gives the event's own end time (OpenF1 sessions), that end is used. The manifest rule (`compatibility.live_state_rule`) is:

> status_normalized == 'live' is trusted only when status_observed_at is at most 70 minutes old AND start_utc <= now <= expected_end_utc + 30 minutes. Otherwise treat it as unknown and fall back to the clock (start..expected_end) shown as 'should be on now', never 'LIVE'.

A cricket Test split into day records has only the day in play `live`; later days are `scheduled` and earlier days `finished` (that day's play). When sources disagree, a merged event takes the most advanced status (finished, postponed or cancelled, then live, then scheduled), then the most recently observed.

**Live asset.** The live-status lane on the SportsLiveInfo host reads the API-Sports live boards (`fixtures?live=all` for football, `games?live=all` for the other team-sport products; not MMA) at most every 30 minutes (15 until 0.3.32), and only while the collected feed has an event between its start and expected end (the cadence applies only while events are in play; outside play the lane makes no provider call, stays quiet 3 minutes either side of a scheduled refresh, and only expires stale statuses). A stored `live` that has not been re-confirmed within 70 minutes (45 until 0.3.32) is downgraded to `unknown` without a provider call and the lane republishes, and `live` asset rows whose `live_until_utc` has passed are omitted when the feed is built. The manifest declares this in the optional `refresh.live_lane` (`enabled`, `interval_minutes` 30, `active_only_while_events_in_play`, `quiet_slots_guard_minutes` 3, `last_run_utc`) and `refresh.live_stale_after_minutes` (70); readers that ignore them are unaffected and `min_reader_minor` is unchanged. Automatic publication is refused (the previous feed stays live) when the new feed has more than 20 % fewer published events, on the days that are today or later in both feeds, or (while the window has not moved to a new day) fewer guide-corroborated bindings than the last published one; a manual publish overrides. A publication that fails on a network error or a GitHub server error is retried (0.3.33). It uses at most 40 calls a day per product, counted in that product's own daily quota, and keeps 20 calls for the scheduled refreshes; provider back-off and learned plan dates apply. An event that leaves the live board becomes `unknown`, never `finished`. When a status changes, or play in progress is confirmed (an unchanged `live` status is re-stamped at each lane pass, every 30 minutes since 0.3.32, so a reader polling every 15 minutes through a 5 minute CDN cache always holds a status younger than the 70 minute limit; no extra provider call, about two live commits an hour while events are in play), the feed gains or updates the `live` asset; with automatic publishing on, a commit then uploads only that asset and the manifests. Readers overlay it on the day assets by `id` when its `status_observed_at` is newer. A feed older than 70 minutes never makes anything "LIVE". No programme data. Scores are carried only under the opt-in rule in §4.4 and are absent from every feed unless the owner approved a source for scores.

**Not carried (20 Nov 2026).** Professional wrestling (WWE, WWF, AEW, NXT, TNA) and sumo are removed at collection and again at feed build: they appear in no asset. **Tennis rows without a final status** (`live`, `finished`, `postponed` and `cancelled` excepted) are omitted from every asset once the collection time is past `expected_end_utc` + 30 minutes; the feed never publishes `finished` for them without evidence.

**Tiers.** Every event has `tier`. `core`: named taxonomy competitions (including the NFL, NBA, NHL and MLB), national-team categories, featured tags (`display_policy.featured_tags`, including `ppv`), the main non-football sports (motorsport, rugby union and league, cricket, tennis, golf, darts, snooker, boxing, MMA, horse racing), and football leagues and cups of England, Scotland, Wales, Northern Ireland, Ireland and France (youth competitions excepted). Tennis is core only for Grand Slams, the ATP/WTA main tour (250, 500, 1000, Finals), Davis Cup, Billie Jean King Cup, United Cup and the Olympics; ITF, Challenger, UTR, WTA 125, exhibition and unrecognised tours are `extra` (20 Nov 2026). Everything else is `extra`. `events:<date>` and `today` carry core only; `events_extra:<date>` carries the rest.

**Guide-corroborated links.** `broadcast_links[].status` is `guide_corroborated`, with `verification: independent_guides_v1`, when all of these hold: the strict title matcher found it (never the loose guide-listing matcher); the programme starts between kick-off − 60 min and + 20 min; the channel is a curated registry channel (not a dictionary-only id); and two or more independent guide families list it. Families come from `providers.EPG_FAMILY` after a lineage audit (15 Nov 2026): farleyflex is a mytelly.co.uk grab; Freeview-EPG (dp247) and every M3UPT file are built from Sky's own EPG and form one family; all EPGTalk files are Schedules Direct data; Matt Huisman's files are one family. Guides whose upstream could not be checked (EPG Share, IPTV-EPG.org, Fazzani/grab, dobleM) never count towards the two. `broadcast_verified` stays false: it is reserved for provider or official evidence. B1G binds a channel for Sports Today or "on now" only from `guide_corroborated` links or links with `confidence: high`; others are shown as "may be on <channel>". (Since S2 the published `binds` decides: see §4.3.)

### 4.3 SportsLiveInfo decides, readers follow (since SportsLiveInfo 0.3.24)

The owner's aim is that corrections and improvements are made once, in SportsLiveInfo, and reach every TV with the feed, with no B1G update. So decisions that B1G used to make itself are now published as data. All of it is additive; `sli/1.6` readers without these fields keep the §4.2 rules.

- **Link order.** `broadcast_links` are published best first, each with `rank` (1 = best), and the manifest says `compatibility.link_order: "best_first"`. The order is, in turn: guide-corroborated; a channel of the home market (GB); a curated registry channel before a dictionary-only id; more independent guide families, then more guides; high confidence; network before regional; then the channel id (case-insensitive tie-break). Readers keep the published order. (Before 0.3.24 links were sorted by channel id, so any capitalised dictionary id such as `VirginMediaTwo.ie` came before every curated id such as `gb.itv.one`.)
- **Binding.** Each link has `binds`: true when it may name the channel showing the event (Sports Today, "on now"); false means "may be on" only. Readers use it as published. **Rule since S2 (`binds_rule` "narrow", the default, published as `compatibility.binds_rule`):** `binds` = the link is `guide_corroborated`, **or** (identity confidence `high` **and** the channel is a curated registry channel **and** the channel's market is the owner's market or one of the event's home markets). The event's home markets are the owner's market (GB) plus the market of its competition country and of its national-team tags ("World" or unknown adds none). Each link therefore also carries the optional `home_market` boolean: true when the channel's market is in that set. Weak foreign guide listings no longer bind: `NBCUniverso.us` (dictionary id) for Bayern v Köln, `hk.bein.*` for a German third-tier match, `nz.sky.sport.*` for a European fixture are published with `binds: false` (still listed, still "may be on"). The old rule (`binds` = corroborated or confidence `high`) is `binds_rule: "legacy"`, a config kill switch that needs no TV update; narrow never binds a link that legacy would not. Dry run: the optional `health` asset carries `binds_dry_run` (links, binds under each rule, `true_to_false` per market and reason, a capped list of demoted event/channel ids) so the effect is visible before and after the switch. Readers that ignore `home_market` and `binds_rule` are unaffected.
- **Corroboration by the broadcaster's own EPG (S2).** `guide_corroborated` also holds, with `verification: "broadcaster_own_epg_v1"`, when the strict match, the kick-off window and the curated-channel conditions of §4.2 hold and the guide family that lists a channel is that broadcaster's own EPG: only `sky_epg` (Sky's own public EPG, lineage audit 15 Nov 2026) for `gb.sky.*` channels. It never covers another broadcaster's channel and guides of unverified lineage never qualify. Config `own_epg_corroboration` (default true) switches it off. A reader treats an unknown `verification` value like `independent_guides_v1`.
- **Rights-holder prior (S2, optional, off by default).** With config `rights_holder_prior` on, an event with no binding link may carry links with `status: "rights_holder_prior"` (confidence `medium`, `guides: 0`, `binds: false`, ranked after real links) naming the usual UK rights holders of its competition (`channel_hints.competition_rights`: Premier League, UEFA club competitions, F1). It is a prior, not evidence; there is none for a Saturday 14:30-15:30 UK Premier League kick-off (blackout), an unconfirmed start or a postponed event. Readers treat the unknown status as `guide_listed_unverified` and `binds` is false, so it is "may be on" at most.
- **Channel hints (S2, optional asset `channel_hints`, schema `sli.channel-hints/1`, capability `channel_hints`).** B1G's keyword tiers and `broadcasterRank` as data: per curated registry channel `sports_class` (`sports`, `general`, `news`, `other`), `tier` (1 sport specialist, 2 main channel of a general broadcaster, 3 secondary general, 4 news, 5 other), `broadcaster` and, for specialists, the `sports` they are the natural home of; `broadcaster_rank` (taxonomy sport id or `default` to broadcaster ids, best first, for the owner's market); and `competition_rights` (the prior above). Order of equally-bound links: sport affinity, then the broadcaster's index in `broadcaster_rank[sport]`, then published `rank`; never a corroborated link below an uncorroborated one. A dictionary-only channel has no entry (fall back to your own tiers). Absent asset: keep the old tiers.
- **Slot hint (S2, optional event field `slot_hint`, only on events with `broadcast_links`).** `{starts_from_utc, starts_to_utc, match}`: look in the provider guide for a programme that starts in that window (kick-off - 60 min to + 20 min, the corroboration window) and overlaps the event; `match` is `teams`, `session` (F1) or `tournament` (competition coverage, never a particular match). Absent when the start is unconfirmed or the event postponed. Derived from the event only, no guide data.
- **Health additions (S2, optional in `sli.health/1`).** `link_coverage`: `events`, `linked`, `corroborated` and `gaps` (the `broadcast_gap` reason to count: `time_unconfirmed`, `fixture_inactive`, `matching_channel_unmapped`, `fixture_title_unmatched`, `no_guide_data`, `outside_guide_dates`, `no_recognised_guide_slot`, `unknown`), overall and per tier. Counts only.
- **LIVE window.** An event whose `status_normalized` is `live` has `live_until_utc` = min(`status_observed_at` + `compatibility.live_max_age_minutes` (70 since 0.3.32), `expected_end_utc` + `compatibility.live_end_grace_minutes` (30)). `live` asset rows carry it too. Readers show LIVE only while `start_utc <= now < live_until_utc`; otherwise the clock decides "should be on now" as in §4.2.
- **Data, not code.** Channel identities (dictionary, `guide_map`, `service_aliases`), event selection and tiers, statuses and the fixtures themselves were already published data; a correction there reaches every TV on its next feed read (at most 30 minutes). Only a new kind of decision, or a change to the B1G matching algorithms themselves (dictionary resolver, event-slot parser), needs a B1G update.

- **Team crests (capability `team_crests`, additive, `min_reader_minor` unchanged).** SportsLiveInfo publishes crest *references*, never images; the TV fetches and caches the image itself and draws an on-device monogram whenever there is no usable crest.
  - Event field `participant_crests`: array index-aligned with `participants` (same length); each entry is `{"src":"apisports","ref":"<product>/teams/<id>"}` (for example `football/teams/42`, `rugby/teams/3`) or `null`. Absent when no side has a reference. A side is `null` when the merged sources disagree or the home/away orientation was uncertain: never a guessed crest.
  - Manifest `rights.crests` (always present): `sources.apisports = {enabled, url_template: "https://media.api-sports.io/{ref}.png", attribution, cache_days: 30}`, `device_lookup.thesportsdb = {enabled, attribution}` and `monogram_only`. This is the master kill switch: readers show a crest only when its source has `enabled: true`, otherwise a monogram; `monogram_only: true` means no crest of any kind. Switching crests off therefore needs no TV update.
  - The capability `team_crests` is listed only when `sources.apisports.enabled` is true. Fresh-install default: `publish_crest_refs` is true (owner statement 20 Nov 2026, see `docs/RIGHTS_RECORD.md`); a configuration saved before the key existed keeps it false. No `participant_crests` appear until an API-Sports source is in `publication_approvals` (empty by default). `publish_crest_refs` false is the kill switch.
  - Readers: use `url_template` with `{ref}` replaced; cache for `cache_days`; never mirror or re-host; show the attribution. football-data.org, Wikimedia and OpenLigaDB crests are not used.

**Metadata, ranking and ordering (additive, `min_reader_minor` unchanged; capabilities `taxonomy_icons`, `participant_metadata`, `feature_rank`, and when present `competition_logos`, `ppv_flag`, `f1_weekends`).** The rule stays *SLI decides, B1G follows the feed*: every field below is computed once in SportsLiveInfo (`metadata.py`) and a reader uses it as published; a reader that knows none of them keeps working, and a reader must never recompute a rank, a short name or an id differently from the feed.

- **Taxonomy asset.** Every `sports[]` entry has `icon_key` (a stable key; unknown keys use the generic icon) next to its existing `order`. `competitions[]` entries have `icon_key` only where an emblem exists. `default_sport_order` lists every `b1g_priority_group` a sport or competition can publish in the default display order (Football, Formula 1, Motorbike racing, Other motorsport, Rugby, Cricket, Tennis, Boxing, MMA, Golf, Darts, Snooker, Horse racing, Cycling, Athletics, Bowling, Esports, Basketball, American football, Ice hockey, Baseball, Handball, Volleyball, Australian rules football, Netball, Other sport). It includes the eight groups B1G has no built-in entry for (Horse racing, Handball, Volleyball, Esports, Bowling, Netball, Australian rules football, Other sport); the set equals the `b1g_priority_group` values in the same asset and a test fails if they drift. The user's own order always overrides it; unknown groups are appended. The same list is in `display_policy.sport_order`; `display_policy.featured_competition_ids` names the competitions to feature and `display_policy.ranking` carries the rule below.
- **`participants_short`** (existing field, now present for every event with participants): index-aligned with `participants`. A source's own short name is kept for that side (football-data.org, OpenLigaDB); otherwise it is derived deterministically: leading "The" and club affixes (FC, AFC, CF, RFC...) dropped, a published table for well-known clubs ("Manchester City" gives "Man City"), the surname for individual sports (tennis, boxing, MMA, darts, snooker, golf; doubles per player), else the name unchanged. Never empty ("TBC" stays "TBC").
- **`season`** (optional event field): short season label only when a source explicitly supplies a usable season value. Cross-calendar football seasons are rendered as `YYYY/YY`; single-year seasons retain the provider year. The field is omitted when no season is supplied; readers must not infer a competition season from an event date.
- **`participant_ids`** (optional): index-aligned with `participants`; `apisports:<product>:<team id>` (for example `apisports:football:42`) when a provider team id is known (including after a merge with an API-Sports record), otherwise `key:<normalised name>` built from the merge logic's identity tokens ("Arsenal FC" and "Arsenal" both give `key:arsenal`); `null` for a TBC side. Ids are opaque strings; a side moves from `key:` to the provider id when one becomes known, so do not parse them.
- **`competition_logo`** (optional, capability `competition_logos`): `{"src":"apisports","ref":"<product>/leagues/<id>"}`, present only when the provider payload already carries a league id (API-Sports football, rugby, basketball, hockey, NFL, baseball, handball, volleyball, AFL; the logo URL is ignored) and only while `rights.crests.sources.apisports.enabled` is true (same `publish_crest_refs` switch and `url_template`, `https://media.api-sports.io/{ref}.png`, as the team crests; switching crests off removes it from the next feed). References, never images; show nothing when absent. Merged fixtures take the reference of the same named competition from any contributor, never a guess.
- **`feature_rank`** (integer 0-100, every event): `clamp(0..100, sport_weight + competition_points + featured_competition + team_points + ppv + corroboration + link + session - penalties)`. `sport_weight` 0-20 (football 20; rugby union and motorsport 16; rugby, cricket, tennis, boxing 14; rugby league, golf, MMA, darts 12; snooker 10; basketball, American football, horse racing 8; athletics 7; ice hockey, cycling 6; baseball 5; everything else 3). `competition_points` = `max(0, 40 - category_priority)` for a named category (id not ending `.other`), else 0; +5 when `competition_id` is in `display_policy.featured_competition_ids`. `team_points`: the highest of `team:england`, `team:england_women`, `team:great_britain`, `team:lions` 20; `team:scotland`, `team:wales`, `team:northern_ireland`, `team:ireland` (and women's sides) 15; any other `team:*` 5. `ppv` tag +25. +5 when `corroboration` is 2 or more. +5 when a `broadcast_links` entry has `binds: true`, else +2 when there is any link. F1 sessions: race +10, qualifying or sprint +5, sprint qualifying +3, practice -10. Penalties: -10 when `start_precision` is `date_only` or `time_tbc`; -15 when `tier` is `extra`. The same text is `display_policy.ranking.rule`. Rank is not time-relative: it does not change as the day passes.
- **`today` ordering.** `ordered_event_ids`: every core event of today best first (`feature_rank` descending, then `start_utc`, then `id`). `featured_event_ids` is now the first `display_policy.featured_event_count` (10) of that list (before: every event with a featured tag, in start order); the tags still feed the rank, so England, home nations, Lions, Great Britain and PPV events rise to the top. `groups` is unchanged (sport and category order). A reader that follows `featured_event_ids` needs no change; one that used the tags itself should move to the feed's list.
- **Tags.** `tags` are published on every event that has them; the cause of "no tags" on the live feed could not be reproduced offline (the pipeline carried tags in every golden fixture), but nation detection only accepted an exact name ("England"). It now also accepts "England Rugby", "England XV", "England Men", "England Under 21", "Scotland (W)" and similar, while "Wales Bonner FC", "New England Revolution" and "England Rose" never match. Unmatched names produce no tag, never a guess.
- **PPV.** `ppv: true` and `ppv_label` (for example `UFC 330 PPV`, `Boxing PPV`) only on boxing and MMA events carrying the `ppv` tag; absent means not PPV. The `ppv` tag itself is unchanged (a title, competition or event type containing PPV, box office or pay per view).
- **Formula 1.** `session_label` (`Practice 1`, `Practice 2`, `Practice 3`, `Qualifying`, `Sprint`, `Sprint Qualifying`, `Race`) from `session`, and `weekend_id` shared by every session of a race weekend: `f1:<season>:<round>` from the Jolpica calendar (also when OpenF1 is the primary record of a merged session), else `f1:openf1:<meeting_key>`. The title is `<race> — <session label>`. Only for competition `motorsport.f1`.
- **Motorsport identifiers.** `circuit_id` is an optional provider circuit key carried only when explicitly supplied (Jolpica circuit ID or OpenF1 circuit key); it is not guessed from the venue name. F1 `round` and `season` are retained from the calendar source, while `weekend_id` remains the stable grouping key.
- **Extra tier.** Policy reviewed, not widened: youth, reserve and academy football (U15-U23, "Premier League 2", reserves, development) stays `extra` everywhere, including the UK, Ireland and France, unless it is a named taxonomy competition or a national side with a category. No event is ever dropped: extras remain in `events_extra:<date>` under the same ids they would have in `events:<date>`, and `today.today_extra_ids` lists today's extras best first with `today.today_extra_summary` = `{count, by_sport}`. Extras rank 15 below the equivalent core event.

Also in 0.3.24 (producer only, no reader change):

- listings that name a past year or season ("England v Samoa — Rugby World Cup 2023", "2023-24") are treated as repeats: never linked to a fixture and never guide-listed live events;
- free streaming (FAST) platform guides (Pluto TV, Samsung TV Plus, Plex, Roku) are identified by the curated registry only, never by a dictionary name match (Pluto's "Rugby Pass TV" was mapped to Premier Sports 1 Asia);
- rugby suffix words (`Rugby`, `RFC`, `RUFC`, `RLFC`, `RC`) are ignored when merging rugby fixtures across sources, so "Scotland Rugby vs Australia Rugby" (TheSportsDB) merges with "Scotland v Australia" (API-Sports).

### 4.4 Scores (format 1.7, capability `scores`; approval-gated, kill switch: `score_approvals` empty)

With `score_approvals` empty (the kill switch), the feed is byte-for-byte what it was before this section existed: no `score` field anywhere, no `scores` capability, no `compatibility.scores` or `rights.scores`, and the manifest still says `sli/1.6`. Scores are a separate right from fixture facts (§5): the owner approves each source on its own in `score_approvals` (Ingress → Publishing → Score approvals), after reading that source's terms. Fresh installs start with `api_sports` and `football_data` listed (owner statement 20 Nov 2026, see `docs/RIGHTS_RECORD.md`; supplier terms not independently verified).

**When approved sources exist** the manifest says `sli/1.7` (`min_reader_minor` stays 0: old readers ignore every new field), adds the capability `scores`, `compatibility.scores` = `{enabled: true, rule}` and `rights.scores.approved_sources` (the owner's list). **Kill switch:** remove every source from `score_approvals` and the next feed has none of these and no `score`; a reader must treat a missing `compatibility.scores` as scores off and show none, even from an older cached feed.

**The exact rule (also `compatibility.scores.rule`).** An event row (day assets) or a live-asset row may carry `score` = `{home: int, away: int, period: string|null, observed_at: ISO-8601 UTC "Z", source: string}`.

- `home` is the score of `participants[0]` and `away` of `participants[1]`, whatever their home or away role (a US "Away @ Home" listing is just participants in that order). SportsLiveInfo re-expresses each source's own home and away into the published event's participants order when sources merge, including when two sources name the sides in opposite order; if the pairing is not certain, or the event does not have exactly two participants, no score is published. A reader that cannot pair a score with exactly two participants ignores it.
- `period` is one of `1H`, `HT`, `2H`, `ET`, `PEN`, `FT`, `AET` (also "after overtime"), `Q1`-`Q4`, `P1`-`P3`, `OT`, or `null` (break times, baseball innings, volleyball sets and unknown codes). Unknown values are treated as `null`. For `PEN` the score is the score before the shootout. **There is no minute field.**
- Day assets (`events:<date>`, `events_extra:<date>`) carry the **final** score of a `finished` event only. The `live` asset carries the live score of an event whose status is `live` (show it only while LIVE holds under §4.3, never after `live_until_utc`) and the final score read after the event ended. A row's `score` is read in the same observation as its `status_observed_at`; an older score is never attached to a newer status.
- A score is absent when unknown, uncertain, not started, postponed, cancelled, abandoned, awarded or when two approved sources disagree about a final. Absent means unknown, never 0-0.
- `source` is the SportsLiveInfo source id and `observed_at` when SportsLiveInfo read it; readers show the score as provided and may credit the source.
- **Sports in v1:** football, rugby (union and league), basketball, ice hockey, American football, baseball, handball and AFL; volleyball as sets won. **Excluded:** tennis, cricket, golf, motorsport (F1), boxing, MMA and everything else.
- **Sources:** only API-Sports (live and final) and football-data.org (final scores of regular-time results only; wired but never approved by default). TheSportsDB, Jolpica, OpenF1 and all other sources are never eligible; the API-Sports MMA product carries no scores.
- **Cost and commits:** no extra provider calls (the live boards and the settle pass already return scores). With scores approved the live lane also republishes when a score changes, not only a status, subject to the same quiet-slot guard and the same regression gate. During play that is at most one commit per 15 minute pass (higher scoring sports can change every pass, roughly doubling live commits compared with the 30 minute status confirmation); each commit uploads only the small `live` asset and the manifests. When no source is approved nothing changes.

### 4.5 History, display state and guarantees (since SportsLiveInfo 0.3.25; additive, `min_reader_minor` unchanged)

Readers that ignore these fields keep §4.2 and §4.3. Nothing here removes or renames anything.

**Yesterday (capability `event_history`).** `window.history_from` is the Europe/London day before `window.from`. The optional asset `events:<history_from>` (`required: false`, `history: true` on its manifest entry, schema `sli.events-day/1`, tier `core` only) carries that day's events as last known: `status_normalized` including `finished`, `finished_at_utc` and the final `score` when known (the score only under §4.4), and the original `broadcast_links` (channel ids and confidence, never guide text), so B1G can recognise a replay. Yesterday is never in `today` or in the required `events:<window.from>` asset, and the optional `events_extra:<date>` assets do not cover it. The day before yesterday is not published. A source that does not cover yesterday leaves the status at what was last read (often `scheduled`: then `display_state` is `finished` without `finished_at_utc`, "probably finished"). If the asset is absent, treat history as unavailable.

**Display state (capability `display_state`).** Events (day assets and history) and `live` rows may carry `display_state`, one of `upcoming`, `starting_soon`, `live`, `should_be_on`, `finished`, `postponed`, `cancelled`, `tbc` (an unknown value: let the clock decide), plus:

- `state_until_utc`: the instant the state expires; absent when it lasts until the status changes.
- `finished_at_utc`: present only when `finished` is known from a source: the event had finished no later than this (the time the final status was read, which is not the end of play).

The order below is the whole rule; the first line that fits wins. `now` is the build time for `live` rows and the collection time for day assets (so a live republish leaves the day assets byte-identical and uploads only the `live` asset), and a reader whose clock is past `state_until_utc` applies the same lines with its own clock.

| # | Condition | `display_state` | `state_until_utc` |
|---|---|---|---|
| 1 | `status_normalized` is `postponed` or `cancelled` | that status | none |
| 2 | `status_normalized` is `finished` | `finished` (with `finished_at_utc`) | none |
| 3 | `status_normalized` is `live` and `start_utc <= now < live_until_utc` (§4.3) | `live` | `live_until_utc` |
| 4 | `start_precision` is `date_only` or `time_tbc` | `tbc` | 00:00 London after that date, if still ahead |
| 5 | `now < start_utc - 30 min` (`compatibility.starting_soon_minutes`) | `upcoming` | `start_utc - 30 min` |
| 6 | `now < start_utc` | `starting_soon` | `start_utc` |
| 7 | `now < expected_end_utc + 30 min` (`live_end_grace_minutes`) | `should_be_on` (a `live` status that is untrusted, expired or unobserved lands here, never `live`) | `expected_end_utc + 30 min` |
| 8 | otherwise | `finished`, without `finished_at_utc` (probably finished) | none |

A `live` row's `display_state` replaces the event's when the row's `status_observed_at` is newer (the overlay rule of §4.2); B1G may delete its own clock rules for the states above and keep only the row-8-style fallback when it is past `state_until_utc` and no newer feed has arrived.

**Guarantees.** Every event in every day asset has:

- `competition_id`: the taxonomy id, or the catch-all `<sport>.other` (for example `football.other`) when the competition is not in the taxonomy. It does not change `tier`, which is still decided from the taxonomy, and it can differ from `category_id` (national-team categories).
- `status_normalized`: `scheduled` when the source gave none.
- `expected_end_utc`: the source's own end or start plus the sport default (§4.2). For `date_only` and `time_tbc` events it is only that default after the placeholder start below; do not show it.
- `status_observed_at` (as since 1.6).

**Time precision.** An event whose `start_precision` is `date_only` or `time_tbc` never carries a clock-looking `start_utc`: it is 00:00 Europe/London on its date (`T00:00:00+00:00` in winter, `T23:00:00+00:00` of the evening before in summer), it has no `end_utc`, and its day in the day assets is that London date. Show the date or "time TBC", never the clock. Other precisions (`scheduled`, `provisional`, `not_before`, `estimated`) carry real times, unchanged.

### 4.6 Standings (capability `standings`, additive; on by default, with a kill switch)

B1G can drop its own standings clients (Highlightly, ESPN, Pulselive, TheSportsDB) and read the table from the feed. Standings remain optional and readers that ignore unknown assets and fields are unaffected.

- **Assets.** One optional asset per competition, kind `standings:<competition_id>` (the same `competition_id` as events, for example `standings:football.premier_league`), schema `sli.standings/1`, `required: false`, with `competition_id` and `records` (rows) in the manifest entry. Competitions: `football.champions_league` (36 teams, league phase), `football.premier_league` (20), `football.la_liga` (20), `football.serie_a` (20), `football.bundesliga` (18), `football.ligue_1` (18), `football.championship` (24), `football.eredivisie` (18), `football.primeira_liga` (18). These are the six leagues of B1G's `SportsLeague` plus three more free football-data.org leagues. A competition with no table yet has no asset.
- **Document.** `{schema, competition_id, competition, season ("2026-27"), season_start_year, season_start?, season_end?, matchday?, groups, teams, expected_teams, table_complete, observed_at, source}`. `groups` is an array of `{name, stage?, rows}`: `name` is `null` for a league table (the Champions League league phase included) and the group's name (`Group A`) for cup groups. A row is `{position, participant, participant_short?, participant_id?, played, won, drawn, lost, goals_for, goals_against, goal_diff, points, form?}`; `form` is letters `W` `D` `L`, oldest first, at most 10, absent when unknown. Rows are in position order. Only the overall (`TOTAL`) table is published, never home or away tables.
- **Completeness.** `teams` counts the rows of all groups. `table_complete` is true only when `teams == expected_teams`, positions run 1..n in every group and no row was dropped as unreadable. B1G's `expectedTeams` rule is therefore decided here: show a table as complete only when `table_complete` is true; otherwise it is a partial table (SportsLiveInfo never promotes a partial table, and it never replaces a complete table of the same season by a smaller answer).
- **Identity.** `participant` is the source's team name (football-data.org writes `Arsenal FC`; the same string football-data events carry in `participants`). `participant_id` is `fd:<football-data.org team id>` or, for the optional API-Sports source, `as:<API-Sports team id>` (the same id the crest references use). Events do not carry team ids yet, so readers match rows to events by normalised name; the id is the stable key for a later events addition.
- **Freshness and sources.** Tables are read once per London day (the first collection of the day, normally the 04:00 refresh) from football-data.org (`source: football_data`; free key, 12 free competitions). `observed_at` is when SportsLiveInfo read the table. A failed refresh keeps the last good table, which stops being published 7 days after its `observed_at` (`rights.standings.max_age_days`; readers must also ignore an older table). The optional second source (`source: api_sports`, config `standings_api_sports`, off by default) only fills a competition football-data.org could not supply completely. Names in `source` are SportsLiveInfo source ids; their attribution is in `rights.standings.sources`.
- **Manifest.** While any standings asset is published: capability `standings`, `compatibility.standings = {enabled: true, rule}` and `rights.standings = {enabled: true, max_age_days: 7, sources: [{source, text, licence}]}`. The attribution text for football-data.org is "Football data provided by the Football-Data.org API" (also listed in `rights.attribution`); readers show it with the table.
- **Kill switch.** Config `publish_standings` (default true; Ingress → Scheduler → League tables). When false, or when no table is inside the age limit, the next feed has no `standings` assets, no capability, no `compatibility.standings` and no `rights.standings`: a reader must then show no feed standings and drop cached feed tables. Nothing is collected while it is off.
- **Cost.** football-data.org: at most 12 calls a day in an own counter (`standings:football_data`; nine competitions need nine), never into the last 10 of the source's 45 daily calls, shared 429 backoff with the fixture lane, 10 calls a minute respected by the existing pacing. API-Sports (only with `standings_api_sports` on): at most 4 calls a day in an own counter (`standings:api_sports`), never into the 20 calls kept for the live lane. One commit per revision as usual: a table changes at most once a day, so it adds no commits beyond the daily refresh.
- **Not published:** fixtures, scores, results or programme text; those stay with the day assets.

### 4.7 Browse identity and selected-day index (format 1.8, optional assets)

These assets are a producer-side foundation for multi-sport browse screens. They do not implement a KIPTV or B1G reader.
They are built only from event rows that passed the existing public-source approval and event-field whitelist.

- **Identity catalogue.** Optional `sports_catalog` (`sli.sports-catalog/1`) contains participant and competition browse candidates observed in the published eight-day window. `participant_entity_ids` align with `participants`; `competition_entity_id` is a scalar per event. The participant list is sport-neutral (teams, pairs and individual competitors are not retyped where the source does not identify the kind). Taxonomy-backed competitions use the taxonomy identity; unknown named competitions use a deterministic sport/name key. These participant IDs remain stable when a provider ID becomes available. Existing `participant_ids` remain unchanged provider crosswalks and may migrate from `key:` to a provider ID.
- **Identity limits.** These are deterministic feed-local browse IDs, not independently verified global identities. Participant IDs are based on sport plus normalized displayed name; a renamed label can therefore create a new candidate ID. Labels are canonicalized only for case, diacritics, punctuation and whitespace; meaningful tokens such as “FC” are retained. `alias_reviewed` is false and unreviewed spelling variants are not merged. Provider IDs are crosswalk observations. Participant type and country are unknown unless supplied by a future reviewed source; neither is inferred from fixture or league country. No badge, image, stadium or personal data is added.
- **Selected-day index.** Optional `browse:<YYYY-MM-DD>` (`sli.browse-day/1`) covers every event row from the listed core and extra assets for that date. Its groups and `ordered_event_ids` reference those assets; order is deterministic (feature rank, start time, ID within groups; taxonomy sport order for groups). Readers still load events from `events:<date>` and `events_extra:<date>` and ignore the index if unsupported.
- **Coverage states.** `complete`, `partial`, `stale`, `unavailable`, and `unknown` are defined. A missing collection is unavailable; collection older than the existing 30-hour freshness threshold is stale; an omitted tier asset is partial. Otherwise this publisher says unknown because current upstream source contracts do not prove an exhaustive event denominator. Empty rows are not proof that no event exists. This release does not claim complete coverage.
- **Reader mapping and semantics.** Read manifest assets by `kind`, verify SHA-256 and byte count, then interpret event timestamps as UTC. `date_only` and `time_tbc` use London midnight as a date placeholder, never a display clock. Trust `live` only under `live_until_utc` / `live_state_rule`; missing scores mean unknown, never zero. A score's two values pair by participant array position. A guide link is an unverified or corroborated channel candidate, not a verified stream; EPG programme text remains unpublished. Taxonomy supplies sport/competition labels and fallback category; standings remain separate rights-gated assets with their own freshness and completeness flags.
- **Publication gate.** `publish_sports_browse` defaults false. When false, no new assets or entity fields are emitted and the existing minor format remains unchanged. Synthetic fixtures opt in to exercise the contract. Enable public output only after the target reader demonstrates unknown-asset/field tolerance and day-index handling.
- **Compatibility.** When enabled, all new assets are optional, `unknown_assets` stays `ignore`, and fields are additive. An older reader can ignore `sports_catalog`, `browse:<date>`, and the new entity fields without changing its existing browse behavior. These assertions are fixture-backed in the SLI producer tests; receiving-reader acceptance is not implied.

## 5. Rights and privacy (unchanged laws)

- Events are published only when the primary source and every fused contributor are listed in `publication_approvals`. Others are omitted and reported. This conservative source-level gate is not the complete per-field licensing model in the design.
- Since 0.3.23 the public feed is built from a merge of approved-source records only, so a fixture an approved source reports stays public when an unapproved source also reports it (audit C1). The published record then names the approved sources only. If the approvals change after the last collection, the feed falls back to dropping any fused event with an unapproved contributor until the next collection.
- Scores (§4.4) are published only for sources listed in `score_approvals`, which is separate from `publication_approvals`, lists `api_sports` and `football_data` on fresh installs (empty for a configuration saved before the key existed), and is limited to the eligible sources and sports of §4.4. An event's score also needs the event itself to be publishable under the rules above.
- Events use a **field whitelist** (`feed.EVENT_FIELDS`). EPG programme text, EPG-derived broadcast candidates, fetch scopes and live state never leave the HA box.
- `broadcasts` appear only when `broadcast_verified` is true, `broadcast_verification_rule` is `approved_v1`, and evidence is present. A reviewed independent rule and real evidence remain acceptance gates; a boolean alone is insufficient.
- Standings (§4.6) are published while config `publish_standings` is true (default; owner statement of 20 Nov 2026 that rights are permitted for this app's use, recorded in `RIGHTS_RECORD.md` §7). They need no `publication_approvals` entry; the kill switch is the config flag, and the football-data.org attribution travels in `rights.standings`.
- Team crests are published as references only (§4.3, `rights.crests`), never as images, and only when `publish_crest_refs` is true (fresh-install default) and an API-Sports source is approved for publication (empty by default). API-Sports crest use is recorded as identification only, private household use, with the terms to be re-read and recorded by the owner (`SOURCE_REGISTRY.md`); without an approved API-Sports source the feed is monogram-only.
- The feed never contains stream URLs, provider credentials, user lineups, hidden channels or IP addresses. The guide catalogue lists only public guide URLs.

## 6. Publishing

- **Manual:** Ingress → Publishing → *Build feed preview (no upload)* writes the exact feed to `/data/feed-preview/`. *Publish feed now* commits it.
- **Automatic:** tick *Publish automatically after every scheduled refresh*. It is attempted after collection only when enabled and approved sources exist, with at least one successful source refresh; `publish()` additionally requires setup, token and a sports snapshot.
- **One commit per revision** via the GitHub Git Data API (blobs → tree with base → commit → ref update, no force). Only new assets are uploaded; an unchanged revision is skipped. The last 10 manifests and every asset they reference are retained; older ones are deleted in the same commit.
- **Token:** fine-grained, contents read/write on the feed repository only.

## 7. Contract fixtures and cross-language parity

- `schemas/*.schema.json` — JSON Schema for every asset.
- `schemas/fixtures/sli-v1/` — a complete golden feed for a fixed day (14 Nov 2026, 14:00 UTC). It is byte-identical to the publisher output, so the manifest hashes verify.
- `schemas/fixtures/sli-v1/matching-cases.json` — channel names → expected canonical id/families, including hard negatives. The B1G Kotlin matcher must reproduce every case.
- `tests/test_feed.py` fails if code and fixtures drift. Regenerate with `PYTHONPATH=sportsliveinfo/src python tools/generate_feed_fixtures.py` and copy the directory to `platforms/android/app/src/test/resources/sli-v1/` in the B1 repo in the same change.

## 8. Owner prerequisites before the first TV reads the feed

1. Install and test SportsLiveInfo on the HAOS mini PC; Test-connect the sources you want.
2. Obtain and record documented redistribution permission and required attribution for every contributing source before configuring `publication_approvals`; personal acceptance alone is not a licence grant.
3. The public feed repository [jimmyfazz/LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) already exists. In the Home Assistant Publishing page use owner `jimmyfazz`, repository `LiveSports-EPG`, branch `main`. Set up a fine-grained token restricted to **that repository only** with Contents read/write, and enable GitHub Pages if choosing the Pages address. A public raw-content URL is also possible once the JSON files actually exist; neither URL is live yet.
4. After test/rights gates, perform an authorized publication and anonymously verify manifest plus every referenced hash/byte count. Implement and validate the B1G reader before configuring its eventual feed setting; that reader is not verified by this repository review.
