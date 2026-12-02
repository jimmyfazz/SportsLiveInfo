Warning: truncated output (original token count: 34107)
Total output lines: 1902

"""Private Home Assistant Ingress UI; no directly published Home Assistant port."""
import base64
import hashlib
import html
import json
import logging
import os
import re
import secrets
import threading
import urllib.parse
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from . import __version__, coverage, dictionary, feed, health, linking, metadata, providers, standings, taxonomy
from .storage import utcnow

LOGGER = logging.getLogger(__name__)
LONDON = ZoneInfo("Europe/London")
LIVE_LABELS = {"live": "LIVE", "live_probable": "Probably live", "upcoming": "Upcoming", "finished": "Finished",
               "probably_finished": "Probably finished", "postponed": "Postponed", "cancelled": "Cancelled",
               "time_tbc": "Time TBC", "unknown": "Unknown"}
STATE_CLASS = {"ok": "ok", "finished": "ok", "test_ok": "ok", "submitted": "ok", "preview": "ok", "unchanged": "ok",
               "partial": "warn", "deferred": "warn", "test_deferred": "warn", "test_partial": "warn", "degraded": "warn", "stale": "warn", "empty": "warn", "needs_key": "warn",
               "no_events_reported": "warn", "coverage_collapse": "warn", "failed": "critical", "test_failed": "critical",
               "lane_error": "critical", "error": "critical"}
ICON_PATHS = (Path(__file__).parent / "icon.png", Path(__file__).resolve().parents[2] / "icon.png")

BULK_SELECTION_SCRIPT = """document.querySelectorAll("[data-select-all]").forEach(button => {
    button.hidden = false;
    button.addEventListener("click", () => {
        button.form.querySelectorAll('input[name="selected"]').forEach(box => { box.checked = true; });
    });
});"""
BULK_SELECTION_HASH = base64.b64encode(hashlib.sha256(BULK_SELECTION_SCRIPT.encode()).digest()).decode()


def bulk_providers(group):
    if group == "keyless_sports":
        return "sports", {name: item[0] for name, item in providers.SPORTS.items() if item[2] is None}
    if group == "epg":
        return "epg", {name: item[0] for name, item in providers.EPG.items()}
    raise ValueError("Unknown source group")


CSS = """
:root{color-scheme:dark;font-family:Inter,system-ui,-apple-system,Segoe UI,sans-serif;background:#081224;color:#e8f3ff}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 90% -30%,#103b54,transparent 55%),#081224}
main{max-width:1140px;margin:auto;padding:24px 24px 50px}header{display:flex;align-items:center;gap:17px;margin-bottom:23px}header img{width:64px;height:64px;object-fit:contain;border-radius:14px}
h1{font-size:27px;letter-spacing:-.7px;margin:0}h2{font-size:18px;margin:0 0 16px}h3{font-size:16px;margin:0 0 8px}
p{line-height:1.55;margin:8px 0 15px;color:#b2c3d6}.sub{font-size:13px;color:#a5b8cc}
nav{display:flex;gap:7px;flex-wrap:wrap;margin-bottom:24px}nav a{color:#d1e6f5;border:1px solid #29465b;border-radius:11px;padding:10px 14px;text-decoration:none}nav a:hover,nav a.active{background:#123c52;border-color:#3fb8ba}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid #a2ef59;outline-offset:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}.card{padding:20px;border-radius:16px;border:1px solid #254157;background:#0d2034;box-shadow:0 8px 20px #0002}
.metric{font-size:32px;font-weight:700;color:#bbf977}.pill{display:inline-block;padding:3px 9px;border-radius:20px;background:#14364a;color:#85e1eb;font-size:12px}
.pill.live{background:#3a1d22;color:#ff9c8f}.pill.warn{background:#3a3020;color:#ffd68b}
.warn{color:#ffd68b}.ok{color:#b1ec91}.critical{color:#ffb1a2}label{display:block;margin:12px 0 6px;font-size:13px;color:#d8e8f7}
input[type=text],input[type=password],input[type=date],select{width:100%;background:#071627;border:1px solid #376078;color:#f4f9ff;padding:12px 13px;border-radius:8px;font:inherit}
input[type=checkbox]{accent-color:#88df88;width:18px;height:18px;vertical-align:middle}button{border:0;background:linear-gradient(110deg,#05c6cc,#a2ef59);color:#071524;border-radius:9px;padding:10px 16px;font-size:14px;font-weight:750;cursor:pointer;margin-top:10px}button:hover{filter:brightness(1.08)}button.secondary{background:#234659;color:white}
button:disabled{background:#2a3a48;color:#8ea3b5;cursor:not-allowed;filter:none}
form{margin:0 0 15px}.help{font-size:12px;color:#94adbf}.formrow{display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap}.formrow>*{flex:1 1 180px}.formrow button{flex:0 0 auto}.formrow label.inline{flex:0 0 auto}
.divider{height:1px;background:#294258;margin:18px 0}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:9px;text-align:left;border-bottom:1px solid #244054;word-break:break-word;vertical-align:top}th{color:#b8d4e4}
table.fixed{table-layout:fixed}table.fixed col.time{width:110px}table.fixed col.chan{width:28%}
tr.group td{background:#10283f;color:#cfe4f3;font-weight:650;border-bottom:1px solid #2c4b63}
.alert{padding:13px 16px;border-radius:11px;border-left:4px solid #80dfe3;background:#133043;margin-bottom:20px}.error{border-color:#ffb181;background:#38252b}
details.group{margin:14px 0;border:1px solid #254157;border-radius:14px;background:#0b1c2e}details.group>summary{cursor:pointer;padding:14px 18px;font-weight:650;list-style-position:inside}
details.group[open]>summary{border-bottom:1px solid #254157}details.group>.grid{padding:14px}
a{color:#7be1eb}small{color:#a0b8cb}.footer{margin-top:30px;color:#829db1;font-size:12px}
.mobile-nav{display:none}
.dashboard-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0}
.dashboard-metrics a{color:inherit;text-decoration:none;min-width:0;padding:12px}
.dashboard-metrics .metric{color:#e8f3ff;font-size:26px}
.collection h2{margin-bottom:6px}.collection p{margin:6px 0}
.refresh-actions{display:flex;flex-wrap:wrap;gap:8px}.refresh-actions button{margin:0;min-height:44px}
.collection form{margin:12px 0 0}.source-list summary,.mobile-nav summary{cursor:pointer}
.source-list summary{padding:10px 0}.source-list details+details{border-top:1px solid #294258}
a:focus-visible,button:focus-visible,summary:focus-visible{outline:2px solid #85e1eb;outline-offset:3px}
@media(max-width:600px){
main{padding:12px}header{gap:10px;margin-bottom:12px}header img{width:42px;height:42px}
h1{font-size:21px}.card{padding:12px}.desktop-nav{display:none}
.mobile-nav{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:5px;margin-bottom:12px}
.mobile-nav>a,.mobile-nav summary{padding:10px 4px;min-height:44px;display:grid;place-items:center;text-align:center;font-size:13px}
.mobile-nav summary{border:1px solid #29465b;border-radius:11px;color:#d1e6f5}
.mobile-nav details[open] summary{background:#123c52}
.mobile-nav details div{position:absolute;right:12px;z-index:2;display:grid;gap:4px;padding:8px;background:#0d2034;border:1px solid #29465b;border-radius:11px}
.dashboard-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
.refresh-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.refresh-actions button:first-child{grid-column:1/-1}
}
"""


LINEUP_UPLOAD_LIMIT = 40_000_000


def _multipart_form(content_type, body):
    """{field: [value]} from a multipart/form-data body (text fields and one uploaded file, decoded as text)."""
    from email.parser import BytesParser
    from email.policy import HTTP
    message = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode("latin-1", "replace")
                                                  + b"\r\n\r\n" + body)
    form = {}
    for part in message.iter_parts() if message.is_multipart() else ():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        payload = part.get_payload(decode=True) or b""
        form.setdefault(name, []).append(payload.decode("utf-8", errors="replace").strip()
                                         if name != "lineup" else payload.decode("utf-8", errors="replace"))
    return form


