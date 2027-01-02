"""Small durable state store; every API secret remains inside HAOS /data."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import providers, rounds

# New sources are always added disabled: an upgrade never starts outbound
# calls the owner has not chosen (REQUESTED_GUIDES are the ones asked for in words).
DEFAULT = {
    "setup_complete": False,
    "sports": {name: name == "jolpica" for name in providers.SPORTS},
    "epg": {name: False for name in providers.EPG},
    "options": {"thesportsdb_sports": list(providers.THESPORTSDB_DEFAULT_SPORTS),
                "thesportsdb_leagues": list(providers.THESPORTSDB_DEFAULT_LEAGUES),
                "thesportsdb_rounds": list(rounds.COMPETITIONS),
                "openligadb_leagues": list(providers.OPENLIGADB_DEFAULT_LEAGUES),
                "highlightly_sports": list(providers.HIGHLIGHTLY_DEFAULT_SPORTS),
                "highlightly_leagues": list(providers.HIGHLIGHTLY_DEFAULT_LEAGUES)},
    "keys": {},
    "schedule": ["04:00", "12:00", "17:00"],
    # Separate public *data* destination, separate from the Home Assistant App repository.
    # Credentials and publication approval remain unset on installation.
    "github": {"owner": "jimmyfazz", "repository": "LiveSports-EPG", "branch": "main",
               "token": "", "enabled": False, "auto_publish": False},
    "publication_approvals": [],
    # Separate public-output approval only. The owner states SLI is an internal data component of their KIPTV app;
    # the private first-party path is available when explicitly enabled. Public export stays off.
    "highlightly_feed_delivery_approved": False,
    # Open Boxing's endpoint provides useful historical/title facts, but no data licence was found; keep its rows
    # and private enrichment out of the public feed independently of the general source approval list.
    "openboxing_feed_delivery_approved": False,
    # Reader-foundation/browse assets are optional and disabled until the receiving reader has passed compatibility
    # acceptance. Synthetic contract fixtures opt in; a normal install never changes the public feed by default.
    "publish_sports_browse": False,
    # Scores (feed sli/1.7): sources whose live and final scores may be published. Fresh installs start with the
    # eligible football sources ticked (owner statement 20 Nov 2026, docs/RIGHTS_RECORD.md). Empty list = off (kill switch).
    # Separate from publication_approvals: a score is published only for an event that is itself publishable.
    # Eligibility is validated in Store.configure (providers.SCORE_ELIGIBLE); other API-Sports products are not on by default.
    "score_approvals": ["api_sports", "football_data"],
    # Team crest references (contract sli/1.6 additive "team_crests"). Fresh installs have the flag on (owner statement
    # 20 Nov 2026). Crest references still need an API-Sports source in publication_approvals, which stays empty by
    # default, so nothing is published until the owner approves a source. false = off (kill switch).
    "publish_crest_refs": True,
    # Link policy (contract §4.3). binds_rule "narrow" (default; "legacy" is the kill switch: the 0.3.24 rule, a link
    # binds when its identity confidence is high). own_epg_corroboration: a broadcaster's own EPG family corroborates
    # its own channels. rights_holder_prior: publish competition->rights-holder links (status rights_holder_prior,
    # never binding); off until the owner enables it.
    "binds_rule": "narrow",
    "own_epg_corroboration": True,
    "rights_holder_prior": False,
    "crest_device_lookup_thesportsdb": False,
    # Optional owner corrections to the seeded hint tables (JSON text, schema in hints.py; "" = built-in tables).
    "broadcaster_rank_override": "",
    "rights_holder_prior_override": "",
   # Light live-status lane (API-Sports live boards in match hours, within a daily budget). Runs only when an
    # API-Sports key is saved and an API-Sports product is enabled; switch off here or on the Scheduler page.
    "live_status": True,
    # League tables (contract §4.6, optional asset kind "standings"). Owner statement 20 Nov 2026: rights permitted for
    # this app's use, so default on; this is the kill switch (nothing collected or published while false).
    "publish_standings": True,
    # Optional second source for tables football-data.org lacks or returns incomplete: API-Sports `standings`, a very
    # small separate daily cap, never into the live-lane reserve. Off by default.
    "standings_api_sports": False,
    # Season fixtures and results per competition (contract §4.7, optional asset kind "fixtures"; Premier League and
    # Champions League daily). Kill switch. In the public feed they also need football_data in publication_approvals.
    "publish_fixtures": True,
    # Scorers, line-ups and statistics for Premier League and Champions League matches (private feed only).
    "publish_match_details": True,
    # Links to free official highlights videos (contract 4.10, asset "highlights", private feed only).
    "publish_highlights": True,
    # Programme listings for the channels SportsLiveInfo knows, for the owner's own TVs (contract 4.11, private feed only).
    "publish_guide_supplement": True,
    # One more such file with the adult stations, for the TVs' adult sections only (contract 4.11, private feed only).
    "publish_adult_guide": True,
    # Listings of America's local stations by call sign, in the US guide file (contract 4.11, private feed only).
    "publish_us_stations": True,
    "trim_private_history": True,             # once a day, old copies leave the private feed's history
    # Fetch again what a collection left out, instead of waiting for the next one (selfcheck.py).
    "self_repair": True,
    # Optional PRIVATE feed for the owner's own TVs (personal use): every collected event plus
    # guide-listed live sport. Uses the GitHub token above; must be a private repository.
    "private_feed": {"owner": "jimmyfazz", "repository": "", "branch": "main", "enabled": False},
    # Optional PRIVATE repository with the owner's ground pictures and track plans (picture_list.py). Only its list is
    # read, never a picture. Without a token of its own the GitHub token above is used. Private feed only.
    "pictures": {"owner": "", "repository": "", "token": ""},
    # Optional public-domain channel identity dictionary (iptv-org database); off until the owner enables it.
    # Extra regions (dictionary.REGIONS) are also off by default: each makes the published dictionary larger.
    "dictionary": {"iptvorg": False, "north_america": False, "latin_america_caribbean": False,
                   "middle_east_north_africa": False, "south_asia": False, "africa": False, "asia_pacific": False},
}


# Fresh installs get DEFAULT (written by Store.__init__). A stored configuration saved before one of these keys existed
# keeps the legacy value below, so an upgrade never starts reading or publishing scores or crest references that the
# owner has not chosen. The owner can save the keys to change them.
LEGACY_ABSENT_DEFAULTS = {"score_approvals": [], "publish_crest_refs": False}


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# 22 Dec 2026: "yes, build 0.3.51" to a list that included SuperSport's guide, and "it has to be automatic".
# epgshare_no: Norway, for the Premier League on V Sport Premier League (part of the wider matching asked for on 28 Dec 2026).
REQUESTED_GUIDES = ("mjh_dstv_za", "epgshare_no")
# Guides whose files stopped updating (France XMLTV on 25 December, Kayo on 4 December 2026). Other guides cover both
# countries. Switched off once; ticked again in Sources, they stay on.
RETIRED_GUIDES = ("fr_xmltv", "mjh_kayo_au")
# Complete rounds added after an install saved its list of competitions: Primeira Liga and A-League, for their grounds.
# 0.3.64 added them to the catalogue only, so an existing install never read them.
REQUESTED_ROUNDS = ("4344", "4356", "4483", "4506", "4485", "4484")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._db() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS kv (name TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS snapshots (
                  product TEXT PRIMARY KEY, updated_at TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL,
                  provider TEXT NOT NULL, state TEXT NOT NULL, details TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS jobs_recent ON jobs(id DESC);
                CREATE TABLE IF NOT EXISTS requests (
                  provider TEXT NOT NULL, utc_day TEXT NOT NULL, count INTEGER NOT NULL,
                  PRIMARY KEY(provider,utc_day));
                CREATE TABLE IF NOT EXISTS scheduler_slots (
                  slot TEXT PRIMARY KEY, claimed_at TEXT NOT NULL);
            """)
        if not self._get("config"):
            self._put("config", DEFAULT)
        self._add_requested_guides()
        self._add_requested_rounds()
        self._retire_guides()

    def _retire_guides(self):
        done, stored = self._get("retired_guides") or [], self._get("config") or {}
        new = [name for name in RETIRED_GUIDES if name not in done]
        if not new or not stored.get("setup_complete"):
            return
        on = [name for name in new if (stored.get("epg") or {}).get(name)]
        if on:
            stored["epg"].update(dict.fromkeys(on, False))
            self._put("config", stored)
        self._put("retired_guides", done + new)

    def _add_requested_rounds(self):
        """Add, once, competitions that a saved list could not contain. An empty list stays empty, and one unticked in
        Sources afterwards stays off."""
        done = self._get("requested_rounds") or []
        new = [league for league in REQUESTED_ROUNDS if league not in done]
        if not new:
            return
        stored = self._get("config") or {}
        chosen = (stored.get("options") or {}).get("thesportsdb_rounds")
        if chosen:
            stored["options"]["thesportsdb_rounds"] = chosen + [league for league in new if league not in chosen]
            self._put("config", stored)
        self._put("requested_rounds", done + new)

    def _add_requested_guides(self):
        """Switch on, once, a guide the owner asked for in words (REQUESTED_GUIDES). Only on an install that already reads
        the overseas sports guides it belongs with; switched off again in Sources, it stays off."""
        done, stored = self._get("requested_guides") or [], self._get("config") or {}
        new = [name for name in REQUESTED_GUIDES if name not in done]
        if new and all((stored.get("epg") or {}).get(name) for name in ("epgshare_my", "epgshare_hk")):
            stored["epg"].update(dict.fromkeys(new, True))
            self._put("config", stored)
            self._put("requested_guides", done + new)

    @contextmanager
    def _db(self):
        c = sqlite3.connect(str(self.path), timeout=10)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def _get(self, name):
        with self._lock, self._db() as db:
            row = db.execute("SELECT data FROM kv WHERE name=?", (name,)).fetchone()
            return json.loads(row[0]) if row else None

    def _put(self, name, obj):
        with self._lock, self._db() as db:
            db.execute("INSERT INTO kv(name,data) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET data=excluded.data", (name, json.dumps(obj, separators=(",", ":"))))

    def config(self):
        # Carry new source defaults into pre-existing v0.1 installations; do not
        # re-enable or overwrite saved provider choices or credentials.
        stored_row = self._get("config")
        stored = stored_row or {}
        config = json.loads(json.dumps(DEFAULT))
        if stored_row is not None:
            for key, legacy in LEGACY_ABSENT_DEFAULTS.items():
                if key not in stored_row:
                    config[key] = json.loads(json.dumps(legacy))
        for key, value in stored.items():
            if key in config:
                if isinstance(config[key], dict) and isinstance(value, dict):
                    config[key].update(value)
                else:
                    config[key] = value
        # Older installs saved an empty repository placeholder. Populate only
        # that placeholder for the original owner; never change an explicitly
        # configured alternative owner, repo, publishing flag, key or token.
        # Sources retired from the catalogue (e.g. guides whose host stopped publishing)
        # disappear from saved choices; nothing else in the saved config changes.
        for section, registry in (("sports", providers.SPORTS), ("epg", providers.EPG)):
            if isinstance(config.get(section), dict):
                config[section] = {k: v for k, v in config[section].items() if k in registry}
        target = config.get("github")
        if (isinstance(target, dict) and target.get("owner") == "jimmyfazz"
                and not target.get("repository")):
            target["repository"] = DEFAULT["github"]["repository"]
        return config

    def configure(self, update):
        """Update selected top-level values; nested dict updates retain other provider keys."""
        with self._lock:
            config = self.config()
            for key, value in update.items():
                if key not in DEFAULT:
                    raise ValueError("Unknown configuration field")
                expected = DEFAULT[key]
                if isinstance(expected, dict):
                    if not isinstance(value, dict):
                        raise ValueError("Configuration section must be a dictionary")
                    if key in ("sports", "epg") and (
                        any(k not in (providers.SPORTS if key == "sports" else providers.EPG) or type(v) is not bool
                            for k, v in value.items())
                    ):
                        raise ValueError("Unknown provider or invalid enabled state")
                    if key in ("github", "private_feed", "pictures") and any(
                            k not in expected or type(v) is not type(expected[k]) for k, v in value.items()):
                        raise ValueError("Unsupported publication setting")
                    if key == "dictionary" and any(k not in expected or type(v) is not bool for k, v in value.items()):
                        raise ValueError("Unknown dictionary source or invalid enabled state")
                    if key == "keys" and any(not isinstance(v, str) for v in value.values()):
                        raise ValueError("Provider keys must be text")
                    if key == "options":
                        for option, values in value.items():
                            allowed = {"thesportsdb_sports": providers.THESPORTSDB_SPORTS,
                                       "thesportsdb_leagues": providers.THESPORTSDB_LEAGUES,
                                       "thesportsdb_rounds": rounds.COMPETITIONS,
                                       "openligadb_leagues": providers.OPENLIGADB_LEAGUES,
                                       "highlightly_sports": providers.HIGHLIGHTLY_IMPLEMENTED_SPORTS,
                                       "highlightly_leagues": providers.HIGHLIGHTLY_DEFAULT_LEAGUES}.get(option)
                            if (allowed is None or not isinstance(values, list)
                                    or any(not isinstance(entry, str) or entry not in allowed for entry in values)):
                                raise ValueError("Invalid source options")
                    config[key].update(value)
                elif isinstance(expected, bool):
                    if type(value) is not bool:
                        raise ValueError("Expected boolean configuration")
                    config[key] = value
                elif isinstance(expected, list):
                    if not isinstance(value, list) or len(value) > 100 or any(not isinstance(x, str) for x in value):
                        raise ValueError("Invalid configuration list")
                    if key == "schedule" and any(
                        len(x) != 5 or x[2] != ":" or not x[:2].isdigit() or not x[3:].isdigit()
                        or int(x[:2]) > 23 or int(x[3:]) > 59 for x in value
                    ):
                        raise ValueError("Invalid scheduler time")
                    if key == "publication_approvals" and any(x not in providers.SPORTS for x in value):
                        raise ValueError("Unknown publication source")
                    if key == "score_approvals" and any(x not in providers.SCORE_ELIGIBLE for x in value):
                        raise ValueError("Source is not eligible for score publication")
                    config[key] = value
                else:
                    if key == "binds_rule" and value not in ("narrow", "legacy"):
                        raise ValueError("binds_rule must be narrow or legacy")
                    if key in ("broadcaster_rank_override", "rights_holder_prior_override") and value != "":
                        from . import hints
                        (hints.validate_rank_override if key == "broadcaster_rank_override"
                         else hints.validate_prior_override)(value)
                    config[key] = value
            self._put("config", config)
            return config

    def snapshot(self, product):
        return self.read_snapshots(products=(product,)).get(product)

    def read_snapshots(self, *, products=(), timestamps_only=()):
        """Read requested snapshots in one SQLite statement, omitting large payloads when possible."""
        names = tuple(dict.fromkeys((*products, *timestamps_only)))
        if not names:
            return {}
        full = ",".join("?" for _ in products) or "NULL"
        requested = ",".join("?" for _ in names)
        with self._lock, self._db() as db:
            rows = db.execute(
                f"SELECT product, updated_at, CASE WHEN product IN ({full}) THEN data END "
                f"FROM snapshots WHERE product IN ({requested})", (*products, *names)
            ).fetchall()
        return {name: {"updated_at": updated_at, "data": json.loads(data) if data is not None else None}
                for name, updated_at, data in rows}

    def save_snapshot(self, product, data):
        self.save_snapshots({product: data})

    def save_snapshots(self, products):
        """Commit related products together using one refresh timestamp."""
        updated_at = utcnow()
        rows = [(product, updated_at, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
                for product, data in products.items()]
        with self._lock, self._db() as db:
            db.executemany("INSERT INTO snapshots(product,updated_at,data) VALUES(?,?,?) "
                           "ON CONFLICT(product) DO UPDATE SET updated_at=excluded.updated_at,data=excluded.data", rows)
            db.commit()

    def job(self, provider, state, details=""):
        # Never call with credentials, source URLs containing credentials, or raw response bodies.
        details = str(details)[:350]
        with self._lock, self._db() as db:
            db.execute("INSERT INTO jobs(time,provider,state,details) VALUES(?,?,?,?)", (utcnow(), provider, state, details))
            db.execute("DELETE FROM jobs WHERE id NOT IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 300)")
            db.commit()

    def recent_jobs(self, limit=20, *, provider=None):
        query = "SELECT time,provider,state,details FROM jobs"
        where = " WHERE provider=?" if provider is not None else ""
        params = (provider, limit) if provider is not None else (limit,)
        with self._lock, self._db() as db:
            return [dict(row) for row in db.execute(query + where + " ORDER BY id DESC LIMIT ?", params)]

    def increment(self, provider, limit):
        """Reserve before network IO; atomic even across separate Store instances/processes.

        RLock alone does not serialize another process using the same SQLite file.
        BEGIN IMMEDIATE avoids a SELECT-then-UPDATE quota overspend race.
        """
        if not isinstance(provider, str) or not provider or type(limit) is not int or limit <= 0:
            raise ValueError("Invalid API quota")
        day = datetime.now(timezone.utc).date().isoformat()
        with self._lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT count FROM requests WHERE provider=? AND utc_day=?", (provider, day)).fetchone()
            count = old[0] if old else 0
            if count >= limit:
                raise RuntimeError("Configured daily call budget exhausted")
            db.execute("INSERT INTO requests(provider,utc_day,count) VALUES(?,?,1) ON CONFLICT(provider,utc_day) DO UPDATE SET count=count+1", (provider, day))
            return count + 1

    def claim_scheduler_slot(self, slot):
        """Claim local-time daily scheduler slot exactly once across restarts/workers."""
        if not isinstance(slot, str) or len(slot) != 16:
            raise ValueError("Invalid scheduler slot")
        try:
            datetime.strptime(slot, "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise ValueError("Invalid scheduler slot") from exc
        with self._lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "INSERT OR IGNORE INTO scheduler_slots(slot,claimed_at) VALUES (?,?)",
                (slot, utcnow()),
            )
            db.execute("DELETE FROM scheduler_slots WHERE claimed_at < ?",
                       ((datetime.now(timezone.utc) - timedelta(days=35)).isoformat(),))
            return cursor.rowcount == 1

    def release_scheduler_slot(self, slot):
        """Undo a slot claim when no collection was scheduled (e.g. collector busy)."""
        with self._lock, self._db() as db:
            db.execute("DELETE FROM scheduler_slots WHERE slot=?", (slot,))

    def usage(self):
        day = datetime.now(timezone.utc).date().isoformat()
        with self._lock, self._db() as db:
            return {r[0]: r[1] for r in db.execute("SELECT provider,count FROM requests WHERE utc_day=?", (day,))}
