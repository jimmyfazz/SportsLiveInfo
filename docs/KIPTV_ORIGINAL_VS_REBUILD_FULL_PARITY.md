# Original KIPTV vs rebuild — full feature parity gap

**Date:** 2026-12-21 · **Status:** read-only findings. · **Scope:** what the **decompiled original KIPTV** app contains that the **rebuild** (tip ~K109) does not, across the whole app (EPG/sports companions: `KIPTV_REBUILD_PARITY_GAPS_AND_IMPROVEMENTS.md`, `..._SPORTS_PAGE_LAYOUT_AND_UX.md`). Kept in the SLI repo at the owner's request.

**Method/caveats:** original = grep over the decompiled `out/jadx157-simple/sources/com/kiptv` (much UI is obfuscated to single-letter classes, so some features show only as string/field names); rebuild status = the whole-app audit at the current tip (register is stale in places; later `K` entries supersede it; much recent UI is **compile/JVM-checked, not device-verified** — "verification debt"). Status key: **Impl / Partial / Stub** (present-not-wired) / **Absent**. **[SLI]** = SLI feed can help (see the collation doc).

## 0. Further-audit corrections & security addendum (2026-12-22, code-confirmed)
Code-level reads refined three table rows below and surfaced a net-new security/data cluster (latest build **3012/3012 unit tests green, 2026-12-21**):
- **Corrections to the table:** the extensionless-**HLS fix is implemented** (`StreamFormatFallback` wired in `PlayerScreen`; `LiveStreamFormatPolicy` still unwired) — not fully open; **recordings = catch-up bookmark + replay implemented, device *capture* absent** (not a pure stub); and the parental finding is worse than "locks return false" — see below.
- **Security (owner should triage; most OPEN):**
  - **SE-01 (HIGH):** the parental **PIN gates nothing** — `shouldGateSettings`/`shouldGateHomeEdit`/`setPlaylistLocked` have no callers; a user can set a PIN and it restricts nothing but itself; category/item lock hardcoded `false`.
  - Compiled-in **TMDB/OMDb + B1G licence keys** sent as query strings and in repo history (SE-03/04); **HTTPS→HTTP redirect downgrade carrying credentials** (`setAllowCrossProtocolRedirects(true)`, SE-05); app-wide **cleartext also covers first-party key-bearing hosts** (BT-04); **credentials sent to a candidate host before host-change confirm** (ST-10); `toString()` dumps credential URLs on `IptvChannel`/`M3uCatalogue` (RB-DATA-12); **private titles on the lock screen** (notification visibility unset, SE-12); **POST_NOTIFICATIONS never requested** → reminders silently dropped on API 33+ (DA-P7); PIN lockout schedule off-by-one (K3); `EPGBootReceiver` `exported=true` where the original is `false`.
- **Data/EPG bugs (OPEN):** midnight-rollover **drops tomorrow's programmes** (RB-EPG-01/02); Stalker `create_link` round-trip **every load** with expiring tokens cached (RB-DATA-03); **silent 50,000-row cap** (RB-DATA-02); Movies/Series **empty after playlist A→B→A** (latch not reset, RB-DATA-01). These are TV-side (provider EPG), not SLI.

## 1. Parity table (original KIPTV capability → rebuild status)