def _coverage_csv(store):
    import csv
    import io
    report = (store.snapshot(coverage.REPORT_PRODUCT) or {}).get("data") or {}
    out = io.StringIO()
    fields = ["market", "category", "name", "genre", "kind", "state", "identity", "identity_method", "match",
              "guide_source", "guide_channel", "programmes"]
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in report.get("rows", []):
        writer.writerow(row)
    return out.getvalue()


def e(value):
    """HTML-escape for text and attributes. Zero and False must still render."""
    return html.escape(str("" if value is None else value), quote=True)


def when(value, now=None):
    """'13 Nov 09:29 GMT (2 h ago)' from an ISO timestamp; raw text if unparsable."""
    if not value:
        return "never"
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
    except ValueError:
        return str(value)
    now = now or datetime.now(timezone.utc)
    seconds = (now - moment).total_seconds()
    if abs(seconds) < 90:
        rel = "just now"
    elif abs(seconds) < 5400:
        rel = "%d min %s" % (round(abs(seconds) / 60), "ago" if seconds > 0 else "from now")
    elif abs(seconds) < 172800:
        rel = "%d h %s" % (round(abs(seconds) / 3600), "ago" if seconds > 0 else "from now")
    else:
        rel = "%d days %s" % (round(abs(seconds) / 86400), "ago" if seconds > 0 else "from now")
    return "%s (%s)" % (moment.astimezone(LONDON).strftime("%d %b %H:%M %Z"), rel)


class _Flash:
    """Short-lived server-side notices so a crafted ?message= URL cannot spoof app alerts."""

    def __init__(self, limit=64):
        self._items, self._lock, self._limit = OrderedDict(), threading.Lock(), limit

    def put(self, text):
        token = secrets.token_urlsafe(6)
        with self._lock:
            self._items[token] = str(text)[:200]
            while len(self._items) > self._limit:
                self._items.popitem(last=False)
        return token

    def get(self, token):
        with self._lock:
            return self._items.get(token or "", "")


def _flash(server):
    flash = getattr(server, "flash", None)
    if flash is None:
        flash = server.flash = _Flash()
    return flash


