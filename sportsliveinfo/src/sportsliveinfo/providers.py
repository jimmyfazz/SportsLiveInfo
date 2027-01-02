"""Small audited provider adapters. No arbitrary-user URL fetch or credential logging."""
import gzip
import hashlib
import io
import json
import lzma
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from . import combat, racing, taxonomy
from .guide import COUNTRY_BY_SOURCE

# Sources whose terms have not been verified for public republication are LOCAL ONLY.
# Every EPG source is disabled by default; URLs marked "verify" must pass the
# Ingress "Test EPG" button before being enabled.
# Retired 13 Nov 2026: fr_programmetv, fr_telerama, iptvorg_sky_uk, iptvorg_foxtel_au. iptv-org no longer
# hosts pre-built guides (HTTP 404 from the collector).
# 23 Nov 2026: iptv-epg.org began returning HTTP 403 to all automated fetchers (Cloudflare TLS fingerprint
# block; not IP- or User-Agent-based — a browser-UA alone does not fix it). All iptv_epg_* source URLs
# redirected to the equivalent epgshare01.online tags; keys and config unchanged, family updated to "epgshare".
EPG = {
    "farleyflex": ("UK sports · farleyflex", "https://raw.githubusercontent.com/farleyflex/epg-guide/main/epg.xml"),
    "uk_freeview": ("UK free-to-air · Freeview-EPG (dp247)", "https://raw.githubusercontent.com/dp247/Freeview-EPG/master/epg.xml"),
    "epgshare_uk": ("UK broad · EPG Share UK1 (verify)", "https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz"),
    "epgshare_ie": ("Ireland · EPG Share IE1 (verify)", "https://epgshare01.online/epgshare01/epg_ripper_IE1.xml.gz"),
    "epgshare_fr": ("France broad · EPG Share FR1 (verify)", "https://epgshare01.online/epgshare01/epg_ripper_FR1.xml.gz"),
    "fr_xmltv": ("France · XMLTV France (racacax/XML-TV-Fr)", "https://xmltvfr.fr/xmltv/xmltv_fr.xml.gz"),
    # Feeds already offered by the B1G Android backup-guide list (SkyGuideScene.backupFeeds).
    "epgtalk_uk": ("UK national · EPGTalk (B1G suggested feed)", "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/UK_guide.xml.gz"),
    "epgtalk_sports": ("Sports · EPGTalk (B1G suggested feed)", "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/Sports_guide.xml.gz"),
    "iptv_epg_fr": ("France · EPGShare FR1 (rerouted from iptv-epg.org 23 Nov 2026; terms not explicit)", "https://epgshare01.online/epgshare01/epg_ripper_FR1.xml.gz"),
    "epgshare_us": ("United States · EPG Share US2", "https://epgshare01.online/epgshare01/epg_ripper_US2.xml.gz"),
    "epgshare_us_sports": ("United States sports · EPG Share US SPORTS1", "https://epgshare01.online/epgshare01/epg_ripper_US_SPORTS1.xml.gz"),
    "iptv_epg_gb": ("UK broad · EPGShare UK1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz"),
    "iptv_epg_au": ("Australia · EPGShare AU1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_AU1.xml.gz"),
    "iptv_epg_de": ("Germany · EPGShare DE1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_DE1.xml.gz"),
    "iptv_epg_it": ("Italy · EPGShare IT1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_IT1.xml.gz"),
    "iptv_epg_es": ("Spain · EPGShare ES1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_ES1.xml.gz"),
    "iptv_epg_nl": ("Netherlands · EPGShare NL1 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_NL1.xml.gz"),
    "iptv_epg_ca": ("Canada · EPGShare CA2 (rerouted from iptv-epg.org 23 Nov 2026)", "https://epgshare01.online/epgshare01/epg_ripper_CA2.xml.gz"),
    # International sports lineups named in the B1G 10 Nov sports-coverage register entry.
    "epgshare_hk": ("Hong Kong · EPG Share HK1 — Now Sports/beIN (verify)", "https://epgshare01.online/epgshare01/epg_ripper_HK1.xml.gz"),
    "iptv_epg_hk": ("Hong Kong · EPGShare HK1 (rerouted from iptv-epg.org 23 Nov 2026; verify)", "https://epgshare01.online/epgshare01/epg_ripper_HK1.xml.gz"),
    "epgshare_my": ("Malaysia · EPG Share MY1 — Astro (verify)", "https://epgshare01.online/epgshare01/epg_ripper_MY1.xml.gz"),
    # Matt Huisman regional guides (path pattern reported in community forums).
    "mjh_nz": ("New Zealand free-to-air · Matt Huisman", "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/nz/epg.xml.gz"),
    "mjh_au_sydney": ("Australia free-to-air (Sydney) · Matt Huisman", "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/au/Sydney/epg.xml.gz"),
    # Sport-only guides from the same repository (checked 14 Nov 2026: Sky Sport NZ 1-9, Sky Sport Premier
    # League, Sky Sport Select, ESPN/ESPN2, 7 days ahead, about 0.1 MB; Kayo: Fox Sports 503-506, Fox
    # Cricket/League/Footy, ESPN, Racing.com). The repository's Foxtel guide was stale (October) and is not offered.
    "mjh_skysportnow_nz": ("New Zealand sport · Sky Sport Now (Matt Huisman)",
                           "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/SkySportNow/epg.xml.gz"),
    "mjh_kayo_au": ("Australia sport · Kayo (Matt Huisman)",
                    "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/Kayo/epg.xml.gz"),
    # UK free streaming (FAST) channels: Stingray, Qwest TV, Vevo, Rakuten TV, DAZN Ringside, Sky Sports
    # Stories/Classics. Checked 14 Nov 2026: Plex 371 channels (3.4 days), Samsung TV Plus 278 (about
    # 17 hours), Pluto TV 183 (about 1 day). Platform ids, not iptv-org ids: matched by name.
    "mjh_plex_gb": ("UK free streaming · Plex (Matt Huisman)",
                    "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/Plex/gb.xml.gz"),
    "mjh_samsung_gb": ("UK free streaming · Samsung TV Plus (Matt Huisman)",
                       "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/SamsungTVPlus/gb.xml.gz"),
    "mjh_pluto_gb": ("UK free streaming · Pluto TV (Matt Huisman)",
                     "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/PlutoTV/gb.xml.gz"),
    # Community guides on GitHub, checked 14 Nov 2026. No licence for the programme data: private use only.
    "es_doblem": ("Spain incl. Movistar Plus+ (M+ LaLiga, Liga de Campeones, Vamos) and DAZN · EPG dobleM",
                  "https://raw.githubusercontent.com/davidmuma/EPG_dobleM/master/guiatv.xml.gz"),
    "fr_mena_grab": ("France + beIN Sports (MENA/FR/EN), OSN, MBC · Fazzani/grab (130 MB, 9 days)",
                     "https://raw.githubusercontent.com/Fazzani/grab/master/merge.xml.gz"),
    "pt_m3upt": ("Portugal (Sport TV 1-7, DAZN 1-5 PT, Eleven) · M3UPT",
                 "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-m3upt.xml.gz"),
    # Second research pass (14 Nov 2026): every file below was downloaded and parsed; channel counts are
    # those with programmes. Ranked by how many of the owner's channels each covers (private measurement).
    "m3upt_sky": ("Sky UK, Germany/Austria and Italy · M3UPT (1,243 channels incl. regions, 7 days; xz)",
                  "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-sky-uk.xml.xz"),
    "m3upt_sky_it": ("Sky Italia · M3UPT (144 channels, 7 days; xz)",
                     "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-sky-it.xml.xz"),
    "m3upt_freeview_uk": ("UK Freeview · M3UPT (338 channels, 7 days; xz)",
                          "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/EPG/epg-freeview-uk.xml.xz"),
    "epgtalk_us": ("United States and Canada · EPGTalk (738 channels incl. regional sports networks, 7 days)",
                   "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/US_guide.xml.gz"),
    "epgtalk_us_local": ("US local stations (ABC/CBS/NBC/FOX by city) · EPGTalk",
                         "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/US_local_guide.xml.gz"),
    "epgtalk_latino": ("Latin America and US Spanish · EPGTalk (595 channels, 7 days)",
                       "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/Latino_guide.xml.gz"),
    "epgtalk_freetv": ("Free streaming channels (Samsung, Pluto, Plex, Roku…) · EPGTalk (1,173 channels)",
                       "https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/FreeTV_guide.xml.gz"),
    "mjh_roku_us": ("US free streaming · Roku (Matt Huisman, 733 channels)",
                    "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/Roku/all.xml.gz"),
    "mjh_plex_us": ("US free streaming · Plex (Matt Huisman, 702 channels)",
                    "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/Plex/us.xml.gz"),
    "mjh_dstv_za": ("South Africa / Africa · DStv incl. SuperSport (Matt Huisman, 155 channels)",
                    "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/DStv/za.xml.gz"),
    "mjh_samsung_in": ("India free streaming · Samsung TV Plus (Matt Huisman)",
                       "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/SamsungTVPlus/in.xml.gz"),
    "mjh_au_all": ("Australia free-to-air, all cities · Matt Huisman (16 days)",
                   "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/au/all/epg.xml.gz"),
    "mjh_skygo_nz": ("New Zealand · Sky Go, all Sky NZ channels (Matt Huisman, 100 channels, about 3 months)",
                     "https://raw.githubusercontent.com/matthuisman/i.mjh.nz/master/SkyGo/epg.xml.gz"),
}
# Further country files (were iptv-epg.org; rerouted to epgshare01.online 23 Nov 2026).
# "verify" with Test EPG before enabling; GE/HK/GE tags may not exist on epgshare01.online.
for _cc in ("se", "no", "dk", "tr", "pt", "pl", "ru", "al", "bg", "cz", "hu", "ro"):
    _tag = "RU1" if _cc == "ru" else _cc.upper() + "1"
    EPG["iptv_epg_" + _cc] = ("%s · EPGShare %s (rerouted from iptv-epg.org 23 Nov 2026; verify)" % (_cc.upper(), _tag),
                              "https://epgshare01.online/epgshare01/epg_ripper_%s.xml.gz" % _tag)
# Further markets present in the owner's provider categories (CA, AU, NZ, PT,
# PL, GR, SG, IN). Canada uses the publisher's CA2 feed.
EPGSHARE_MARKETS = {
    "CA": "Canada (TSN/Sportsnet)", "AU": "Australia (Fox/Kayo)", "NZ": "New Zealand (Sky Sport NZ)",
    "PT": "Portugal (Sport TV)", "PL": "Poland (Polsat/Canal+ Sport)", "GR": "Greece (Nova/Cosmote)",
    "SG": "Singapore (Hub Sports)", "IN": "India (Star/Sony Sports)",
    # Added 14 Nov 2026 from the publisher's file list (iptv-org/epg sites/epgshare01.online channel counts).
    "DE": "Germany", "ES": "Spain", "IT": "Italy", "NL": "Netherlands", "CH": "Switzerland",
    "SE": "Sweden", "NO": "Norway", "DK": "Denmark", "FI": "Finland", "TR": "Turkey", "RO": "Romania",
    "BG": "Bulgaria", "HU": "Hungary", "CZ": "Czech Republic", "SK": "Slovakia", "HR": "Croatia",
    "BA": "Bosnia and Herzegovina", "AL": "Albania", "SA": "Saudi Arabia (SSC/Thmanyah)", "EG": "Egypt and pan-Arab (MBC)",
}
for _cc, _label in EPGSHARE_MARKETS.items():
    _tag = "CA2" if _cc == "CA" else _cc + "1"
    EPG["epgshare_" + _cc.lower()] = ("%s · EPG Share %s (verify)" % (_label, _tag),
                                      "https://epgshare01.online/epgshare01/epg_ripper_%s.xml.gz" % _tag)
# Upstream families: two guides from one family are not independent evidence.
#
# Lineage audit for the 0.3.23 "guide_corroborated" rule (feed contract sli/1.6 §4), checked 15 Nov 2026 against
# each publisher's own repository files, because independence comes from the listing data a guide is built from,
# not from who hosts the file:
# * farleyflex: its channels.xml is an iptv-org/epg grabber config with site="mytelly.co.uk" -> family "mytelly".
# * uk_freeview (dp247/Freeview-EPG): channels.json gives "src": "sky" with Sky service ids, i.e. Sky's own public
#   EPG. M3UPT's Sky UK/Italy files use Sky service ids too, so both publishers are one family, "sky_epg"; M3UPT's
#   Freeview and Portugal files share that publisher's pipeline and are kept in the same family (never counted as
#   a second, independent guide against it).
# * EPGTalk: channel ids are "<id>.schedulesdirect.org" (Gracenote data through Schedules Direct) -> "schedules_direct".
# * Matt Huisman (mjh_*): each file is read from one platform's own app or API; one publisher -> "mjh".
# * XML-TV-Fr (fr_xmltv): its own French scrapers -> "xmltvfr".
# * Unverified lineage (UNVERIFIED_LINEAGE_FAMILIES below): EPG Share's "ripper" files and IPTV-EPG.org do not say what
#   they are built from and could not be fetched from the development sandbox; Fazzani/grab is a merge of other
#   guides; dobleM was not audited; the retired iptv-org builds mixed several sites. They may well copy one of the
#   families above, so they never count towards two independent families. They still match and link as before.
EPG_FAMILY = {
    "farleyflex": "mytelly", "uk_freeview": "sky_epg",
    "epgshare_uk": "epgshare", "epgshare_ie": "epgshare", "epgshare_fr": "epgshare",
    "epgshare_us": "epgshare", "epgshare_us_sports": "epgshare", "epgshare_hk": "epgshare", "epgshare_my": "epgshare",
    "fr_programmetv": "iptv_org", "fr_telerama": "iptv_org", "iptvorg_sky_uk": "iptv_org", "iptvorg_foxtel_au": "iptv_org",
    "fr_xmltv": "xmltvfr", "mjh_sky_uk": "mjh", "mjh_nz": "mjh", "mjh_au_sydney": "mjh",
    "mjh_skysportnow_nz": "mjh", "mjh_kayo_au": "mjh", "epgtalk_uk": "schedules_direct",
    "epgtalk_sports": "schedules_direct",
    **{f"iptv_epg_{market}": "epgshare" for market in ("gb", "au", "de", "it", "es", "nl", "ca")},
    "iptv_epg_fr": "epgshare", "iptv_epg_hk": "epgshare",
}
UNVERIFIED_LINEAGE_FAMILIES = frozenset({"epgshare", "iptv_epg_org", "fazzani_grab", "doblem", "iptv_org"})
EPG["epgshare_bein"] = ("beIN Sports MENA (Arabic/English) · EPG Share BEIN1 (verify)",
                        "https://epgshare01.online/epgshare01/epg_ripper_BEIN1.xml.gz")
EPG_FAMILY.update({"epgshare_" + cc.lower(): "epgshare" for cc in EPGSHARE_MARKETS})
EPG_FAMILY.update({"epgshare_bein": "epgshare", "es_doblem": "doblem", "fr_mena_grab": "fazzani_grab",
                   "pt_m3upt": "sky_epg", "m3upt_sky": "sky_epg", "m3upt_sky_it": "sky_epg", "m3upt_freeview_uk": "sky_epg",
                   "epgtalk_us": "schedules_direct", "epgtalk_us_local": "schedules_direct",
                   "epgtalk_latino": "schedules_direct", "epgtalk_freetv": "schedules_direct",
                   "mjh_roku_us": "mjh", "mjh_plex_us": "mjh", "mjh_dstv_za": "mjh",
                   "mjh_samsung_in": "mjh", "mjh_au_all": "mjh", "mjh_skygo_nz": "mjh", "mjh_plex_gb": "mjh", "mjh_samsung_gb": "mjh", "mjh_pluto_gb": "mjh",
                   **{"iptv_epg_" + cc: "epgshare" for cc in ("se", "no", "dk", "tr", "pt", "pl", "ru", "al",
                                                               "bg", "cz", "hu", "ro")}})