### Player
| Original KIPTV | Rebuild | Note |
|---|---|---|
| **OpenSubtitles** integration (`OSSubtitle`,`OSUploader`,`OSLoginResponse`,`OSSearchResponse`, quota) | **Absent** | external-subtitle files + OS search unbuilt (M-B09) |
| Subtitle styling (mode/size/colour/bg/position/edge/bold) | Partial | basic subtitle style applied (#79); full style surface open |
| **Refresh-rate / frame-rate switching** (`refresh_hz`, `getRefreshRate`) | **Absent** | M-B05 |
| Hardware-accel / deinterlacing / network-buffer settings | Partial | buffer/seek open (M-B06) |
| Engine-fallback settings (ExoPlayer only in both; **no MPV/VLC** class in either) | Stub | selector unwired; no 2nd engine (M-B02) |
| Skip intro/recap/credits/preview (IntroDB segments) | Partial | skip-intro built+verified (K39); credits-aware autoplay/next-ep open (M-B10) |
| Chromecast (`CastOptionsProvider`) | Stub/Absent | cast not wired |

### Live TV / Guide / EPG
| Original KIPTV | Rebuild | Note |
|---|---|---|
| Full **EPG programme model** (`EPGProgram`,`XtreamEPGResponse`, `epg_channel_id`, `epgRefreshMinutes`) | Partial | Xtream short-EPG only, rotating 20-ch sample, wall-clock not epoch-ms (M-C01) |
| **XMLTV ingest** + M3U/Stalker guides (`url-tvg`, `xmltv.php`) | Absent (written, uncalled) | `ProviderXmltvIngest` has no callers (M-C02, M-L12) |
| **EPG→TMDB** programme matching (`EPGTMDBMatchResult`) | Partial | detail-sheet TMDB only, no categories |
| Per-channel EPG offsets/overrides (`channelEpgOffsets/Overrides`) | Absent | not applied |
| Day browsing, manual guide match | Absent | unbuilt (K58) |
| Guide logo column / info header / channel numbers / quality chips | Partial | names only; M-U04 |
| **In-player live zapping / CH± / number entry / last-channel** | *Not in KIPTV decompile* (no `KEYCODE_CHANNEL_*`); rebuild has it **ported-but-unwired** | M-L01–04 — likely a B1G-changelog feature, not KIPTV |

### Catch-up / DVR / downloads
| Original KIPTV | Rebuild | Note |
|---|---|---|
| **Device recording with real capture** (`DeviceRecordingService` + wifi/wake locks, exact alarms, groups) | **Stub (no capture)** | M-F01–F03 |
| Catch-up (`M3UCatchupInfo`, `tvArchiveDuration`) | Partial | `CatchupPolicy` compile-checked; token engine open (M-C03). **Catch-up source maps are device-side, not SLI** |
| **Downloads / offline** (`OfflineMovie/Series/EpisodeMetadata`, `DownloadService`, cellular/limits) | **Absent** | no download code |

### Content / discovery
| Original KIPTV | Rebuild | Note |
|---|---|---|
| Rich VOD detail (status/network/budget/revenue/production/screenplay/music/original-title) | Partial | detail works; some fields/long-press "not yet available" |
| **Media-server providers Emby/Jellyfin/Plex** (`core/mediaserver` 17 classes, `MSQuickConnect`, `MSPlaybackInfo`) | **Stub** | `PlaylistKind` values only, no client (M-F04) |
| Home sections: `traktList/customFeed/platform/nowOnTV/tonightOnTV/newEpisodes/recommended` | Partial | "recommended" never filled; custom/platform/Trakt rows unwired (M-G01) |
| **Custom feeds** (`CustomFeedDefinition`: mediaType/genre/year/votes/providers/sort) | Absent | not wired |
| 24/7 channels (`SeriesChannel*`) | Partial | series 24/7 only; movie-collection 24/7 absent |
| Continue-watching w/ progress + upcoming | Partial | remaining-time label open (M-U01) |
| **Trakt + Simkl full sync** (watched/progress/scrobble/ratings, OAuth device-code) | Stub | UI shell only |
| Trailers (`TMDBVideo`) | Partial | open externally |
| Search dedup / genre image tiles | Partial | initial-focus fix compile-only; programme search unwired |

### Account / parental / settings / platform
| Original KIPTV | Rebuild | Note |
|---|---|---|
| **Device pairing** (`TVPairingRepository`,`MobilePairingRepository`,`DeviceRegistry`/revoke) | **Absent** | no pairing/registry |
| **Subscription / paywall** (`SubscriptionStatus`, `PlayDecision{PAYWALL,ASK_PIN,PLAY}`) | **Absent** | no paywall/account tier |
| **Support system** (`SupportTicket/Message/ReleaseCheck/AuditLog`) | Absent | none |
| **Functional content locks** (`lockedCategories/lockedItems`, PIN for home/settings) | **Partial/non-functional** | lock returns `false`; gates nothing |
| Content-rating **descriptors** (violence/fear/language/sex/nudity/drugs/alcohol/discrimination) | Absent | single age number only |
| Keyword auto-hide (`autoHideKeywords`) | Absent | — |
| My List **tag taxonomy** (14: mustWatch/rewatch/classics/kids/family/news/liveSports/myChannels…) | Partial | basic My List |
| Settings **backup/restore** (`PlaylistBackupUpdate`) | Absent (recovery only) | M-C10 |
| Version picker (`VersionChoicePrefs`, live/vod version preference) | Partial | `VersionPicker` reconstructed |
| **Auto-start on boot** (`TvAutoStartReceiver` BOOT/QUICKBOOT) | Absent (receiver present, unwired) | M-G03 area |
| **Sideload self-update** (`SideloadInstallReceiver`,`SideloadUpdateManifest`) | Absent | M-G08 (owner decision) |
| Leanback launcher basics | Partial | no Watch-Next / Home-Screen channels / search entry |
| **Trivia during loads** (`TriviaFile/Service`) | Absent | — |
| **Feedback form** (`FeedbackRepository`) | Absent | — |
| Onboarding (`hasOnboarded`) | Partial | wizard shell; preference consumers open (M-C12) |
| Reminders fire while on-air | **Bug** | rebuild `pruneExpired` drops reminders missed while box off (M-C11) |

## 2. Biggest missing blocks (advisor ranking)
1. **EPG/Guide full stack** — XMLTV ingest (written, uncalled), epoch-ms model, M3U/Stalker guides, offsets, day-browse, manual match. The single largest area. **[SLI helps with identity/+1/sport-enrichment only, not programme text]**
2. **Recordings capture + Downloads/offline + NAS/media-server (Emby/Jellyfin/Plex)** — original has real capture + offline + MS clients; rebuild is stub/absent.
3. **Account layer: device pairing + subscription/paywall + support** — entirely absent in the rebuild; original has all three.
4. **Functional parental locks + content-rating descriptors** — rebuild locks gate nothing.
5. **Discovery depth: custom feeds, Trakt/Simkl sync, full Home section kinds** — original rich; rebuild shells.
6. **Platform integration: auto-start, sideload self-update, Watch-Next/Leanback channels, refresh-rate switching.**
7. **OpenSubtitles, trivia, feedback** — small, self-contained original features absent in the rebuild.

## 3. SLI-dependency callouts (what SLI can/can't help)
- **SLI can help:** sports/EPG channel **identity**, `slot_hint`/channel line, +1 links, sport **guide_text** enrichment, standings/bracket/winners/H2H (per the collation doc), rights priors. → EPG identity & sports depth only.
- **SLI cannot/should-not help (pure TV-side):** recordings capture, downloads, media-server clients, pairing, paywall, support, content locks, parental descriptors, custom feeds, Trakt/Simkl sync, platform integration, OpenSubtitles, trivia, feedback, player tech (engines/refresh-rate/PiP). **Catch-up source maps are device-side** (per-account, credential-bearing) — SLI contributes only identity + match timing.

## 4. Caveats
- **Unconfirmed from decompile:** the sports **Follow / Your Teams / team-hub** and **"All sports / Your Leagues"** strings were **not found** in the decompiled KIPTV (may be in resources or a different build). The parity audit claims the original has a team-hub; **a live capture is needed** to confirm these are KIPTV features vs B1G-changelog wishes.
- Several "rebuild Absent/Stub" items are tracked and may have advanced since the register (K-series); verify against `CURRENT_STATE`/latest `K` entries before building.
- Some items the rebuild **deliberately dropped** (per its "do not port" list): B1G parental PIN, Cast, Trakt (as full), plaintext-password backup, native/Rust. Those are choices, not gaps.