class UI(BaseHTTPRequestHandler):
    server_version = "SportsLiveInfo/" + __version__
    timeout = 20  # a client that announces more body than it sends cannot pin a thread

    def setup(self):
        if not hasattr(self.request, "settimeout"):
            self.timeout = None
        super().setup()

    def log_message(self, format, *args):
        # Never emit paths or form fields; some future auth connectors may use URLs.
        if self.path and self.path.startswith("/healthz"):
            return  # suppress 2-minute supervisor polling — 720 INFO entries/day
        LOGGER.info("Ingress %s %s", self.command, self.client_address[0])

    def _allowed(self):
        # Home Assistant Ingress is the sole production entry point; use an
        # explicit admin-configured proxy IP set, never a spoofable HTTP header.
        peers = os.environ.get("SLI_INGRESS_TRUSTED_IPS", "172.30.32.2,127.0.0.1,::1")
        trusted = {address.strip() for address in peers.split(",") if address.strip()}
        return (os.environ.get("SLI_DEV") == "1"
                or self.client_address[0] in trusted)

    def _headers(self, code=200, content_type="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", f"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'sha256-{BULK_SELECTION_HASH}'; form-action 'self'; base-uri 'none'; frame-ancestors 'self'")
        self.end_headers()

    @property
    def store(self):
        return self.server.store

    @property
    def engine(self):
        return self.server.engine

    def _publishing_active(self):
        engine = getattr(self.server, "engine", None)
        return bool(engine is not None and engine.publishing_active())

    def do_GET(self):
        try:
            self._get()
        except Exception as exc:  # always answer; the Ingress proxy otherwise shows a blank 502
            LOGGER.exception("Ingress page failed")
            try:
                self.store.job("ui", "error", "Page failed: %s" % type(exc).__name__)
                self._headers(500)
                self.wfile.write(b"<p>SportsLiveInfo could not render this page. See Diagnostics.</p>")
            except Exception:
                pass

    def _get(self):
        if not self._allowed():
            self._headers(403)
            self.wfile.write(b"Not available outside authenticated Home Assistant Ingress")
            return
        route = urllib.parse.urlsplit(self.path)
        if route.path == "/icon.png":
            data = next((p.read_bytes() for p in ICON_PATHS if p.is_file()), None)
            if data is None:
                self._headers(404)
                return
            self._headers(200, "image/png")
            self.wfile.write(data)
            return
        if route.path == "/healthz":
            # 200 healthy, 503 stalled (scheduler heartbeat stale or manifest overdue). ?scope=liveness (used by the
            # Supervisor watchdog) judges the scheduler heartbeat only: a restart cannot fix a stale manifest.
            code, payload = health.healthz(self.store, __version__, urllib.parse.parse_qs(route.query).get("scope", [""])[0])
            self._headers(code, "application/json")
            self.wfile.write(json.dumps(payload).encode())
            return
        if route.path == "/coverage.csv":
            self._headers(200, "text/csv; charset=utf-8")
            self.wfile.write(_coverage_csv(self.store).encode("utf-8"))
            return
        if route.path not in ("/", ""):
            self._headers(404)
            return
        query = urllib.parse.parse_qs(route.query)
        page = query.get("page", ["dashboard"])[0]
        notice = _flash(self.server).get(query.get("m", [""])[0])
        config = self.store.config()
        if not config["setup_complete"] and page == "dashboard":
            page = "sources"
        body = self.render(page, config, notice, {k: v[0][:80] for k, v in query.items()})
        self._headers()
        self.wfile.write(body.encode("utf-8"))

    def do_POST(self):
        if not self._allowed():
            self._headers(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            self._headers(400)
            return
        content_type = self.headers.get("Content-Type", "")
        upload = content_type.startswith("multipart/form-data")
        if size < 0 or size > (LINEUP_UPLOAD_LIMIT if upload else 12_000):
            self._headers(413)
            return
        if upload:
            form = _multipart_form(content_type, self.rfile.read(size))
        else:
            form = urllib.parse.parse_qs(self.rfile.read(size).decode("utf-8", errors="replace"), keep_blank_values=True)
        value = lambda key: form.get(key, [""])[0].strip()
        # Compare bytes: str compare_digest raises TypeError on non-ASCII input.
        if not secrets.compare_digest(value("csrf").encode("utf-8"), self.server.csrf.encode("utf-8")):
            self._headers(403)
            return
        action = value("action")
        page = "dashboard" if self.store.config()["setup_complete"] else "sources"
        message = "Settings saved"
        page = {"sports": "sources", "bulk_sources": "sources", "options": "sources",
                "epg": "sources", "test_source": "sources", "dictionary": "sources", "github": "publishing",
                "test_github": "publishing", "approvals": "publishing", "score_approvals": "publishing", "crest_settings": "publishing", "hint_overrides": "publishing", "publish": "publishing",
                "private_feed": "publishing", "test_private_github": "publishing",
                "preview_feed": "publishing", "schedule": "scheduler", "live_status": "scheduler", "standings": "scheduler", "lineup_upload": "coverage",
                "lineup_delete": "coverage", "coverage_survey": "coverage", "coverage_rebuild": "coverage",
                "tv_export_upload": "coverage", "tv_export_delete": "coverage"}.get(action, page)
        try:
            page, message = self._action(action, form, value, page, message)
        except (ValueError, RuntimeError) as exc:
            # Render only own controlled errors, not upstream URLs or secret-bearing exceptions.
            message = str(exc)[:140]
        except Exception as exc:
            LOGGER.exception("Ingress action %s failed", action[:20])
            self.store.job("ui", "error", "Action %s failed: %s" % (action[:20], type(exc).__name__))
            message = "Unexpected error (%s). See Diagnostics." % type(exc).__name__
        url = "?page=%s&m=%s" % (urllib.parse.quote(page), urllib.parse.quote(_flash(self.server).put(message)))
        self.send_response(303)
        self.send_header("Location", url)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _action(self, action, form, value, page, message):
        if action == "lineup_upload":
            count = self.engine.import_lineup(form.get("lineup", [""])[0])
            return "coverage", "Channel list stored on this Home Assistant only (%d entries); report is being built" % count
        if action == "lineup_delete":
            self.engine.delete_lineup()
            return "coverage", "Channel list and report deleted"
        if action == "tv_export_upload":
            count = self.engine.import_tv_export(form.get("tv_export", [""])[0])
            return "coverage", "B1G export stored on this Home Assistant only (%d channels); comparing" % count
        if action == "tv_export_delete":
            self.engine.delete_tv_export()
            return "coverage", "B1G export and comparison deleted"
        if action == "coverage_survey":
            started = self.engine.start_coverage(survey=True)
            return "coverage", ("Guide survey started: every guide is downloaded once (this can take 20-40 minutes "
                                "and about 1 GB); refresh this page for progress" if started else "Already running")
        if action == "coverage_rebuild":
            started = self.engine.start_coverage(survey=False)
            return "coverage", "Report is being rebuilt" if started else "Already running"
        if action == "sports":
            name = value("provider")
            if name not in providers.SPORTS:
                raise ValueError("Unknown sports provider")
            key_name = providers.SPORTS[name][2]
            secret = value("key")
            if secret and value("remove") == "on":
                raise ValueError("Enter a new key or tick Remove saved key, not both")
            update = {"sports": {name: value("enabled") == "on"}}
            if key_name:
                if len(secret) > 512:
                    raise ValueError("API key exceeds safe length")
                if value("remove") == "on":
                    update["keys"] = {key_name: ""}
                elif secret:
                    update["keys"] = {key_name: secret}
            self.store.configure(update)
            return "sources", message
        if action == "bulk_sources":
            section, allowed = bulk_providers(value("group"))
            selected = set(form.get("selected", []))
            if selected - allowed.keys():
                raise ValueError("Selection contains a provider outside this source group")
            self.store.configure({section: {name: name in selected for name in allowed}})
            return "sources", "Source selections saved (%d enabled)" % len(selected)
        if action == "options":
            sports = [s for s in form.get("tsdb", []) if s in providers.THESPORTSDB_SPORTS]
            competitions = [c for c in form.get("tsdbl", []) if c in providers.THESPORTSDB_LEAGUES]
            leagues = [l for l in form.get("old", []) if l in providers.OPENLIGADB_LEAGUES]
            if not sports or not leagues:
                raise ValueError("Choose at least one TheSportsDB sport and one OpenLigaDB league")
            self.store.configure({"options": {"thesportsdb_sports": sports, "thesportsdb_leagues": competitions,
                                              "openligadb_leagues": leagues}})
            return "sources", message
        if action == "epg":
            name = value("provider")
            if name not in providers.EPG:
                raise ValueError("Unknown EPG source")
            self.store.configure({"epg": {name: value("enabled") == "on"}})
            return "sources", message
        if action == "dictionary":
            self.store.configure({"dictionary": dict({"iptvorg": value("iptvorg") == "on"},
                                                     **{key: value(key) == "on" for key in dictionary.REGIONS})})
            return "sources", ("Channel dictionary enabled; it downloads with the next EPG refresh"
                               if value("iptvorg") == "on" else "Channel dictionary disabled")
        if action == "test_source":
            kind, name = value("kind"), value("provider")
            if kind not in ("sports", "epg") or name not in (providers.SPORTS if kind == "sports" else providers.EPG):
                raise ValueError("Unknown test source")
            # One source only. No credentials or untrusted URLs enter logs.
            return "sources", self.engine.test_source(kind, name)
        if action == "github":
            from .engine import parse_github_repository, validate_github_target
            owner, repository = parse_github_repository(value("owner"), value("repository"))
            owner, repository, branch = validate_github_target(owner, repository, value("branch").strip() or "main")
            updates = {"owner": owner, "repository": repository, "branch": branch, "enabled": value("enabled") == "on",
                       "auto_publish": value("auto_publish") == "on"}
            if value("token") and value("remove") == "on":
                raise ValueError("Enter a new token or tick Remove saved token, not both")
            if value("token"):
                if len(value("token")) > 400:
                    raise ValueError("GitHub token exceeds safe length")
                updates["token"] = value("token")
            if value("remove") == "on":
                updates["token"] = ""
            self.store.configure({"github": updates})
            return "publishing", message
        if action == "approvals":
            chosen = sorted({s for s in form.get("approve", []) if s in providers.SPORTS})
            if chosen and value("attest") != "on":
                raise ValueError("Confirm you have reviewed each selected source's redistribution terms")
            self.store.configure({"publication_approvals": chosen})
            log = (self.store._get("approval_log") or [])[-49:]
            log.append({"at": utcnow(), "approved": chosen})
            self.store._put("approval_log", log)
            return "publishing", ("Publication approvals saved: %s" % ", ".join(chosen)) if chosen else "All publication approvals withdrawn"
        if action == "score_approvals":
            # Scores are a separate right from fixture facts: each source's score terms are approved on their own.
            chosen = sorted({s for s in form.get("approve_score", []) if s in providers.SCORE_ELIGIBLE})
            if chosen and value("attest_scores") != "on":
                raise ValueError("Confirm you have read each selected source's terms for publishing scores")
            self.store.configure({"score_approvals": chosen})
            log = (self.store._get("approval_log") or [])[-49:]
            log.append({"at": utcnow(), "scores_approved": chosen})
            self.store._put("approval_log", log)
            return "publishing", ("Score approvals saved: %s" % ", ".join(chosen)) if chosen else "All score approvals withdrawn"
        if action == "crest_settings":
            # Crest references publish provider media URLs (API-Sports); the device lookup only tells TVs they may fetch
            # TheSportsDB badges. Both are rights decisions, so turning either on needs the same attestation as scores.
            crest_refs, device = value("publish_crest_refs") == "on", value("crest_device_lookup_thesportsdb") == "on"
            if (crest_refs or device) and value("attest_crests") != "on":
                raise ValueError("Confirm you have read the crest and badge terms of each source you are switching on")
            self.store.configure({"publish_crest_refs": crest_refs, "crest_device_lookup_thesportsdb": device})
            log = (self.store._get("approval_log") or [])[-49:]
            log.append({"at": utcnow(), "crest_refs": crest_refs, "crest_device_lookup": device})
            self.store._put("approval_log", log)
            return "publishing", "Crest settings saved: references %s, device lookup %s" % (
                "on" if crest_refs else "off", "on" if device else "off")
        if action == "hint_overrides":
            # Owner corrections to the seeded tables (hints.py). Empty = built-in; invalid JSON or ids are refused whole.
            from . import hints
            updates = {}
            for field, key in (("rank_override", hints.RANK_KEY), ("prior_override", hints.PRIOR_KEY)):
                text = value(field)
                updates[key] = text
            self.store.configure(updates)
            log = (self.store._get("approval_log") or [])[-49:]
            log.append({"at": utcnow(), "hint_overrides": sorted(k for k, v in updates.items() if v)})
            self.store._put("approval_log", log)
            return "publishing", "Table overrides saved (the next feed uses them; empty fields use the built-in tables)"
        if action == "test_github":
            # Authenticate and inspect the SAVED destination; never commit. Runs in the background.
            started = self.engine.start_connection_test(private=False)
            return "publishing", ("Connection test started: refresh this page in a few seconds for the result"
                                  if started else "A connection test is already running")
        if action == "private_feed":
            from .engine import parse_github_repository, validate_github_target
            enabled = value("enabled") == "on"
            owner, repository = parse_github_repository(value("owner"), value("repository"))
            branch = value("branch").strip() or "main"
            if repository or enabled:
                if not repository:
                    raise ValueError("Enter the private repository name (e.g. LiveSports-EPG-private) before enabling")
                owner, repository, branch = validate_github_target(owner, repository, branch)
            public = self.store.config()["github"]
            if repository and (owner.casefold(), repository.casefold()) == (public.get("owner", "").casefold(),
                                                                           public.get("repository", "").casefold()):
                raise ValueError("Use a separate private repository, not the public feed repository")
            self.store.configure({"private_feed": {"owner": owner, "repository": repository, "branch": branch,
                                                   "enabled": enabled}})
            return "publishing", "Private feed settings saved" + (" and enabled" if enabled else "")
        if action == "test_private_github":
            started = self.engine.start_connection_test(private=True)
            return "publishing", ("Private feed connection test started: refresh this page in a few seconds "
                                  "for the result" if started else "A private feed connection test is already running")
        if action == "schedule":
            times = []
            for t in value("times").split(","):
                t = t.strip()
                if t and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t):
                    times.append(t)
                elif t:
                    raise ValueError("Enter times as HH:MM, separated by commas")
            if not times or len(times) > 6:
                raise ValueError("Choose 1 to 6 daily refresh times")
            self.store.configure({"schedule": list(dict.fromkeys(times))})
            return "scheduler", message
        if action == "live_status":
            enabled = value("enabled") == "on"
            self.store.configure({"live_status": enabled})
            return "scheduler", "Live status lane %s" % ("switched on" if enabled else "switched off")
        if action == "standings":
            enabled = value("enabled") == "on"
            self.store.configure({"publish_standings": enabled, "standings_api_sports": value("api_sports") == "on"})
            return "scheduler", "League tables %s" % ("switched on" if enabled else "switched off")
        if action == "finish":
            self.store.configure({"setup_complete": True})
            return "dashboard", "First-run setup complete; collector is ready"
        if action == "collect":
            if not self.store.config()["setup_complete"]:
                raise ValueError("Finish initial setup first")
            started = self.engine.start_collection(value("scope") or "both")
            return "dashboard", "Refresh started. Check source history shortly" if started else "A refresh is already running"
        if action == "publish":
            # Background job: the page reports progress and the final result
            # (also recorded in Diagnostics and the App log).
            if self.engine.start_publish():
                return "publishing", "Publishing started. This page updates itself; the result appears below in under a minute"
            return "publishing", "A publication is already running; its result will appear below"
        if action == "preview_feed":
            manifest = self.engine.preview_feed()
            return "publishing", "Feed preview %s built locally (%d assets); nothing uploaded" % (manifest["revision"], len(manifest["assets"]))
        raise ValueError("Unsupported action")

    def _form(self, action, inner, extra=""):
        return '<form method="post"><input type="hidden" name="csrf" value="%s"><input type="hidden" name="action" value="%s">%s%s</form>' % (e(self.server.csrf), e(action), extra, inner)

    def render(self, page, config, notice, query=None):
        query = query or {}
        tabs = [("dashboard", "Overview"), ("today", "Live today"), ("sources", "Sources & API keys"), ("events", "Sports events"), ("guide", "EPG coverage"), ("coverage", "Channel coverage"), ("scheduler", "Scheduler"), ("publishing", "Publishing"), ("health", "Diagnostics")]
        if page not in {key for key, _ in tabs}:
            page = "dashboard" if config["setup_complete"] else "sources"
        # While a publication runs, the Publishing page refreshes itself so the
        # outcome is shown without another click.
        refresh = ('<meta http-equiv="refresh" content="4;url=?page=publishing">'
                   if page == "publishing" and self._publishing_active() else "")
        head = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">%s<title>SportsLiveInfo</title><style>%s</style></head><body><main>' % (refresh, CSS)
        head += '<header><img src="icon.png" alt="" width="64" height="64"><div><h1>SportsLiveInfo</h1><div class="sub">International EPG intelligence · Live sporting fixtures</div></div></header>'
        if not config["setup_complete"]:
            head += '<div class="alert">First-run setup: configure providers, review refresh times and optionally set a publishing destination. Credentials are stored privately in the Home Assistant App data volume.</div>'
        if notice:
            head += '<div class="alert">%s</div>' % e(notice)
        try:
            stalls = health.evaluate(self.store)["reasons"] if config["setup_complete"] else []
        except Exception:
            stalls = []
        if stalls:
            head += '<div class="alert error"><strong>Stalled:</strong> %s <a href="?page=health">Diagnostics</a></div>' % e("; ".join(r["message"] for r in stalls))
        def tab(key, label):
            current = ' class="active" aria-current="page"' if page == key else ""
            return '<a%s href="?page=%s">%s</a>' % (current, e(key), e(label))

        head += '<nav class="desktop-nav" aria-label="SportsLiveInfo">' + ''.join(tab(*item) for item in tabs) + '</nav>'
        primary = {"dashboard": "Overview", "today": "Live today", "guide": "Guide"}
        head += '<nav class="mobile-nav" aria-label="SportsLiveInfo">' + ''.join(tab(*item) for item in primary.items())
        head += '<details><summary>More</summary><div>' + ''.join(tab(*item) for item in tabs if item[0] not in primary)
        head += '</div></details></nav>'
        if page == "sources":
            body = self.sources(config)
        elif page == "today":
            body = self.today(query)
        elif page == "events":
            body = self.events(query)
        elif page == "guide":
            body = self.guide()
        elif page == "coverage":
            body = self.coverage_page(query)
        elif page == "scheduler":
            body = self.schedule(config)
        elif page == "publishing":
            body = self.publishing(config)
        elif page == "health":
            body = self.health(config)
        else:
            body = self.dashboard(config)
        if not config["setup_complete"]:
            body += '<section class="card" style="margin-top:18px"><h2>Complete first-run setup</h2><p>You can return later to change individual suppliers and the schedule. The wizard will not show again automatically after finishing.</p>'
            body += self._form("finish", '<button type="submit">Finish setup</button>') + '</section>'
        return head + body + '<div class="footer">%s · Local-first operation · No public access to Home Assistant · No TV write access to GitHub</div></main></body></html>' % e(__version__)

    def dashboard(self, config):
        snapshots = self.store.read_snapshots(products=("sports", "epg", "today"))
        sport, epg, today = (snapshots.get(name) for name in ("sports", "epg", "today"))
        events = sport["data"]["events"] if sport else []
        sources = epg["data"]["sources"] if epg else []
        day = today["data"] if today else {}
        live = {"live": 0, "live_probable": 0}
        for group in day.get("sports", []):
            for category in group["categories"]:
                for event in category["events"]:
                    state = event.get("live_state")
                    if state in live:
                        live[state] += 1

        result = '<section class="card collection"><h2>Collection status</h2>'
        result += '<p class="sub">Sports <strong>%s</strong> · EPG <strong>%s</strong></p>' % (
            e(self._uk_timestamp(sport["updated_at"] if sport else None)),
            e(self._uk_timestamp(epg["upda…16107 tokens truncated…resh.</p></section>'
        return body

    def schedule(self, config):
        times = ", ".join(config["schedule"])
        text = '<h2>Scheduled provider refresh</h2><p>Times are in Europe/London and automatically follow GMT/BST. Heavy EPG import remains separate from the television interface. An unavailable source retains its previous successful snapshot.</p>'
        text += '<section class="card">' + self._form("schedule", '<label for="times">Daily refresh times (HH:MM, commas between entries)</label><input id="times" type="text" name="times" value="%s" required><p class="help">Default: 04:00, 12:00, 17:00. Limit 1–6 refresh slots per local day. Quota budgets can block individual calls. Multi-day fixture discovery runs once per day; other slots refresh today.</p><button type="submit">Save schedule</button>' % e(times)) + '</section>'
        local = datetime.now(LONDON)
        beat = self.store._get("scheduler_heartbeat")
        text += '<p class="sub">Current London time: %s · Scheduler last active: %s</p>' % (e(local.strftime("%d %b %Y, %H:%M %Z")), e(when(beat)))
        return text + self._live_card(config) + self._standings_card(config)

    def _standings_card(self, config):
        """League tables (feed asset ``standings``): kill switch, optional API-Sports source, budgets and last pass."""
        from . import standings
        on = standings.enabled(config)
        usage = self.store.usage()
        last = (self.store.recent_jobs(1, provider="standings") or [{}])[0]
        form = ('<label><input type="checkbox" name="enabled" value="on" %s> Publish league tables</label>'
                '<label><input type="checkbox" name="api_sports" value="on" %s> Also use API-Sports for tables '
                'football-data.org lacks (needs the API-Sports key; at most %d calls a day)</label>'
                '<button type="submit">Save</button>' % ("checked" if on else "",
                                                          "checked" if config.get("standings_api_sports") else "",
                                                          standings.AS_DAILY_BUDGET))
        return ('<section class="card" style="margin-top:16px"><h3>League tables</h3><p>Once a day (first refresh of the '
                'London day) SportsLiveInfo reads each supported league table from football-data.org (needs its key and '
                'the source enabled): at most %d calls a day, always leaving %d of its daily calls for fixtures. Tables '
                'are published as small <code>standings</code> assets with the football-data.org attribution; switching '
                'this off removes them from the next feed.</p><p class="%s">%s</p>'
                '<p class="sub">Last pass: %s · %s · Calls today (UTC): football-data.org %d/%d, API-Sports %d/%d</p>%s'
                '</section>') % (
            standings.FD_DAILY_BUDGET, standings.FD_RESERVE, "ok" if on else "warn", "On." if on else "Switched off.",
            e(when(last.get("time"))), e(last.get("details") or "not run yet"),
            usage.get("standings:football_data", 0), standings.FD_DAILY_BUDGET,
            usage.get("standings:api_sports", 0), standings.AS_DAILY_BUDGET, self._form("standings", form))

    def _live_card(self, config):
        """The live-status lane: switch, whether it can run, and its last pass (Scheduler page and Diagnostics)."""
        from .engine import (LIVE_BACKOFF_INTERVAL, LIVE_DAILY_BUDGET, LIVE_EVENING_END, LIVE_EVENING_SHARE,
                             LIVE_EVENING_START, LIVE_PRODUCTS, SETTLE_DAILY_BUDGET, Engine, live_daily_budget)
        on = bool(config.get("live_status", True))
        if not on:
            state = "Switched off."
        elif Engine.live_lane_enabled(config):
            state = "On."
        else:
            state = "On, but idle: it needs a saved API-Sports key and an enabled API-Sports football or games product."
        last = self.store._get("live_lane") or {}
        usage = self.store.usage()
        counters = {row["product"]: row for row in health.live_counters(self.store, datetime.now(timezone.utc))}

        def budget(name):
            return live_daily_budget(providers.SPORTS[name][3])

        def counts(name):
            row = counters.get(name)
            text = "%s %d/%d" % (name, usage.get("live:" + name, 0), budget(name))
            if row:
                text += " (core %d, extra %d in play, last call %s%s%s)" % (
                    row["core"], row["extra"], when(row["last_call"]) if row["last_call"] else "none today",
                    ", slowed to every %d min" % (LIVE_BACKOFF_INTERVAL.total_seconds() // 60) if row["backoff"] else "",
                    ", BUDGET USED UP until 00:00 UTC" if row["exhausted"] else "")
            return text
        calls = "; ".join(counts(name) for name in LIVE_PRODUCTS
                          if config["sports"].get(name)) or "no API-Sports product enabled"
        settle_last = self.store._get("settle_lane") or {}
        settle = ", ".join("%s %d/%d" % (name, usage.get("settle:" + name, 0), SETTLE_DAILY_BUDGET)
                           for name in LIVE_PRODUCTS if config["sports"].get(name)) or "none"
        form = ('<label><input type="checkbox" name="enabled" value="on" %s> Check live statuses during matches</label>'
                '<button type="submit">Save</button>' % ("checked" if on else ""))
        return ('<section class="card" style="margin-top:16px"><h3>Live status lane</h3><p>While a collected core-tier '
                'event is between its start and expected end, SportsLiveInfo reads the API-Sports live board at most every '
                '15 minutes (football <code>fixtures?live=all</code>, other products <code>games?live=all</code>); '
                'extra-tier events never trigger a read but are updated when a read happens. At most %d calls a day per '
                'product, counted in the product\'s own daily quota and always leaving calls for the scheduled refreshes; '
                '%d%% of the budget is held back for %02d:00-%02d:00 UTC, and when less than a quarter is left the lane '
                'polls every 30 minutes, only while a core event is live. Only status changes are published, as the small <code>live</code> '
                'asset (when automatic publishing is on). Scores are kept and published only for sources you approve on '
                'the Publishing page (Score approvals, off by default); with none approved no score is read, stored or '
                'published. A changed score also republishes the live asset, so approved live scores can add up to '
                'one commit per 15 minute pass during play.</p><p class="%s">%s</p>'
                '<p class="sub">Last pass: %s · %s · Live calls today (UTC): %s</p>'
                '<p class="sub">Settle pass (final results after the end, hourly, at most %d calls a day per product): '
                '%s · %s · Settle calls today (UTC): %s</p>%s</section>') % (
            LIVE_DAILY_BUDGET, round(LIVE_EVENING_SHARE * 100), LIVE_EVENING_START, LIVE_EVENING_END,
            "ok" if on else "warn", e(state), e(when(last.get("last_run"))),
            e(last.get("summary") or "not run yet"), e(calls), SETTLE_DAILY_BUDGET,
            e(when(settle_last.get("last_run"))), e(settle_last.get("summary") or "not run yet"), e(settle),
            self._form("live_status", form))

    def _test_result(self, target):
        result = self.store._get("connection_test:" + target)
        if not result:
            return ""
        label = {"running": "Running", "succeeded": "Passed", "failed": "Failed"}.get(result.get("state"), "")
        return '<p class="help"><strong>Last test: %s</strong> %s — %s</p>' % (
            e(label), e(when(result.get("at"))), e(result.get("message", "")))

    def publishing(self, config):
        github = config["github"]
        owner, repository, branch = github.get("owner") or "", github.get("repository") or "", github.get("branch") or ""
        state = self.store._get("feed_state") or {}
        preview = self.store._get("feed_preview") or {}
        approvals = list(config.get("publication_approvals", []))
        form = ('<label for="gh-owner">GitHub owner</label><input id="gh-owner" name="owner" type="text" value="%s" required>'
                '<label for="gh-repo">Separate public feed repository name</label><input id="gh-repo" name="repository" type="text" value="%s" placeholder="LiveSports-EPG" required>'
                '<label for="gh-branch">Branch</label><input id="gh-branch" name="branch" type="text" value="%s" required>'
                '<label for="gh-token">Fine-grained GitHub publishing token</label><input id="gh-token" name="token" type="password" autocomplete="new-password" placeholder="%s">'
                '<label><input type="checkbox" name="remove" value="on"> Remove saved token</label>') % (
            e(owner), e(repository), e(branch), "Saved — enter replacement only" if github.get("token") else "Token (only rights-cleared feed repository)")
        form += '<label><input type="checkbox" name="enabled" value="on" %s> Enable publishing</label>' % ("checked" if github.get("enabled") else "")
        form += '<label><input type="checkbox" name="auto_publish" value="on" %s> Publish automatically after every scheduled refresh</label><button type="submit">Save GitHub settings</button>' % ("checked" if github.get("auto_publish") else "")
        destination = "%s/%s" % (owner, repository) if owner and repository else "not set"
        published = ("Last published revision <code>%s</code> %s." % (e(state["last_revision"]), e(when(state.get("published_at"))))
                     if state.get("last_revision") else "No feed has been published from this installation yet.")
        body = '<h2>Outbound GitHub distribution</h2><p>Only SportsLiveInfo on Home Assistant will write to GitHub. B1G TVs remain read-only; no incoming connections to Home Assistant are needed.</p>'
        if owner and repository:
            body += '<p>Public data repository: <a href="https://github.com/%s/%s" rel="noopener noreferrer" target="_blank">%s</a> (branch <code>%s</code>). This is the JSON output destination, not the Home Assistant App installation repository. %s</p>' % (
                e(urllib.parse.quote(owner)), e(urllib.parse.quote(repository)), e(destination), e(branch), published)
        else:
            body += '<p>No public data repository is configured yet. %s</p>' % published
        body += '<div class="alert error">Public publishing requires documented permission to redistribute every selected source. No programme guide source has been cleared for public export; EPG copying is disabled. No sporting source has been approved by default.</div>'
        body += (
            '<section class="card" style="margin-top:16px"><h2>Set up your GitHub publishing token</h2>'
            '<p>You only need one fine-grained personal access token on this Home Assistant installation. '
            'Do not put it in GitHub files or on any of the B1G televisions.</p>'
            '<ol>'
            '<li>Open <a href="https://github.com/settings/personal-access-tokens/new" '
            'target="_blank" rel="noopener noreferrer">GitHub: Generate a fine-grained token</a> '
            '(sign in to your <strong>jimmyfazz</strong> account).</li>'
            '<li>Give it a descriptive name such as <strong>SportsLiveInfo Publisher</strong>. '
            'Set an expiry (for example 90 days); make a note to renew it before it expires.</li>'
            '<li>Choose <strong>Resource owner: jimmyfazz</strong>. Under Repository access choose '
            '<strong>Only select repositories</strong> and select <strong>LiveSports-EPG</strong> only. '
            'Do not choose All repositories or the SportsLiveInfo app source repository.</li>'
            '<li>Under Repository permissions, set <strong>Contents: Read and write</strong>. '
            'Leave other permissions at their defaults, then click <strong>Generate token</strong>.</li>'
            '<li>Copy the token from GitHub into the masked field below. '
            'Keep owner <strong>jimmyfazz</strong>, repository <strong>LiveSports-EPG</strong> '
            'and branch <strong>main</strong>. Click <strong>Save GitHub settings</strong>.</li>'
            '<li>Click <strong>Test saved GitHub connection</strong>. This checks authentication, '
            'public repository access, branch existence and write access. It creates no commit '
            'and no file, and never publishes anything.</li>'
            '<li>Keep <strong>Enable publishing</strong> and <strong>Publish automatically</strong> '
            'unticked until programme/event redistribution permissions have been reviewed. '
            'Later, preview the feed before enabling publishing. '
            'Only authorised source-derived data may be published.</li>'
            '</ol>'
            '<p class="help">If the token expires or is revoked, create a replacement token in GitHub '
            'and paste it here; Save changes only the provided token. The existing one is not shown '
            'after saving. Any Home Assistant backup containing tokens is sensitive.</p></section>'
        )
        body += '<section class="card" style="margin-top:16px">' + self._form("github", form) + '<div class="divider"></div><p class="help">Saved token: %s.</p>' % ("yes" if github.get("token") else "no") + '</section>'
        body += '<section class="card" style="margin-top:16px"><h3>Connection check (no upload)</h3><p>Save the token and destination first. Testing confirms the token can write, but never enables publication, commits or changes any file.</p>' + self._form("test_github", '<button class="secondary" type="submit">Test saved GitHub connection</button>') + self._test_result("public") + '</section>'
        private = config.get("private_feed") or {}
        private_state = self.store._get("private_feed_state") or {}
        private_form = ('<label for="pf-owner">GitHub owner</label><input id="pf-owner" name="owner" type="text" value="%s">'
                        '<label for="pf-repo">Private repository name</label><input id="pf-repo" name="repository" type="text" value="%s" placeholder="LiveSports-EPG-private">'
                        '<label for="pf-branch">Branch</label><input id="pf-branch" name="branch" type="text" value="%s">'
                        '<label><input type="checkbox" name="enabled" value="on" %s> Enable private feed</label>'
                        '<button type="submit">Save private feed settings</button>') % (
            e(private.get("owner") or owner), e(private.get("repository") or ""), e(private.get("branch") or "main"),
            "checked" if private.get("enabled") else "")
        private_published = ("Last private revision <code>%s</code> %s." % (e(private_state["last_revision"]), e(when(private_state.get("published_at"))))
                             if private_state.get("last_revision") else "No private feed has been published yet.")
        body += ('<section class="card" style="margin-top:16px"><h2>Private feed for your own TVs</h2>'
                 '<p>A personal-use copy for your B1G televisions: every collected event (no publication approval needed) '
                 'and live sport listed in your TV guides, with channel names and times. It is published to a '
                 '<strong>private</strong> repository after each publication and never to the public feed.</p>'
                 '<ol><li>On GitHub create a new <strong>private</strong> repository, for example <strong>LiveSports-EPG-private</strong>, '
                 'with a README so the branch exists.</li>'
                 '<li>Edit the publishing token above: add that repository with <strong>Contents: Read and write</strong>.</li>'
                 '<li>Enter it here, tick Enable and save, then run the private connection test.</li>'
                 '<li>For the TVs, create a separate fine-grained token with <strong>Contents: Read-only</strong> on the private repository only. '
                 'Never put the publishing token on a TV.</li></ol>'
                 + self._form("private_feed", private_form)
                 + '<p class="help">%s The private repository must stay private: the connection test and publisher refuse a public one, '
                   'and it must differ from the public feed repository.</p>' % private_published
                 + self._form("test_private_github", '<button class="secondary" type="submit">Test private feed connection</button>')
                 + self._test_result("private") + '</section>')
        # Rights register: the only place event publication can be authorised.
        rights = '<p>Tick only sources whose terms you have reviewed and that permit public redistribution of fixture facts (teams, times, competition). A fused event is published only when <em>every</em> contributing source is approved. EPG programme text is never published.</p><div class="grid">'
        for name, (label, _, _, _) in providers.SPORTS.items():
            note = providers.SOURCE_NOTES.get(providers.SPORT_FAMILY[name], "")
            rights += '<label class="card" style="margin:0"><input type="checkbox" name="approve" value="%s" %s> <strong>%s</strong><br><small>%s</small></label>' % (
                e(name), "checked" if name in approvals else "", e(label), e(note))
        rights += '</div><label><input type="checkbox" name="attest" value="on"> I have reviewed the redistribution terms of every source ticked above.</label><button type="submit">Save publication approvals</button>'
        log = self.store._get("approval_log") or []
        last = ("Last changed %s." % e(when(log[-1]["at"]))) if log else "Never changed."
        body += '<section class="card" style="margin-top:16px"><h2>Publication rights register</h2><p class="sub">Approved now: %s. %s</p>%s</section>' % (
            e(", ".join(approvals) or "none"), last, self._form("approvals", rights))
        score_approved = list(config.get("score_approvals", []))
        scores = ('<p>Scores (feed sli/1.7) are a separate right from fixture facts. A fresh install starts with API-Sports and '
                  'football-data.org ticked (owner statement 20 Nov 2026, see the rights record); this is not a licence check. '
                  'Tick a source only after reading its terms for publishing scores. Eligible: API-Sports products '
                  '(live and final scores for football, rugby, basketball, ice hockey, American football, baseball, '
                  'handball, volleyball and AFL) and football-data.org (final scores only). TheSportsDB, Jolpica and OpenF1 '
                  'are never eligible; tennis, cricket, golf, motorsport, boxing and MMA never carry scores. A score is '
                  'published only for an event that is also approved above. Untick everything to switch scores off.</p><div class="grid">')
        for name in providers.SCORE_ELIGIBLE:
            scores += ('<label class="card" style="margin:0"><input type="checkbox" name="approve_score" value="%s" %s> '
                       '<strong>%s</strong><br><small>%s</small></label>') % (
                e(name), "checked" if name in score_approved else "", e(providers.SPORTS[name][0]),
                "final scores only" if providers.SCORE_ELIGIBLE[name] == "final" else "live and final scores")
        scores += ('</div><label><input type="checkbox" name="attest_scores" value="on"> I have read the terms of every '
                   'source ticked above and they allow publishing scores.</label><button type="submit">Save score approvals</button>')
        body += '<section class="card" style="margin-top:16px"><h2>Score approvals</h2><p class="sub">Approved now: %s.</p>%s</section>' % (
            e(", ".join(score_approved) or "none (no score is published)"), self._form("score_approvals", scores))
        snapshot = self.store.snapshot("sports")
        body += self._crest_card(config, approvals,
                                 feed.crest_preview(((snapshot or {}).get("data") or {}).get("events")),
                                 len(((snapshot or {}).get("data") or {}).get("events") or []))
        body += self._link_policy_card(config)
        blockers = []
        if not config.get("setup_complete"):
            blockers.append("first-run setup is not finished (Sources page)")
        if not github.get("enabled"):
            blockers.append("publishing is not enabled")
        if not github.get("token"):
            blockers.append("no token is saved")
        if not approvals:
            blockers.append("no source is approved in the rights register")
        if not self.store.snapshot("sports"):
            blockers.append("no sports snapshot has been collected")
        body += '<section class="card" style="margin-top:16px"><h2>B1G feed (format sli/1)</h2><p>One atomic GitHub commit per revision: taxonomy, channel registry, guide catalogue, eight daily event files, today grouping and source health, all referenced by <code>v1/manifest.json</code>. Assets are content-addressed, so TVs download only what changed. EPG programme text and unverified channel candidates are never included.</p>'
        body += '<p class="sub">Last preview: %s · Last published: %s</p>' % (
            e("%s (%s assets, %s bytes, %s events)" % (preview["revision"], preview["assets"], preview["bytes"], preview["coverage"]["events"])) if preview else "none",
            e("%s %s" % (state["last_revision"], when(state.get("published_at")))) if state.get("last_revision") else "never")
        for note in preview.get("notices", []):
            body += '<p class="warn help">%s</p>' % e(note)
        body += self._form("preview_feed", '<button class="secondary" type="submit">Build feed preview (no upload)</button>')
        running = self._publishing_active()
        status = self.store._get("publish_status") or {}
        if running:
            body += '<p class="help"><strong>Publishing now…</strong> This page refreshes automatically until GitHub confirms the commit.</p>'
        elif status.get("state") in ("succeeded", "failed"):
            body += '<div class="alert%s"><strong>Last publication attempt %s (%s, %s):</strong> %s</div>' % (
                " error" if status["state"] == "failed" else "", e(status["state"]), e(status.get("trigger", "")),
                e(when(status.get("at"))), e(status.get("message", "")))
        if blockers:
            body += '<p class="warn help">Publishing is unavailable because %s.</p>' % e("; ".join(blockers))
        body += self._form("publish", '<button type="submit"%s>%s</button>' % (
            " disabled" if blockers or running else "", "Publishing…" if running else "Publish feed now")) + '</section>'
        return body

    def _crest_card(self, config, approvals, would_carry=0, collected=0):
        """Crest toggles: same config-save path and attestation pattern as score approvals."""
        refs = config.get("publish_crest_refs") is True
        device = config.get("crest_device_lookup_thesportsdb") is True
        has_source = any(src in approvals for src in providers.API_SPORTS_CREST_PRODUCT)
        effective = ("published for events from an approved API-Sports source" if refs and has_source else
                     "switched on but nothing is published until an API-Sports source is approved in the rights register"
                     if refs else "off: the feed carries no crest references")
        published = refs and has_source
        preview = ("Crest references: %s \u2014 %d of %d collected events %s crests." % (
            "ON" if published else "OFF", would_carry, collected,
            "carry" if published else "would carry")
                   + ("" if published else " Switch on and approve an API-Sports source to publish them."
                      if refs else " Tick the box below, attest, and approve an API-Sports source above to publish them."))
        form = ('<p class="%s help"><strong>%s</strong></p>' % ("" if published else "warn", e(preview))
                + '<label><input type="checkbox" name="publish_crest_refs" value="on" %s> Publish team crest references '
                '(API-Sports)</label><p class="help">Effect: events carry the provider\'s media address (media.api-sports.io) '
                'for each team crest so TVs can fetch and cache it; the image itself is never copied into the feed. '
                'Needs an API-Sports source in the rights register above. Kill switch: untick and save; the next feed '
                'drops every crest reference and says <code>monogram_only</code>.</p>'
                '<label><input type="checkbox" name="crest_device_lookup_thesportsdb" value="on" %s> Allow TVs to look up '
                'badges on TheSportsDB</label><p class="help">Effect: only sets the manifest flag '
                '<code>rights.crests.device_lookup.thesportsdb.enabled</code>; the App itself fetches nothing and TheSportsDB '
                'artwork is not redistributed. Kill switch: untick and save.</p>'
                '<label><input type="checkbox" name="attest_crests" value="on"> I have read the crest and badge terms of '
                'every source ticked above and they allow this use. (Required to switch anything on; untick both and save to '
                'switch both off.)</label><button type="submit">Save crest settings</button>') % (
            "checked" if refs else "", "checked" if device else "")
        return ('<section class="card" style="margin-top:16px"><h2>Team crests</h2><p class="sub">Crest references: %s. '
                'TheSportsDB device lookup: %s.</p>%s</section>' % (e(effective), "on" if device else "off",
                                                                     self._form("crest_settings", form)))

    def _link_policy_card(self, config):
        """Read-only state of the link policy and rights-holder prior (changed in the stored config, not here)."""
        from . import hints
        policy = feed.link_policy(config)
        overrides = hints.override_status(config)
        return ('<section class="card" style="margin-top:16px"><h2>Channel link policy</h2>'
                '<p>Binding rule: <strong>%s</strong> (<code>binds_rule</code>; <code>legacy</code> is the kill switch). '
                'Rights-holder prior links: <strong>%s</strong> (<code>rights_holder_prior</code>; they never bind). '
                'Broadcaster ranking table: %s. Rights-holder prior table: %s.</p></section>' % (
                    e(policy.binds_rule), "published" if policy.rights_prior else "off", e(overrides["broadcaster_rank"]),
                    e(overrides["rights_holder_prior"]))
                + self._form("hint_overrides",
                             '<h3>Correct the seeded tables (optional)</h3><p class="help">JSON, validated before saving; empty means the '
                             'built-in table. Formats and the current tables are in docs/SEEDED_TABLES_REVIEW.md. Rank: '
                             '<code>{"football": ["sky_sports", "tnt_sports"]}</code> (replaces that sport\'s order). Prior: '
                             '<code>{"football.premier_league": {"channels": ["gb.sky.sports.premier_league"], "blackout": true}}</code> '
                             '(an empty channel list removes the prior).</p>'
                             '<label for="ho-rank">broadcaster_rank_override</label><textarea id="ho-rank" name="rank_override" rows="4" '
                             'style="width:100%%">%s</textarea>'
                             '<label for="ho-prior">rights_holder_prior_override</label><textarea id="ho-prior" name="prior_override" rows="4" '
                             'style="width:100%%">%s</textarea><button type="submit">Save table overrides</button>' % (
                                 e(config.get(hints.RANK_KEY) or ""), e(config.get(hints.PRIOR_KEY) or ""))))

    def _health_card(self):
        """Service health: the same data /healthz and the Home Assistant notifications use."""
        try:
            report = health.evaluate(self.store)
        except Exception:
            return '<section class="card" style="margin-top:16px"><h3>Service health</h3><p class="warn">Health could not be computed.</p></section>'
        snap, now = report["snapshot"], datetime.now(timezone.utc)
        alerts = self.store._get("health_alerts") or {}
        notify = "Home Assistant notifications: " + ("on" if os.environ.get("SUPERVISOR_TOKEN") else "off (no Supervisor token; development run)")
        verdict = ('<p class="critical">Stalled: %s</p>' % e("; ".join(r["message"] for r in report["reasons"]))
                   if report["reasons"] else '<p class="ok">Healthy (/healthz answers 200).</p>')
        expiry = ("not reported by GitHub" if snap["token_expires_at"] is None else
                  "%s (%s day(s) left)" % (snap["token_expires_at"], snap["token_days_left"]))
        rows = [
            ("Scheduler heartbeat", when(snap["scheduler_heartbeat"], now)),
            ("Last successful collection", "%s (%s)" % (when(snap["last_collect_ok"], now), snap["last_collect_state"] or "none yet")),
            ("Last publication (manifest)", when(snap["last_publish"], now)),
            ("Last publication activity", when(snap["last_publish_activity"], now)),
            ("Publishing expected automatically", "yes" if snap["publish_expected"] else "no"),
            ("Publish status", "%s %s" % (snap["publish_status"]["state"] or "none", when(snap["publish_status"]["at"], now) if snap["publish_status"]["at"] else "")),
            ("GitHub token expiry", expiry),
            ("Failing sources", ", ".join("%s (%d)" % (s["name"], s["consecutive_failures"]) for s in snap["failing_sources"]) or "none"),
            ("Live-lane calls today (UTC)", "; ".join(
                "%s %d/%d, core %d / extra %d in play, last call %s%s%s" % (
                    r["product"], r["used"], r["limit"], r["core"], r["extra"],
                    when(r["last_call"], now) if r["last_call"] else "none", ", slowed (30 min)" if r["backoff"] else "",
                    ", BUDGET USED UP (resets %s UTC)" % r["resets_at"][:16].replace("T", " ") if r["exhausted"] else "")
                for r in snap.get("live_budget") or []) or ", ".join(
                "%s %d/%d" % (k, v, snap["budgets"].get("live_daily_budget", 0))
                for k, v in sorted((snap["budgets"].get("live_calls_today") or {}).items())) or "none"),
            ("Stall threshold", "%g h after a scheduled refresh slot" % report["settings"]["stall_hours"]),
            ("Open notifications", ", ".join(sorted(alerts)) or "none"),
        ]
        table = "".join("<tr><th>%s</th><td>%s</td></tr>" % (e(k), e(v)) for k, v in rows)
        incidents = "".join("<li>%s</li>" % e("%s: %s" % (i["code"], i["message"])) for i in report["incidents"])
        return ('<section class="card" style="margin-top:16px"><h3>Service health</h3>%s<table>%s</table>%s<p class="help">%s</p></section>'
                % (verdict, table, "<ul>%s</ul>" % incidents if incidents else "", e(notify)))

    def health(self, config=None):
        config = config or self.store.config()
        rows = self.store.recent_jobs(300)
        usage = self.store.usage()
        now = datetime.now(timezone.utc)
        body = '<h2>Provider health &amp; diagnostics</h2><p>Errors are recorded locally without API keys, programme titles or private account URLs. Stalls, blocked publishing, an expiring GitHub token and repeatedly failing sources raise one Home Assistant notification per incident (dismissed on recovery).</p>'
        beat = self.store._get("scheduler_heartbeat")
        stale = True
        try:
            stale = (now - datetime.fromisoformat(beat)).total_seconds() > 120
        except (TypeError, ValueError):
            pass
        body += '<section class="card"><h3>Scheduler</h3><p class="%s">Last heartbeat: %s%s</p></section>' % (
            "warn" if stale else "ok", e(when(beat, now)), " — not running or stalled" if stale else "")
        body += self._health_card()
        by_source = OrderedDict()
        for row in rows:
            by_source.setdefault(row["provider"], []).append(row)
        body += '<section class="card" style="margin-top:16px"><h3>Enabled sources</h3>'
        enabled = [(n, providers.SPORTS[n][0], providers.SPORTS[n][3], n) for n in providers.SPORTS if config["sports"].get(n)]
        enabled += [(n, providers.EPG[n][0], providers.EPG_DAILY_REQUEST_LIMIT, "epg:" + n) for n in providers.EPG if config["epg"].get(n)]
        if enabled:
            body += '<table><tr><th>Source</th><th>Last result</th><th>Last success</th><th>Consecutive failures</th><th>Calls today</th><th>Retry after</th></tr>'
            for name, label, limit, ledger in enabled:
                history = [row for row in by_source.get(name, []) if not row["state"].startswith("test_")]
                last = history[0] if history else {}
                fails = 0
                for row in history:
                    if row["state"] in ("failed", "test_failed"):
                        fails += 1
                    elif row["state"] != "deferred":
                        break
                product = ("sports:" if name in providers.SPORTS else "epg:") + name
                snap = self.store.read_snapshots(timestamps_only=(product,)).get(product)
                calls = usage.get(ledger, 0)
                retry_at = self.store._get("sports_backoff:" + name) if name in providers.SPORTS else None
                if calls >= limit:
                    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                    retry_at = max(retry_at or "", midnight.isoformat())
                retry = self._uk_timestamp(retry_at) if retry_at and retry_at > now.isoformat() else "—"
                body += '<tr><td>%s</td><td class="%s">%s</td><td>%s</td><td class="%s">%d</td><td>%d / %d</td><td>%s</td></tr>' % (
                    e(label), STATE_CLASS.get(last.get("state"), ""), e(last.get("state", "not run yet")),
                    e(when(snap["updated_at"], now)) if snap else "never", "critical" if fails >= 3 else "", fails,
                    calls, limit, e(retry))
            body += '</table>'
        else:
            body += '<p>No source is enabled.</p>'
        body += '</section>' + self._live_card(config) + '<section class="card" style="margin-top:16px"><h3>Requests reserved today (UTC)</h3>'
        if usage:
            body += '<table><tr><th>Provider</th><th>Count</th></tr>' + ''.join('<tr><td>%s</td><td>%d</td></tr>' % (e(k), v) for k, v in sorted(usage.items())) + '</table>'
        else:
            body += '<p>No provider requests have been made today.</p>'
        body += '</section><section class="card" style="margin-top:16px"><h3>Last 35 operations</h3><table><tr><th>When</th><th>Source</th><th>Status</th><th>Details</th></tr>'
        for row in rows[:35]:
            body += '<tr><td>%s</td><td>%s</td><td class="%s">%s</td><td>%s</td></tr>' % (
                e(when(row["time"], now)), e(row["provider"]), STATE_CLASS.get(row["state"], ""), e(row["state"]), e(row["details"]))
        body += '</table></section>'
        return body


def serve(store, engine):
    bind = os.environ.get("SLI_BIND", "0.0.0.0")
    port = int(os.environ.get("SLI_PORT", "8099"))
    instance = ThreadingHTTPServer((bind, port), UI)
    instance.store, instance.engine, instance.flash = store, engine, _Flash()
    csrf = store._get("csrf")
    if not csrf:
        csrf = secrets.token_urlsafe(32)
        store._put("csrf", csrf)
    instance.csrf = csrf
    LOGGER.info("SportsLiveInfo Ingress HTTP ready on internal port %d", port)
    instance.serve_forever(poll_interval=0.5)