# (max download bytes, max programmes) per guide; broad national guides are large.
EPG_LIMITS = {
    # The publisher serves an uncompressed file of about 21 MB.
    "uk_freeview": (30_000_000, 100_000),
    "iptv_epg_gb": (40_000_000, 250_000), "iptv_epg_au": (40_000_000, 250_000),
    "epgshare_us_sports": (5_000_000, 150_000),
    "iptv_epg_ca": (40_000_000, 250_000), "iptv_epg_nl": (40_000_000, 250_000),
    "epgshare_uk": (60_000_000, 300_000), "epgshare_fr": (40_000_000, 250_000),
    "epgshare_ie": (30_000_000, 200_000), "epgshare_us": (60_000_000, 300_000),
    "epgshare_hk": (30_000_000, 200_000), "epgshare_my": (30_000_000, 200_000),
    "fr_xmltv": (30_000_000, 250_000),
    # EPGTalk UK grew past the 100k default on 14 Nov 2026 (10.7 MB, 102,312 programmes, 560 channels):
    # every refresh failed with "exceeded an import size or record limit".
    "epgtalk_uk": (20_000_000, 180_000),
    # Current public guide samples are 1.24 MB / 9.8k rows (NZ) and
    # 0.73 MB / 13.8k rows (Sydney); these caps allow growth without using
    # the much larger broad-feed defaults.
    "mjh_nz": (5_000_000, 50_000), "mjh_au_sydney": (5_000_000, 50_000),
    "mjh_skysportnow_nz": (2_000_000, 20_000), "mjh_kayo_au": (2_000_000, 20_000),
}
EPG_LIMITS.update({"epgshare_" + cc.lower(): (40_000_000, 250_000) for cc in EPGSHARE_MARKETS})
EPG_LIMITS.update({"es_doblem": (15_000_000, 150_000), "fr_mena_grab": (25_000_000, 260_000),
                   "pt_m3upt": (8_000_000, 100_000), "mjh_plex_gb": (3_000_000, 40_000),
                   "mjh_samsung_gb": (4_000_000, 60_000), "mjh_pluto_gb": (2_000_000, 20_000),
                   # Measured 14 Nov 2026 (download MB / programmes): Sky xz 7.4/241k, EPGTalk US 14.4/127k,
                   # Latino 10.3/104k, FreeTV 6.9/98k, Roku 3.5/67k, Plex US 2.8/57k, Sky Go NZ 6.7/49k.
                   "m3upt_sky": (12_000_000, 320_000), "m3upt_sky_it": (3_000_000, 50_000),
                   "m3upt_freeview_uk": (3_000_000, 90_000), "epgtalk_us": (22_000_000, 200_000),
                   "epgtalk_us_local": (5_000_000, 50_000), "epgtalk_latino": (16_000_000, 160_000),
                   "epgtalk_freetv": (11_000_000, 150_000), "mjh_roku_us": (6_000_000, 100_000),
                   "mjh_plex_us": (5_000_000, 90_000), "mjh_dstv_za": (2_000_000, 30_000),
                   "mjh_samsung_in": (3_000_000, 40_000), "mjh_au_all": (4_000_000, 50_000),
                   "mjh_skygo_nz": (10_000_000, 80_000)})
EPG_DAILY_REQUEST_LIMIT = 4
DEFAULT_EPG_LIMIT = (14_000_000, 100_000)
# XML TV Fr lists an expanded France-only file of about 70 MiB.
EPG_EXPANDED_LIMITS = {
    "epgshare_in": 110_000_000,                # 89 MB on 1 January 2027: over the default, so India's guide was refused
    "fr_xmltv": 85_000_000, "epgshare_ca": 85_000_000, "epgshare_us": 95_000_000,
    "iptv_epg_gb": 95_000_000, "iptv_epg_ca": 95_000_000, "epgtalk_uk": 115_000_000,
    "mjh_nz": 25_000_000, "mjh_au_sydney": 15_000_000, "mjh_skysportnow_nz": 10_000_000, "mjh_kayo_au": 5_000_000,
    # Measured 14 Nov 2026 (uncompressed): dobleM 95 MB, Fazzani/grab 130 MB, M3UPT 38 MB, Plex GB 5 MB.
    "es_doblem": 130_000_000, "fr_mena_grab": 170_000_000, "pt_m3upt": 60_000_000,
    "mjh_plex_gb": 15_000_000, "mjh_samsung_gb": 25_000_000, "mjh_pluto_gb": 10_000_000,
    "m3upt_sky": 190_000_000, "m3upt_sky_it": 30_000_000, "m3upt_freeview_uk": 35_000_000,
    "epgtalk_us": 170_000_000, "epgtalk_us_local": 30_000_000, "epgtalk_latino": 140_000_000,
    "epgtalk_freetv": 105_000_000, "mjh_roku_us": 55_000_000, "mjh_plex_us": 30_000_000,
    "mjh_dstv_za": 15_000_000, "mjh_samsung_in": 15_000_000, "mjh_au_all": 28_000_000, "mjh_skygo_nz": 95_000_000,
}
# The standard XMLTV prologue names an *external* DTD that the parser never fetches.
# Remove only that exact marker at the start of the file, for every source; an
# internal subset ("[...]"), entities or a second DOCTYPE are still refused.
XMLTV_DTD_SOURCES = frozenset({"fr_xmltv", "epgtalk_uk", "epgtalk_sports"})  # historical; now applied to all
_XMLTV_DTD_PROLOGUE = re.compile(
    rb'\A((?:\xef\xbb\xbf)?(?:<\?xml [^<>]*\?>)?[ \t\r\n]*)'
    rb'<!DOCTYPE tv SYSTEM "[A-Za-z0-9:/._-]{0,120}xmltv\.dtd">'
)

# name -> (label, base URL, shared key name or None, conservative daily call budget)
TENNIS_API_HOST = "tennis-api-atp-wta-itf.p.rapidapi.com"
HIGHLIGHTLY_BASE_URL = "https://sport-highlights-api.p.rapidapi.com"
HIGHLIGHTLY_RAPIDAPI_HOST = "sport-highlights-api.p.rapidapi.com"
OPENBOXING_API_BASE_URL = "https://openboxing.org/api"
# Highlightly's All Sports API covers these prefixes. It does not document an F1/motorsport or boxing prefix;
# retain Jolpica/OpenF1 and Open Boxing as the dedicated sources for those sports.
HIGHLIGHTLY_SPORT_PREFIXES = {
    "football": "football", "american-football": "american_football", "nba": "basketball",
    "baseball": "baseball", "nhl": "ice_hockey", "cricket": "cricket", "basketball": "basketball",
    "hockey": "hockey", "rugby": "rugby", "volleyball": "volleyball", "handball": "handball",
}
HIGHLIGHTLY_DEFAULT_SPORTS = ["football", "cricket", "rugby", "basketball"]
HIGHLIGHTLY_DEFAULT_LEAGUES = ["Premier League", "UEFA Champions League", "FA Cup", "Championship"]
# Enable only response shapes whose official schemas/examples have been mapped explicitly. Other prefixes remain
# visible in the provider catalogue but cannot be selected until their sport-specific parsing is reviewed.
HIGHLIGHTLY_IMPLEMENTED_SPORTS = frozenset({"football", "cricket", "rugby", "basketball"})
SPORTS = {
    "bha_racing": ("Horse racing · British Horseracing Authority", "https://crate.horseracing.software/ics/fixtures", None, 4),
    "openboxing": ("Boxing · Open Boxing world title bouts", "https://openboxing.org/api/bouts/scheduled/index.json", None, 4),
    "pandascore": ("Esports · PandaScore", "https://api.pandascore.co/matches/upcoming", "pandascore", 24),
    "tennis_api": ("Tennis · Tennis API (RapidAPI)", f"https://{TENNIS_API_HOST}/tennis/v2/extend/api/events", "tennis_api", 40),
    "jolpica": ("Formula 1 · Jolpica (Ergast)", "https://api.jolpi.ca/ergast/f1/current.json", None, 6),
    "openf1": ("Formula 1 sessions · OpenF1", "https://api.openf1.org/v1/sessions", None, 6),
    "openligadb": ("Football · OpenLigaDB", "https://api.openligadb.de/getmatchdata", None, 24),
    "football_data": ("Football · football-data.org (PL, CL, Championship, top European leagues)", "https://api.football-data.org/v4/matches", "football_data", 45),
    "api_sports": ("Football · API-Sports (worldwide incl. FA Cup, EFL Cup, UEL, UECL, internationals)", "https://v3.football.api-sports.io/fixtures", "api_sports", 80),
    "api_sports_rugby": ("Rugby union & league · API-Sports", "https://v1.rugby.api-sports.io/games", "api_sports", 80),
    "api_sports_basketball": ("Basketball · API-Sports", "https://v1.basketball.api-sports.io/games", "api_sports", 80),
    "api_sports_hockey": ("Ice hockey · API-Sports", "https://v1.hockey.api-sports.io/games", "api_sports", 80),
    "api_sports_nfl": ("American football · API-Sports", "https://v1.american-football.api-sports.io/games", "api_sports", 80),
    "api_sports_baseball": ("Baseball · API-Sports", "https://v1.baseball.api-sports.io/games", "api_sports", 80),
    "api_sports_handball": ("Handball · API-Sports", "https://v1.handball.api-sports.io/games", "api_sports", 80),
    "api_sports_volleyball": ("Volleyball · API-Sports", "https://v1.volleyball.api-sports.io/games", "api_sports", 80),
    "api_sports_afl": ("Australian rules (AFL) · API-Sports", "https://v1.afl.api-sports.io/games", "api_sports", 80),
    "api_sports_mma": ("MMA · API-Sports", "https://v1.mma.api-sports.io/fights", "api_sports", 80),
    "thesportsdb": ("Multi-sport · TheSportsDB (free public key)", "https://www.thesportsdb.com/api/v1/json/123/eventsday.php", None, 200),
    "cricketdata": ("Cricket · CricketData.org (CricAPI)", "https://api.cricapi.com/v1/matches", "cricketdata", 60),
    # Free Basic is 100 requests/day. SLI intentionally sets an 80-call hard budget, leaving headroom for
    # selected on-demand detail requests if/when those are separately approved and integrated.
    "highlightly": ("Multi-sport · Highlightly All Sports API (RapidAPI)", HIGHLIGHTLY_BASE_URL, "highlightly", 80),
}
SPORT_FAMILY = {name: ("api_sports" if name.startswith("api_sports") else name) for name in SPORTS}
API_SPORTS_SPORT = {
    "api_sports": "football", "api_sports_rugby": "rugby", "api_sports_basketball": "basketball",
    "api_sports_hockey": "ice_hockey", "api_sports_nfl": "american_football", "api_sports_baseball": "baseball",
    "api_sports_handball": "handball", "api_sports_volleyball": "volleyball", "api_sports_mma": "mma",
    "api_sports_afl": "aussie_rules",
}
SOURCE_NOTES = {
    "highlightly": "RapidAPI All Sports API Basic is listed at 100 requests/day; SLI hard-stops at 80 and reserves 20. Verified mappers cover football, cricket, rugby and basketball. Free-tier clips are collected only for English Championship football, cricket and rugby; other sports remain disabled until their plan exclusions are mapped. Geo-restrictions are unavailable. No F1 or boxing prefix. API key is stored locally in Home Assistant. Feed delivery remains behind source publication/visibility settings.",
    "bha_racing": "Official British meeting dates and session labels. First-race times and TV availability require separate evidence. Private collection.",
    "openboxing": "Scheduled world title bouts with date-only timing, scheduled rounds, titles at stake and venue details when supplied. No card time, broadcaster or PPV is inferred; profile history is linked to Open Boxing where champion IDs exist.",
    "pandascore": "Optional PandaScore token. Upcoming fixtures only. The first 100 matches are collected; coverage may be partial. Private collection.",
    "tennis_api": "Optional RapidAPI key. Live singles and the first 50 upcoming matches per tour, when supplied. Check the RapidAPI plan for endpoint access and quota. Private collection.",
    "jolpica": "Ergast-compatible F1 calendar incl. practice/qualifying/sprint. CC BY-NC-SA attribution.",
    "openf1": "Historical F1 sessions with end times (2023+). Free historical access; live telemetry requires provider access.",
    "openligadb": "Community fixtures for selected German and European competitions. ODbL attribution/share-alike.",
    "football_data": "Free plan: 12 competitions incl. Premier League, Champions League, Championship, World Cup, Euros. 10 calls/min; delayed scores.",
    "api_sports": "One key works across these products. Provider quotas and season access depend on the product and plan.",
    "thesportsdb": "Free public key 123 (30 requests a minute): complete rounds first, then today's events for each chosen sport and the next 7 days for each chosen competition that no complete round covers. The free key returns at most 3 events per request.",
    "cricketdata": "Free lifetime plan 100 hits/day. Key travels in the query string (provider requirement); never logged.",
}
THESPORTSDB_DEFAULT_SPORTS = ["Soccer", "Rugby", "Cricket", "Motorsport", "Fighting", "Golf", "Darts", "Snooker",
                      "Tennis", "Ice Hockey", "Basketball", "American Football", "Cycling", "Horse Racing", "Wrestling"]
THESPORTSDB_SPORTS = THESPORTSDB_DEFAULT_SPORTS + ["Athletics", "Bowling", "eSports", "Boxing"]
# TheSportsDB competitions asked for day by day over the week ahead (eventsday.php?d=…&l=…). The free key returns at
# most 3 events per request, so a competition filter recovers fixtures a whole-sport day request would cut off.
# Ids checked with lookupleague.php on 15 November 2026.
THESPORTSDB_LEAGUES = {
    "5852": ("Rugby union · Nations Championship (November tests)", "Rugby"),
    "4714": ("Rugby union · Six Nations", "Rugby"),
    "4574": ("Rugby union · Rugby World Cup", "Rugby"),
    "4446": ("Rugby union · United Rugby Championship", "Rugby"),
    "4414": ("Rugby union · Premiership Rugby", "Rugby"),
    "4550": ("Rugby union · European Champions Cup", "Rugby"),
    "5418": ("Rugby union · European Challenge Cup", "Rugby"),
    "4415": ("Rugby league · Super League", "Rugby"),
    "4554": ("Darts · PDC", "Darts"),
    "4555": ("Snooker · World Snooker", "Snooker"),
    "4426": ("Golf · DP World Tour", "Golf"),
    "4443": ("MMA · UFC", "Fighting"),
}
THESPORTSDB_DEFAULT_LEAGUES = ["5852", "4714", "4446", "4414", "4550", "4415", "4554", "4555", "4443"]
THESPORTSDB_LEAGUE_DAYS = 7
OPENLIGADB_DEFAULT_LEAGUES = ("bl1", "bl2", "bl3")
OPENLIGADB_LEAGUES = {
    "bl1": ("Bundesliga", "Germany"),
    "bl2": ("2. Bundesliga", "Germany"),
    "bl3": ("3. Liga", "Germany"),
    "dfb": ("DFB-Pokal", "Germany"),
    "ffb1": ("Frauen-Bundesliga", "Germany"),
    "ucl": ("UEFA Champions League", "World"),
    "la1": ("La Liga", "Spain"),
}

ALLOW_HOSTS = {urllib.parse.urlparse(item[1]).hostname for item in list(EPG.values()) + list(SPORTS.values())}
ALLOW_HOSTS |= {"www.youtube.com"}       # public channel listings and the video lookup only (highlights.py)


class RedirectGuard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        verify_url(newurl)
        # Never forward provider credentials to a *different* allowed hostname.
        # A host allowlist alone cannot prevent this cross-origin credential leak.
        src = urllib.parse.urlsplit(req.full_url)
        dst = urllib.parse.urlsplit(newurl)
        if (src.hostname, src.port or 443) != (dst.hostname, dst.port or 443):
            raise ValueError("Cross-origin provider redirect blocked")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def verify_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in ALLOW_HOSTS or u.username or u.password or u.port not in (None, 443):
        raise ValueError("Source URL is not on the approved HTTPS provider list")


class UpstreamHTTPError(RuntimeError):
    def __init__(self, status, retry_after=None):
        super().__init__(f"HTTP {status} from upstream")
        self.status = status
        self.retry_after = retry_after


class ProviderRejected(ValueError):
    """Safe classification of a provider error envelope."""


_ISO_DAY = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


class PlanWindow(ProviderRejected):
    """A plan restriction that names the dates the key may read ("try from 2026-11-14 to 2026-11-16")."""

    def __init__(self, message, first, last):
        super().__init__(message)
        self.first, self.last = first, last


def api_sports_plan_window(payload):
    """(first, last) dates an API-Sports plan restriction allows, or None. Only the two dates are read."""
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if not isinstance(errors, dict):
        return None
    for key, value in errors.items():
        if str(key).casefold() not in {"plan", "subscription"} or not isinstance(value, str):
            continue
        days = _ISO_DAY.findall(value)
        if len(days) < 2:
            return None
        try:
            first, last = date.fromisoformat(days[0]), date.fromisoformat(days[1])
        except ValueError:
            return None
        return (first, last) if first <= last and (last - first).days <= 31 else None
    return None


def api_sports_error(payload):
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if not errors:
        return None
    keys = {str(key).casefold() for key in errors} if isinstance(errors, dict) else set()
    if keys & {"requests", "quota", "ratelimit", "rate_limit"}:
        return "Provider quota or rate limit"
    if keys & {"token", "key", "auth", "authentication"}:
        return "Provider rejected the API key"
    if keys & {"plan", "subscription", "season"}:
        return "Provider plan or season restriction"
    return "Provider rejected the requested scope"


# ---- wall-clock deadlines (audit 15 Nov, O1) -----------------------------------------------------------------------
# urllib's timeout is per socket read, so a server that drips one byte every 29 s could hold a request (and the
# collector's busy lock) for hours. Every fetch therefore has an overall deadline, read in chunks, and a source
# collection can carry a wider one. The deadline travels in a thread-local so callers (and test doubles of ``fetch``)
# keep the same signature.
REQUEST_DEADLINE = 120.0      # seconds, whole HTTP request including the body
SOURCE_DEADLINE = 900.0       # seconds, all requests and the parse of one source collection
READ_CHUNK = 65536
_clock = time.monotonic       # patched by tests
_deadline_scope = threading.local()


class DeadlineExceeded(TimeoutError):
    """An upstream request or a source collection ran past its wall-clock deadline."""


class Deadline:
    def __init__(self, seconds, clock=None):
        self._clock = clock or _clock
        self.seconds = float(seconds)
        self.at = self._clock() + self.seconds

    def remaining(self):
        return self.at - self._clock()

    def expired(self):
        return self.remaining() <= 0

    def check(self):
        if self.expired():
            raise DeadlineExceeded("Upstream request exceeded its deadline")


class deadline_scope:
    """``with deadline_scope(seconds):`` bounds every fetch and XMLTV parse made by this thread inside the block.
    ``request``: one request may take that long, for a file too large for the usual limit on a slow line."""

    def __init__(self, seconds, *, request=None):
        self.deadline = Deadline(seconds)
        self.deadline.request = request

    def __enter__(self):
        self._previous = getattr(_deadline_scope, "deadline", None)
        _deadline_scope.deadline = self.deadline
        return self.deadline

    def __exit__(self, *exc):
        _deadline_scope.deadline = self._previous
        return False


def current_deadline():
    return getattr(_deadline_scope, "deadline", None)


def out_of_time():
    """True when the enclosing source collection has used up its time (not merely one slow request)."""
    outer = current_deadline()
    return outer is not None and outer.expired()


def _request_deadline():
    """The tighter of one request's own limit and the enclosing source collection's remaining time."""
    outer = current_deadline()
    own = Deadline(getattr(outer, "request", None) or REQUEST_DEADLINE)
    return outer if outer is not None and outer.at < own.at else own


def _bound_socket(response, deadline):
    """Best effort: make the next blocking read wait no longer than the time left (never raises)."""
    try:
        sock = response.fp.raw._sock
        sock.settimeout(max(0.5, min(30.0, deadline.remaining())))
    except Exception:
        pass


def fetch(url, headers=None, max_bytes=14_000_000, *, response_headers=None):
    verify_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "SportsLiveInfo/0.3 (self-hosted EPG and sports collector)", **(headers or {})})
    opener = urllib.request.build_opener(RedirectGuard())
    deadline = _request_deadline()
    try:
        deadline.check()
        with opener.open(request, timeout=max(1.0, min(30.0, deadline.remaining()))) as response:
            # +1 permits explicit rejection without unbounded memory consumption.
            chunks, total = [], 0
            while total <= max_bytes:
                deadline.check()
                _bound_socket(response, deadline)
                chunk = response.read(min(READ_CHUNK, max_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            deadline.check()
            data = b"".join(chunks)
            if len(data) > max_bytes:
                raise ValueError("Provider response exceeded configured size limit")
            if response_headers is not None:
                for field in ("ETag", "Last-Modified", "Retry-After", "x-ratelimit-requests-remaining",
                              "x-ratelimit-requests-reset"):
                    value = response.headers.get(field)
                    if value and len(value) <= 256 and "\r" not in value and "\n" not in value:
                        response_headers[field] = value
            return data
    except urllib.error.HTTPError as exc:
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        exc.close()
        if exc.code == 304 and headers and ("If-None-Match" in headers or "If-Modified-Since" in headers):
            return None
        raise UpstreamHTTPError(exc.code, retry_after) from None
    except urllib.error.URLError:
        raise RuntimeError("Upstream network request failed") from None


def _utc(value):
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("Timestamp lacks an explicit offset")
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def _epoch(value):
    return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat(timespec="seconds")


def _season_label(value):
    """Conservative season label from an explicit provider season value, or None when unavailable."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return str(value) if 1800 <= value <= 2200 else None
    if isinstance(value, str):
        label = value.strip()
        return label if label and len(label) <= 40 else None
    if isinstance(value, dict):
        year = value.get("year")
        if isinstance(year, int) and not isinstance(year, bool) and 1800 <= year <= 2200:
            return str(year)
        start = value.get("startDate") or value.get("start_date")
        end = value.get("endDate") or value.get("end_date")
        if isinstance(start, str) and re.match(r"^\d{4}", start):
            start_year = start[:4]
            if isinstance(end, str) and re.match(r"^\d{4}", end) and end[:4] != start_year:
                return "%s/%s" % (start_year, end[2:4])
            return start_year
    return None


_LIVE = {"1h", "2h", "ht", "et", "bt", "p", "pt", "live", "in_play", "paused", "int", "q1", "q2", "q3", "q4", "ot",
         "in progress", "1st half", "2nd half", "half time", "halftime", "extra time", "break time", "penalty in progress"}
_FINISHED = {"ft", "aet", "pen", "finished", "match finished", "after over time", "after penalties", "awarded", "awd", "wo", "aw",
             "ended", "aot", "ap", "complete", "completed", "result"}
_POSTPONED = {"pst", "post", "postponed", "match postponed", "susp", "suspended", "delayed"}
_CANCELLED = {"canc", "cancelled", "canceled", "abd", "abandoned", "intr", "interrupted"}
_SCHEDULED = {"ns", "tbd", "scheduled", "timed", "not started", "time to be defined", ""}


# Audit 15 Nov (C6): API-Sports product codes for play in progress that the shared table above did not know, so live
# games read "unknown". Kept per product: a bare "IN" means "in progress" only in the MMA API.
_API_SPORTS_LIVE = {
    "ice_hockey": {"p1", "p2", "p3", "ot", "pt", "bt"},           # periods, overtime, penalties, break
    "baseball": {"in%d" % n for n in range(1, 21)},                # innings 1-9 and extra innings
    "volleyball": {"s1", "s2", "s3", "s4", "s5"},                  # sets
    "mma": {"in", "eor", "live"},                                  # in progress, end of round
    "aussie_rules": {"q1", "q2", "q3", "q4", "qt", "ht", "bt"},   # quarters, quarter/half time
    "basketball": {"q1", "q2", "q3", "q4", "ot", "bt", "ht"},
    "american_football": {"q1", "q2", "q3", "q4", "ot", "ht"},
    "handball": {"1h", "2h", "ht", "et", "bt", "pt"},
    "rugby": {"1h", "2h", "ht", "et", "bt", "pt"},
}


def status_of(raw, sport=None):
    """Normalised status; ``sport`` (an API-Sports product's sport) adds that product's own live codes."""
    value = str(raw or "").strip().casefold()
    for state, values in (("live", _LIVE), ("finished", _FINISHED), ("postponed", _POSTPONED),
                          ("cancelled", _CANCELLED), ("scheduled", _SCHEDULED)):
        if value in values:
            return state
    if value in _API_SPORTS_LIVE.get(sport, ()):
        return "live"
    return "unknown"


# ---- scores (feed sli/1.7, capability "scores"; default OFF, see docs/FEED_CONTRACT_SLI_V1.md section 4.4) ------------
# Sources whose scores may ever be published, and only when the owner lists them in config ``score_approvals`` after
# reading their terms. TheSportsDB, Jolpica, OpenF1 and every other source are never eligible. football-data.org is
# wired for final scores only. The API-Sports MMA product has no scores here.
SCORE_ELIGIBLE = {name: ("final" if name == "football_data" else "live_and_final")
                  for name in ("api_sports", "api_sports_rugby", "api_sports_basketball", "api_sports_hockey",
                               "api_sports_nfl", "api_sports_baseball", "api_sports_handball", "api_sports_volleyball",
                               "api_sports_afl", "football_data", "highlightly")}
# Sports whose scores v1 may carry. Tennis, cricket, golf, motorsport, boxing and MMA are excluded by design.
SCORE_SPORTS = frozenset({"football", "rugby", "rugby_union", "rugby_league", "basketball", "ice_hockey",
                          "american_football", "baseball", "handball", "volleyball", "aussie_rules"})
# Closed period vocabulary: 1H HT 2H ET PEN FT AET (AET also covers "after overtime"), basketball/NFL/AFL Q1-Q4,
# hockey P1-P3, OT. Anything else (break times, baseball innings, volleyball sets) is null: never invented.
SCORE_PERIODS = frozenset({"1H", "HT", "2H", "ET", "PEN", "FT", "AET", "Q1", "Q2", "Q3", "Q4", "P1", "P2", "P3", "OT"})
_PERIOD_OF_STATUS = {
    "1h": "1H", "ht": "HT", "2h": "2H", "et": "ET", "p": "PEN", "pt": "PEN", "ap": "PEN", "pen": "PEN", "ft": "FT",
    "aet": "AET", "aot": "AET", "q1": "Q1", "q2": "Q2", "q3": "Q3", "q4": "Q4", "p1": "P1", "p2": "P2", "p3": "P3",
    "ot": "OT",
}
# Awarded or walkover results carry no played score.
_NO_SCORE_STATUS = {"awd", "wo", "aw", "awarded"}


def score_period(raw_status):
    """Canonical period for a provider status code, or None (break times, innings, sets and unknown codes)."""
    return _PERIOD_OF_STATUS.get(str(raw_status or "").strip().casefold())


def _points(value):
    """A non-negative whole number from an API-Sports score cell: an int, a digit string, or a dict holding its
    ``total`` (basketball, NFL, baseball) or ``score`` (AFL). Anything else (null before the start) is None."""
    if isinstance(value, dict):
        value = value.get("total") if value.get("total") is not None else value.get("score")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value < 1000 else None
    if isinstance(value, str) and value.isdigit() and len(value) < 4:
        return int(value)
    return None


def _score_of(home, away, raw_status, status_normalized):
    """``{"home", "away", "period"}`` in the record's own participants order, or None when it is not certain:
    both sides must be whole numbers and the status live or finished (never awarded, abandoned or postponed)."""
    if status_normalized not in ("live", "finished") or str(raw_status or "").strip().casefold() in _NO_SCORE_STATUS:
        return None
    home, away = _points(home), _points(away)
    if home is None or away is None:
        return None
    return {"home": home, "away": away, "period": score_period(raw_status)}


def xmltv_time(value):
    value = (value or "").strip()
    if value.endswith("Z"):
        value = value[:-1].rstrip() + " +0000"
    for fmt in ("%Y%m%d%H%M%S %z", "%Y%m%d%H%M %z"):
        try:
            return datetime.strptime(value, fmt).astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            pass
    raise ValueError("XMLTV time missing explicit UTC offset or invalid")


def _display_name(node, fallback):
    names = node.findall("display-name")
    for preferred in names:
        if (preferred.get("lang") or "").lower().startswith("en") and preferred.text:
            return preferred.text
    for name in names:
        if name.text:
            return name.text
    return fallback


class _LimitedXmlInput:
    """Provide bounded bytes to ElementTree without expanding the entire gzip.

    The rolling tail also detects DTD/ENTITY declarations split across chunk
    boundaries. Peak decompression memory is bounded independently of the
    compressed HTTP response size.
    """

    def __init__(self, stream, byte_limit, strip_xmltv_dtd=False):
        self.deadline = current_deadline()    # a parse is bounded by the enclosing source collection too
        self.stream = stream
        self.byte_limit = byte_limit
        self.total = 0
        self.tail = b""
        self.strip_xmltv_dtd = strip_xmltv_dtd

    def read(self, size=-1):
        size = 65536 if size is None or size < 0 else min(size, 65536)
        if self.deadline is not None:
            self.deadline.check()
        payload = self.stream.read(min(size, self.byte_limit - self.total + 1))
        self.total += len(payload)
        if self.total > self.byte_limit:
            raise ValueError("XMLTV decompressed past safety limit")
        if self.strip_xmltv_dtd:
            # ElementTree's first read covers these prologues. A truncated
            # or altered declaration still goes through the guard.
            self.strip_xmltv_dtd = False
            payload = _XMLTV_DTD_PROLOGUE.sub(rb"\1", payload, count=1)
        marker = (self.tail + payload).upper()
        if b"<!DOCTYPE" in marker or b"<!ENTITY" in marker or b"\x00" in payload:
            raise ValueError("XMLTV declarations and entities are not allowed")
        self.tail = marker[-16:]
        return payload


class _ParseGate:
    """Global limit on concurrent XMLTV parses (audit 15 Nov, O3, C4): the scheduled lane, the coverage survey and
    the Ingress test button each parse in their own thread, and two large guides at once can exhaust the mini PC."""

    def __init__(self, limit=1):
        self._cond = threading.Condition()
        self.limit, self.active, self.peak = limit, 0, 0

    def acquire(self, timeout):
        end = _clock() + timeout
        with self._cond:
            while self.active >= self.limit:
                left = end - _clock()
                if left <= 0:
                    raise DeadlineExceeded("Another guide is still being parsed; try again later")
                self._cond.wait(min(left, 5.0))
            self.active += 1
            self.peak = max(self.peak, self.active)

    def release(self):
        with self._cond:
            self.active -= 1
            self._cond.notify()


PARSE_CONCURRENCY = 1
PARSE_WAIT = 600.0            # seconds a parse may queue behind another
PARSE_GATE = _ParseGate(PARSE_CONCURRENCY)


def decode_xmltv(raw, source, max_expanded=None, max_programmes=100_000, max_channels=40_000, describe=None):
    """Stream bounded XMLTV (plain, gzip or xz) with source-aware programme detail.

    ``describe``: (from, to) as UTC datetimes; programmes on air between them keep a short description, for the private guide
    files (``guide_supplement``). Without it no description is kept.

    One parse at a time process-wide (``PARSE_GATE``). This is private source collection, never licence approval for
    redistribution.
    """
    outer = current_deadline()
    PARSE_GATE.acquire(max(1.0, min(PARSE_WAIT, outer.remaining())) if outer is not None else PARSE_WAIT)
    try:
        return _decode_xmltv(raw, source, max_expanded, max_programmes, max_channels, describe)
    finally:
        PARSE_GATE.release()


_DSTV_MATCH = re.compile(r"^'(.{5,220}?)'\.(?:\s+(LIVE)\b|\s|$)")


def _decode_xmltv(raw, source, max_expanded, max_programmes, max_channels, describe=None):
    first, last = (moment.astimezone(timezone.utc).isoformat(timespec="seconds") for moment in describe) if describe else ("", "")
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("Empty XMLTV input")
    if raw[:2] == b"\x1f\x8b":
        stream = gzip.GzipFile(fileobj=io.BytesIO(raw))
    elif raw[:6] == b"\xfd7zXZ\x00":            # .xz (M3UPT guides); expansion bounded below as for gzip
        stream = lzma.LZMAFile(io.BytesIO(raw))
    else:
        stream = io.BytesIO(raw)
    if max_expanded is None:
        max_expanded = EPG_EXPANDED_LIMITS.get(source, 65_000_000)
    channels, icons, programmes, bad = {}, {}, [], 0
    root = None
    with stream:
        for event, node in ET.iterparse(
                _LimitedXmlInput(stream, max_expanded, True),
                events=("start", "end")):
            if root is None:
                root = node
                if root.tag != "tv":
                    raise ValueError("Not an XMLTV programme guide")
            if event != "end":
                continue
            if node.tag == "channel":
                if len(channels) >= max_channels:
                    raise ValueError("XMLTV channel count exceeded safety limit")
                channel_id = node.get("id", "")[:180]
                name = _display_name(node, channel_id)
                if channel_id:
                    channels[channel_id] = name[:180]
                    icon = node.find("icon")
                    if icon is not None and (icon.get("src") or "").startswith("https://"):
                        icons[channel_id] = icon.get("src")[:300]
                node.clear()
            elif node.tag == "programme":
                if len(programmes) >= max_programmes:
                    raise ValueError("XMLTV programme count exceeded safety limit")
                try:
                    start, end = xmltv_time(node.get("start")), xmltv_time(node.get("stop"))
                    title_node = node.find("title")
                    title = (title_node.text or "").strip() if title_node is not None else ""
                    if not title or end <= start:
                        raise ValueError("Incomplete programme")
                    subtitle, live = (node.findtext("sub-title") or "").strip(), node.find("live") is not None
                    if source == "mjh_dstv_za" and not subtitle:
                        # DStv shortens titles ("PL 26/27: Chelsea v A Villa") and writes the match in full, and "LIVE",
                        # at the start of the description. Only those two facts are read; the description is not kept.
                        full = _DSTV_MATCH.match((node.findtext("desc") or "").strip())
                        if full:
                            subtitle, live = full.group(1), live or bool(full.group(2))
                    if COUNTRY_BY_SOURCE.get(source) in racing.MARKETS and re.search(r"(?i)\brac(?:ing|e ?day)\b", title + " " + subtitle):
                        # Racing channels name the day's courses only in the description. The course names are all that is read.
                        courses = racing.courses_named(title, subtitle, node.findtext("desc") or "")
                        if courses:
                            named = ", ".join(course.title() for course in courses)
                            subtitle, live = (subtitle + ": " + named if subtitle else named), True
                    programmes.append({
                        "channel_id": node.get("channel", "")[:180],
                        "start_utc": start, "end_utc": end,
                        "title": title[:240],
                        "subtitle": subtitle[:240],
                        # Used only by the private guide files; otherwise not kept (audit C4: slim records).
                        "description": " ".join((node.findtext("desc") or "").split())[:201] if first < end and start < last else "",
                        "categories": [cat.text.strip()[:60] for cat in node.findall("category")
                                       if cat.text and cat.text.strip()][:5],
                        "is_live": live,
                        "is_repeat": node.find("previously-shown") is not None,
                        "is_premiere": node.find("premiere") is not None,
                        "episode_num": (node.findtext("episode-num") or "").strip()[:40],
                        "language": title_node.get("lang", "")[:12] if title_node is not None else "",
                        "source_id": source,
                    })
                except ValueError:
                    bad += 1
                node.clear()
                # ElementTree retains sibling references; release them in
                # bounded batches AFTER their complete end event.
                if root is not None and len(root) > 512:
                    root.clear()
    orphans = sum(1 for p in programmes if p["channel_id"] not in channels)
    return {"source_id": source, "channels": channels, "channel_icons": icons,
            "programmes": programmes, "invalid_programmes": bad,
            "orphaned_programmes": orphans, "source_redistribution_approved": False}


_F1_SESSIONS = {"race": "race", "FirstPractice": "practice1", "SecondPractice": "practice2", "ThirdPractice": "practice3",
                "Qualifying": "qualifying", "Sprint": "sprint", "SprintQualifying": "sprint_qualifying",
                "SprintShootout": "sprint_qualifying"}
# Session labels for event titles ("<raceName> — <label>"), so practice, qualifying and race are distinguishable.
_F1_LABELS = {"race": "Race", "FirstPractice": "Practice 1", "SecondPractice": "Practice 2", "ThirdPractice": "Practice 3",
              "Qualifying": "Qualifying", "Sprint": "Sprint", "SprintQualifying": "Sprint Qualifying",
              "SprintShootout": "Sprint Shootout"}


def f1_events(data):
    obj = json.loads(data)
    table = obj.get("MRData", {}).get("RaceTable", {})
    if not isinstance(table.get("Races"), list):
        raise ValueError("Jolpica F1 races payload missing or invalid")
    rows = table["Races"]
    events = []
    for race in rows:
        try:
            circuit = race.get("Circuit", {})
            location = circuit.get("Location", {})
            season, round_ = str(race["season"]), str(race["round"])
            sessions = [("race", race)]
            sessions.extend((key, race[key]) for key in ("FirstPractice", "SecondPractice", "ThirdPractice", "Qualifying", "Sprint", "SprintQualifying", "SprintShootout") if key in race)
            for kind, entry in sessions:
                if not entry.get("date"):
                    continue
                if entry.get("time"):
                    utc = datetime.fromisoformat(entry["date"] + "T" + entry["time"].replace("Z", "+00:00")).astimezone(timezone.utc)
                    precision = "scheduled"
                elif kind == "race":
                    # A confirmed race date without a time is still a real fixture.
                    utc = datetime.fromisoformat(entry["date"] + "T12:00:00+00:00")
                    precision = "date_only"
                else:
                    continue
                event = {"id": f"f1:{season}:{round_}:{kind}", "sport": "motorsport", "competition": "Formula 1", "event_type": kind,
                               "season": season, "round": round_, "circuit_id": str(circuit.get("circuitId") or ""),
                               "session": _F1_SESSIONS[kind],
                               "title": "%s — %s" % (race.get("raceName", "Formula 1"), _F1_LABELS[kind]),
                               "start_utc": utc.isoformat(timespec="seconds"), "start_precision": precision,
                               # The calendar gives no end time or result, so a session is only ever "scheduled" here.
                               "status_normalized": "scheduled",
                               "venue": circuit.get("circuitName", ""), "country": location.get("country", ""),
                               "source_id": "jolpica", "broadcasts": [], "broadcast_verified": False}
                if isinstance(location.get("locality"), str) and location["locality"].strip():
                    event["venue_city"] = location["locality"].strip()[:100]
                    event["venue_city_source_ids"] = ["jolpica"]
                if isinstance(location.get("country"), str) and location["country"].strip():
                    event["venue_country"] = location["country"].strip()[:80]
                    event["venue_country_source_ids"] = ["jolpica"]
                events.append(event)
        except (KeyError, ValueError, TypeError):
            continue
    return events


_OPENF1_SESSIONS = {"practice 1": "practice1", "practice 2": "practice2", "practice 3": "practice3", "qualifying": "qualifying",
                    "sprint": "sprint", "sprint qualifying": "sprint_qualifying", "sprint shootout": "sprint_qualifying", "race": "race"}


def openf1_events(data, now=None):
    now = now or datetime.now(timezone.utc)
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("OpenF1 sessions payload missing or invalid")
    events = []
    for row in rows:
        try:
            name = str(row["session_name"])
            session = _OPENF1_SESSIONS.get(name.casefold())
            if not session:
                continue
            place = row.get("country_name") or row.get("location") or ""
            event = {"id": "openf1:%s" % row["session_key"], "sport": "motorsport", "competition": "Formula 1",
                     "event_type": name, "session": session, "season": _season_label(row.get("year")),
                     "circuit_id": str(row.get("circuit_key")) if row.get("circuit_key") not in (None, "") else None,
                     "title": ("Formula 1 %s — %s" % (place, name)) if place else "Formula 1 — %s" % name,
                     "start_utc": _utc(row["date_start"]), "start_precision": "scheduled", "status_normalized": "scheduled",
                     "venue": row.get("circuit_short_name") or row.get("location") or "", "country": row.get("country_name") or "",
                     "source_id": "openf1", "broadcasts": [], "broadcast_verified": False}
            if isinstance(row.get("location"), str) and row["location"].strip() \
                    and isinstance(row.get("circuit_short_name"), str) and row["circuit_short_name"].strip():
                event["venue_city"] = row["location"].strip()[:100]
                event["venue_city_source_ids"] = ["openf1"]
            if isinstance(row.get("country_name"), str) and row["country_name"].strip():
                event["venue_country"] = row["country_name"].strip()[:80]
                event["venue_country_source_ids"] = ["openf1"]
            if row.get("meeting_key") not in (None, ""):
                event["weekend_key"] = str(row["meeting_key"])    # internal: the feed's F1 weekend_id (metadata.f1_fields)
            if row.get("date_end"):
                event["end_utc"] = _utc(row["date_end"])
                # "finished" only when the provider itself gives an end time that has already passed.
                if datetime.fromisoformat(event["end_utc"]) < now:
                    event["status_normalized"] = "finished"
            events.append(event)
        except (KeyError, ValueError, TypeError):
            continue
    return events


def _venue_capacity(value):
    """Return a plausible explicitly supplied venue capacity; do not infer it from attendance or seating text."""
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        return None
    try:
        capacity = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return capacity if 1 <= capacity <= 2_000_000 else None


def _set_venue_fact(event, field, value):
    """Attach a validated venue fact with its exact contributing provider (local metadata only)."""
    if value in (None, ""):
        return
    event[field] = value
    source_id = event.get("source_id")
    if isinstance(source_id, str) and source_id:
        event[field + "_source_ids"] = [source_id]


def _football_data_name(value):
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip()[:100] if isinstance(value, str) and value.strip() else ""


def _football_data_person_id(value):
    """Preserve a bounded provider-local person ID when the existing match payload supplies one."""
    raw = value.get("id") if isinstance(value, dict) else None
    if isinstance(raw, int) and not isinstance(raw, bool) and 0 < raw <= 9_999_999_999_999_999:
        return str(raw)
    if isinstance(raw, str) and re.fullmatch(r"[1-9][0-9]{0,15}", raw.strip()):
        return raw.strip()
    return None


def _football_data_minute(value):
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number <= 150 else None


def _football_data_detail(match):
    """Normalize optional detail embedded in an existing match response; never performs a detail request."""
    score = match.get("score") if isinstance(match.get("score"), dict) else {}
    score_periods = {}
    for source, target in (("halfTime", "half_time"), ("fullTime", "full_time"),
                           ("extraTime", "extra_time"), ("penalties", "penalties")):
        period = score.get(source) if isinstance(score.get(source), dict) else {}
        home, away = period.get("homeTeam"), period.get("awayTeam")
        if all(isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 for value in (home, away)):
            score_periods[target] = [home, away]
    timeline = []
    for row in (match.get("goals") if isinstance(match.get("goals"), list) else [])[:50]:
        if not isinstance(row, dict):
            continue
        player = _football_data_name(row.get("scorer"))
        team = _football_data_name(row.get("team"))
        if not player and not team:
            continue
        item = {"kind": "goal", "minute": _football_data_minute(row.get("minute")),
                "extra_minute": _football_data_minute(row.get("extraTime")), "team": team,
                "player": player, "detail": str(row.get("type") or "")[:40]}
        person_id = _football_data_person_id(row.get("scorer"))
        if person_id:
            item["player_id"] = person_id
        assist = _football_data_name(row.get("assist"))
        if assist:
            item["assist"] = assist
            assist_id = _football_data_person_id(row.get("assist"))
            if assist_id:
                item["assist_id"] = assist_id
        timeline.append(item)
    for row in (match.get("bookings") if isinstance(match.get("bookings"), list) else [])[:50]:
        if not isinstance(row, dict):
            continue
        player, team = _football_data_name(row.get("player")), _football_data_name(row.get("team"))
        if not player and not team:
            continue
        item = {"kind": "booking", "minute": _football_data_minute(row.get("minute")),
                "extra_minute": _football_data_minute(row.get("extraTime")), "team": team,
                "player": player, "detail": str(row.get("card") or "Card")[:40]}
        person_id = _football_data_person_id(row.get("player"))
        if person_id:
            item["player_id"] = person_id
        timeline.append(item)
    for row in (match.get("substitutions") if isinstance(match.get("substitutions"), list) else [])[:50]:
        if not isinstance(row, dict):
            continue
        player_out, player_in = _football_data_name(row.get("playerOut")), _football_data_name(row.get("playerIn"))
        team = _football_data_name(row.get("team"))
        if not player_out and not player_in:
            continue
        item = {"kind": "substitution", "minute": _football_data_minute(row.get("minute")),
                "extra_minute": _football_data_minute(row.get("extraTime")), "team": team,
                "player_out": player_out, "player_in": player_in}
        player_out_id = _football_data_person_id(row.get("playerOut"))
        player_in_id = _football_data_person_id(row.get("playerIn"))
        if player_out_id:
            item["player_out_id"] = player_out_id
        if player_in_id:
            item["player_in_id"] = player_in_id
        timeline.append(item)
    timeline.sort(key=lambda item: (item.get("minute") is None, item.get("minute") or 0,
                                    item.get("extra_minute") or 0))
    teams = []
    for side, label in (("homeTeam", "home"), ("awayTeam", "away")):
        source = match.get(side) if isinstance(match.get(side), dict) else {}
        team = {"side": label, "name": _football_data_name(source.get("name"))}
        formation = source.get("formation")
        if isinstance(formation, str) and formation.strip():
            team["formation"] = formation.strip()[:30]
        coach = _football_data_name(source.get("coach"))
        if coach:
            team["coach"] = coach
        for field, target in (("lineup", "starters"), ("bench", "bench")):
            players = source.get(field) if isinstance(source.get(field), list) else []
            cleaned = []
            for player in players[:30]:
                if not isinstance(player, dict):
                    continue
                name = _football_data_name(player)
                if not name:
                    continue
                entry = {"name": name}
                person_id = _football_data_person_id(player)
                if person_id:
                    entry["provider_person_id"] = person_id
                role = player.get("position")
                if isinstance(role, str) and role.strip():
                    entry["position"] = role.strip()[:30]
                shirt = player.get("shirtNumber")
                if isinstance(shirt, int) and not isinstance(shirt, bool) and 0 <= shirt <= 99:
                    entry["shirt"] = shirt
                cleaned.append(entry)
            if cleaned:
                team[target] = cleaned
        if any(key in team for key in ("formation", "coach", "starters", "bench")):
            teams.append(team)
    detail = {}
    if score_periods:
        detail["score_periods"] = score_periods
    duration = score.get("duration")
    if duration in ("REGULAR", "EXTRA_TIME", "PENALTY_SHOOTOUT"):
        detail["duration"] = duration
    if timeline:
        detail["timeline"] = timeline
    if teams:
        detail["teams"] = teams
    minute = _football_data_minute(match.get("minute"))
    if minute is not None:
        clock = {"minute": minute}
        injury_time = _football_data_minute(match.get("injuryTime"))
        if injury_time is not None and injury_time <= 30:
            clock["injury_time"] = injury_time
        detail["match_clock"] = clock
    attendance = match.get("attendance")
    if isinstance(attendance, int) and not isinstance(attendance, bool) and 0 <= attendance <= 250_000:
        detail["attendance"] = attendance
    referees = []
    for official in (match.get("referees") if isinstance(match.get("referees"), list) else [])[:10]:
        if not isinstance(official, dict):
            continue
        name = _football_data_name(official.get("name"))
        role = official.get("type")
        if not name or not isinstance(role, str) or not re.fullmatch(r"[A-Z0-9_]{1,40}", role):
            continue
        referees.append({"name": name, "role": role})
    if referees:
        detail["referees"] = referees
    return detail or None


def football_data_events(data):
    payload = json.loads(data)
    if not isinstance(payload.get("matches"), list):
        raise ValueError("football-data.org matches payload missing or invalid")
    matches = payload["matches"]
    events = []
    for m in matches:
        try:
            when = m.get("utcDate")
            if not when:
                continue
            utc = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(timezone.utc)
            home_team, away_team = m.get("homeTeam") or {}, m.get("awayTeam") or {}
            home = home_team.get("name") or "TBC"
            away = away_team.get("name") or "TBC"
            competition = m.get("competition") or {}
            raw_status = m.get("status", "SCHEDULED")
            event = ({"id": "football-data:%s" % m["id"], "sport": "football", "competition": competition.get("name", ""),
                           "season": _season_label(m.get("season")),
                           "competition_code": "fd:%s" % competition["code"] if competition.get("code") else None,
                           "competition_country": (m.get("area") or competition.get("area") or {}).get("name", ""),
                           "event_type": "match", "title": f"{home} v {away}", "participants": [home, away],
                           "participants_short": [home_team.get("shortName") or home, away_team.get("shortName") or away],
                           "start_utc": utc.isoformat(timespec="seconds"),
                           # SCHEDULED = date known, kick-off not yet fixed; TIMED = kick-off set.
                           "start_precision": "provisional" if raw_status == "SCHEDULED" else "scheduled",
                           "status": raw_status, "status_normalized": status_of(raw_status),
                           "stage": m.get("stage") or "", "round": str(m.get("matchday") or ""), "venue": m.get("venue") or "",
                           "source_id": "football_data", "broadcasts": [], "broadcast_verified": False})
            # Final scores only, and only a result decided in regular time: extra time and shootouts are not read
            # (the full-time cell is not reliably "after 90 minutes" there), so nothing is carried when uncertain.
            result = m.get("score") if isinstance(m.get("score"), dict) else {}
            full = result.get("fullTime") if isinstance(result.get("fullTime"), dict) else {}
            score = (_score_of(full.get("home"), full.get("away"), "FT", "finished")
                     if raw_status == "FINISHED" and result.get("duration") == "REGULAR" else None)
            if score:
                event["score"] = score
            detail = _football_data_detail(m)
            if detail:
                event["football_detail"] = detail
            events.append(event)
        except (ValueError, KeyError, TypeError):
            continue
    return events


# Team crest REFERENCES (not images). API-Sports team ids are carried as {"src": "apisports", "ref": "<product>/teams/<id>"}
# so a reader can build media.api-sports.io/<ref>.png itself; SLI never fetches, stores or mirrors an image, and the
# logo URL in the payload is deliberately ignored. Index-aligned with ``participants``; absent when no side has an id.
API_SPORTS_CREST_PRODUCT = {
    "api_sports": "football", "api_sports_rugby": "rugby", "api_sports_basketball": "basketball",
    "api_sports_hockey": "hockey", "api_sports_nfl": "american-football", "api_sports_baseball": "baseball",
    "api_sports_handball": "handball", "api_sports_volleyball": "volleyball", "api_sports_afl": "afl",
}


def _api_sports_crests(source_id, teams):
    product = API_SPORTS_CREST_PRODUCT.get(source_id)
    if not product or not isinstance(teams, dict):
        return None
    refs = []
    for side in ("home", "away"):
        team = teams.get(side)
        team_id = team.get("id") if isinstance(team, dict) else None
        if isinstance(team_id, int) and not isinstance(team_id, bool) and team_id > 0:
            refs.append({"src": "apisports", "ref": "%s/teams/%d" % (product, team_id)})
        else:
            refs.append(None)
    return refs if any(refs) else None


def _api_sports_competition_logo(source_id, league):
    """Competition logo REFERENCE ``{"src": "apisports", "ref": "<product>/leagues/<id>"}`` from the league id the payload
    already carries (the logo URL is ignored, as for crests). None without a valid id."""
    product = API_SPORTS_CREST_PRODUCT.get(source_id)
    league_id = league.get("id") if isinstance(league, dict) else None
    if product and isinstance(league_id, int) and not isinstance(league_id, bool) and league_id > 0:
        return {"src": "apisports", "ref": "%s/leagues/%d" % (product, league_id)}
    return None


def _api_sports_football_score_pair(value):
    """Return a bounded football score pair from the existing API-Sports fixture score shape."""
    if isinstance(value, str):
        match = re.fullmatch(r"(\d{1,2})-(\d{1,2})", value.strip())
        return [int(match.group(1)), int(match.group(2))] if match else None
    if isinstance(value, dict):
        home, away = value.get("home"), value.get("away")
        if all(isinstance(item, int) and not isinstance(item, bool) and 0 <= item <= 99 for item in (home, away)):
            return [home, away]
    return None


def api_sports_events(data):
    payload = json.loads(data)
    if payload.get("errors"):
        raise ValueError("API-Sports reported an upstream data error")
    paging = payload.get("paging") or {}
    if int(paging.get("total", 1)) > int(paging.get("current", 1)):
        raise ValueError("API-Sports fixture page incomplete; keep previous last-good")
    rows = payload.get("response")
    if not isinstance(rows, list):
        raise ValueError("API-Sports fixtures payload missing or invalid")
    events = []
    for row in rows:
        try:
            fixture = row["fixture"]
            when = datetime.fromisoformat(fixture["date"].replace("Z", "+00:00")).astimezone(timezone.utc)
            teams = row.get("teams") or {}
            home = (teams.get("home") or {}).get("name") or "TBC"
            away = (teams.get("away") or {}).get("name") or "TBC"
            league = row.get("league") or {}
            short = (fixture.get("status") or {}).get("short", "NS")
            event = ({"id": f"api-sports:{fixture['id']}", "sport": "football", "competition": league.get("name", ""),
                           "season": _season_label(league.get("season")),
                           "competition_code": "as:%s" % league["id"] if league.get("id") else None,
                           "competition_country": league.get("country") or "",
                           "event_type": "match", "title": f"{home} v {away}", "participants": [home, away],
                           "start_utc": when.isoformat(timespec="seconds"),
                           "start_precision": "time_tbc" if short == "TBD" else "scheduled",
                           "status": short, "status_normalized": status_of(short), "round": league.get("round") or "",
                           "venue": (fixture.get("venue") or {}).get("name") or "",
                           "source_id": "api_sports", "broadcasts": [], "broadcast_verified": False})
            venue = fixture.get("venue") if isinstance(fixture.get("venue"), dict) else {}
            if isinstance(venue.get("city"), str) and venue["city"].strip():
                _set_venue_fact(event, "venue_city", venue["city"].strip()[:100])
            capacity = _venue_capacity(venue.get("capacity"))
            if capacity is not None:
                _set_venue_fact(event, "venue_capacity", capacity)
            goals = row.get("goals") or {}
            score = _score_of(goals.get("home"), goals.get("away"), short, event["status_normalized"])
            if score:
                event["score"] = score      # kept in the record's own order; the feed decides whether it is published
            raw_score = row.get("score") if isinstance(row.get("score"), dict) else {}
            period_scores = {}
            for source, target in (("halftime", "half_time"), ("fulltime", "full_time"),
                                   ("extratime", "extra_time"), ("penalty", "penalties")):
                pair = _api_sports_football_score_pair(raw_score.get(source))
                if pair:
                    period_scores[target] = pair
            if period_scores:
                event["football_detail"] = {"score_periods": period_scores}
            crests = _api_sports_crests("api_sports", teams)
            if crests:
                event["participant_crests"] = crests
            logo = _api_sports_competition_logo("api_sports", league)
            if logo:
                event["competition_logo"] = logo
            events.append(event)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return events


def api_sports_games_events(data, source_id, sport):
    """Shared decoder for API-Sports v1 'games' APIs (rugby, basketball, hockey, NFL, baseball, handball, volleyball).

    The epoch timestamp is preferred because it is unambiguous; the NFL API
    nests date/status inside a 'game' object.
    """
    payload = json.loads(data)
    if payload.get("errors"):
        raise ValueError("API-Sports reported an upstream data error")
    rows = payload.get("response")
    if not isinstance(rows, list):
        raise ValueError("API-Sports games payload missing or invalid")
    events = []
    for row in rows:
        try:
            game = row.get("game") if isinstance(row.get("game"), dict) else row
            raw_date = game.get("date")
            timestamp = game.get("timestamp") or (raw_date.get("timestamp") if isinstance(raw_date, dict) else None)
            if timestamp:
                start = _epoch(timestamp)
            elif isinstance(raw_date, str):
                start = _utc(raw_date)
            else:
                continue
            teams = row.get("teams") or {}
            home = (teams.get("home") or {}).get("name") or "TBC"
            away = (teams.get("away") or {}).get("name") or "TBC"
            league = row.get("league") or {}
            country = row.get("country") or league.get("country") or {}
            short = (game.get("status") or {}).get("short", "NS")
            event = ({"id": "%s:%s" % (source_id.replace("_", "-"), game["id"]), "sport": sport,
                           "competition": league.get("name", ""), "season": _season_label(league.get("season")),
                           "competition_code": "as-%s:%s" % (sport, league["id"]) if league.get("id") else None,
                           "competition_country": country.get("name", "") if isinstance(country, dict) else str(country),
                           "event_type": "match", "title": f"{home} v {away}", "participants": [home, away],
                           "start_utc": start, "start_precision": "time_tbc" if short in ("TBD", "NS-TBD") else "scheduled",
                           "status": short, "status_normalized": status_of(short, sport),
                           "round": str(row.get("week") or game.get("week") or game.get("stage") or ""),
                           "venue": (game.get("venue") or {}).get("name", "") if isinstance(game.get("venue"), dict) else "",
                           "source_id": source_id, "broadcasts": [], "broadcast_verified": False})
            venue = game.get("venue") if isinstance(game.get("venue"), dict) else {}
            if isinstance(venue.get("city"), str) and venue["city"].strip():
                _set_venue_fact(event, "venue_city", venue["city"].strip()[:100])
            capacity = _venue_capacity(venue.get("capacity"))
            if capacity is not None:
                _set_venue_fact(event, "venue_capacity", capacity)
            points = row.get("scores") if isinstance(row.get("scores"), dict) else {}
            score = _score_of(points.get("home"), points.get("away"), short, event["status_normalized"])
            if score and sport in SCORE_SPORTS:
                event["score"] = score
            # Basketball/NFL periods and Baseball innings are embedded in their games responses.
            # Keep sport detail local-only; do not add a follow-up request or feed field.
            if sport in ("basketball", "american_football"):
                quarter_scores = {}
                home_periods = points.get("home") if isinstance(points.get("home"), dict) else {}
                away_periods = points.get("away") if isinstance(points.get("away"), dict) else {}
                overtime_key = "overtime" if sport == "american_football" else "over_time"
                for key in ("quarter_1", "quarter_2", "quarter_3", "quarter_4", overtime_key):
                    home_value, away_value = home_periods.get(key), away_periods.get(key)
                    if all(isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 999
                           for value in (home_value, away_value)):
                        quarter_scores[key] = [home_value, away_value]
                if quarter_scores:
                    detail_key = "american_football_detail" if sport == "american_football" else "basketball_detail"
                    event[detail_key] = {"period_scores": quarter_scores}
            if sport == "baseball":
                baseball_detail = _api_sports_baseball_detail(points)
                if baseball_detail:
                    event["baseball_detail"] = baseball_detail
            crests = _api_sports_crests(source_id, teams)
            if crests:
                event["participant_crests"] = crests
            logo = _api_sports_competition_logo(source_id, league)
            if logo:
                event["competition_logo"] = logo
            events.append(event)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    return events


def _api_sports_baseball_detail(scores):
    """Normalize innings, hits and errors already embedded in API-Sports games rows; local-only."""
    if not isinstance(scores, dict):
        return None
    sides = {side: scores.get(side) if isinstance(scores.get(side), dict) else {}
             for side in ("home", "away")}
    detail = {}
    side_stats = {}
    for side, values in sides.items():
        stats = {}
        for field in ("hits", "errors"):
            value = values.get(field)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99:
                stats[field] = value
        if stats:
            side_stats[side] = stats
    if side_stats:
        detail["team_stats"] = side_stats

    innings_by_side = {}
    for side, values in sides.items():
        raw_innings = values.get("innings") if isinstance(values.get("innings"), dict) else {}
        innings_by_side[side] = {str(key).strip().lower(): value for key, value in raw_innings.items()}
    inning_keys = set()
    for innings in innings_by_side.values():
        for key in innings:
            text = str(key).strip().lower()
            if text == "extra" or text.isdigit() and len(text) <= 2 and 1 <= int(text) <= 20:
                inning_keys.add(text)

    def inning_order(value):
        return (1, 0) if value == "extra" else (0, int(value))

    rows = []
    for key in sorted(inning_keys, key=inning_order)[:21]:
        pair = []
        for side in ("home", "away"):
            value = innings_by_side[side].get(key)
            pair.append(value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 else None)
        if any(value is not None for value in pair):
            rows.append({"inning": key, "runs": pair})
    if rows:
        detail["innings"] = rows
    return detail or None


def api_sports_mma_events(data, source_id="api_sports_mma"):
    payload = json.loads(data)
    if payload.get("errors"):
        raise ValueError("API-Sports reported an upstream data error")
    rows = payload.get("response")
    if not isinstance(rows, list):
        raise ValueError("API-Sports fights payload missing or invalid")
    events = []
    for row in rows:
        try:
            start = _epoch(row["timestamp"]) if row.get("timestamp") else _utc(row["date"])
            fighters = row.get("fighters") or {}
            first = (fighters.get("first") or {}).get("name") or "TBC"
            second = (fighters.get("second") or {}).get("name") or "TBC"
            short = (row.get("status") or {}).get("short", "NS")
            events.append({"id": "api-sports-mma:%s" % row["id"], "sport": "mma",
                           "competition": row.get("slug") or row.get("category") or "MMA",
                           "event_type": "main_event" if row.get("is_main") else "bout",
                           "title": f"{first} v {second}", "participants": [first, second],
                           "weight_class": row.get("category") or "", "start_utc": start,
                           # Individual bout times on a card are estimates.
                           "start_precision": "estimated", "status": short, "status_normalized": status_of(short, "mma"),
                           "source_id": source_id, "broadcasts": [], "broadcast_verified": False})
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    return events


def bha_racing_events(data, *, year):
    """Decode the BHA year download, which lists one all-day entry per date."""
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    text = re.sub(r"\n[ \t]", "", text)
    lines = text.strip().splitlines()
    if (not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR"
            or f"X-WR-CALNAME:British Horseracing Authority Fixture List {year}" not in lines):
        raise ValueError("Unexpected BHA calendar or season")
    events = {}
    for entry in re.findall(r"(?m)^BEGIN:VEVENT$\n(.*?)^END:VEVENT$", text, re.DOTALL):
        if re.search(r"(?m)^STATUS:CANCELLED$", entry):
            continue
        start = re.search(r"(?m)^DTSTART;VALUE=DATE:(\d{8})$", entry)
        title = re.search(r"(?m)^SUMMARY:(.+)$", entry)
        if not start or not title:
            continue
        try:
            day = date.fromisoformat(start[1])
        except ValueError:
            continue
        if day.year != year:
            continue
        for meeting in title[1].split(" / "):
            course, separator, session = meeting.strip().rpartition(" (")
            if not separator or not session.endswith(")"):
                continue
            course = re.sub(r"\\([,;\\])", r"\1", course).strip()
            session = session[:-1].strip()
            if not course or not session:
                continue
            identity = hashlib.sha256(f"{course.casefold()}|{session.casefold()}".encode()).hexdigest()[:16]
            event_id = f"bha:{day.isoformat()}:{identity}"
            events[event_id] = {
                "id": event_id, "source_id": "bha_racing", "sport": "horse_racing", "event_type": "meeting",
                "competition": "British horse racing", "title": f"{course} ({session})", "session": session,
                "venue": course, "country": "United Kingdom", "start_utc": f"{day.isoformat()}T12:00:00+00:00",
                "start_precision": "date_only", "status_normalized": "scheduled",
                "broadcasts": [], "broadcast_verified": False,
            }
    # A full-year download must resemble a full-year calendar before its
    # successful scope can replace the previous season.
    if len({event["start_utc"] for event in events.values()}) < 300:
        raise ValueError("BHA calendar has incomplete annual coverage")
    return list(events.values())


def openboxing_events(data):
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("Open Boxing bouts payload missing or invalid")
    events = []
    for row in rows:
        try:
            if row["status"] != "SCHEDULED" or type(row["boutId"]) is not int:
                continue
            day = date.fromisoformat(row["date"])
            participants = []
            boxer_details = []
            for side in ("boxerA", "boxerB"):
                boxer = row["boxers"][side]
                name = boxer["name"]
                if isinstance(name, dict):
                    name = " ".join(part for part in (name.get("first"), name.get("last")) if part)
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("Boxer name missing")
                participants.append(name.strip())
                boxer_row = {"name": name.strip()[:120]}
                champion_id = boxer.get("championId") if isinstance(boxer, dict) else None
                if type(champion_id) is int and 0 < champion_id <= 999_999_999_999:
                    boxer_row["champion_id"] = str(champion_id)
                born = boxer.get("born") if isinstance(boxer, dict) else None
                if isinstance(born, str):
                    try:
                        boxer_row["born"] = date.fromisoformat(born).isoformat()
                    except ValueError:
                        pass
                boxer_details.append(boxer_row)
            weight_data = row.get("weight") if isinstance(row.get("weight"), dict) else {}
            weight = weight_data.get("class") or ""
            location = row.get("location") if isinstance(row.get("location"), dict) else {}
            country = location.get("country") if isinstance(location.get("country"), str) else ""
            venue = location.get("venue") if isinstance(location.get("venue"), str) else ""
            event = {
                "id": f'openboxing:{row["boutId"]}', "source_id": "openboxing", "sport": "boxing",
                "event_type": "bout", "competition": "World title boxing", "weight_class": weight,
                "title": " v ".join(participants), "participants": participants,
                "start_utc": f"{day.isoformat()}T12:00:00+00:00", "start_precision": "date_only",
                "status_normalized": "scheduled", "country": country.strip()[:80],
                "venue": venue.strip()[:160], "broadcasts": [], "broadcast_verified": False,
            }
            scheduled_rounds = row.get("scheduledRounds")
            if type(scheduled_rounds) is int and 1 <= scheduled_rounds <= 20:
                event["boxing_detail"] = {"scheduled_rounds": scheduled_rounds, "boxers": boxer_details}
            else:
                event["boxing_detail"] = {"boxers": boxer_details}
            limit_lb = weight_data.get("lb")
            if isinstance(limit_lb, str) and limit_lb.strip():
                event["boxing_detail"]["weight_limit_lb"] = limit_lb.strip()[:20]
            titles = []
            for title in (row.get("titles") if isinstance(row.get("titles"), list) else [])[:12]:
                if not isinstance(title, dict):
                    continue
                org = title.get("org") if isinstance(title.get("org"), dict) else {}
                org_name = org.get("name") if isinstance(org.get("name"), dict) else {}
                label = org_name.get("abbreviation") or org_name.get("short") or org_name.get("full")
                title_weight = title.get("weight") if isinstance(title.get("weight"), dict) else {}
                title_class = title_weight.get("class")
                if isinstance(label, str) and label.strip():
                    titles.append({"organization": label.strip()[:60],
                                   **({"weight_class": title_class.strip()[:60]}
                                      if isinstance(title_class, str) and title_class.strip() else {}),
                                   **({"active": title["active"]} if isinstance(title.get("active"), bool) else {})})
            if titles:
                event["boxing_detail"]["titles_at_stake"] = titles
            if isinstance(location, dict):
                locality = location.get("locality")
                if isinstance(locality, str) and locality.strip():
                    event["venue_city"] = locality.strip()[:100]
                    event["venue_city_source_ids"] = ["openboxing"]
                if isinstance(location.get("country"), str) and location["country"].strip():
                    event["venue_country"] = location["country"].strip()[:80]
                    event["venue_country_source_ids"] = ["openboxing"]
                for source, target in (("latitude", "latitude"), ("longitude", "longitude")):
                    value = location.get(source)
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                        bound = 90 if source == "latitude" else 180
                        if -bound <= value <= bound:
                            event["boxing_detail"].setdefault("location", {})[target] = value
            if event["boxing_detail"]:
                event["boxing_detail"]["source"] = "Open Boxing"
                if isinstance(weight, str) and weight.strip():
                    event["boxing_detail"]["weight_class"] = weight.strip()[:60]
                location_detail = {key: location[key].strip()[:120] for key in ("venue", "locality", "country")
                                   if isinstance(location.get(key), str) and location[key].strip()}
                if location_detail:
                    event["boxing_detail"]["location"] = location_detail | event["boxing_detail"].get("location", {})
            events.append(event)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    if rows and not events:
        raise ValueError("Open Boxing response contained no valid scheduled bouts")
    return events


def openboxing_champion_profile(data, *, expected_champion_id):
    """Sanitize one documented champion endpoint; its record is world-title bouts, not a complete pro record."""
    payload = json.loads(data)
    champion = payload.get("champion") if isinstance(payload, dict) else None
    if not isinstance(champion, dict) or str(champion.get("championId")) != str(expected_champion_id):
        raise ValueError("Open Boxing profile did not match requested champion ID")

    def boxer_name(boxer):
        if not isinstance(boxer, dict):
            return ""
        value = boxer.get("name")
        if isinstance(value, dict):
            value = " ".join(part for part in (value.get("first"), value.get("last")) if isinstance(part, str))
        return value.strip()[:120] if isinstance(value, str) and value.strip() else ""

    champion_name = boxer_name(champion)
    if not champion_name:
        raise ValueError("Open Boxing profile missing champion name")
    records = {"wins": 0, "losses": 0, "draws": 0, "no_contests": 0}
    recorded_results = 0
    bouts = []
    for bout in payload.get("bouts") if isinstance(payload.get("bouts"), list) else []:
        if not isinstance(bout, dict) or bout.get("status") != "FINISHED":
            continue
        try:
            day = date.fromisoformat(str(bout.get("date"))).isoformat()
        except ValueError:
            continue
        sides = bout.get("boxers") if isinstance(bout.get("boxers"), dict) else {}
        side_names = {side: boxer_name(sides.get(side)) for side in ("boxerA", "boxerB")}
        matched_side = next((side for side in ("boxerA", "boxerB")
                             if isinstance(sides.get(side), dict)
                             and str(sides[side].get("championId")) == str(expected_champion_id)), None)
        if matched_side is None:
            matched_side = next((side for side in ("boxerA", "boxerB")
                                 if side_names[side].casefold() == champion_name.casefold()), None)
        if matched_side is None:
            continue
        opponent_side = "boxerB" if matched_side == "boxerA" else "boxerA"
        opponent = side_names[opponent_side]
        if not opponent:
            continue
        result = bout.get("result") if isinstance(bout.get("result"), dict) else {}
        winner = result.get("winner")
        side_label = {"boxerA": "BOXER A", "boxerB": "BOXER B"}
        outcome = ("win" if winner == side_label[matched_side] else "loss" if winner == side_label[opponent_side]
                   else "draw" if winner == "DRAW" else "no_contest" if winner == "NO CONTEST" else None)
        if outcome:
            records["no_contests" if outcome == "no_contest" else outcome + "s" if outcome in ("win", "loss")
                    else "draws"] += 1
            recorded_results += 1
        weight = bout.get("weight") if isinstance(bout.get("weight"), dict) else {}
        titles = []
        for title in (bout.get("titles") if isinstance(bout.get("titles"), list) else [])[:12]:
            if not isinstance(title, dict):
                continue
            org = title.get("org") if isinstance(title.get("org"), dict) else {}
            org_name = org.get("name") if isinstance(org.get("name"), dict) else {}
            label = org_name.get("abbreviation") or org_name.get("short")
            if isinstance(label, str) and label.strip():
                titles.append(label.strip()[:40])
        location = bout.get("location") if isinstance(bout.get("location"), dict) else {}
        row = {"date": day, "opponent": opponent, "outcome": outcome or "unknown"}
        method = result.get("methodOfVictory")
        if isinstance(method, str) and method.strip():
            row["method"] = method.strip()[:60]
        rounds = result.get("totalRounds")
        if type(rounds) is int and 0 <= rounds <= 20:
            row["rounds"] = rounds
        if isinstance(weight.get("class"), str) and weight["class"].strip():
            row["weight_class"] = weight["class"].strip()[:60]
        if titles:
            row["titles"] = titles
        venue = location.get("venue") if isinstance(location.get("venue"), str) else ""
        locality = location.get("locality") if isinstance(location.get("locality"), str) else ""
        country = location.get("country") if isinstance(location.get("country"), str) else ""
        where = [part.strip()[:100] for part in (venue, locality, country) if part.strip()]
        if where:
            row["location"] = where
        bouts.append(row)
    bouts.sort(key=lambda item: item["date"], reverse=True)

    reigns = []
    for reign in payload.get("reigns") if isinstance(payload.get("reigns"), list) else []:
        if not isinstance(reign, dict):
            continue
        period = reign.get("period") if isinstance(reign.get("period"), dict) else {}
        title = reign.get("title") if isinstance(reign.get("title"), dict) else {}
        weight = title.get("weight") if isinstance(title.get("weight"), dict) else {}
        org = title.get("org") if isinstance(title.get("org"), dict) else {}
        org_name = org.get("name") if isinstance(org.get("name"), dict) else {}
        row = {"current": period.get("current") is True}
        for source, target in (("begins", "begins"), ("ends", "ends")):
            value = period.get(source)
            if isinstance(value, str):
                try:
                    row[target] = date.fromisoformat(value).isoformat()
                except ValueError:
                    pass
        for value, key in ((weight.get("class"), "weight_class"),
                           (org_name.get("abbreviation") or org_name.get("short"), "organization")):
            if isinstance(value, str) and value.strip():
                row[key] = value.strip()[:60]
        if len(row) > 1:
            reigns.append(row)
    reigns.sort(key=lambda item: item.get("begins", ""), reverse=True)
    reigns.sort(key=lambda item: item.get("current") is not True)
    return {"source": "Open Boxing", "champion_id": str(expected_champion_id), "name": champion_name,
            "record_scope": "world_title_bouts_only", "record": records if recorded_results else {},
            "recorded_results": recorded_results, "request_succeeded": True,
            "available": bool(bouts),
            "recent_bouts": bouts[:5], "reigns": reigns[:8]}


def pandascore_events(data):
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("PandaScore fixtures payload missing or invalid")
    events = []
    for row in rows:
        try:
            if not row.get("id") or not row.get("name") or not row.get("begin_at"):
                continue
            start = _utc(row["begin_at"])
            league = (row.get("league") or {}).get("name") or ""
            series = (row.get("serie") or {}).get("full_name") or ""
            game = (row.get("videogame") or {}).get("name") or ""
            participants = [item["opponent"]["name"] for item in row.get("opponents", [])
                            if isinstance(item.get("opponent"), dict) and item["opponent"].get("name")]
            events.append({
                "id": f'pandascore:{row["id"]}', "sport": "esports",
                "competition": league or series or game, "event_type": "match",
                "title": str(row["name"]), "participants": participants,
                "start_utc": start, "start_precision": "scheduled",
                "status_normalized": "cancelled" if row.get("status") == "canceled" else "scheduled",
                "source_id": "pandascore", "broadcasts": [], "broadcast_verified": False,
            })
        except (AttributeError, TypeError, ValueError, KeyError):
            continue
    return events


_MIDNIGHT_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T00:00:00(?:Z|\+00:00)?")
_DAY_ONLY_SPORTS = {"golf", "snooker", "darts", "motorsport"}


# Owner decision 3 Dec 2026 supersedes CA-16 for WWE only: restore WWE programming as its own
# `wrestling` event category. Sumo and non-WWE wrestling promotions remain excluded. This is local
# collection/display support only; TheSportsDB-derived WWE rows stay out of the public feed until
# source rights are reviewed and approved separately.
_SUMO = re.compile(r"\b(?:sumo|basho)\b", re.I)
_WRESTLING = re.compile(r"\b(?:wwe|wwf|aew|nxt|tna|wrestling)\b", re.I)
_WWE_EVENT = re.compile(
    r"\b(?:wwe|wwf|world wrestling entertainment|nxt|wrestlemania|royal rumble|survivor series|"
    r"summerslam|summer slam|money in the bank|elimination chamber|backlash|crown jewel|john cena classic)\b", re.I)


def is_wwe_event(*names):
    """Require an explicit WWE brand or named WWE event; generic wrestling is not enough."""
    return bool(_WWE_EVENT.search(" ".join(str(n or "") for n in names)))


def is_not_carried(*names):
    """Exclude sumo and non-WWE wrestling; WWE is restored as a separate local event category."""
    text = " ".join(str(n or "") for n in names)
    return bool(_SUMO.search(text) or (_WRESTLING.search(text) and not is_wwe_event(text)))


_RUGBY_NATIONS = frozenset({"south africa", "new zealand", "australia", "argentina", "fiji", "samoa", "tonga", "japan", "france",
                            "italy", "georgia", "portugal", "spain", "romania", "uruguay", "chile", "usa", "canada", "namibia",
                            "zimbabwe", "hong kong"})


def _national_side(name, sport):
    """National sides carry the sport in their name here ("England Cricket"); clubs such as "Bath Rugby" keep it."""
    for suffix in (" Cricket", " Rugby"):
        if name and sport == suffix.strip() and name.endswith(suffix):
            bare = name[:-len(suffix)]
            if sport == "Cricket" or taxonomy.nation_key(bare) or bare.casefold() in _RUGBY_NATIONS:
                return bare
    return name


def thesportsdb_events(data):
    """TheSportsDB v1 eventsday. strTimestamp/strTime are UTC by provider convention."""
    payload = json.loads(data)
    if not isinstance(payload, dict) or "events" not in payload:
        raise ValueError("TheSportsDB events payload missing or invalid")
    rows = payload["events"] or []
    if not isinstance(rows, list):
        raise ValueError("TheSportsDB events payload invalid")
    events = []
    for row in rows:
        try:
            if not row.get("idEvent"):
                continue
            stamp = row.get("strTimestamp")
            precision = "scheduled"
            if stamp and _MIDNIGHT_STAMP.fullmatch(str(stamp).strip()) and str(row.get("strSport") or "").casefold() in _DAY_ONLY_SPORTS:
                # These feeds write T00:00:00 for "day only" (no kick-off or session time is known): date_only at noon, as elsewhere.
                when = datetime.fromisoformat(str(stamp).strip()[:10] + "T12:00:00")
                precision = "date_only"
            elif stamp:
                when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            elif row.get("dateEvent") and re.fullmatch(r"\d{2}:\d{2}(?::\d{2})?.*", str(row.get("strTime") or "")):
                when = datetime.fromisoformat("%sT%s" % (row["dateEvent"], row["strTime"][:8]))
            elif row.get("dateEvent"):
                when = datetime.fromisoformat(row["dateEvent"] + "T12:00:00")
                precision = "date_only"
            else:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            home, away = row.get("strHomeTeam"), row.get("strAwayTeam")
            named = (home, away)
            home, away = (_national_side(name, row.get("strSport")) for name in named)
            participants = [p for p in (home, away) if p]
            raw_status = "postponed" if str(row.get("strPostponed", "")).lower() == "yes" else row.get("strStatus") or ""
            sport = row.get("strSport") or "other"
            league = row.get("strLeague") or ""
            title = " v ".join(participants) if (home, away) != named else row.get("strEvent") or " v ".join(participants)
            if is_not_carried(sport, league, title):
                continue
            if is_wwe_event(sport, league, title):
                sport = "wrestling"
            elif sport.casefold() == "fighting" and re.search(r"\bboxing\b", f"{league} {title}", re.I):
                sport = "boxing"
            if sport.casefold() in ("boxing", "fighting", "mma"):
                # The fighters stand only in the title, and midnight means that the time is not known yet.
                participants = participants or combat.fighters(title, "boxing" if sport == "boxing" else "mma")
                if (when.hour, when.minute) == (0, 0):
                    when, precision = when.replace(hour=12), "date_only"
            events.append({"id": "thesportsdb:%s" % row["idEvent"], "sport": sport,
                           "competition": league, "season": _season_label(row.get("strSeason")),
                           "competition_code": "tsdb:%s" % row["idLeague"] if row.get("idLeague") else None,
                           "competition_country": row.get("strCountry") or "",
                           "event_type": "match" if len(participants) == 2 else "event",
                           "title": title, "participants": participants,
                           "start_utc": when.astimezone(timezone.utc).isoformat(timespec="seconds"), "start_precision": precision,
                           "time_basis": "provider_declared_utc",
                           "status": raw_status, "status_normalized": status_of(raw_status),
                           "round": str(row.get("intRound") or ""), "venue": row.get("strVenue") or "",
                           "source_id": "thesportsdb", "broadcasts": [], "broadcast_verified": False})
            # Keep only a direct YouTube link already embedded in this scheduled-event response. This is a
            # local UI reference, not permission to download, embed, or republish the video.
            video = row.get("strVideo")
            if isinstance(video, str) and len(video) <= 2048:
                try:
                    parsed = urllib.parse.urlsplit(video.strip())
                    host = (parsed.hostname or "").lower().rstrip(".")
                    if (parsed.scheme == "https" and parsed.port in (None, 443)
                            and host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be")
                            and parsed.username is None and parsed.password is None):
                        events[-1]["highlight_url"] = video.strip()
                except ValueError:
                    pass  # A malformed optional media URL must not discard the fixture row.
            city = row.get("strCity")
            if isinstance(city, str) and city.strip():
                _set_venue_fact(events[-1], "venue_city", city.strip()[:100])
            capacity = _venue_capacity(row.get("intVenueCapacity") or row.get("venueCapacity"))
            if capacity is not None:
                _set_venue_fact(events[-1], "venue_capacity", capacity)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return events


def highlightly_events(data, *, sport_prefix="football"):
    """Normalize Highlightly match-list rows without guessing missing fields.

    Football, rugby and basketball use timed head-to-head fixtures; cricket can be multi-day and can report a
    date-only start. Cricket's scorecard remains a private source-specific display object because its innings
    strings cannot be represented faithfully as the feed's two-integer score pair. Returned score facts still
    pass through the feed's independent source/score approval gates.
    """
    payload = json.loads(data)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Highlightly matches payload missing data array")
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    plan_note = str(plan.get("message") or "").casefold()
    coverage_limited = "hidden" in plan_note or "restricted" in plan_note
    sport = HIGHLIGHTLY_SPORT_PREFIXES.get(sport_prefix)
    if not sport:
        raise ValueError("Unsupported Highlightly sport prefix")
    events = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        match_id = row.get("id")
        if not isinstance(match_id, (int, str)) or isinstance(match_id, bool) or not str(match_id).strip():
            continue
        try:
            raw_date = row.get("startTime") if sport_prefix == "cricket" else row.get("date")
            precision = "scheduled"
            if sport_prefix == "cricket" and not raw_date:
                raw_date = row.get("startDate")
                precision = "date_only"
            if not isinstance(raw_date, str) or not raw_date.strip():
                continue
            when = datetime.fromisoformat(raw_date.strip().replace("Z", "+00:00"))
            if when.tzinfo is None:
                # Highlightly's cricket startDate is a calendar date, not a local wall-clock time. Keep it as
                # date-only and use UTC midnight solely as the sortable timestamp; consumers must hide the time.
                if precision != "date_only":
                    continue
                when = when.replace(tzinfo=timezone.utc)
            home_team = row.get("homeTeam") if isinstance(row.get("homeTeam"), dict) else {}
            away_team = row.get("awayTeam") if isinstance(row.get("awayTeam"), dict) else {}
            home, away = home_team.get("name"), away_team.get("name")
            if not isinstance(home, str) or not home.strip() or not isinstance(away, str) or not away.strip():
                continue
            league = row.get("league") if isinstance(row.get("league"), dict) else {}
            state = row.get("state") if isinstance(row.get("state"), dict) else {}
            raw_status = str(state.get("description") or "Unknown")[:40]
            status_key = raw_status.strip().casefold()
            if status_key in {"first half", "second half", "half time", "extra time", "break time", "penalties",
                              "in progress", "first quarter", "second quarter", "third quarter", "fourth quarter",
                              "over time", "in play", "innings break", "drinks", "lunch", "tea", "stumps",
                              "timeout"}:
                normalized = "live"
            elif status_key in {"finished", "finished after penalties", "finished after extra time", "awarded",
                                "finished after over time"}:
                normalized = "finished"
            elif status_key in {"postponed", "suspended"}:
                normalized = "postponed"
            elif status_key == "cancelled":
                normalized = "cancelled"
            elif status_key in {"not started", "to be announced", "scheduled"}:
                normalized = "scheduled"
            # Abandoned/interrupted are not equivalent to a confirmed cancellation: the provider describes
            # abandoned fixtures as potentially resumable and interrupted fixtures as unresolved. Preserve the
            # source label but leave the normalized state unknown until a supported SLI state exists.
            else:
                normalized = "unknown"
            title = f"{home.strip()} v {away.strip()}"
            event = {
                "id": "highlightly:%s:%s" % (sport_prefix, str(match_id)),
                "sport": sport,
                "competition": str(league.get("name") or "")[:120],
                # Provider IDs are opaque source metadata, never SLI taxonomy IDs.
                "highlightly_competition_id": str(league.get("id")) if league.get("id") is not None else None,
                "season": _season_label(league.get("season")),
                "event_type": "match", "title": title, "participants": [home.strip(), away.strip()],
                "participant_ids": [str(home_team.get("id")) if home_team.get("id") is not None else None,
                                    str(away_team.get("id")) if away_team.get("id") is not None else None],
                "start_utc": when.astimezone(timezone.utc).isoformat(timespec="seconds"),
                "start_precision": precision,
                "time_basis": "provider_date_only" if precision == "date_only" else "provider_declared_iso8601",
                "status": raw_status, "status_normalized": normalized,
                "round": str(row.get("round") or "")[:120],
                "competition_country": str((row.get("country") or {}).get("name") or "")[:80]
                    if isinstance(row.get("country"), dict) else "",
                "source_id": "highlightly", "broadcasts": [], "broadcast_verified": False,
                "highlightly_match_id": str(match_id), "highlightly_sport_prefix": sport_prefix,
            }
            if coverage_limited:
                event["highlightly_coverage_limited"] = True
            score_obj = state.get("score") if isinstance(state.get("score"), dict) else {}
            pair = score_obj.get("current")
            if sport_prefix == "rugby":
                pair = state.get("score")
            if sport_prefix == "cricket":
                cricket_state = state.get("teams") if isinstance(state.get("teams"), dict) else {}
                home_score = cricket_state.get("home") if isinstance(cricket_state.get("home"), dict) else {}
                away_score = cricket_state.get("away") if isinstance(cricket_state.get("away"), dict) else {}
                # Preserve innings notation such as 139/4 and overs/target text as source-specific private detail;
                # never coerce it to a misleading 139-4 score pair.
                cricket_score = {"home": {k: home_score[k] for k in ("score", "info")
                                             if isinstance(home_score.get(k), str) and home_score[k]},
                                 "away": {k: away_score[k] for k in ("score", "info")
                                             if isinstance(away_score.get(k), str) and away_score[k]}}
                event["highlightly_score_display"] = {
                    "source": "Highlightly", "format": str(row.get("format") or "")[:20] or None,
                    "day_type": str(row.get("dayType") or "")[:20] or None,
                    "report": str(state.get("report") or "")[:300] or None,
                    "teams": cricket_score,
                }
            if sport_prefix == "basketball" and isinstance(pair, str):
                event["highlightly_period_scores"] = {
                    key: score_obj[key] for key in ("q1", "q2", "q3", "q4", "overTime")
                    if isinstance(score_obj.get(key), str) and score_obj[key]
                }
            if (normalized in ("live", "finished") and status_key != "awarded" and isinstance(pair, str)):
                parsed = re.fullmatch(r"\s*(\d{1,3})\s*[-:]\s*(\d{1,3})\s*", pair)
                if parsed:
                    event["score"] = {"home": int(parsed.group(1)), "away": int(parsed.group(2)),
                                       "period": "FT" if normalized == "finished" else None}
            events.append(event)
        except (ValueError, TypeError, OverflowError):
            continue
    return events


def highlightly_match_detail(data, *, expected_match_id):
    """Sanitize one documented football match-by-id response for local/private detail use.

    Does not retain provider logos, predictions, news images/links, or arbitrary fields. Missing optional fields stay
    absent; an empty detail block is a valid coverage result, not an invitation to invent values.
    """
    payload = json.loads(data)
    rows = payload if isinstance(payload, list) else [payload]
    match = next((row for row in rows if isinstance(row, dict)
                  and str(row.get("id")) == str(expected_match_id)), None)
    if match is None:
        raise ValueError("Highlightly match detail did not contain the requested match")
    detail = {}

    clean_venue = _highlightly_venue(match)
    if clean_venue:
        detail["venue"] = clean_venue

    referee = match.get("referee") if isinstance(match.get("referee"), dict) else {}
    clean_referee = {key: referee[key].strip()[:100] for key in ("name", "nationality")
                     if isinstance(referee.get(key), str) and referee[key].strip()}
    if clean_referee:
        detail["referee"] = clean_referee

    statistics = []
    for team in (match.get("statistics") if isinstance(match.get("statistics"), list) else [])[:2]:
        if not isinstance(team, dict):
            continue
        team_info = team.get("team") if isinstance(team.get("team"), dict) else {}
        team_name = team_info.get("name")
        if not isinstance(team_name, str) or not team_name.strip():
            continue
        values = []
        for stat in (team.get("statistics") if isinstance(team.get("statistics"), list) else [])[:80]:
            if not isinstance(stat, dict):
                continue
            label, value = stat.get("displayName"), stat.get("value")
            if (not isinstance(label, str) or not label.strip() or isinstance(value, bool)
                    or not isinstance(value, (int, float)) or not math.isfinite(value)):
                continue
            values.append({"name": label.strip()[:80], "value": value})
        if values:
            statistics.append({"team": team_name.strip()[:120], "values": values})
    if statistics:
        detail["statistics"] = statistics

    timeline = []
    for item in (match.get("events") if isinstance(match.get("events"), list) else [])[:100]:
        if not isinstance(item, dict):
            continue
        event_type = item.get("type")
        time_label = item.get("time")
        if not isinstance(event_type, str) or not event_type.strip():
            continue
        row = {"type": event_type.strip()[:60]}
        if isinstance(time_label, str) and time_label.strip():
            row["time"] = time_label.strip()[:20]
        team = item.get("team") if isinstance(item.get("team"), dict) else {}
        if isinstance(team.get("name"), str) and team["name"].strip():
            row["team"] = team["name"].strip()[:120]
        for source, target in (("player", "player"), ("assist", "assist"), ("substituted", "substituted")):
            value = item.get(source)
            if isinstance(value, str) and value.strip():
                row[target] = value.strip()[:120]
        timeline.append(row)
    if timeline:
        detail["events"] = timeline

    shots = []
    top_players = []
    for side in ("homeTeam", "awayTeam"):
        team = match.get(side) if isinstance(match.get(side), dict) else {}
        team_name = team.get("name")
        if not isinstance(team_name, str) or not team_name.strip():
            continue
        for shot in (team.get("shots") if isinstance(team.get("shots"), list) else [])[:30]:
            if not isinstance(shot, dict):
                continue
            row = {"team": team_name.strip()[:120]}
            for source, target, limit in (("playerName", "player", 100), ("time", "time", 20),
                                          ("outcome", "outcome", 50), ("goalTarget", "target", 50)):
                value = shot.get(source)
                if isinstance(value, str) and value.strip():
                    row[target] = value.strip()[:limit]
            if len(row) > 1:
                shots.append(row)
        for player in (team.get("topPlayers") if isinstance(team.get("topPlayers"), list) else [])[:10]:
            if not isinstance(player, dict) or not isinstance(player.get("name"), str) or not player["name"].strip():
                continue
            values = []
            for stat in (player.get("statistics") if isinstance(player.get("statistics"), list) else [])[:20]:
                if not isinstance(stat, dict) or not isinstance(stat.get("name"), str):
                    continue
                value = stat.get("value")
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    continue
                values.append({"name": stat["name"].strip()[:80], "value": value})
            row = {"team": team_name.strip()[:120], "name": player["name"].strip()[:100]}
            position = player.get("position")
            if isinstance(position, str) and position.strip():
                row["position"] = position.strip()[:40]
            if values:
                row["statistics"] = values
            top_players.append(row)
    if shots:
        detail["shots"] = shots
    if top_players:
        detail["top_players"] = top_players
    supported_fields = ("venue", "referee", "statistics", "events", "shots", "top_players")
    detail["unavailable_fields"] = [field for field in supported_fields if field not in detail]
    return detail


def _highlightly_venue(match):
    """Sanitize the shared venue object returned by Highlightly match-by-ID routes."""
    venue = match.get("venue") if isinstance(match.get("venue"), dict) else {}
    clean_venue = {}
    for key, limit in (("name", 160), ("city", 100), ("country", 80)):
        value = venue.get(key)
        if isinstance(value, str) and value.strip():
            clean_venue[key] = value.strip()[:limit]
    capacity_raw = venue.get("capacity")
    if isinstance(capacity_raw, int) and not isinstance(capacity_raw, bool):
        capacity = capacity_raw
    elif isinstance(capacity_raw, str) and re.fullmatch(r"\s*[0-9][0-9, ]{0,15}\s*", capacity_raw):
        try:
            capacity = int(re.sub(r"[, ]", "", capacity_raw))
        except ValueError:
            capacity = None
    else:
        capacity = None
    if isinstance(capacity, int) and 1 <= capacity <= 2_000_000:
        clean_venue["capacity"] = capacity
    return clean_venue


def highlightly_match_venue(data, *, expected_match_id):
    """Extract only documented venue facts from a non-football Highlightly match-by-ID response.

    Other sports have different detail shapes; until those shapes are separately fixture-verified, this adapter
    intentionally publishes only their common venue object and does not reinterpret statistics or timelines.
    """
    payload = json.loads(data)
    rows = payload if isinstance(payload, list) else [payload]
    match = next((row for row in rows if isinstance(row, dict)
                  and str(row.get("id")) == str(expected_match_id)), None)
    if match is None:
        raise ValueError("Highlightly match detail did not contain the requested match")
    venue = _highlightly_venue(match)
    return {"venue": venue} if venue else {"unavailable_fields": ["venue"]}


def highlightly_match_highlights(data, *, expected_match_id):
    """Return sanitized clips for one match, preserving links only when they are HTTPS URLs.

    Clip images are intentionally excluded; URLs remain source-reported links and are never treated as proof that a
    video is playable or available in the user's region. Caller enforces the per-sport free-plan coverage list.
    """
    payload = json.loads(data)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Highlightly highlights payload missing data array")
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    plan_note = str(plan.get("message") or "").casefold()
    coverage_limited = "hidden" in plan_note or "restricted" in plan_note
    clips = []
    unverified_excluded = False
    for item in rows[:10]:
        if not isinstance(item, dict):
            continue
        match = item.get("match") if isinstance(item.get("match"), dict) else {}
        if str(match.get("id")) != str(expected_match_id):
            continue
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        verification = item.get("type") if isinstance(item.get("type"), str) else ""
        if verification.strip().casefold() != "verified":
            unverified_excluded = True
            continue
        row = {"title": title.strip()[:240]}
        for source, target, limit in (("type", "verification", 30), ("source", "source", 80),
                                      ("channel", "channel", 120), ("category", "category", 60),
                                      ("description", "description", 400)):
            value = item.get(source)
            if isinstance(value, str) and value.strip():
                row[target] = value.strip()[:limit]
        for source, target in (("url", "url"), ("embedUrl", "embed_url")):
            value = item.get(source)
            if not isinstance(value, str):
                continue
            try:
                parsed = urllib.parse.urlsplit(value.strip())
                if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
                    row[target] = value.strip()[:2048]
            except ValueError:
                continue
        if "url" in row or "embed_url" in row:
            clips.append(row)
    return {"clips": clips, "coverage_limited": coverage_limited,
            "unverified_excluded": unverified_excluded}


_TBC_NAMES = {"tbc", "tba", "to be confirmed"}


def _tbc_name(name):
    return str(name or "").strip().casefold() in _TBC_NAMES


def _tbc_pair(text):
    halves = re.split(r"\s+(?:v|vs\.?)\s+", str(text or ""), flags=re.IGNORECASE)
    return len(halves) == 2 and all(_tbc_name(h) for h in halves)


def cricketdata_events(data, horizon_days=8, now=None):
    """CricAPI /v1/matches. dateTimeGMT is GMT by field definition. Test matches expand to one record per playing day.

    Audit 15 Nov (C2): a started Test used to become five "live" day records. Only the day in play now may be live;
    later days are "scheduled" and earlier days "finished" (that day's play, not the match)."""
    now = now or datetime.now(timezone.utc)
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get("status") != "success" or not isinstance(payload.get("data"), list):
        raise ValueError("CricketData.org returned an unsuccessful or invalid response")
    events = []
    for row in payload["data"]:
        try:
            gmt = row.get("dateTimeGMT")
            if not gmt or not row.get("id"):
                continue
            start = datetime.fromisoformat(gmt.replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            start = start.astimezone(timezone.utc)
            teams = [t for t in (row.get("teams") or []) if t][:2]
            parts = str(row.get("name") or "").split(", ")
            competition = ", ".join(parts[2:]) if len(parts) > 2 else (row.get("series") or "")
            if len(teams) == 2 and all(_tbc_name(t) for t in teams):
                teams = []      # both sides unknown: no participants, and no "Tbc v Tbc" title
            # The first name part is the fixture when it is known; a placeholder pair falls back to the competition.
            head = parts[0] if parts and not _tbc_pair(parts[0]) else (competition or "Cricket")
            match_type = str(row.get("matchType") or "").lower()
            if row.get("matchEnded"):
                state = "finished"
            elif row.get("matchStarted"):
                state = "live"
            else:
                state = "scheduled"
            base = {"sport": "cricket", "competition": competition, "match_type": match_type,
                    "event_type": match_type or "match", "participants": teams,
                    "status": str(row.get("status") or "")[:120], "status_normalized": state,
                    "venue": row.get("venue") or "", "source_id": "cricketdata", "broadcasts": [], "broadcast_verified": False}
            # The documented /matches endpoint can include a compact match-wide innings score array. Preserve it for
            # local detail only; the public event projection deliberately drops it. Test matches expand into one row
            # per playing day, so label the scorecard as match-wide when it is shown beside each day's event.
            innings = _cricket_innings(row.get("score"))
            if innings:
                base["cricket_scorecard"] = innings
                if match_type == "test":
                    base["cricket_scorecard_scope"] = "match"
            title = " v ".join(teams) if len(teams) == 2 else head
            days = 5 if match_type == "test" else 1
            ended = bool(row.get("matchEnded"))
            current = max(0, min(days - 1, (now - start) // timedelta(days=1))) if now >= start else 0
            for day in range(min(days, horizon_days)):
                day_start = start + timedelta(days=day)
                if ended and day and day_start > now:
                    break  # a finished Test has no future playing days
                day_state = state
                if days > 1 and state == "live":
                    day_state = "finished" if day < current else "live" if day == current else "scheduled"
                event = dict(base, id="cricketdata:%s" % row["id"] + (":d%d" % (day + 1) if days > 1 else ""),
                             status_normalized=day_state,
                             title=title + (" — Day %d" % (day + 1) if days > 1 else ""),
                             start_utc=day_start.isoformat(timespec="seconds"),
                             start_precision="scheduled" if day == 0 else "not_before")
                if days > 1:
                    event["day_number"] = day + 1
                events.append(event)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return events


def _cricket_innings(value):
    """Normalize the documented CricketData compact score array without inventing missing values."""
    if not isinstance(value, list):
        return []

    def integer(raw):
        if isinstance(raw, bool):
            return None
        if isinstance(raw, int) and raw >= 0:
            return raw
        if isinstance(raw, str) and re.fullmatch(r"\d{1,6}", raw.strip()):
            return int(raw.strip())
        return None

    innings = []
    for item in value[:12]:
        if not isinstance(item, dict):
            continue
        row = {}
        label = item.get("inning")
        if isinstance(label, str) and label.strip():
            row["inning"] = label.strip()[:120]
        runs = integer(item.get("r"))
        wickets = integer(item.get("w"))
        overs = item.get("o")
        if runs is not None:
            row["runs"] = runs
        if wickets is not None:
            row["wickets"] = wickets
        if not isinstance(overs, bool) and isinstance(overs, (int, float, str)):
            text = str(overs).strip()
            if re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", text):
                row["overs"] = text
        if any(key in row for key in ("runs", "wickets", "overs")):
            innings.append(row)
    return innings


def openligadb_events(data, league=None):
    """Parse community-maintained football match records (no supplied secret).

    Prefer the unambiguous UTC timestamp. Never infer dates from a naïve
    local-time string or fabricate teams or television carriage.
    """
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("OpenLigaDB returned an unexpected response shape")
    events = []
    for m in rows:
        if not isinstance(m, dict):
            continue
        try:
            raw_time = m.get("matchDateTimeUTC")
            if not raw_time or not m.get("matchID"):
                continue
            when = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
            if when.tzinfo is None:
                continue
            when = when.astimezone(timezone.utc)
            home = m["team1"]["teamName"]
            away = m["team2"]["teamName"]
            if not home or not away:
                continue
            shortcut = league or m.get("leagueShortcut") or "bl1"
            if league and m.get("leagueShortcut") not in (None, league):
                continue
            label, country = OPENLIGADB_LEAGUES.get(shortcut, ("OpenLigaDB football", ""))
            event = {
                "id": "openligadb:%s" % m["matchID"],
                "sport": "football", "competition": label if shortcut in OPENLIGADB_LEAGUES else m.get("leagueName") or label,
                "competition_code": "old:%s" % shortcut, "competition_country": country,
                "event_type": "match", "title": f"{home} v {away}",
                "participants": [home, away],
                "participants_short": [m["team1"].get("shortName") or home, m["team2"].get("shortName") or away],
                "start_utc": when.isoformat(timespec="seconds"), "start_precision": "scheduled",
                "status": "finished" if m.get("matchIsFinished") else "scheduled",
                "status_normalized": "finished" if m.get("matchIsFinished") else "scheduled",
                "round": (m.get("group") or {}).get("groupName") or "",
                "venue": (m.get("location") or {}).get("locationStadium") or "",
                "source_id": "openligadb", "broadcasts": [], "broadcast_verified": False,
            }
            # Match-list payloads already contain period results and scorers. Keep
            # these as local detail only; aggregate-score publication stays gated.
            detail = {}
            score_periods = {}
            result_kinds = {
                "HalfTime": "half_time", "After90Minutes": "full_time",
                "AfterExtraTime": "extra_time", "AfterPenalties": "penalties",
            }
            for result in (m.get("matchResults") if isinstance(m.get("matchResults"), list) else [])[:12]:
                if not isinstance(result, dict):
                    continue
                target = result_kinds.get(result.get("resultTypeKind"))
                # Older rows may lack resultTypeKind. Half-time is unambiguous;
                # “Endergebnis” is not, especially for knockout matches.
                if target is None and str(result.get("resultName") or "").strip().casefold() in (
                        "halbzeit", "halbzeitergebnis", "half time", "half-time"):
                    target = "half_time"
                home_score, away_score = result.get("pointsTeam1"), result.get("pointsTeam2")
                if target and all(isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99
                                  for value in (home_score, away_score)):
                    score_periods[target] = [home_score, away_score]
            if score_periods:
                detail["score_periods"] = score_periods
            timeline = []
            previous_goal_score = (0, 0)
            for goal in (m.get("goals") if isinstance(m.get("goals"), list) else [])[:50]:
                if not isinstance(goal, dict):
                    continue
                score1, score2 = goal.get("scoreTeam1"), goal.get("scoreTeam2")
                team = ""
                score_label = ""
                if all(isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99
                       for value in (score1, score2)):
                    delta = (score1 - previous_goal_score[0], score2 - previous_goal_score[1])
                    if delta == (1, 0):
                        team = str(home)[:100]
                    elif delta == (0, 1):
                        team = str(away)[:100]
                    if delta in ((1, 0), (0, 1)):
                        score_label = "%d–%d" % (score1, score2)
                    if score1 >= previous_goal_score[0] and score2 >= previous_goal_score[1]:
                        previous_goal_score = (score1, score2)
                player = goal.get("goalGetterName")
                if not isinstance(player, str) or not player.strip():
                    continue
                minute = goal.get("matchMinute")
                if isinstance(minute, bool) or not isinstance(minute, int) or not 0 <= minute <= 150:
                    minute = None
                annotations = []
                if goal.get("isOwnGoal") is True:
                    annotations.append("Own goal")
                if goal.get("isPenalty") is True:
                    annotations.append("Penalty")
                timeline.append({"kind": "goal", "minute": minute, "team": team, "score": score_label,
                                 "player": player.strip()[:100], "detail": " · ".join(annotations)})
            if timeline:
                timeline.sort(key=lambda item: (item.get("minute") is None, item.get("minute") or 0))
                detail["timeline"] = timeline
            if detail:
                event["football_detail"] = detail
            events.append(event)
            city = (m.get("location") or {}).get("locationCity")
            if isinstance(city, str) and city.strip():
                _set_venue_fact(events[-1], "venue_city", city.strip()[:100])
        except (TypeError, KeyError, ValueError):
            continue
    return events


def tennis_api_events(data, *, live=False):
    """Normalise the documented Tennis API live-board records."""
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("Tennis API reported an upstream error")
    rows = payload.get("results")
    if not isinstance(rows, list):
        raise ValueError("Tennis API results missing or invalid")
    events = []
    for row in rows:
        try:
            match_key = row["matchKey"]
            if not isinstance(match_key, str) or not re.fullmatch(r"\d+-\d+-\d+-\d+", match_key):
                continue
            tour = row["tourType"].lower()
            if tour not in ("atp", "wta"):
                continue
            players = [row.get(f"participant{i}") or (row.get(f"player{i}") or {}).get("name") for i in (1, 2)]
            if not all(isinstance(p, str) and p.strip() for p in players):
                continue
            timestamp = row["startTimestamp"]
            if type(timestamp) is not int or timestamp <= 0:
                continue
            status = row.get("status", "").casefold().replace(" ", "")
            if live and status != "inplay":
                continue
            if not live and status not in ("notstarted", "upcoming"):
                continue
            tournament = (row.get("tournament") or {}).get("name") or row.get("league")
            if not isinstance(tournament, str) or not tournament.strip():
                continue
            event = {
                "id": f"tennis-api:{tour}:{match_key}", "source_id": "tennis_api",
                "sport": "tennis", "competition": tournament, "event_type": "match",
                "title": " v ".join(players), "participants": players,
                "start_utc": _epoch(timestamp), "start_precision": "scheduled",
                "status_normalized": "live" if live else "scheduled",
                "broadcasts": [], "broadcast_verified": False,
            }
            detail = _tennis_match_detail(row, match_key)
            if detail:
                event["tennis_detail"] = detail
            events.append(event)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
    if rows and not events and live:
        # Non-live rows on the live board can be ignored. Invalid live rows
        # should not invalidate otherwise useful upcoming scopes.
        if any(isinstance(row, dict) and str(row.get("status", "")).casefold() == "inplay" for row in rows):
            raise ValueError("Tennis API live records could not be decoded")
    return events


def _tennis_match_detail(row, match_key=None):
    """Read optional detail embedded in the existing Tennis API board response; never makes a follow-up request."""
    detail = {}
    ids = match_key.split("-") if isinstance(match_key, str) else []
    if len(ids) != 4 or not all(re.fullmatch(r"[1-9][0-9]{0,11}", value) for value in ids):
        ids = []
    score = row.get("score")
    if isinstance(score, str) and len(score) <= 80 and re.fullmatch(
            r"\d{1,2}-\d{1,2}(?:\(\d{1,2}\))?(?:,\d{1,2}-\d{1,2}(?:\(\d{1,2}\))?){0,4}", score):
        detail["set_score"] = score
    points = row.get("points")
    if isinstance(points, str) and re.fullmatch(r"(?:0|15|30|40|A)-(?:0|15|30|40|A)", points):
        detail["game_points"] = points
    indicator = row.get("indicator")
    if indicator in ("1,0", "0,1"):
        detail["server"] = 1 if indicator == "1,0" else 2
    tournament = row.get("tournament") if isinstance(row.get("tournament"), dict) else {}
    for source, target, limit in (("surface", "surface", 30), ("level", "level", 40), ("country", "tournament_country", 60)):
        value = tournament.get(source)
        if isinstance(value, str) and value.strip():
            detail[target] = value.strip()[:limit]
    # The current live-board response can include a compact two-player stats summary. Keep only bounded values already
    # present in this response; detailed-stat endpoints require separate calls and are deliberately not requested.
    stats = row.get("stats") if isinstance(row.get("stats"), dict) else {}
    player_stats = [{}, {}]
    for field in ("aces", "double_faults", "win_1st_serve", "break_point_conversions"):
        values = stats.get(field)
        if not isinstance(values, list) or len(values) != 2:
            continue
        cleaned = []
        for value in values:
            if not isinstance(value, (str, int)) or isinstance(value, bool):
                cleaned.append(None)
                continue
            text = str(value).strip()
            if field in ("aces", "double_faults"):
                cleaned.append(text if re.fullmatch(r"\d{1,3}", text) else None)
            elif field == "break_point_conversions":
                match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", text)
                cleaned.append(text if match and 0 <= int(match.group(1)) <= int(match.group(2)) <= 99 else None)
            else:
                match = re.fullmatch(r"(\d{1,3}(?:\.\d{1,2})?)%?", text)
                cleaned.append((match.group(1) + "%") if match and float(match.group(1)) <= 100 else None)
        for index, value in enumerate(cleaned):
            if value is not None:
                player_stats[index][field] = value
    if any(player_stats):
        if ids:
            detail["player_ids"] = ["tennis_api:" + ids[0], "tennis_api:" + ids[1]]
        detail["player_stats"] = player_stats
    return detail or None
