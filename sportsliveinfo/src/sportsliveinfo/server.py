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

from . import __version__, adult_guide, coverage, dictionary, feed, guide_supplement, health, linking, metadata, missing_grounds, picture_list, providers, rounds, standings, taxonomy, us_stations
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
a.button{display:inline-block;background:linear-gradient(110deg,#05c6cc,#a2ef59);color:#071524;border-radius:9px;padding:10px 16px;font-weight:700;text-decoration:none}form{margin:0 0 15px}.help{font-size:12px;color:#94adbf}.formrow{display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap}.formrow>*{flex:1 1 180px}.formrow button{flex:0 0 auto}.formrow label.inline{flex:0 0 auto}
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

    def _headers(self, code=200, content_type="text/html; charset=utf-8", disposition=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        if disposition:
            self.send_header("Content-Disposition", disposition)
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
        if route.path == "/missing-grounds.txt":
            name, text = self._missing_grounds()
            self._headers(200, "text/plain; charset=utf-8", 'attachment; filename="%s"' % name)
            self.wfile.write(text.encode("utf-8"))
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
                "private_feed": "publishing", "test_private_github": "publishing", "test_pictures": "publishing", "pictures": "publishing",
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
            full_rounds = [c for c in form.get("tsdbr", []) if c in rounds.COMPETITIONS]
            leagues = [l for l in form.get("old", []) if l in providers.OPENLIGADB_LEAGUES]
            highlightly_sports = [s for s in form.get("highlightly_sports", [])
                                  if s in providers.HIGHLIGHTLY_IMPLEMENTED_SPORTS]
            highlightly_leagues = [s.strip()[:120] for s in form.get("highlightly_leagues", [])
                                   if isinstance(s, str) and s.strip()][:4]
            if not sports or not leagues:
                raise ValueError("Choose at least one TheSportsDB sport and one OpenLigaDB league")
            if not highlightly_sports or len(highlightly_sports) > 4:
                raise ValueError("Choose one to four mapped Highlightly sports")
            if "football" in highlightly_sports and not highlightly_leagues:
                raise ValueError("Choose at least one Highlightly football competition")
            self.store.configure({"options": {"thesportsdb_sports": sports, "thesportsdb_leagues": competitions,
                                              "thesportsdb_rounds": full_rounds,
                                              "openligadb_leagues": leagues,
                                              "highlightly_sports": highlightly_sports,
                                              "highlightly_leagues": highlightly_leagues}})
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
        if action == "pictures":
            from .engine import parse_github_repository, validate_github_target
            typed, token = value("repository").strip(), value("token").strip()
            if token and value("remove") == "on":
                raise ValueError("Enter a new token or tick Remove saved token, not both")
            if len(token) > 400 or any(not 32 < ord(ch) < 127 for ch in token):
                raise ValueError("That does not look like a GitHub token")
            owner, repository = parse_github_repository("", typed) if typed else ("", "")
            if typed:
                try:
                    validate_github_target(owner, repository, "main")
                except ValueError:
                    raise ValueError("Enter the picture repository as owner/name") from None
            updates = {"owner": owner, "repository": repository}
            if token or value("remove") == "on":
                updates["token"] = token
            config = self.store.configure({"pictures": updates})
            if not typed:
                return "publishing", "Picture repository removed: the built-in ground pictures list is used"
            if not (config.get("private_feed") or {}).get("enabled"):
                return "publishing", "Picture repository saved. It is only read while the private feed is enabled"
            self.engine.start_picture_list()
            return "publishing", "Picture repository saved. Reading its list now: refresh this page in a few seconds"
        if action == "test_pictures":
            started = self.engine.start_connection_test(pictures=True)
            return "publishing", ("Picture repository test started: refresh this page in a few seconds for the result" if started
                                  else "A picture repository test is already running")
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
            self.store.configure({"publish_standings": enabled, "standings_api_sports": value("api_sports") == "on",
                                  "publish_fixtures": value("fixtures") == "on",
                                  "publish_match_details": value("match_details") == "on",
                                  "publish_highlights": value("highlights") == "on",
                                  "publish_guide_supplement": value("guide_supplement") == "on",
                                  "publish_adult_guide": value("adult_guide") == "on",
                                  "publish_us_stations": value("us_stations") == "on",
                                  "trim_private_history": value("trim_private_history") == "on",
                                  "self_repair": value("self_repair") == "on"})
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

    def _missing_grounds(self):
        """(file name, text) of the grounds that still need a picture, with the instruction for making them."""
        return missing_grounds.text(self.store._get(picture_list.GAPS_KEY) or {},
                                    picture_list.current(self.store, self.store.config()), datetime.now(timezone.utc))

    def _pictures_card(self, config):
        """Settings and state of the owner's own ground pictures and track plans (picture_list.py)."""
        chosen = config.get("pictures") or {}
        name = "%s/%s" % (chosen["owner"], chosen["repository"]) if chosen.get("repository") else ""
        form = ('<label for="pic-repo">Picture repository (owner/name)</label><input id="pic-repo" name="repository" type="text" value="%s" placeholder="owner/name">'
                '<label for="pic-token">Read-only token (only if needed)</label><input id="pic-token" name="token" type="password" autocomplete="new-password" placeholder="%s">'
                '<label><input type="checkbox" name="remove" value="on"> Remove saved token</label>'
                '<button type="submit">Save and read the list</button>') % (
            e(name), "Saved — enter replacement only" if chosen.get("token") else "Leave empty to use the GitHub token above")
        catalog = picture_list.current(self.store, config)
        kept, status = picture_list.kept(self.store, config), self.store._get(picture_list.STATUS_KEY) or {}
        rows = catalog.document["venues"]
        plans = len(kept["list"]["maps"]) if kept else 0
        using = ("list version %d, last read %s" % (kept["list"]["version"], when(kept.get("read_at"))) if kept
                 else "the list built into this app")
        lines = "<p><strong>In use:</strong> %s. %d grounds, %d pictures, %d track plans.</p>" % (
            e(using), len(rows), sum(len(row["images"]) for row in rows), plans)
        if name and status.get("target") == picture_list.target_id(config):
            lines += "<p>Last attempt %s: %s</p>" % (e(when(status.get("at"))), (
                "read with %s." % ("its own token" if status.get("own_token") else "the GitHub token above")) if status.get("ok")
                else "<strong>not used</strong>, because %s." % e(status.get("reason") or "it could not be read"))
        gaps = self.store._get(picture_list.GAPS_KEY) or {}
        if gaps.get("grounds"):
            lines += ('<details><summary>%d grounds in upcoming events have no picture</summary><table><tr><th>Ground</th><th>Sport</th>'
                      '<th>Events</th><th>Next</th></tr>%s</table>%s</details>') % (gaps["total"], "".join(
                          "<tr><td>%s</td><td>%s</td><td>%d</td><td>%s %s</td></tr>" % (
                              e(row["ground"]), e(str(row["sport"] or "").replace("_", " ")), row["events"], e(when(row["next"])), e(row["event"]))
                          for row in gaps["grounds"][:60]),
                          "<p>The first 60 are shown. The file below has them all.</p>" if len(gaps["grounds"]) > 60 else "")
            lines += ('<p><a class="button" href="missing-grounds.txt" download>Save the list for ChatGPT (.txt)</a></p>'
                      '<p class="help">The file has the instructions for accurate pictures, every missing ground in order of '
                      'importance, and the exact names that SportsLiveInfo and B1G Player need. Give it to ChatGPT as it is.</p>'
                      '<details><summary>Cannot save it on this device? Copy the text instead</summary>'
                      '<textarea readonly rows="12" style="width:100%%" aria-label="Missing grounds">%s</textarea></details>'
                      ) % e(self._missing_grounds()[1])
        elif gaps.get("at"):
            lines += "<p>Every named ground in the last private feed has a picture.</p>"
        return ('<section class="card" style="margin-top:16px"><h2>Your ground pictures</h2>'
                '<p>Optional. The private repository where you keep ground pictures and track plans. Its list is read at every '
                'collection, so a new picture reaches your own TVs without an app update. Pictures are never downloaded here, '
                'and nothing about them goes into the public feed.</p>' + lines + self._form("pictures", form)
                + (self._test_result("pictures") + self._form(
                    "test_pictures", '<button class="secondary" type="submit">Test picture repository</button>') if name else "")
                + '<p class="help">If the GitHub token above cannot read that repository, create a fine-grained token with '
                  '<strong>Contents: Read-only</strong> on it alone and save it here.</p></section>')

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
            e(self._uk_timestamp(epg["updated_at"] if epg else None)))
        jobs = self.store.recent_jobs(1, provider="collector")
        if jobs:
            job = jobs[0]
            state = {"started": "Refreshing…", "degraded": "Partial refresh", "deferred": "Refresh deferred", "finished": "Refresh complete"}.get(
                job["state"], job["state"].replace("_", " ").capitalize())
            tone = {"degraded": "warn", "deferred": "warn", "failed": "critical", "finished": "ok"}.get(job["state"], "")
            result += '<p><strong class="%s">%s</strong> · %s · <a href="?page=health">Details</a></p>' % (
                tone, e(state), e(self._uk_timestamp(job["time"])))
            if job["details"]:
                result += '<p class="sub">%s</p>' % e(job["details"])
        result += self._form("collect", '<div class="refresh-actions">'
                             '<button type="submit" name="scope" value="both">Refresh all</button>'
                             '<button type="submit" class="secondary" name="scope" value="sports">Refresh sports</button>'
                             '<button type="submit" class="secondary" name="scope" value="epg">Refresh EPG</button>'
                             '</div>')
        result += '</section><div class="dashboard-metrics">'
        current_day = day.get("date") == datetime.now(ZoneInfo("Europe/London")).date().isoformat()
        live_count = live["live"] if current_day else "—"
        live_note = "%s probably live" % live["live_probable"] if current_day else "Refresh sports for today"
        for title, value, description, page in (
            ("Live at refresh", live_count, live_note, "today"),
            ("Events today", day.get("count", 0) if current_day else "—",
             day.get("date") if current_day else "Awaiting today’s snapshot", "today"),
            ("Sports events", len(events), "Eight-day schedule", "events"),
            ("EPG feeds", len(sources), "Feeds with saved guides", "guide"),
        ):
            result += '<a class="card" href="?page=%s"><div class="sub">%s</div><div class="metric">%s</div><div class="help">%s</div></a>' % (
                e(page), e(title), e(value), e(description))
        result += '</div><div class="grid">'
        latest = {}
        for job in self.store.recent_jobs(300):
            if not job["state"].startswith("test_"):
                latest.setdefault(job["provider"], job)
        for kind, title, registry, saved, count_key in (
            ("sports", "Sports sources", providers.SPORTS, sport["data"].get("sources", []) if sport else [], "events"),
            ("epg", "EPG sources", providers.EPG, sources, "programmes"),
        ):
            saved_by_id = {entry["id"]: entry for entry in saved}
            result += '<section class="card source-list"><h2>%s</h2>' % e(title)
            for name, (label, *_) in registry.items():
                if not config[kind].get(name):
                    continue
                entry = saved_by_id.get(name, {})
                job = latest.get(name, {})
                state = job.get("state")
                status = {"ok": "Refreshed", "partial": "Partially refreshed",
                          "no_events_reported": "No events returned", "failed": "Refresh failed",
                          "stale": "Stale guide", "empty": "Empty guide",
                          "coverage_collapse": "Coverage dropped", "needs_key": "Key required",
                          "deferred": "Refresh deferred", "unchanged": "Using saved data"}.get(
                              state, state.replace("_", " ").capitalize() if state else "Awaiting refresh")
                result += '<details><summary>%s <span class="pill">%s</span></summary>' % (e(label), e(status))
                result += '<p class="sub">Last successful import · %s</p>' % e(self._uk_timestamp(entry.get("last_success")))
                if count_key in entry:
                    result += '<p class="sub">%s %s in saved data</p>' % (e(entry[count_key]), count_key)
                if job.get("details"):
                    result += '<p class="sub">%s</p>' % e(job["details"])
                result += '</details>'
            result += '<p><a href="?page=sources">Manage sources</a></p></section>'
        return result + '</div>'

    @staticmethod
    def _uk_timestamp(value):
        if not value:
            return "Awaiting collection"
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo:
                return stamp.astimezone(ZoneInfo("Europe/London")).strftime("%d %b, %H:%M %Z")
        except (TypeError, ValueError):
            pass
        return value

    def _bulk_sources(self, config, group, title, help_text):
        section, options = bulk_providers(group)
        content = '<p>%s</p>' % e(help_text)
        content += "".join(
            '<label><input type="checkbox" name="selected" value="%s"%s> %s</label>' % (
                e(name), " checked" if config[section].get(name) else "", e(label))
            for name, label in options.items()
        )
        content += ('<button type="button" class="secondary" data-select-all hidden>Tick all</button> '
                    '<button type="submit">Save selected sources</button>')
        form = self._form("bulk_sources", content, '<input type="hidden" name="group" value="%s">' % e(group))
        return '<section class="card"><h3>%s</h3>%s</section>' % (e(title), form)

    @staticmethod
    def _source_status(snapshot, job, remaining):
        result = '<p class="help">Last successful refresh: %s · %s requests remaining today (UTC)</p>' % (
            e(when(snapshot["updated_at"]) if snapshot else "None"), e(remaining))
        if job:
            result += '<p class="help">Latest activity: %s · %s%s</p>' % (
                e(job["state"].replace("_", " ")), e(when(job["time"])),
                " · " + e(job["details"]) if job["details"] else "")
        return result

    def sources(self, config):
        snapshots = self.store.read_snapshots(timestamps_only=(
            *("sports:" + name for name in providers.SPORTS), *("epg:" + name for name in providers.EPG),
        ))
        usage = self.store.usage()
        latest = {}
        for job in self.store.recent_jobs(300):
            latest.setdefault(job["provider"], job)
        body = '<h2>Sporting event APIs</h2><p>Keys are entered once on Home Assistant, never on the ten televisions. Each Save preserves keys for other providers; no-key services are clearly labelled. One API-Sports key serves every API-Sports sport. Provider allowances depend on the sport and plan.</p><div class="grid">'
        body += self._bulk_sources(config, "keyless_sports", "Sports providers without API keys",
                                   "Choose sources individually or tick all, then save the group once.")
        body += '</div><details class="group"><summary>Sports provider settings and connection tests</summary><div class="grid">'
        for name, (label, url, keyname, limit) in providers.SPORTS.items():
            note = providers.SOURCE_NOTES.get(providers.SPORT_FAMILY[name], "")
            content = '<p class="help">%s</p>' % e(note) if note else ""
            if keyname:
                enabled = bool(config["sports"].get(name))
                saved = bool(config["keys"].get(keyname))
                content += '<input type="hidden" name="provider" value="%s"><label><input type="checkbox" name="enabled" value="on" %s> Enabled</label>' % (e(name), "checked" if enabled else "")
                content += '<p class="help">%s (%s) · configured safe daily budget: %d calls</p><label>API key (leave blank to keep saved key)</label><input type="password" name="key" autocomplete="new-password" placeholder="%s"><label><input type="checkbox" name="remove" value="on"> Remove saved key</label>' % ("Key saved" if saved else "No key configured", e(keyname), limit, "Saved — enter a replacement" if saved else "Enter provider key")
                content += '<button type="submit">Save this provider</button>'
                content = self._form("sports", content)
            else:
                content += '<p class="ok">No API key required · conservative daily budget: %d calls</p>' % limit
            test_label = ("Test ATP, WTA and live (up to 3 calls)" if name == "tennis_api"
                          else "Test connection (uses 1 quota call)")
            test_button = self._form("test_source", '<button class="secondary" type="submit">%s</button>' % e(test_label),
                '<input type="hidden" name="kind" value="sports"><input type="hidden" name="provider" value="%s">' % e(name))
            body += '<section class="card"><h3>%s</h3><p class="help">Endpoint: %s</p>%s%s</section>' % (
                e(label), e(urllib.parse.urlsplit(url).hostname), self._source_status(
                    snapshots.get("sports:" + name), latest.get(name), max(0, limit - usage.get(name, 0))
                ) + content, test_button)
        options = config.get("options", {})
        chosen_sports, chosen_leagues = set(options.get("thesportsdb_sports", [])), set(options.get("openligadb_leagues", []))
        chosen_competitions = set(options.get("thesportsdb_leagues", providers.THESPORTSDB_DEFAULT_LEAGUES))
        option_form = '<h3>TheSportsDB sports (today, one call per sport)</h3><div class="formrow">'
        option_form += ''.join('<label class="inline"><input type="checkbox" name="tsdb" value="%s" %s> %s</label>' % (e(s), "checked" if s in chosen_sports else "", e(s)) for s in providers.THESPORTSDB_SPORTS)
        chosen_rounds = set(options.get("thesportsdb_rounds", list(rounds.COMPETITIONS)))
        option_form += ('</div><h3>TheSportsDB complete rounds (every match of the current and next round, in this order)</h3>'
                        '<div class="formrow">')
        option_form += ''.join('<label><input type="checkbox" name="tsdbr" value="%s" %s> %s</label>' % (
            e(c), "checked" if c in chosen_rounds else "", e(label)) for c, (label, _) in rounds.COMPETITIONS.items())
        option_form += ('</div><h3>TheSportsDB competitions (the next %d days, one call per competition per day, once a day)</h3>'
                        '<div class="formrow">' % providers.THESPORTSDB_LEAGUE_DAYS)
        option_form += ''.join('<label><input type="checkbox" name="tsdbl" value="%s" %s> %s</label>' % (e(c), "checked" if c in chosen_competitions else "", e(label)) for c, (label, _) in providers.THESPORTSDB_LEAGUES.items())
        option_form += '</div><h3>OpenLigaDB leagues</h3><div class="formrow">'
        option_form += ''.join('<label><input type="checkbox" name="old" value="%s" %s> %s</label>' % (e(l), "checked" if l in chosen_leagues else "", e(label)) for l, (label, _) in providers.OPENLIGADB_LEAGUES.items())
        hl_sports = set(options.get("highlightly_sports", providers.HIGHLIGHTLY_DEFAULT_SPORTS))
        hl_leagues = set(options.get("highlightly_leagues", providers.HIGHLIGHTLY_DEFAULT_LEAGUES))
        option_form += '</div><h3>Highlightly mapped sports</h3><div class="formrow">'
        option_form += ''.join('<label><input type="checkbox" name="highlightly_sports" value="%s" %s> %s</label>' %
                               (e(prefix), "checked" if prefix in hl_sports else "", e(prefix.replace("-", " ").title()))
                               for prefix in sorted(providers.HIGHLIGHTLY_IMPLEMENTED_SPORTS))
        option_form += '<p class="help">Other documented sports will be enabled after their response shapes are verified against provider fixtures.</p>'
        option_form += '</div><h3>Highlightly football competitions (7-day schedule)</h3><div class="formrow">'
        option_form += ''.join('<label><input type="checkbox" name="highlightly_leagues" value="%s" %s> %s</label>' %
                               (e(league), "checked" if league in hl_leagues else "", e(league))
                               for league in providers.HIGHLIGHTLY_DEFAULT_LEAGUES)
        option_form += '</div><button type="submit">Save source options</button>'
        body += '</div></details><section class="card" style="margin-top:16px"><h2>Source options</h2>%s</section>' % self._form("options", option_form)
        body += '<h2 style="margin-top:28px">International television EPG sources</h2><p>Sources marked "verify" use a URL pattern that must pass Test EPG first. Optional, private guide collection only. Public re-publication of third-party programme text is DISABLED until verified rights are available. Source quality, geography and licence restrictions vary.</p><div class="grid">'
        body += self._bulk_sources(config, "epg", "Private EPG guides",
                                   "Test unfamiliar guides before enabling them. Saving makes no provider requests.")
        body += self._dictionary_card(config)
        body += '</div><details class="group"><summary>Guide connection tests and last results</summary><div class="grid">'
        for name, (label, url) in providers.EPG.items():
            test_button = self._form("test_source", '<button class="secondary" type="submit">Test EPG (downloads guide)</button>',
                '<input type="hidden" name="kind" value="epg"><input type="hidden" name="provider" value="%s">' % e(name))
            body += '<section class="card"><h3>%s</h3><p class="help">Source: %s</p>%s%s</section>' % (
                e(label), e(urllib.parse.urlsplit(url).hostname), self._source_status(
                    snapshots.get("epg:" + name), latest.get(name),
                    max(0, providers.EPG_DAILY_REQUEST_LIMIT - usage.get("epg:" + name, 0)),
                ), test_button)
        return body + '</div></details><script>' + BULK_SELECTION_SCRIPT + '</script>'

    @staticmethod
    def _uk_time(event, fmt="%d %b %H:%M %Z"):
        try:
            if event.get("start_precision") in linking.UNCONFIRMED_START_PRECISIONS:
                return datetime.fromisoformat(event["start_utc"]).astimezone(ZoneInfo("Europe/London")).strftime("%d %b") + " (time TBC)"
            return datetime.fromisoformat(event["start_utc"]).astimezone(ZoneInfo("Europe/London")).strftime(fmt)
        except (ValueError, KeyError, TypeError):
            return "Unconfirmed"

    def _channel_cell(self, event):
        if event.get("broadcast_verified"):
            names = ", ".join(str(c.get("name", "")) for c in event.get("broadcasts", []) if isinstance(c, dict))
            return e(names or "Verified")
        candidates = linking.rank_candidates(event.get("broadcast_candidates") or [], event)
        if not candidates:
            return e({
                "time_unconfirmed": "Fixture time TBC",
                "fixture_inactive": "Fixture postponed or cancelled",
                "fixture_title_unmatched": "No fixture match in available guides",
                "matching_channel_unmapped": "Matching listing on an unmapped channel",
                "no_guide_data": "No saved guide data",
                "outside_guide_dates": "Outside available guide dates",
                "no_recognised_guide_slot": "No usable guide slot on recognised channels",
            }.get(event.get("broadcast_gap"), "Not verified"))
        items = []
        for candidate in candidates:
            name = candidate.get("channel_name", "")
            market = linking.channel_market(candidate.get("canonical_channel_id")).upper() or "?"
            guide_start = candidate.get("programme_start_utc")
            coverage = self._uk_time({"start_utc": guide_start})
            timing = ""
            try:
                fixture_start = datetime.fromisoformat(str(event["start_utc"]).replace("Z", "+00:00"))
                listed_start = datetime.fromisoformat(str(guide_start).replace("Z", "+00:00"))
                offset = round((listed_start - fixture_start).total_seconds() / 60)
                if abs(offset) <= 24 * 60:
                    timing = " · guide listing begins at fixture start" if offset == 0 else (
                        " · guide listing begins %d min %s fixture start" %
                        (abs(offset), "before" if offset < 0 else "after"))
            except (KeyError, TypeError, ValueError):
                pass
            source_ids = candidate.get("epg_sources", [])
            sources = ", ".join(providers.EPG.get(source, (source,))[0] for source in source_ids)
            family_count = len({providers.EPG_FAMILY.get(source, source) for source in source_ids})
            if family_count < len(source_ids):
                sources += " · %d guides share %d upstream %s" % (
                    len(source_ids), family_count, "source" if family_count == 1 else "sources")
            basis = {"epg_title_teams": "Fixture title", "epg_f1_session": "F1 session",
                     "epg_tournament_session": "Named event or session"}.get(candidate.get("match_basis"))
            identity_confidence = candidate.get("channel_identity_confidence", "unknown")
            identity_label = {"high": "channel identity high", "medium": "channel identity needs review"}.get(
                identity_confidence, "channel identity unknown")
            items.append("<li>%s · %s<br><small>%s · Guide start %s%s · %s%s</small></li>" %
                         (e(name), e(market), e(identity_label), e(coverage), e(timing), e(sources),
                          " · " + e(basis) if basis else ""))
        first = candidates[0]
        first_market = linking.channel_market(first.get("canonical_channel_id")).upper() or "?"
        label = "Guide-corroborated" if linking.guide_corroborated(event, first) else "Fixture title/session match · not corroborated"
        return '<details><summary>%s · %s (%s)%s</summary><ul>%s</ul></details>' % (
            label,
            e(first.get("channel_name", "")), e(first_market),
            " +%d" % (len(candidates) - 1) if len(candidates) > 1 else "", "".join(items))

    def _event_row(self, event, fmt="%d %b %H:%M %Z", show_sport=False, standings_docs=None):
        sources = event.get("sources") or [event.get("source_id", "")]
        if event.get("origin") == "guide_listing":
            # Not from an event source: the TV guides list it as live (private, never published).
            confidence = "Listed live in TV guide · %s" % ", ".join(event.get("epg_sources") or [])
        else:
            confidence = "%s · %s" % (event.get("fixture_confidence", "reported"), ", ".join(sources))
        if event.get("start_conflict"):
            confidence += " · start time disagreement"
        state = event.get("live_state", "")
        pill = ""
        if state in LIVE_LABELS and state not in ("unknown",):
            css = "live" if state in ("live", "live_probable") else ("warn" if state in ("postponed", "cancelled", "time_tbc") else "")
            pill = '<br><span class="pill %s">%s</span>' % (css, e(LIVE_LABELS[state]))
        category = event.get("category_label") or event.get("sport", "")
        if show_sport:
            category = "%s · %s" % (event.get("sport_label") or taxonomy.SPORTS.get(event.get("sport"), ("Other",))[0], category)
        competition = event.get("competition", "")
        sub = "" if not competition or competition == event.get("category_label") else competition
        detail = (self._local_event_detail(event, standings_docs) + self._cricket_scorecard(event)
                  + self._football_match_detail(event) + self._highlightly_match_detail(event)
                  + self._highlightly_match_highlights(event) + self._openboxing_detail(event)) if show_sport else ""
        return '<tr><td>%s%s</td><td>%s<br><small>%s</small></td><td>%s%s</td><td>%s</td></tr>' % (
            e(self._uk_time(event, fmt)), pill, e(event.get("title", "")), e(confidence) + detail,
            e(category), ('<br><small>%s</small>' % e(sub)) if sub else "", self._channel_cell(event))

    @staticmethod
    def _local_broadcast_video_coverage(events):
        """Summarize fixture-to-guide and direct-video evidence without claiming completeness."""
        if not events:
            return ""
        by_sport = {}
        detail_fields = ("football_detail", "basketball_detail", "american_football_detail",
                         "tennis_detail", "cricket_scorecard", "baseball_detail", "highlightly_detail")
        gap_labels = {"time_unconfirmed": "Time unconfirmed", "fixture_inactive": "Inactive fixture",
                      "fixture_title_unmatched": "Fixture title unmatched", "matching_channel_unmapped": "Channel unmapped",
                      "no_guide_data": "No guide snapshot", "outside_guide_dates": "Outside guide dates",
                      "no_recognised_guide_slot": "No recognised guide slot"}
        for event in events:
            sport = str(event.get("sport") or "other")
            row = by_sport.setdefault(sport, {"events": 0, "suggestions": 0, "corroborated": 0,
                                              "verified": 0, "provider_video": 0, "structured_detail": 0,
                                              "gap_reasons": {}})
            row["events"] += 1
            candidates = linking.rank_candidates(event.get("broadcast_candidates") or [], event)
            if candidates:
                row["suggestions"] += 1
                if any(linking.guide_corroborated(event, candidate) for candidate in candidates):
                    row["corroborated"] += 1
            elif event.get("broadcast_verified") is not True:
                reason = event.get("broadcast_gap")
                if reason in gap_labels:
                    gaps = row["gap_reasons"]
                    gaps[reason] = gaps.get(reason, 0) + 1
            if event.get("broadcast_verified") is True:
                row["verified"] += 1
            if UI._provider_video_url(event):
                row["provider_video"] += 1
            highlightly_detail = event.get("highlightly_detail") if isinstance(event.get("highlightly_detail"), dict) else {}
            if any(bool(event.get(field)) for field in detail_fields if field != "highlightly_detail") \
                    or highlightly_detail.get("available") is True:
                row["structured_detail"] += 1

        rows = []
        for sport in sorted(by_sport, key=taxonomy.sport_order):
            item = by_sport[sport]
            label = taxonomy.SPORTS.get(sport, (sport.replace("_", " ").title(),))[0]
            gaps = ", ".join("%s: %d" % (gap_labels[key], count)
                              for key, count in sorted(item["gap_reasons"].items(), key=lambda pair: pair[0])) or "—"
            rows.append("<tr><td>%s</td><td>%d</td><td>%d (%d%%)</td><td>%d</td><td>%d</td><td>%s</td><td>%d</td><td>%d</td></tr>" % (
                e(label), item["events"], item["suggestions"],
                round(100 * item["suggestions"] / item["events"]), item["corroborated"], item["verified"],
                e(gaps), item["provider_video"], item["structured_detail"]))
        return ('<details class="card" style="margin-bottom:14px"><summary>Fixture links and detail coverage</summary>'
                '<p class="help">Local snapshot counts only. A guide suggestion is not a viewing authorization; '
                'corroboration means two independent guide families agree or the broadcaster’s own guide lists its channel. Provider video URLs are supplied links, '
                'not verified free clips. Structured detail is present in local event data; absence does not prove '
                'that a provider has no such information. Nothing in this report is added to the public feed.</p>'
                '<table><tr><th>Sport</th><th>Fixtures</th><th>Guide suggestions</th><th>Guide-corroborated</th>'
                '<th>Approved broadcast links</th><th>Why no guide match</th><th>Provider video URLs</th>'
                '<th>Structured match detail</th></tr>%s</table></details>') % (
                    "".join(rows))

    def _local_detail_coverage(self, events, source_rows=None):
        """Summarize local event detail by sport/source and source-snapshot freshness."""
        if not events:
            return ""
        approvals = feed.score_approvals(self.store.config())
        by_sport = {}
        by_source_sport = {}

        def detail_sources(event, field, expected_source):
            detail = event.get(field)
            if not isinstance(detail, dict) or not detail:
                return []
            contributors = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
            return [expected_source] if expected_source in contributors else []

        def valid_fact_sources(event, field):
            raw = event.get(field + "_source_ids")
            sources = raw if isinstance(raw, list) else [event.get("source_id")]
            contributors = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
            return [source for source in sources if isinstance(source, str) and source in contributors]

        for event in events:
            sport = str(event.get("sport") or "other")
            row = by_sport.setdefault(sport, {"events": 0, "participants": 0, "scores": 0, "venues": 0,
                                               "venue_locations": 0, "venue_capacities": 0,
                                               "season_round_session": 0, "cricket_innings": 0,
                                               "baseball_innings": 0, "combat_weight": 0})
            row["events"] += 1
            if isinstance(event.get("participants"), list) and any(event["participants"]):
                row["participants"] += 1
            if feed.published_score(event, list((event.get("scores") or {}).values()), approvals,
                                    event.get("status_normalized"), final_only=False):
                row["scores"] += 1
            if isinstance(event.get("venue"), str) and event["venue"].strip():
                row["venues"] += 1
            if isinstance(event.get("venue_city"), str) and event["venue_city"].strip():
                row["venue_locations"] += 1
            if isinstance(event.get("venue_capacity"), int) and not isinstance(event.get("venue_capacity"), bool) \
                    and 1 <= event["venue_capacity"] <= 2_000_000:
                row["venue_capacities"] += 1
            if any(isinstance(event.get(key), str) and event[key].strip()
                   for key in ("season", "round", "stage", "session", "session_label")):
                row["season_round_session"] += 1
            if event.get("sport") == "cricket" and isinstance(event.get("cricket_scorecard"), list) and event["cricket_scorecard"]:
                row["cricket_innings"] += 1
            baseball = event.get("baseball_detail") if isinstance(event.get("baseball_detail"), dict) else {}
            if event.get("sport") == "baseball" and isinstance(baseball.get("innings"), list) and baseball["innings"]:
                row["baseball_innings"] += 1
            if event.get("sport") in ("boxing", "mma") and isinstance(event.get("weight_class"), str) \
                    and event["weight_class"].strip():
                row["combat_weight"] += 1

            contributors = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
            contributors = sorted({source for source in contributors if isinstance(source, str) and source})
            for source in contributors:
                by_source_sport.setdefault((sport, source), {"events": 0, "score_detail": 0, "other_detail": 0,
                    "venue_locations": 0, "venue_capacities": 0})["events"] += 1

            score_sources = set()
            football = event.get("football_detail") if isinstance(event.get("football_detail"), dict) else {}
            if isinstance(football.get("score_periods"), dict) and football["score_periods"]:
                ids = event.get("football_score_sources")
                score_sources.update(ids if isinstance(ids, list) else [event.get("source_id")])
            for field, source_id in (("basketball_detail", "api_sports_basketball"),
                                     ("american_football_detail", "api_sports_nfl")):
                detail = event.get(field) if isinstance(event.get(field), dict) else {}
                if isinstance(detail.get("period_scores"), dict) and detail["period_scores"]:
                    score_sources.update(detail_sources(event, field, source_id))
            tennis = event.get("tennis_detail") if isinstance(event.get("tennis_detail"), dict) else {}
            if isinstance(tennis.get("set_score"), str) and tennis["set_score"].strip():
                score_sources.update(detail_sources(event, "tennis_detail", "tennis_api"))
            innings = event.get("cricket_scorecard")
            if event.get("sport") == "cricket" and isinstance(innings, list) and innings:
                score_sources.update(["cricketdata"] if "cricketdata" in contributors else [])
            if event.get("sport") == "baseball" and isinstance(baseball.get("innings"), list) and baseball["innings"]:
                score_sources.update(detail_sources(event, "baseball_detail", "api_sports_baseball"))
            for source in score_sources & set(contributors):
                by_source_sport[(sport, source)]["score_detail"] += 1

            other_sources = set()
            ids = event.get("football_other_detail_sources")
            if isinstance(ids, list):
                other_sources.update(ids)
            if any(tennis.get(key) not in (None, "", []) for key in ("game_points", "server", "surface", "level", "tournament_country")):
                other_sources.update(detail_sources(event, "tennis_detail", "tennis_api"))
            if isinstance(baseball.get("team_stats"), dict) and baseball["team_stats"]:
                other_sources.update(detail_sources(event, "baseball_detail", "api_sports_baseball"))
            if isinstance(event.get("highlightly_detail"), dict) and event["highlightly_detail"].get("available") is True:
                other_sources.update(detail_sources(event, "highlightly_detail", "highlightly"))
            for source in other_sources & set(contributors):
                by_source_sport[(sport, source)]["other_detail"] += 1

            if isinstance(event.get("venue_city"), str) and event["venue_city"].strip():
                for source in valid_fact_sources(event, "venue_city"):
                    by_source_sport[(sport, source)]["venue_locations"] += 1
            if isinstance(event.get("venue_capacity"), int) and not isinstance(event.get("venue_capacity"), bool) \
                    and 1 <= event["venue_capacity"] <= 2_000_000:
                for source in valid_fact_sources(event, "venue_capacity"):
                    by_source_sport[(sport, source)]["venue_capacities"] += 1

        rows = []
        for sport in sorted(by_sport, key=taxonomy.sport_order):
            data = by_sport[sport]
            label = taxonomy.SPORTS.get(sport, (sport.replace("_", " ").title(),))[0]
            rows.append("<tr><td>%s</td><td>%d</td><td>%d / %d</td><td>%d / %d</td><td>%d / %d</td>"
                        "<td>%d / %d</td><td>%d / %d</td><td>%d / %d</td><td>%d / %d</td><td>%d / %d</td><td>%d / %d</td></tr>" % (
                            e(label), data["events"], data["participants"], data["events"], data["scores"], data["events"],
                            data["venues"], data["events"], data["season_round_session"], data["events"],
                            data["cricket_innings"], data["events"], data["baseball_innings"], data["events"],
                            data["combat_weight"], data["events"],
                            data["venue_locations"], data["events"], data["venue_capacities"], data["events"]))
        source_meta = {row.get("id"): row for row in (source_rows or []) if isinstance(row, dict) and row.get("id")}

        def coverage(value, total):
            if not total:
                return "—"
            missing = total - value
            return "%d/%d (%d%%; %d missing)" % (value, total, round(value * 100 / total), missing)

        source_detail_rows = []
        for sport, source in sorted(by_source_sport, key=lambda key: (taxonomy.sport_order(key[0]), key[1])):
            data = by_source_sport[(sport, source)]
            sport_label = taxonomy.SPORTS.get(sport, (sport.replace("_", " ").title(),))[0]
            source_label = providers.SPORTS.get(source, (source,))[0]
            last_success = source_meta.get(source, {}).get("last_success")
            source_detail_rows.append("<tr><td>%s</td><td>%s</td><td>%d</td><td>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td><td>%s</td></tr>" % (e(sport_label), e(source_label), data["events"],
                    coverage(data["score_detail"], data["events"]), coverage(data["other_detail"], data["events"]),
                    coverage(data["venue_locations"], data["events"]), coverage(data["venue_capacities"], data["events"]),
                    e(when(last_success))))
        return ('<details class="card" style="margin-bottom:14px"><summary>Detail-field coverage in this local snapshot</summary>'
                '<p class="help">Counts cover event rows collected in this local window, not provider-wide coverage. Missing means the field was not present in these saved rows; it does not prove the provider lacks it. Score detail counts period/set/innings breakdowns and is separate from approved aggregate scores. Last collected is the source snapshot time.</p>'
                '<table><tr><th>Sport</th><th>Events</th><th>Participants</th><th>Approved scores</th><th>Venue</th>'
                '<th>Season / round / session</th><th>Cricket innings</th><th>Baseball innings</th><th>Combat weight class</th>'
                '<th>Venue city</th><th>Venue capacity</th></tr>%s</table>'
                '<h4>Coverage by sport and source</h4><table><tr><th>Sport</th><th>Source</th><th>Events</th>'
                '<th>Score detail</th><th>Other match detail</th><th>Venue city</th><th>Capacity</th><th>Last collected</th>'
                '</tr>%s</table></details>') % ("".join(rows), "".join(source_detail_rows))

    def _local_event_detail(self, event, standings_docs=None):
        """Show only already-collected, owner-approved local event details; this does not change feed output."""
        details = []
        score = feed.published_score(event, list((event.get("scores") or {}).values()),
                                     feed.score_approvals(self.store.config()),
                                     event.get("status_normalized"), final_only=False)
        participants = event.get("participants") or []
        if score and len(participants) == 2:
            label = "%s %d–%d %s" % (participants[0], score["home"], score["away"], participants[1])
            if score.get("period"):
                label += " · " + score["period"]
            details.append(label)
        season = event.get("season")
        if isinstance(season, str) and season.strip():
            details.append("Season " + season.strip())
        round_stage = event.get("round") or event.get("stage")
        if isinstance(round_stage, str) and round_stage.strip():
            details.append(round_stage.strip())
        phase = self._live_phase_detail(event)
        if phase:
            details.append(phase)
        session = event.get("session_label") or event.get("session")
        if isinstance(session, str) and session.strip():
            details.append(session.strip())
        if event.get("sport") in ("boxing", "mma") and isinstance(event.get("weight_class"), str):
            if event["weight_class"].strip():
                details.append(event["weight_class"].strip())
        tennis_detail = self._tennis_match_detail(event)
        if tennis_detail:
            details.append(tennis_detail)
        basketball_detail = self._basketball_match_detail(event)
        if basketball_detail:
            details.append(basketball_detail)
        nfl_detail = self._american_football_match_detail(event)
        if nfl_detail:
            details.append(nfl_detail)
        baseball_detail = self._baseball_match_detail(event)
        if baseball_detail:
            details.append(baseball_detail)
        venue = event.get("venue")
        venue_parts = [value.strip() for value in (venue, event.get("venue_city"), event.get("venue_country") or event.get("country"))
                       if isinstance(value, str) and value.strip()]
        if venue_parts:
            details.append(" · ".join(venue_parts))
        city_sources = self._venue_fact_sources(event, "venue_city")
        if event.get("venue_city") and city_sources:
            details.append("Location source: " + ", ".join(city_sources))
        capacity = event.get("venue_capacity")
        if isinstance(capacity, int) and not isinstance(capacity, bool) and 1 <= capacity <= 2_000_000:
            capacity_label = "Venue capacity %s" % format(capacity, ",")
            capacity_sources = self._venue_fact_sources(event, "venue_capacity")
            if capacity_sources:
                capacity_label += " · source: " + ", ".join(capacity_sources)
            details.append(capacity_label)
        if event.get("ppv") is True:
            details.append("PPV event marker")
        table_note = self._local_standings_summary(event, standings_docs)
        output = "<br><small>%s</small>" % e(" · ".join(details)) if details else ""
        if table_note:
            output += '<br><details><summary>Current table positions</summary><small>%s</small></details>' % e(table_note)
        highlight = self._local_highlight_link(event)
        if highlight:
            output += highlight
        return output

    @staticmethod
    def _highlightly_match_detail(event):
        """Render only sanitized Highlightly fields already present in the local/private event snapshot."""
        detail = event.get("highlightly_detail") if isinstance(event.get("highlightly_detail"), dict) else {}
        if not detail:
            return ""
        observed = detail.get("observed_at")
        stamp = " · checked %s" % e(when(observed)) if isinstance(observed, str) and observed else ""
        if detail.get("available") is not True:
            return '<br><small>Highlightly match detail unavailable%s</small>' % stamp
        sections = []
        venue = detail.get("venue") if isinstance(detail.get("venue"), dict) else {}
        venue_text = " · ".join(str(venue[key]) for key in ("name", "city", "country")
                                if isinstance(venue.get(key), str) and venue[key].strip())
        if isinstance(venue.get("capacity"), int) and not isinstance(venue.get("capacity"), bool):
            venue_text += (" · " if venue_text else "") + "capacity %s" % format(venue["capacity"], ",")
        if venue_text:
            sections.append("<p>Venue · %s</p>" % e(venue_text))
        referee = detail.get("referee") if isinstance(detail.get("referee"), dict) else {}
        referee_text = " · ".join(str(referee[key]) for key in ("name", "nationality")
                                  if isinstance(referee.get(key), str) and referee[key].strip())
        if referee_text:
            sections.append("<p>Referee · %s</p>" % e(referee_text))
        statistics = detail.get("statistics") if isinstance(detail.get("statistics"), list) else []
        stat_rows = []
        for team in statistics[:2]:
            if not isinstance(team, dict):
                continue
            team_name = team.get("team") if isinstance(team.get("team"), str) else ""
            values = team.get("values") if isinstance(team.get("values"), list) else []
            for item in values[:80]:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    continue
                value = item.get("value")
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                display = str(value) if isinstance(value, int) else ("%.3f" % value).rstrip("0").rstrip(".")
                stat_rows.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" %
                                 (e(team_name), e(item["name"]), e(display)))
        if stat_rows:
            sections.append("<h4>Match statistics · Highlightly</h4><table><tr><th>Team</th><th>Statistic</th><th>Value</th></tr>%s</table>"
                            % "".join(stat_rows))

        events = detail.get("events") if isinstance(detail.get("events"), list) else []
        event_rows = []
        for item in events[:100]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("type") or "")
            player = item.get("player")
            if isinstance(player, str) and player:
                label += ": " + player
            assist = item.get("assist")
            if isinstance(assist, str) and assist:
                label += " (assist: " + assist + ")"
            substituted = item.get("substituted")
            if isinstance(substituted, str) and substituted:
                label += " · " + substituted
            team = item.get("team")
            if isinstance(team, str) and team:
                label += " · " + team
            time_label = item.get("time") if isinstance(item.get("time"), str) else ""
            event_rows.append("<li>%s%s</li>" % (e(time_label), (" · " if time_label else "") + e(label)))
        if event_rows:
            sections.append("<h4>Match events · Highlightly</h4><ul>%s</ul>" % "".join(event_rows))

        shots = detail.get("shots") if isinstance(detail.get("shots"), list) else []
        shot_rows = []
        for shot in shots[:60]:
            if not isinstance(shot, dict):
                continue
            cells = [shot.get(key, "") for key in ("team", "time", "player", "outcome", "target")]
            shot_rows.append("<tr>%s</tr>" % "".join("<td>%s</td>" % e(value) for value in cells))
        if shot_rows:
            sections.append("<details><summary>Shot detail · Highlightly</summary><table><tr><th>Team</th><th>Time</th>"
                            "<th>Player</th><th>Outcome</th><th>Target</th></tr>%s</table></details>" % "".join(shot_rows))

        players = detail.get("top_players") if isinstance(detail.get("top_players"), list) else []
        player_rows = []
        for player in players[:20]:
            if not isinstance(player, dict):
                continue
            stats = player.get("statistics") if isinstance(player.get("statistics"), list) else []
            stat_text = []
            for stat in stats[:20]:
                if isinstance(stat, dict) and isinstance(stat.get("name"), str) \
                        and isinstance(stat.get("value"), (int, float)) and not isinstance(stat.get("value"), bool):
                    stat_text.append("%s: %s" % (stat["name"], stat["value"]))
            player_rows.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                e(player.get("team", "")), e(player.get("name", "")), e(player.get("position", "")),
                e(" · ".join(stat_text))))
        if player_rows:
            sections.append("<details><summary>Top player contributions · Highlightly</summary><table><tr><th>Team</th>"
                            "<th>Player</th><th>Position</th><th>Available stats</th></tr>%s</table></details>" %
                            "".join(player_rows))
        missing = detail.get("unavailable_fields") if isinstance(detail.get("unavailable_fields"), list) else []
        missing = [field.replace("_", " ") for field in missing if isinstance(field, str)]
        if missing:
            sections.append("<small>Unavailable in provider response: %s</small>" % e(", ".join(missing)))
        if not sections:
            return ""
        return '<br><details><summary>Match detail · Highlightly%s</summary>%s</details>' % (stamp, "".join(sections))

    @staticmethod
    def _highlightly_match_highlights(event):
        """Render only cached, sanitized HTTPS clip links; do not embed or fetch the video from the admin UI."""
        result = event.get("highlightly_highlights") if isinstance(event.get("highlightly_highlights"), dict) else {}
        if not result:
            return ""
        observed = result.get("observed_at")
        stamp = " · checked %s" % e(when(observed)) if isinstance(observed, str) and observed else ""
        clips = result.get("clips") if isinstance(result.get("clips"), list) else []
        rows = []
        for clip in clips[:10]:
            if not isinstance(clip, dict):
                continue
            title = clip.get("title") if isinstance(clip.get("title"), str) else "Highlight"
            source = clip.get("source") if isinstance(clip.get("source"), str) else ""
            channel = clip.get("channel") if isinstance(clip.get("channel"), str) else ""
            category = clip.get("category") if isinstance(clip.get("category"), str) else ""
            verification = clip.get("verification") if isinstance(clip.get("verification"), str) else ""
            url = clip.get("url") if isinstance(clip.get("url"), str) else ""
            embed_url = clip.get("embed_url") if isinstance(clip.get("embed_url"), str) else ""
            link = url or embed_url
            if link:
                try:
                    parsed = urllib.parse.urlsplit(link)
                    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
                        link = ""
                except ValueError:
                    link = ""
            label = " · ".join(value for value in (category, source, channel, verification) if value)
            content = e(title) + (" <small>· %s</small>" % e(label) if label else "")
            if link:
                content = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (e(link), content)
            rows.append("<li>%s</li>" % content)
        if not rows:
            suffix = " · coverage limited by plan" if result.get("coverage_limited") is True else ""
            if result.get("unverified_excluded") is True:
                suffix += " · unverified clips excluded"
            return '<br><small>Highlightly clips unavailable%s%s</small>' % (e(suffix), stamp)
        return '<br><details><summary>Match highlights · Highlightly%s</summary><ul>%s</ul></details>' % (
            stamp, "".join(rows))

    @staticmethod
    def _openboxing_detail(event):
        """Show the scheduled-bout facts present in Open Boxing's own response; never infer PPV or card billing."""
        detail = event.get("boxing_detail") if isinstance(event.get("boxing_detail"), dict) else {}
        sources = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
        if not detail or "openboxing" not in sources:
            return ""
        rows = []
        rounds = detail.get("scheduled_rounds")
        if isinstance(rounds, int) and not isinstance(rounds, bool) and 1 <= rounds <= 20:
            rows.append("Scheduled rounds: %d" % rounds)
        limit_lb = detail.get("weight_limit_lb")
        if isinstance(limit_lb, str) and limit_lb.strip():
            rows.append("Weight limit: %s lb" % e(limit_lb))
        titles = detail.get("titles_at_stake") if isinstance(detail.get("titles_at_stake"), list) else []
        title_labels = []
        for title in titles[:12]:
            if not isinstance(title, dict) or not isinstance(title.get("organization"), str):
                continue
            weight = title.get("weight_class") if isinstance(title.get("weight_class"), str) else ""
            title_labels.append("%s%s" % (title["organization"], " · " + weight if weight else ""))
        if title_labels:
            rows.append("Titles at stake: %s" % e(", ".join(title_labels)))
        boxers = detail.get("boxers") if isinstance(detail.get("boxers"), list) else []
        profiles = []
        for boxer in boxers[:2]:
            if not isinstance(boxer, dict) or not isinstance(boxer.get("champion_id"), str) \
                    or not boxer["champion_id"].isdigit():
                continue
            name = boxer.get("name") if isinstance(boxer.get("name"), str) else "Champion profile"
            href = "https://openboxing.org/champions/%s/" % boxer["champion_id"]
            profiles.append('<a href="%s" target="_blank" rel="noopener noreferrer">%s profile</a>' %
                            (e(href), e(name)))
        if profiles:
            rows.append("Boxer history: " + " · ".join(profiles))
        boxer_names = {row.get("champion_id"): row.get("name") for row in boxers if isinstance(row, dict)
                       and isinstance(row.get("champion_id"), str) and isinstance(row.get("name"), str)}
        history_items = []
        profile_rows = detail.get("profiles") if isinstance(detail.get("profiles"), list) else []
        seen_profile_ids = set()
        for profile in profile_rows:
            if not isinstance(profile, dict):
                continue
            champion_id = profile.get("champion_id")
            if isinstance(champion_id, str):
                seen_profile_ids.add(champion_id)
            name = profile.get("name") if isinstance(profile.get("name"), str) else boxer_names.get(champion_id, "Boxer")
            if profile.get("available") is not True:
                note = "no world-title history returned" if profile.get("request_succeeded") is True else \
                    "profile request unavailable"
                history_items.append("<li>%s · %s</li>" % (e(name), e(note)))
                continue
            record = profile.get("record") if isinstance(profile.get("record"), dict) else {}
            counts = []
            for key, label in (("wins", "W"), ("losses", "L"), ("draws", "D"), ("no_contests", "NC")):
                value = record.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    counts.append("%s %d" % (label, value))
            item_text = e(name) + (" · title-bout record " + e("–".join(counts)) if counts else "")
            result_count = profile.get("recorded_results")
            if counts and isinstance(result_count, int) and not isinstance(result_count, bool):
                item_text += " (%d recorded outcomes)" % result_count
            reigns = profile.get("reigns") if isinstance(profile.get("reigns"), list) else []
            reign_labels = []
            for reign in reigns[:3]:
                if not isinstance(reign, dict):
                    continue
                title = " ".join(value for value in (reign.get("organization"), reign.get("weight_class"))
                                 if isinstance(value, str) and value.strip())
                if not title:
                    continue
                period = "current reign" if reign.get("current") is True else "reign"
                begins = reign.get("begins")
                ends = reign.get("ends")
                dates = "–".join(value for value in (begins, ends) if isinstance(value, str) and value)
                reign_labels.append("%s %s%s" % (title, period, " · " + dates if dates else ""))
            if reign_labels:
                item_text += "<br><small>Title reigns: %s</small>" % e(" | ".join(reign_labels))
            bouts = profile.get("recent_bouts") if isinstance(profile.get("recent_bouts"), list) else []
            recent = []
            for bout in bouts[:5]:
                if not isinstance(bout, dict):
                    continue
                outcome = bout.get("outcome") if isinstance(bout.get("outcome"), str) else "unknown"
                opponent = bout.get("opponent") if isinstance(bout.get("opponent"), str) else "opponent unavailable"
                date_label = bout.get("date") if isinstance(bout.get("date"), str) else "date unavailable"
                label = "%s %s vs %s" % (date_label, outcome.upper(), opponent)
                method = bout.get("method")
                rounds = bout.get("rounds")
                if isinstance(method, str) and method:
                    label += " · " + method
                if isinstance(rounds, int) and not isinstance(rounds, bool) and rounds > 0:
                    label += " · %d rounds" % rounds
                recent.append(label)
            if recent:
                item_text += "<br><small>Recent world-title bouts: %s</small>" % e(" | ".join(recent))
            history_items.append("<li>%s</li>" % item_text)
        for boxer in boxers:
            if not isinstance(boxer, dict):
                continue
            champion_id = boxer.get("champion_id")
            if isinstance(champion_id, str) and champion_id not in seen_profile_ids:
                name = boxer.get("name") if isinstance(boxer.get("name"), str) else "Boxer"
                history_items.append("<li>%s · world-title history not loaded yet</li>" % e(name))
            elif not champion_id:
                name = boxer.get("name") if isinstance(boxer.get("name"), str) else "Boxer"
                history_items.append("<li>%s · no Open Boxing champion profile ID</li>" % e(name))
        if history_items:
            rows.append("<ul>" + "".join(history_items) + "</ul>")
        location = detail.get("location") if isinstance(detail.get("location"), dict) else {}
        latitude, longitude = location.get("latitude"), location.get("longitude")
        if isinstance(latitude, (int, float)) and not isinstance(latitude, bool) \
                and isinstance(longitude, (int, float)) and not isinstance(longitude, bool):
            rows.append("Venue coordinates: %.5f, %.5f" % (latitude, longitude))
        if not rows:
            return ""
        return '<br><details><summary>World-title bout detail · Open Boxing</summary><p>%s</p></details>' % \
            "<br>".join(rows)

    @staticmethod
    def _provider_video_url(event):
        """Return a source-bound HTTPS YouTube URL or None; never trust arbitrary hosts or markup."""
        if not isinstance(event, dict):
            return None
        sources = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
        url = event.get("highlight_url")
        if "thesportsdb" not in sources or not isinstance(url, str) or len(url) > 2048:
            return None
        try:
            parsed = urllib.parse.urlsplit(url.strip())
            host = (parsed.hostname or "").lower().rstrip(".")
            if (parsed.scheme == "https" and parsed.port in (None, 443)
                    and host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be")
                    and parsed.username is None and parsed.password is None):
                return url.strip()
        except ValueError:
            pass
        return None

    @staticmethod
    def _local_highlight_link(event):
        """Show supplied video links and on-demand participant/action searches; never fetch or embed video."""
        if not isinstance(event, dict):
            return ""
        parts = []
        provider_video = UI._provider_video_url(event)
        if provider_video:
            parts.append('<a href="%s" target="_blank" rel="noopener noreferrer">Open provider-supplied video (check free access)</a>' % e(provider_video))

        sport_terms = {
            "football": ("goals and match highlights", "goals"), "soccer": ("goals and match highlights", "goals"),
            "boxing": ("fight highlights", "punches and knockouts"), "mma": ("fight highlights", "strikes and finishes"),
            "golf": ("tournament highlights", "best shots and swings"), "tennis": ("match highlights", "best points and shots"),
            "cricket": ("match highlights", "boundaries and wickets"), "basketball": ("game highlights", "best plays and shots"),
            "american_football": ("game highlights", "touchdowns and key plays"), "ice_hockey": ("game highlights", "goals and saves"),
            "hockey": ("game highlights", "goals and saves"), "rugby": ("match highlights", "tries and tackles"),
            "rugby_union": ("match highlights", "tries and tackles"), "motorsport": ("race highlights", "overtakes and podium"),
            "baseball": ("game highlights", "home runs and key plays"),
            "cycling": ("race highlights", "sprint and finish"), "darts": ("match highlights", "180s and finishes"),
            "snooker": ("match highlights", "century breaks and shots"), "horse_racing": ("race highlights", "finish and race replay"),
            "aussie_rules": ("match highlights", "goals and key plays"), "volleyball": ("match highlights", "spikes and blocks"),
            "handball": ("match highlights", "goals and saves"), "esports": ("match highlights", "best plays"),
            "netball": ("match highlights", "goals and intercepts"), "athletics": ("event highlights", "race finish and record"),
        }
        sport = re.sub(r"[\s-]+", "_", str(event.get("sport") or "").casefold()).strip("_")
        event_term, action_term = sport_terms.get(sport, ("event highlights", "key moments"))
        raw_participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        participants = []
        for name in raw_participants[:2]:
            if isinstance(name, str) and name.strip() and name.strip() not in participants:
                participants.append(name.strip()[:100])
        title = event.get("title") if isinstance(event.get("title"), str) else ""
        competition_label = event.get("competition") or event.get("category_label")
        context = re.sub(r"\s+", " ", competition_label.strip())[:100] if isinstance(competition_label, str) else ""
        start_utc = event.get("start_utc")
        uk_day = UI._event_day(event)
        if uk_day:
            try:
                context = (context + " " + date.fromisoformat(uk_day).strftime("%d %b %Y")).strip()
            except ValueError:
                pass
        elif isinstance(start_utc, str) and len(start_utc) >= 4 and start_utc[:4].isdigit():
            context = (context + " " + start_utc[:4]).strip()
        subject = " v ".join(participants) or title.strip()[:160]
        if subject:
            query = "%s %s %s official free" % (subject, context, event_term)
            href = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
            parts.append('<a href="%s" target="_blank" rel="noopener noreferrer">Search this fixture’s highlights</a>' % e(href))
        for participant in participants:
            query = "%s %s %s official free" % (participant, context, event_term)
            href = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
            parts.append('<a href="%s" target="_blank" rel="noopener noreferrer">Search %s videos</a>' % (e(href), e(participant)))
        if subject:
            query = "%s %s %s official free" % (subject, context, action_term)
            href = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
            parts.append('<a href="%s" target="_blank" rel="noopener noreferrer">Search action highlights</a>' % e(href))
        official = UI._official_video_destinations(event, sport)
        official_html = ""
        if official:
            items = ''.join('<li><a href="%s" target="_blank" rel="noopener noreferrer">%s</a></li>' % (e(url), e(label))
                            for label, url in official)
            official_html = ('<details><summary>Official video libraries · free clips only</summary><ul>%s</ul>'
                             '<small>Use free-to-watch clips only. Skip any paid subscription, trial or paywall. '
                             'Some publishers mix free clips with paid replays; a matching free event clip is not guaranteed.</small></details>' % items)
        if not parts and not official_html:
            return ""
        search_html = ('<details><summary>Find free highlights</summary><ul>%s</ul>'
                       '<small>Free viewing only: do not subscribe or start a paid trial. Search results and external clips '
                       'are not verified for event accuracy, official status, free availability or rights.</small></details>'
                       % "".join("<li>%s</li>" % part for part in parts)) if parts else ""
        return search_html + official_html

    @staticmethod
    def _official_video_destinations(event, sport):
        """Curated official publisher pages; destination links do not assert a clip match or reuse licence."""
        competition = ' '.join(str(event.get(key) or '') for key in ("competition", "competition_id", "title")).casefold()
        sources = []
        if sport in ("football", "soccer") and re.search(r"\b(efl|championship)\b", competition):
            sources.append(("EFL official YouTube channel", "https://www.youtube.com/channel/UCCmo_NIuQR5eU4AvBa6sEQQ"))
        if sport == "motorsport" and re.search(r"\b(f1|formula\s*(?:1|one))\b", competition):
            sources.extend((
                ("Formula 1 official video", "https://www.formula1.com/en/video"),
                ("Formula 1 official YouTube channel", "https://www.youtube.com/channel/UCB_qr75-ydFVKSF9Dmo6izg"),
            ))
        if sport == "golf":
            if "pga tour" in competition:
                sources.append(("PGA TOUR official highlights", "https://www.pgatour.com/watch/video/competition/highlights"))
            elif "dp world" in competition or "european tour" in competition:
                sources.append(("DP World Tour official videos", "https://www.europeantour.com/dpworld-tour/watch/"))
            else:
                sources.extend((
                    ("PGA TOUR official highlights", "https://www.pgatour.com/watch/video/competition/highlights"),
                    ("DP World Tour official videos", "https://www.europeantour.com/dpworld-tour/watch/"),
                ))
        if sport == "boxing":
            sources.extend((
                ("DAZN Boxing official YouTube channel", "https://www.youtube.com/channel/UCurvRE5fGcdUgCYWgh-BDsg"),
                ("Top Rank Boxing official YouTube channel", "https://www.youtube.com/channel/UCbzRzJNHx7ZLlJML9BjZQVQ"),
                ("Queensberry official videos", "https://queensberry.co.uk/pages/videos"),
                ("Matchroom Boxing official site", "https://matchroom.com/sports/boxing/"),
            ))
        # These are intentionally tied to publisher/competition identity where
        # possible: a sport-wide directory is not evidence that it covers this event.
        if sport == "cricket" and re.search(r"\b(icc|world cup|world test championship|champions trophy)\b", competition):
            sources.append(("ICC official cricket highlights", "https://www.icc-cricket.com/videos/category/highlights"))
        if sport == "tennis":
            if re.search(r"\b(wta|women.s tennis association)\b", competition):
                sources.append(("WTA official videos", "https://www.wtatennis.com/videos"))
            elif re.search(r"\b(atp|association of tennis professionals)\b", competition):
                sources.append(("ATP Tour official videos", "https://www.atptour.com/en/video/"))
            else:
                sources.extend((
                    ("WTA official videos", "https://www.wtatennis.com/videos"),
                    ("ATP Tour official videos", "https://www.atptour.com/en/video/"),
                ))
        if sport in ("rugby", "rugby_union") and re.search(r"\b(world rugby|rugby world cup|six nations|the rugby championship)\b", competition):
            sources.append(("World Rugby tournament videos", "https://www.world.rugby/tournaments/videos?lang=en"))
        if sport in ("ice_hockey", "hockey") and re.search(r"\b(nhl|national hockey league)\b", competition):
            sources.append(("NHL official highlights", "https://www.nhl.com/video/topic/highlights/"))
        if sport == "mma" and re.search(r"\b(ufc|ultimate fighting championship)\b", competition):
            sources.append(("UFC official video library", "https://www.ufc.com/watch/library"))
        if sport == "basketball" and re.search(r"\bnba\b|national basketball association", competition):
            sources.append(("NBA official video", "https://www.nba.com/watch/featured"))
        if sport == "darts" and re.search(r"\b(pdc|professional darts corporation|world darts championship)\b", competition):
            sources.append(("PDC official video library", "https://www.video.pdc.tv/videos"))
        if sport == "volleyball" and re.search(r"\b(vnl|volleyball nations league|volleyball world|fivb)\b", competition):
            sources.append(("Volleyball World video highlights", "https://www.volleyballworld.com/"))
        if sport == "athletics" and re.search(r"\b(world athletics|diamond league|world indoor|world relays)\b", competition):
            sources.append(("World Athletics videos and highlights", "https://worldathletics.org/videos"))
        return sources

    @staticmethod
    def _live_phase_detail(event):
        """Translate recognized in-play provider codes for the local UI; never affects feed status."""
        if (not isinstance(event, dict) or event.get("status_normalized") != "live"
                or event.get("live_state") != "live"):
            return ""
        sport = event.get("sport")
        code = event.get("status")
        if not isinstance(code, str):
            return ""
        code = code.strip().casefold()
        phases = {
            "football": {"1h": "First half", "ht": "Half-time", "2h": "Second half",
                         "et": "Extra time", "bt": "Break", "p": "Penalty phase", "pt": "Penalty phase"},
            "rugby": {"1h": "First half", "ht": "Half-time", "2h": "Second half",
                      "et": "Extra time", "bt": "Break", "pt": "Penalty phase"},
            "handball": {"1h": "First half", "ht": "Half-time", "2h": "Second half",
                          "et": "Extra time", "bt": "Break", "pt": "Penalty phase"},
            "ice_hockey": {"p1": "First period", "p2": "Second period", "p3": "Third period",
                            "ot": "Overtime", "pt": "Penalty phase", "bt": "Break"},
            "basketball": {"q1": "First quarter", "q2": "Second quarter", "q3": "Third quarter",
                           "q4": "Fourth quarter", "ot": "Overtime", "ht": "Half-time", "bt": "Break"},
            "american_football": {"q1": "First quarter", "q2": "Second quarter", "q3": "Third quarter",
                                  "q4": "Fourth quarter", "ot": "Overtime", "ht": "Half-time"},
            "aussie_rules": {"q1": "First quarter", "q2": "Second quarter", "q3": "Third quarter",
                             "q4": "Fourth quarter", "qt": "Quarter break", "ht": "Half-time", "bt": "Break"},
            "volleyball": {"s1": "Set 1", "s2": "Set 2", "s3": "Set 3", "s4": "Set 4", "s5": "Set 5"},
            "mma": {"in": "In progress", "eor": "End of round"},
        }
        if sport == "baseball" and code.startswith("in") and code[2:].isdigit():
            inning = int(code[2:])
            label = "Inning %d" % inning if 1 <= inning <= 20 else None
        else:
            label = phases.get(sport, {}).get(code)
        return "Live phase · " + label if label else ""

    @staticmethod
    def _venue_fact_sources(event, field):
        labels = {
            "api_sports": "API-Sports", "football_data": "football-data.org",
            "openligadb": "OpenLigaDB", "thesportsdb": "TheSportsDB",
        }
        raw = event.get(field + "_source_ids")
        if not isinstance(raw, list):
            raw = [event.get("source_id")]
        return sorted({labels.get(source, source) for source in raw if isinstance(source, str) and source})

    @staticmethod
    def _tennis_match_detail(event):
        if event.get("sport") != "tennis" or not isinstance(event.get("tennis_detail"), dict):
            return ""
        detail = event["tennis_detail"]
        items = []
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        player_stats = detail.get("player_stats")
        has_player_stats = isinstance(player_stats, list) and len(player_stats) == 2 and any(
            isinstance(stats, dict) and stats for stats in player_stats)
        score = detail.get("set_score")
        if isinstance(score, str) and len(score) <= 80 and re.fullmatch(
                r"\d{1,2}-\d{1,2}(?:\(\d{1,2}\))?(?:,\d{1,2}-\d{1,2}(?:\(\d{1,2}\))?){0,4}", score):
            pair_label = " (%s / %s)" % (participants[0], participants[1]) \
                if has_player_stats and len(participants) == 2 else ""
            items.append("Sets%s " % pair_label + score.replace("-", "–").replace(",", ", "))
        points = detail.get("game_points")
        if isinstance(points, str) and re.fullmatch(r"(?:0|15|30|40|A)-(?:0|15|30|40|A)", points):
            pair_label = " (%s / %s)" % (participants[0], participants[1]) \
                if has_player_stats and len(participants) == 2 else ""
            items.append("Current game%s " % pair_label + points.replace("-", "–"))
        server = detail.get("server")
        if isinstance(server, int) and not isinstance(server, bool) and server in (1, 2) \
                and isinstance(participants, list) and len(participants) == 2 and participants[server - 1]:
            items.append("Serving: " + str(participants[server - 1]))
        for field, label in (("surface", "Surface"), ("level", "Tournament level"),
                             ("tournament_country", "Tournament country")):
            value = detail.get(field)
            if isinstance(value, str) and value.strip():
                items.append(label + " " + value.strip()[:60])
        player_ids = detail.get("player_ids")
        stat_labels = (("aces", "aces"), ("double_faults", "double faults"),
                       ("win_1st_serve", "first-serve points won"),
                       ("break_point_conversions", "break points"))
        if isinstance(player_stats, list) and len(player_stats) == 2 and len(participants) == 2:
            for index, stats in enumerate(player_stats):
                if not isinstance(stats, dict):
                    continue
                fragments = []
                for key, label in stat_labels:
                    value = stats.get(key)
                    if not isinstance(value, str) or len(value) > 12:
                        continue
                    if key == "break_point_conversions":
                        match = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})", value)
                        valid = bool(match and int(match.group(1)) <= int(match.group(2)))
                    else:
                        match = re.fullmatch(r"([0-9]{1,3}(?:\.[0-9]{1,2})?)%?", value)
                        valid = bool(match and float(match.group(1)) <= 100)
                    if valid:
                        fragments.append(label + " " + value)
                if fragments:
                    name = str(participants[index])
                    identity = player_ids[index] if isinstance(player_ids, list) and len(player_ids) == 2 else None
                    if isinstance(identity, str) and re.fullmatch(r"tennis_api:[1-9][0-9]{0,11}", identity):
                        name += " [Tennis API-local ID " + identity.split(":", 1)[1] + "]"
                    items.append(name + " · " + ", ".join(fragments))
        return "Tennis · " + " · ".join(items) if items else ""

    @staticmethod
    def _basketball_match_detail(event):
        """Render quarter scores already present in the API-Sports games response, locally only."""
        if event.get("sport") != "basketball" or not isinstance(event.get("basketball_detail"), dict):
            return ""
        scores = event["basketball_detail"].get("period_scores")
        if not isinstance(scores, dict):
            return ""
        labels = (("quarter_1", "Q1"), ("quarter_2", "Q2"), ("quarter_3", "Q3"),
                  ("quarter_4", "Q4"), ("over_time", "OT"))
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        items = []
        for key, label in labels:
            pair = scores.get(key)
            if isinstance(pair, list) and len(pair) == 2 and all(
                    isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 999 for value in pair):
                items.append("%s %d–%d (%s / %s)" % (label, pair[0], pair[1], participants[0], participants[1])
                             if len(participants) == 2 else "%s %d–%d" % (label, pair[0], pair[1]))
        return "Basketball periods · " + " · ".join(items) if items else ""

    @staticmethod
    def _american_football_match_detail(event):
        """Render quarter/overtime scores already present in API-Sports' games response, locally only."""
        if event.get("sport") != "american_football" or not isinstance(event.get("american_football_detail"), dict):
            return ""
        scores = event["american_football_detail"].get("period_scores")
        if not isinstance(scores, dict):
            return ""
        labels = (("quarter_1", "Q1"), ("quarter_2", "Q2"), ("quarter_3", "Q3"),
                  ("quarter_4", "Q4"), ("overtime", "OT"))
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        items = []
        for key, label in labels:
            pair = scores.get(key)
            if isinstance(pair, list) and len(pair) == 2 and all(
                    isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 999 for value in pair):
                items.append("%s %d–%d (%s / %s)" % (label, pair[0], pair[1], participants[0], participants[1])
                             if len(participants) == 2 else "%s %d–%d" % (label, pair[0], pair[1]))
        return "American football periods · " + " · ".join(items) if items else ""

    @staticmethod
    def _baseball_match_detail(event):
        """Render inning runs plus hits/errors already included in API-Sports games, locally only."""
        if event.get("sport") != "baseball" or not isinstance(event.get("baseball_detail"), dict):
            return ""
        detail = event["baseball_detail"]
        items = []
        stats = detail.get("team_stats") if isinstance(detail.get("team_stats"), dict) else {}
        home = stats.get("home") if isinstance(stats.get("home"), dict) else {}
        away = stats.get("away") if isinstance(stats.get("away"), dict) else {}
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        for field, label in (("hits", "Hits"), ("errors", "Errors")):
            pair = (home.get(field), away.get(field))
            values = [value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 else None
                      for value in pair]
            if any(value is not None for value in values):
                first, second = "—" if values[0] is None else values[0], "—" if values[1] is None else values[1]
                items.append("%s %s–%s (%s / %s)" % (label, first, second, participants[0], participants[1])
                             if len(participants) == 2 else "%s %s–%s" % (label, first, second))
        innings = detail.get("innings") if isinstance(detail.get("innings"), list) else []
        inning_items = []
        for row in innings[:21]:
            if not isinstance(row, dict):
                continue
            label = str(row.get("inning", "")).strip().lower()
            if not (label == "extra" or label.isdigit() and len(label) <= 2 and 1 <= int(label) <= 20):
                continue
            pair = row.get("runs")
            if not isinstance(pair, list) or len(pair) != 2:
                continue
            values = [value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 else None
                      for value in pair]
            if all(value is None for value in values):
                continue
            first, second = "—" if values[0] is None else values[0], "—" if values[1] is None else values[1]
            inning_label = "Extra" if label == "extra" else "Inn. " + label
            inning_items.append("%s: %s–%s (%s / %s)" % (inning_label, first, second, participants[0], participants[1])
                                if len(participants) == 2 else "%s: %s–%s" % (inning_label, first, second))
        if inning_items:
            items.append("Runs by inning " + ", ".join(inning_items))
        return "Baseball · " + " · ".join(items) if items else ""

    @staticmethod
    def _local_standings_summary(event, standings_docs):
        """Link a football event to a current table by exact competition and unique normalized team names."""
        if event.get("sport") != "football" or not event.get("competition_id") or not standings_docs:
            return ""
        document = next((doc for doc in standings_docs
                         if doc.get("competition_id") == event.get("competition_id")), None)
        participants = event.get("participants")
        if not document or not isinstance(participants, list) or len(participants) != 2:
            return ""
        rows = [row for group in document.get("groups", []) if isinstance(group, dict)
                for row in group.get("rows", []) if isinstance(row, dict)]
        positions = []
        forms = []
        for participant in participants:
            key = metadata.participant_key(str(participant or ""))
            matches = [row for row in rows if key and metadata.participant_key(str(row.get("participant") or "")) == key]
            if len(matches) != 1:
                return ""
            row = matches[0]
            position, points = row.get("position"), row.get("points")
            if not isinstance(position, int) or not isinstance(points, int):
                return ""
            suffix = "th" if 10 <= position % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(position % 10, "th")
            positions.append("%s %d%s (%d pts)" % (participant, position, suffix, points))
            form = row.get("form")
            if isinstance(form, str) and re.fullmatch(r"[WDL]{1,10}", form):
                recent = form[-5:]
                forms.append("%s %s" % (participant, " ".join(recent)))
        quality = "" if document.get("table_complete") is True else ", partial table"
        context = "Table %s: %s vs %s" % (document.get("season", ""), positions[0], positions[1])
        if forms:
            context += "; Recent form (oldest to newest): " + " · ".join(forms)
        return "%s%s, updated %s" % (context, quality, when(document.get("observed_at")))

    def _cricket_scorecard(self, event):
        """Render compact CricketData innings scores only inside the local Home Assistant admin UI."""
        rows = event.get("cricket_scorecard")
        if event.get("sport") != "cricket" or not isinstance(rows, list) or not rows:
            return ""
        items = []
        for row in rows[:12]:
            if not isinstance(row, dict):
                continue
            label = row.get("inning") if isinstance(row.get("inning"), str) else "Innings"
            parts = []
            for key, shown in (("runs", "runs"), ("wickets", "wickets")):
                value = row.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    parts.append("%d %s" % (value, shown))
            overs = row.get("overs")
            if isinstance(overs, str) and re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", overs):
                parts.append("%s overs" % overs)
            if parts:
                items.append("<li>%s: %s</li>" % (e(label), e(" · ".join(parts))))
        if not items:
            return ""
        observed = when(event.get("cricket_scorecard_observed_at"))
        scope_note = (" Match-wide figures are repeated on each Test day." if event.get("cricket_scorecard_scope") == "match" else "")
        return ('<br><details><summary>Innings scores · CricketData (local only)</summary><ul>%s</ul>'
                '<small>Source update: %s · Compact summary only; no ball-by-ball or full scorecard.%s</small></details>') % (
                    "".join(items), e(observed), e(scope_note))

    @staticmethod
    def _football_match_detail(event):
        """Render detail already present in the football-data match-list payload; no follow-up request is made."""
        detail = event.get("football_detail")
        if event.get("sport") != "football" or not isinstance(detail, dict):
            return ""
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        identity_warning = False

        def fixture_team(label):
            if not isinstance(label, str) or not label.strip() or len(participants) != 2:
                return None
            key = metadata.participant_key(label)
            matches = [name for name in participants if isinstance(name, str) and key
                       and metadata.participant_key(name) == key]
            return matches[0] if len(matches) == 1 else None

        score_period_labels = (("half_time", "Half-time"), ("full_time", "Full-time"),
                               ("extra_time", "Extra time"), ("penalties", "Penalties"))
        participants = event.get("participants") if isinstance(event.get("participants"), list) else []
        score_periods = detail.get("score_periods") if isinstance(detail.get("score_periods"), dict) else {}
        score_lines = []
        for field, label in score_period_labels:
            pair = score_periods.get(field)
            if isinstance(pair, list) and len(pair) == 2 and all(
                    isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 for value in pair):
                score_lines.append("%s %d–%d (%s / %s)" % (label, pair[0], pair[1], participants[0], participants[1])
                                   if len(participants) == 2 else "%s %d–%d" % (label, pair[0], pair[1]))
        duration_labels = {"REGULAR": "Regular time", "EXTRA_TIME": "Extra time", "PENALTY_SHOOTOUT": "Penalty shootout"}
        duration = duration_labels.get(detail.get("duration"))
        facts = []
        clock = detail.get("match_clock") if isinstance(detail.get("match_clock"), dict) else {}
        minute = clock.get("minute")
        if isinstance(minute, int) and not isinstance(minute, bool) and 0 <= minute <= 150:
            injury = clock.get("injury_time")
            clock_label = str(minute) + ("+%d" % injury if isinstance(injury, int) and not isinstance(injury, bool)
                                           and 1 <= injury <= 30 else "") + "′"
            facts.append("Match clock " + clock_label)
        attendance = detail.get("attendance")
        if isinstance(attendance, int) and not isinstance(attendance, bool) and 0 <= attendance <= 250_000:
            facts.append("Attendance " + format(attendance, ","))
        officials = []
        for official in detail.get("referees", [])[:10] if isinstance(detail.get("referees"), list) else []:
            if not isinstance(official, dict):
                continue
            name, role = official.get("name"), official.get("role")
            if isinstance(name, str) and name.strip() and isinstance(role, str) and re.fullmatch(r"[A-Z0-9_]{1,40}", role):
                officials.append((role.replace("_", " ").title(), name.strip()[:100]))
        timeline = []
        player_contributions = {}

        def record_person(person, person_id, kind, team_name):
            if not isinstance(person, str) or not person.strip() or not isinstance(person_id, str) \
                    or not re.fullmatch(r"[1-9][0-9]{0,15}", person_id):
                return
            entry = player_contributions.setdefault(person_id, {"name": person.strip()[:100], "teams": set(),
                                                                  "goals": 0, "assists": 0, "cards": 0,
                                                                  "sub_on": 0, "sub_off": 0})
            team = fixture_team(team_name) if team_name else None
            if team:
                entry["teams"].add(team)
            entry[kind] += 1

        for item in detail.get("timeline", [])[:100] if isinstance(detail.get("timeline"), list) else []:
            if not isinstance(item, dict):
                continue
            minute = item.get("minute")
            minute_label = ("%d%s′" % (minute, "+%d" % item["extra_minute"] if isinstance(item.get("extra_minute"), int)
                                         and not isinstance(item.get("extra_minute"), bool) and item["extra_minute"] else "")
                            if isinstance(minute, int) and not isinstance(minute, bool) else "")
            kind = item.get("kind")
            if kind == "goal":
                text = "Goal: " + (item.get("player") or "")
                record_person(item.get("player"), item.get("player_id"), "goals", item.get("team"))
                if item.get("detail") and item["detail"] != "REGULAR":
                    text += " · " + item["detail"].replace("_", " ").title()
                if item.get("assist"):
                    text += " (assist: " + item["assist"] + ")"
                    record_person(item.get("assist"), item.get("assist_id"), "assists", item.get("team"))
            elif kind == "booking":
                text = (item.get("detail") or "Card").replace("_", " ").title() + ": " + (item.get("player") or "")
                record_person(item.get("player"), item.get("player_id"), "cards", item.get("team"))
            elif kind == "substitution":
                text = "Substitution: %s → %s" % (item.get("player_out") or "", item.get("player_in") or "")
                record_person(item.get("player_in"), item.get("player_in_id"), "sub_on", item.get("team"))
                record_person(item.get("player_out"), item.get("player_out_id"), "sub_off", item.get("team"))
            else:
                continue
            reported_team = item.get("team")
            if reported_team:
                resolved_team = fixture_team(reported_team)
                if resolved_team:
                    text += " · " + resolved_team
                else:
                    identity_warning = True
            if isinstance(item.get("score"), str) and re.fullmatch(r"\d{1,2}–\d{1,2}", item["score"]):
                text += " · " + item["score"]
            timeline.append("<li>%s%s</li>" % (e(minute_label), (" · " if minute_label else "") + e(text)))
        teams = []
        for side in detail.get("teams", [])[:2] if isinstance(detail.get("teams"), list) else []:
            if not isinstance(side, dict):
                continue
            reported_name = side.get("name")
            if isinstance(reported_name, str) and reported_name.strip():
                label = fixture_team(reported_name)
                if not label:
                    identity_warning = True
                    continue
            elif len(participants) == 2 and side.get("side") in ("home", "away"):
                label = participants[0 if side["side"] == "home" else 1]
            else:
                identity_warning = True
                continue
            players = []
            for field, title in (("starters", "Starting XI"), ("bench", "Bench")):
                entries = side.get(field) if isinstance(side.get(field), list) else []
                names = []
                for player in entries[:30]:
                    if not isinstance(player, dict) or not isinstance(player.get("name"), str):
                        continue
                    value = player["name"]
                    if isinstance(player.get("shirt"), int) and not isinstance(player.get("shirt"), bool):
                        value = "%d. %s" % (player["shirt"], value)
                    if isinstance(player.get("position"), str) and player["position"]:
                        value += " · " + player["position"]
                    person_id = player.get("provider_person_id")
                    if isinstance(person_id, str) and re.fullmatch(r"[1-9][0-9]{0,15}", person_id):
                        value += " · football-data ID " + person_id
                    names.append(e(value))
                if names:
                    players.append("<small><b>%s</b>: %s</small>" % (e(title), ", ".join(names)))
            meta = []
            for field, title in (("formation", "Formation"), ("coach", "Coach")):
                if isinstance(side.get(field), str) and side[field]:
                    meta.append("%s %s" % (title, e(side[field])))
            if players or meta:
                teams.append("<p><b>%s</b>%s%s</p>" % (
                    e(label), " · " + " · ".join(meta) if meta else "", "<br>".join(players)))
        if player_contributions:
            player_rows = []
            for person_id, item in sorted(player_contributions.items(), key=lambda pair: pair[1]["name"].casefold()):
                team = next(iter(item["teams"])) if len(item["teams"]) == 1 else "Team not uniquely resolved"
                player_rows.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td></tr>" % (
                    e(item["name"]), e(person_id), e(team), item["goals"], item["assists"], item["cards"],
                    item["sub_on"], item["sub_off"]))
            teams.append('<details><summary>Identified player contributions · football-data.org</summary>'
                         '<table><tr><th>Player</th><th>Provider ID</th><th>Fixture team</th><th>Goals</th>'
                         '<th>Assists</th><th>Cards</th><th>Subbed on</th><th>Subbed off</th></tr>%s</table>'
                         '<small>IDs are specific to football-data.org, not universal player identities.</small></details>'
                         % "".join(player_rows))
        if not timeline and not teams and not score_lines and not facts and not officials:
            return ""
        parts = []
        if facts:
            parts.append("<p>%s</p>" % e(" · ".join(facts)))
        if officials:
            parts.append("<p>%s</p>" % e(" · ".join("%s: %s" % item for item in officials)))
        if identity_warning:
            parts.append('<p class="help">A provider team label did not resolve uniquely to this fixture; that team attribution was hidden.</p>')
        if score_lines:
            score_summary = " · ".join(score_lines)
            if duration:
                score_summary += " · " + duration
            parts.append("<p>%s</p>" % e(score_summary))
        if timeline:
            parts.append("<ul>%s</ul>" % "".join(timeline))
        parts.extend(teams)
        source_labels = {"football_data": "football-data.org", "api_sports": "API-Sports",
                         "openligadb": "OpenLigaDB"}
        score_sources = event.get("football_score_sources") if isinstance(event.get("football_score_sources"), list) else []
        other_sources = event.get("football_other_detail_sources") if isinstance(event.get("football_other_detail_sources"), list) else []
        source_ids = set(score_sources) | set(other_sources)
        if not source_ids and isinstance(event.get("source_id"), str):
            source_ids.add(event["source_id"])
        sources = sorted(source_labels.get(source, source) for source in source_ids if isinstance(source, str))
        source_text = ", ".join(sources) if sources else "provider"
        return '<br><details><summary>Match detail · %s (local only)</summary>%s</details>' % (e(source_text), "".join(parts))

    def today(self, query=None):
        snapshot = self.store.snapshot("today")
        day = snapshot["data"] if snapshot else {}
        now = datetime.now(timezone.utc)
        body = '<h2>Live action today</h2><p>Fixtures, races and sessions for the UK day. Live estimates update when you open this page. Channel suggestions are unverified.</p>'
        if day.get("date") and day["date"] != now.astimezone(LONDON).date().isoformat():
            return body + '<p class="warn">The saved schedule is for %s. Refresh sports to update today’s list.</p>' % e(day["date"])
        if not day.get("count"):
            return body + '<section class="card"><p>No events collected for today yet. Enable sources and run a refresh.</p></section>'
        live_count = sum(linking.live_state(event, now) in ("live", "live_probable")
                         for group in day.get("sports", []) for category in group.get("categories", [])
                         for event in category.get("events", []))
        body += '<p class="sub">%s · %s events · %s live or probably live · collected %s</p>' % (
            e(day.get("date")), e(day.get("count")), e(live_count), e(when(day.get("generated_at"), now)))
        groups = day.get("sports", [])
        sport = (query or {}).get("sport", "")
        if sport not in {group["sport"] for group in groups}:
            sport = ""
        options = "".join('<option value="%s"%s>%s</option>' % (
            e(group["sport"]), " selected" if group["sport"] == sport else "", e(group["label"]))
            for group in groups)
        body += ('<form method="get"><input type="hidden" name="page" value="today">'
                 '<label for="today-sport">Sport</label><select id="today-sport" name="sport">'
                 '<option value="">All sports</option>%s</select><button type="submit">Filter</button></form>') % options

        featured = [event for event in day.get("featured", []) if not sport or event.get("sport") == sport]
        if featured:
            body += '<section class="card" style="margin-bottom:14px"><h3>Featured: England, home nations &amp; PPV</h3>'
            body += self._today_rows(featured, now) + '</section>'
        for group in groups:
            if sport and group["sport"] != sport:
                continue
            body += '<section class="card" style="margin-bottom:14px"><h3>%s <span class="pill">%s</span></h3>' % (
                e(group["label"]), e(group["count"]))
            for category in group["categories"]:
                label = "Other competitions" if category["id"] == group["sport"] + ".other" else category["label"]
                body += '<p><strong>%s</strong> <small>(%s)</small></p>%s' % (
                    e(label), e(category["count"]), self._today_rows(category["events"], now))
            body += '</section>'
        return body

    def _today_rows(self, events, now):
        events = [dict(event, live_state=linking.live_state(event, now)) for event in events]
        table_head = '<table><tr><th>UK time</th><th>Category</th><th>Event</th><th>Channel</th></tr>'
        closed = {"finished", "probably_finished", "postponed", "cancelled"}
        live = {"live", "live_probable"}
        active = sorted((event for event in events if event.get("live_state") not in closed),
                        key=lambda event: event.get("live_state") not in live)
        ended = [event for event in events if event.get("live_state") in closed]
        body = ""
        for rows, collapsed in ((active, False), (ended, True)):
            if not rows:
                continue
            if collapsed:
                body += '<details><summary>Finished, postponed or cancelled (%s)</summary>' % e(len(rows))
            body += table_head + ''.join(self._event_row(event, "%H:%M") for event in rows[:60]) + '</table>'
            if len(rows) > 60:
                body += '<p class="help">Showing 60 of %s events. See <a href="?page=events">Sports events</a> for more.</p>' % e(len(rows))
            if collapsed:
                body += '</details>'
        return body

    @staticmethod
    def _event_day(event):
        try:
            return datetime.fromisoformat(event["start_utc"]).astimezone(LONDON).date().isoformat()
        except (KeyError, TypeError, ValueError):
            return ""

    @staticmethod
    def _event_sources(event):
        raw = event.get("sources") if isinstance(event.get("sources"), list) else [event.get("source_id")]
        return {source for source in raw if isinstance(source, str) and source}

    @staticmethod
    def _event_has_detail(event, field):
        """Check normalized local fields only; do not infer detail from a provider or competition label."""
        if field == "participants":
            participants = event.get("participants")
            return isinstance(participants, list) and any(
                isinstance(name, str) and name.strip() and name.strip().casefold() not in ("tbc", "tbd", "unknown")
                for name in participants)
        if field == "score_detail":
            football = event.get("football_detail")
            if isinstance(football, dict) and football.get("score_periods"):
                return True
            for key in ("basketball_detail", "american_football_detail"):
                detail = event.get(key)
                if isinstance(detail, dict) and detail.get("period_scores"):
                    return True
            tennis = event.get("tennis_detail")
            if isinstance(tennis, dict) and isinstance(tennis.get("set_score"), str) and tennis["set_score"].strip():
                return True
            baseball = event.get("baseball_detail")
            return (isinstance(event.get("cricket_scorecard"), list) and bool(event["cricket_scorecard"])) \
                or (isinstance(baseball, dict) and bool(baseball.get("innings")))
        if field == "venue":
            return isinstance(event.get("venue"), str) and bool(event["venue"].strip())
        if field == "venue_city":
            return isinstance(event.get("venue_city"), str) and bool(event["venue_city"].strip())
        if field == "venue_capacity":
            value = event.get("venue_capacity")
            return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 2_000_000
        if field == "competition_context":
            return any(isinstance(event.get(key), str) and event[key].strip()
                       for key in ("season", "round", "stage", "session", "session_label"))
        if field == "sport_detail":
            return any(isinstance(event.get(key), dict) and bool(event[key])
                       for key in ("football_detail", "basketball_detail", "american_football_detail", "tennis_detail",
                                   "baseball_detail")) \
                or (isinstance(event.get("cricket_scorecard"), list) and bool(event["cricket_scorecard"]))
        return True

    def events(self, query=None):
        query = query or {}
        snapshot = self.store.snapshot("sports")
        data = snapshot["data"] if snapshot else {}
        events = data.get("events", [])
        standings_docs = standings.documents(self.store, self.store.config())
        sport, category, text = query.get("sport", ""), query.get("category", ""), query.get("q", "").casefold()
        source = query.get("source", "")
        gap = query.get("gap", "")
        link_gap = query.get("link_gap", "")
        link_gap_labels = {
            "fixture_inactive": "Postponed or cancelled",
            "fixture_title_unmatched": "Fixture title unmatched",
            "matching_channel_unmapped": "Matching channel unmapped",
            "no_guide_data": "No saved guide data",
            "outside_guide_dates": "Outside available guide dates",
            "no_recognised_guide_slot": "No recognised guide slot",
            "time_unconfirmed": "Fixture time unconfirmed",
            "unknown": "Unknown gap reason",
        }
        if link_gap not in link_gap_labels:
            link_gap = ""
        detail_gaps = {
            "participants": "Named participants", "score_detail": "Sport-specific score detail",
            "venue": "Venue name", "venue_city": "Venue city", "venue_capacity": "Venue capacity",
            "competition_context": "Season, round or session", "sport_detail": "Sport-specific detail",
        }
        if gap not in detail_gaps:
            gap = ""
        with_guide = query.get("guide") == "1"
        uk_date = query.get("date", "")
        try:
            uk_date = date.fromisoformat(uk_date).isoformat()
        except ValueError:
            uk_date = ""
        sports_present = sorted({ev.get("sport", "") for ev in events}, key=taxonomy.sport_order)
        sources_present = sorted({source_id for ev in events for source_id in self._event_sources(ev)})
        categories_present = sorted({(ev.get("category_id", ""),
                                      "Other competitions" if ev.get("category_id") == ev.get("sport", "") + ".other"
                                      else ev.get("category_label", "")) for ev in events
                                     if not sport or ev.get("sport") == sport}, key=lambda c: c[1])
        shown = [ev for ev in events if (not sport or ev.get("sport") == sport)
                 and (not category or ev.get("category_id") == category)
                 and (not source or source in self._event_sources(ev))
                 and (not gap or not self._event_has_detail(ev, gap))
                 and (not uk_date or self._event_day(ev) == uk_date)
                 and (not with_guide or link_gap or ev.get("broadcast_candidates") or ev.get("broadcast_verified"))
                 and (not link_gap or (not ev.get("broadcast_candidates") and not ev.get("broadcast_verified")
                                       and (ev.get("broadcast_gap") or "unknown") == link_gap))
                 and (not text or text in ("%s %s %s" % (ev.get("title", ""), ev.get("competition", ""), " ".join(ev.get("participants") or []))).casefold())]
        body = '<h2>Sporting events</h2><p>Independent sports fixtures, races and sessions for the next eight UK days, de-duplicated across sources. Open an EPG match to see the service, region, guide start time and source.</p>'
        filters = '<form method="get"><input type="hidden" name="page" value="events"><div class="formrow"><div><label for="f-sport">Sport</label><select id="f-sport" name="sport"><option value="">All sports</option>%s</select></div><div><label for="f-cat">Competition</label><select id="f-cat" name="category"><option value="">All competitions</option>%s</select></div><div><label for="f-source">Contributing source</label><select id="f-source" name="source"><option value="">All sources</option>%s</select></div><div><label for="f-gap">Missing detail</label><select id="f-gap" name="gap"><option value="">All detail states</option>%s</select></div><div><label for="f-link-gap">Broadcast-link gap</label><select id="f-link-gap" name="link_gap"><option value="">All channel states</option>%s</select></div><div><label for="f-q">Team or competition</label><input id="f-q" type="text" name="q" value="%s" placeholder="e.g. England, Arsenal, Six Nations"></div><div><label for="f-date">UK date</label><input id="f-date" name="date" type="date" value="%s"></div><label><input type="checkbox" name="guide" value="1"%s> With channel information</label><button type="submit">Filter</button></div></form>' % (
            "".join('<option value="%s" %s>%s</option>' % (e(s), "selected" if s == sport else "", e(taxonomy.SPORTS.get(s, ("Other",))[0])) for s in sports_present),
            "".join('<option value="%s" %s>%s</option>' % (e(c), "selected" if c == category else "", e(label)) for c, label in categories_present),
            "".join('<option value="%s" %s>%s</option>' % (e(s), "selected" if s == source else "",
                     e(providers.SPORTS.get(s, (s.replace("_", " ").title(),))[0])) for s in sources_present),
            "".join('<option value="%s" %s>%s</option>' % (e(key), "selected" if key == gap else "", e(label))
                    for key, label in detail_gaps.items()),
            "".join('<option value="%s" %s>%s</option>' % (e(key), "selected" if key == link_gap else "", e(label))
                    for key, label in link_gap_labels.items()),
            e(query.get("q", "")), e(uk_date), " checked" if with_guide and not link_gap else "")
        contributions = [row for row in data.get("sources", []) if "window_fixtures" in row]
        if contributions:
            body += '<details class="card"><summary>Fixture contribution by source</summary><p class="help">Counts are for the full eight-day window after de-duplication. Exclusive fixtures were supplied by just one source.</p>'
            body += '<table><tr><th>Source</th><th>Fixtures</th><th>Exclusive fixtures</th></tr>'
            for row in sorted(contributions, key=lambda row: (-row["exclusive_fixtures"], -row["window_fixtures"], row["id"])):
                name = row["id"]
                body += '<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                    e(providers.SPORTS.get(name, (name,))[0]), e(row["window_fixtures"]), e(row["exclusive_fixtures"]))
            body += '</table></details>'
        body += self._local_broadcast_video_coverage(events)
        body += self._local_detail_coverage(events, data.get("sources", []))
        body += '<p class="help">The Missing detail and Contributing source filters below apply to the event list. Coverage above remains the full local snapshot; a source-filtered gap means no contributing source supplied that field on the merged event row.</p>'
        competition_groups = {}
        for event in shown:
            identity = event.get("category_id") or (str(event.get("sport") or "") + ":" + str(event.get("competition") or ""))
            item = competition_groups.setdefault(identity, {"label": event.get("category_label") or event.get("competition") or "Other",
                                                                "count": 0, "days": set(), "sources": set()})
            item["count"] += 1
            day = self._event_day(event)
            if day:
                item["days"].add(day)
            item["sources"].update(self._event_sources(event))
        if competition_groups:
            category_ids_present = {event.get("category_id") for event in shown if event.get("category_id")}
            summary = []
            for identity, item in sorted(competition_groups.items(), key=lambda pair: (-pair[1]["count"], pair[1]["label"].casefold()))[:30]:
                category_id = identity if identity in category_ids_present else ""
                params = urllib.parse.urlencode({"page": "events", "sport": sport, "category": category_id,
                    "source": source, "gap": gap, "q": query.get("q", ""), "date": uk_date})
                if with_guide:
                    params += "&guide=1"
                date_range = (min(item["days"]) + " – " + max(item["days"])) if item["days"] else "Date unavailable"
                label = '<a href="?%s">%s</a>' % (e(params), e(item["label"])) if category_id else e(item["label"])
                summary.append('<tr><td>%s</td><td>%d</td><td>%s</td><td>%d</td></tr>' %
                    (label, item["count"], e(date_range), len(item["sources"])))
            body += '<details class="card" style="margin-bottom:14px"><summary>Competition overview · %d groups in current filters</summary><p class="help">Groups use SLI competition categories and show only the current local event snapshot. Select a row to filter the list.</p><table><tr><th>Competition</th><th>Events</th><th>UK date range</th><th>Sources</th></tr>%s</table>%s</details>' % (
                len(competition_groups), "".join(summary),
                '<p class="help">Showing the first 30 groups by event count.</p>' if len(competition_groups) > 30 else "")
        body += '<section class="card">%s<h3>%s of %s events</h3><p class="help">%s · Data is private on this Home Assistant instance.</p>' % (
            filters, e(len(shown)), e(len(events)), e(snapshot["updated_at"] if snapshot else "No sporting snapshot yet"))
        body += '<table><tr><th>UK start time</th><th>Category and competition</th><th>Event and sources</th><th>Channel</th></tr>'
        page_size = 50
        page_count = max(1, (len(shown) + page_size - 1) // page_size)
        try:
            page = max(1, min(int(query.get("p", "1")), page_count))
        except ValueError:
            page = 1
        start = (page - 1) * page_size
        body += ''.join(self._event_row(ev, show_sport=True, standings_docs=standings_docs)
                        for ev in shown[start:start + page_size]) + '</table>'
        if page_count > 1:
            links = []
            for target, label in ((page - 1, "Previous"), (page + 1, "Next")):
                if 1 <= target <= page_count:
                    params = urllib.parse.urlencode({"page": "events", "sport": sport, "category": category,
                                                     "source": source, "gap": gap, "q": query.get("q", ""),
                                                     "date": uk_date, "p": target})
                    if with_guide:
                        params += "&guide=1"
                    links.append('<a href="?%s">%s</a>' % (e(params), label))
            body += '<p class="help">Page %d of %d · %s</p>' % (page, page_count, " · ".join(links))
        if not events:
            body += '<p>No events have been collected yet. Configure sources and run a refresh.</p>'
        elif not shown:
            body += '<p>No events match this filter.</p>'
        return body + '</section>'

    def _dictionary_card(self, config):
        """Opt-in public-domain channel dictionary (iptv-org database) for UK and Europe."""
        enabled = bool(config.get("dictionary", {}).get("iptvorg"))
        snapshot = self.store.snapshot("channel-dictionary")
        meta = (snapshot or {}).get("data", {}).get("meta", {}) if snapshot else {}
        scope = " + ".join(["UK and Europe"] + [dictionary.REGIONS[k][0] for k in meta.get("regions", [])
                                                 if k in dictionary.REGIONS])
        status = ("Last checked %s · %s channels and %s feeds for %s" % (
            e(when(meta.get("checked_at"))), e(meta.get("channels", "?")), e(meta.get("feeds", "?")), e(scope))
                  if meta.get("checked_at") else "Not downloaded yet; it is fetched with the next EPG refresh after enabling.")
        form = ('<label><input type="checkbox" name="iptvorg" value="on" %s> Use the iptv-org channel database '
                '(public domain; about 3 MB once a day from raw.githubusercontent.com)</label>'
                '<p class="help">Extra regions, only for channels you actually have from those regions. Each one makes '
                'the published dictionary larger for every TV (all six together take it from about 3 MB to about '
                '9 MB). They take effect at the next EPG refresh.</p>%s'
                '<button type="submit">Save channel dictionary</button>') % (
            "checked" if enabled else "",
            "".join('<label><input type="checkbox" name="%s" value="on" %s> %s</label>' % (
                key, "checked" if config.get("dictionary", {}).get(key) else "", e(label))
                for key, (label, _countries) in dictionary.REGIONS.items()))
        return ('</div><section class="card" style="margin-top:16px"><h3>Channel identity dictionary</h3>'
                '<p>Matches channel names, alternative names, regional/HD/+1 feeds, rebrands and closures to standard '
                'channel ids used by many guides, within each channel\'s country. B1G uses it to find the right guide for '
                'channels without a matching guide id, and to describe channels that no guide carries. Ambiguous names '
                'are never applied automatically.</p><p class="sub">%s</p>%s</section><div class="grid">') % (
            status, self._form("dictionary", form))

    def _identity_card(self):
        """Schedule-based channel identity across guides: results and the owner review queue."""
        snapshot = self.store.snapshot("channel-identity")
        if not snapshot:
            return ('<section class="card" style="margin-bottom:14px"><h3>Channel identity across guides</h3>'
                    '<p class="help">Built after the next EPG refresh. Channels that show the same programmes at the '
                    'same times in different guides are linked, so B1G can use another guide\'s data for the same channel.</p></section>')
        report = snapshot["data"].get("report", {})
        document = snapshot["data"].get("document", {})
        stats = report.get("stats", {})
        body = ('<section class="card" style="margin-bottom:14px"><h3>Channel identity across guides</h3>'
                '<p class="sub">Updated %s · %s guides · %s channels compared · <strong>%s services linked</strong> '
                '(%s guide channels) · %s timeshift (+1/+2) links · %s pairs for review</p>') % (
            e(when(snapshot.get("updated_at"))), e(stats.get("guides", 0)), e(stats.get("channels_fingerprinted", 0)),
            e(stats.get("clusters", 0)), e(stats.get("linked_channels", 0)), e(stats.get("timeshifts", 0)),
            e(stats.get("suggestions", 0)))
        body += ('<p class="help">Linked only when names agree apart from decoration (HD, TV, prefixes) and schedules '
                 'agree; +1, Sports+, numbers, regions and languages are never merged. Only channel ids and names are '
                 'published (asset <code>identity</code>); programme data never leaves Home Assistant.</p>')
        linked = [c for c in document.get("channels", []) if len(c.get("members", [])) > 1]
        if linked:
            body += '<details><summary>Linked services (%d)</summary><table><tr><th>Service</th><th>Names in guides</th><th>Guides</th></tr>' % len(linked)
            for c in linked[:150]:
                body += '<tr><td><code>%s</code></td><td>%s</td><td>%s</td></tr>' % (
                    e(c["id"]), e(" / ".join(c.get("names", []))),
                    e(", ".join(sorted({m["source_id"] for m in c["members"]}))))
            body += '</table></details>'
        suggestions = report.get("suggestions", [])
        if suggestions:
            body += ('<details><summary>Needs your review (%d)</summary><p class="help">Same schedules, different names: '
                     'rebrands, aliases or sister channels. These are <strong>not</strong> linked automatically.</p>'
                     '<table><tr><th>Guide channel</th><th>Guide channel</th><th>Schedule agreement</th></tr>') % len(suggestions)
            for row in suggestions[:60]:
                body += '<tr><td>%s <small>(%s)</small></td><td>%s <small>(%s)</small></td><td>%d%%</td></tr>' % (
                    e(row.get("a_name")), e((row.get("a") or ["?"])[0]), e(row.get("b_name")),
                    e((row.get("b") or ["?"])[0]), round(100 * float(row.get("schedule_agreement", 0))))
            body += '</table></details>'
        return body + '</section>'

    def coverage_page(self, query):
        """Owner channel list (local only) against every guide: what is identified, what has a guide."""
        lineup = (self.store.snapshot(coverage.LINEUP_PRODUCT) or {}).get("data") or {}
        report = (self.store.snapshot(coverage.REPORT_PRODUCT) or {}).get("data") or {}
        status = self.store._get("coverage:status") or {}
        running = status.get("state") == "running"
        body = ('<section class="card"><h2>Channel coverage</h2><p>Import your provider\'s channel list to see, '
                'for every channel (entertainment, movies, kids, news, documentaries, music, sport …), whether it '
                'is identified and which guide carries it, and which guides to switch on. <b>The list stays on this '
                'Home Assistant</b>: it is never published or sent to GitHub, and stream addresses (which contain '
                'your provider login) are discarded while the file is read.</p>')
        upload = ('<label>M3U playlist or text file (one channel per line) <input type="file" name="lineup" '
                  'accept=".m3u,.m3u8,.txt,.csv" required></label><button type="submit">Import channel list</button>')
        body += ('<form method="post" enctype="multipart/form-data"><input type="hidden" name="csrf" value="%s">'
                 '<input type="hidden" name="action" value="lineup_upload">%s</form>') % (e(self.server.csrf), upload)
        if lineup.get("entries"):
            body += '<p class="sub">%d entries imported %s.</p>' % (len(lineup["entries"]), e(when(lineup.get("imported_at"))))
            body += self._form("coverage_survey", '<button type="submit"%s>Survey every guide</button>' % (
                " disabled" if running else ""), '<p class="help">Downloads each guide in the catalogue once '
                '(including those marked "verify"), keeps only channel names and counts, and never switches '
                'anything on. Allow 20-40 minutes and about 1 GB.</p>')
            body += self._form("coverage_rebuild", '<button type="submit"%s>Rebuild report</button>' % (
                " disabled" if running else ""))
            body += self._form("lineup_delete", '<button type="submit">Delete channel list</button>')
        if status:
            body += '<p class="sub">%s: %s (%s)</p>' % (e(status.get("state", "")), e(status.get("message", "")),
                                                         e(when(status.get("at"))))
        body += '</section>'
        if not report.get("rows"):
            return body
        totals = report["totals"]
        def pct(c, key):
            return "%.0f %%" % (100.0 * c.get(key, 0) / c["channels"]) if c.get("channels") else "–"
        def guide_pct(c):
            n = c.get("guide_enabled", 0) + c.get("guide_available", 0) + c.get("slot_from_name", 0)
            return "%.0f %%" % (100.0 * n / c["channels"]) if c.get("channels") else "–"
        def table(prefix, title):
            rows = sorted(((k[len(prefix):], v) for k, v in totals.items() if k.startswith(prefix)),
                          key=lambda kv: -kv[1]["channels"])
            html_rows = "".join('<tr><td>%s</td><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%d</td></tr>' % (
                e(name if name != "?" else "unknown"), v["channels"], pct(v, "identified"), pct(v, "guide_enabled"),
                guide_pct(v), v.get("ambiguous", 0)) for name, v in rows)
            return ('<section class="card"><h3>%s</h3><table><tr><th></th><th>Channels</th><th>Identified</th>'
                    '<th>Guide now</th><th>Guide possible</th><th>Ambiguous</th></tr>%s</table></section>') % (
                e(title), html_rows)
        overall = totals.get("*all", {})
        body += ('<section class="card"><h3>Overall</h3><p>%d linear and event channels: %s identified, %s with a guide '
                 'you have switched on, %s with a guide available. Built %s.</p>') % (
            overall.get("channels", 0), pct(overall, "identified"), pct(overall, "guide_enabled"), guide_pct(overall),
            e(when(report.get("built_at"))))
        if report.get("recommendations"):
            items = "".join("<li><b>%s</b> (%s): +%d channels</li>" % (
                e(r["source_id"]), e(providers.EPG.get(r["source_id"], ("", ""))[0]), r["adds_channels"])
                for r in report["recommendations"])
            body += "<p>Switch on these guides (Sources page), in this order, for the most new coverage:</p><ol>%s</ol>" % items
        if report.get("region_recommendations"):
            items = "".join("<li>%s: %d channels</li>" % (e(r["label"]), r["channels"])
                            for r in report["region_recommendations"])
            body += "<p>Dictionary regions to switch on (Sources page) to identify more channels:</p><ul>%s</ul>" % items
        if not report.get("dictionary"):
            body += '<p class="help">The channel dictionary is off: identification uses guide names only.</p>'
        body += '<p><a href="coverage.csv">Download the per-channel table (CSV)</a> — stays on your device.</p></section>'
        body += table("genre:", "By type of channel") + table("market:", "By market")
        return body + self._tv_comparison_card()

    def _tv_comparison_card(self):
        """Acceptance: B1G's per-channel export against SportsLiveInfo's result for the same channels (local only)."""
        comparison = (self.store.snapshot(coverage.COMPARISON_PRODUCT) or {}).get("data") or {}
        body = ('<section class="card"><h3>Compare with B1G</h3><p>On the TV, export B1G\'s per-channel result '
                '(same columns as the CSV above) and import it here. Each channel in your imported list is checked '
                'against what SportsLiveInfo computes from the same published feed. The file stays on this Home '
                'Assistant.</p>')
        upload = ('<label>B1G channel export (CSV) <input type="file" name="tv_export" accept=".csv" required></label>'
                  '<button type="submit">Compare</button>')
        body += ('<form method="post" enctype="multipart/form-data"><input type="hidden" name="csrf" value="%s">'
                 '<input type="hidden" name="action" value="tv_export_upload">%s</form>') % (e(self.server.csrf), upload)
        if not comparison.get("counts"):
            return body + '</section>'
        c = comparison["counts"]
        verdict = "passes" if comparison.get("passes") else "does not pass yet"
        agreement = comparison.get("identity_agreement")
        body += ('<p><b>Result: %s.</b> %d channels compared (%d in the export are not in your imported list). '
                 'Identity agreement %s on %d channels both identified (target 99 %%); %d identified only by '
                 'SportsLiveInfo, %d only by B1G. <b>Wrong region or +1: %d</b> (must be 0). Guide channel '
                 'acceptable for %d of %d. Type %d, market %d, genre %d agree. Built %s.</p>') % (
            e(verdict), c.get("compared", 0), c.get("not_in_list", 0),
            ("%.2f %%" % agreement) if agreement is not None else "–", c.get("identity_both", 0),
            c.get("identity_only_sli", 0), c.get("identity_only_tv", 0), c.get("serious", 0),
            c.get("guide_ok", 0), c.get("guide_checked", 0), c.get("kind_agree", 0), c.get("market_agree", 0),
            c.get("genre_agree", 0), e(when(comparison.get("built_at"))))
        rows = sorted(comparison.get("differences") or [], key=lambda d: (not d.get("serious"), d["field"]))
        if rows:
            body += ('<details><summary>%d differences (serious first)</summary><table><tr><th>Category</th>'
                     '<th>Channel</th><th>Field</th><th>SportsLiveInfo</th><th>B1G</th></tr>%s</table></details>') % (
                c.get("differences", 0), "".join(
                    '<tr><td>%s</td><td>%s%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                        e(d["category"]), "<b>!</b> " if d.get("serious") else "", e(d["name"]), e(d["field"]),
                        e(d["sli"]), e(d["tv"])) for d in rows))
        body += self._form("tv_export_delete", '<button type="submit">Delete B1G export</button>')
        return body + '</section>'

    def guide(self):
        body = '<h2>International EPG coverage</h2><p>Private guide analysis: distinguish a real 24-hour programme schedule from a feed that merely responds successfully. Canonical IDs are conservative hints; actual IPTV stream mapping remains local to B1G.</p>'
        epg = (self.store.snapshot("epg") or {}).get("data", {})
        summaries = epg.get("sources", [])
        rows = [row for row in summaries if "window_matches" in row]
        if rows:
            body += '<section class="card"><h3>Guide contribution</h3><p class="help">Fixture and channel pairs across today and the next seven UK dates. Exclusive means only this guide supplied that pair.</p>'
            body += '<table><tr><th>Guide</th><th>Guide horizon at import</th><th>Matches</th><th>Exclusive matches</th></tr>'
            for row in sorted(rows, key=lambda row: (-row["exclusive_matches"], -row["window_matches"], row["id"])):
                name = row["id"]
                hours = row.get("horizon_hours")
                body += '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                    e(providers.EPG.get(name, (name,))[0]), e(f"{hours:.0f} h" if isinstance(hours, (int, float)) else "Unknown"),
                    e(row["window_matches"]), e(row["exclusive_matches"]))
            body += '</table></section>'
        body += self._identity_card()
        dsnap = self.store.snapshot("channel-dictionary")
        dmeta = (dsnap or {}).get("data", {}).get("meta", {}) if dsnap else {}
        if dmeta.get("channels"):
            body += ('<section class="card" style="margin-bottom:14px"><h3>Channel identity dictionary</h3><p class="sub">'
                     'iptv-org database (public domain) · %s channels, %s feeds for UK and Europe · checked %s · '
                     'published as feed asset <code>dictionary</code></p></section>') % (
                e(dmeta["channels"]), e(dmeta.get("feeds", 0)), e(when(dmeta.get("checked_at"))))
        any_source = False
        for name, (label, _) in providers.EPG.items():
            snapshot = self.store.snapshot("epg-quality:" + name)
            if not snapshot:
                continue
            any_source = True
            q = snapshot["data"]
            total = int(q.get("channels", 0))
            full = q.get("full_coverage_channels", {})
            body += '<section class="card" style="margin-bottom:14px"><h3>%s (%s)</h3>' % (e(label), e(q.get("country", "unknown")))
            horizon = q.get("horizon_hours")
            body += '<p class="sub">Analysed %s · %d channels · %d valid programmes · %d generic titles · %d invalid programmes%s</p>' % (
                e(when(q.get("analysed_at"))), total, int(q.get("valid_programmes", 0)),
                int(q.get("generic_programmes", 0)), int(q.get("invalid_programmes", 0)),
                (" · guide reaches %.0f h ahead" % horizon) if isinstance(horizon, (int, float)) else "")
            body += '<div class="grid">'
            for span in ("24h", "72h", "168h"):
                body += '<div><div class="metric">%d / %d</div><div class="help">Channels with a full %s guide</div></div>' % (
                    int(full.get(span, 0)), total, e(span))
            body += '</div>'
            families = q.get("families", {})
            if families:
                body += '<div class="divider"></div><h3>Lineup families in this guide</h3><table><tr><th>Family</th><th>Channels</th><th>Full 24h guide</th></tr>'
                for row in sorted(families.values(), key=lambda r: -r["channels"]):
                    body += '<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (e(row["label"]), e(row["channels"]), e(row["full_24h"]))
                body += '</table><div>'
            body += '</div><div class="divider"></div><h3>24-hour schedule gaps</h3>'
            # Match the full-coverage threshold used in the guide analysis.
            gaps = [row for row in q.get("channels_needing_attention", [])
                    if row.get("coverage_hours", {}).get("24h", 0) < 23.9]
            if gaps:
                body += '<table><tr><th>Channel</th><th>Recognised service</th><th>24h programme coverage</th></tr>'
                for row in gaps:
                    body += '<tr><td>%s</td><td>%s</td><td>%s h</td></tr>' % (
                        e(row.get("name", "")), e(row.get("canonical_id") or "Needs matching"),
                        e(row.get("coverage_hours", {}).get("24h", 0)))
                body += '</table>'
            elif full.get("24h") == total:
                body += '<p>All channels meet the 24-hour coverage threshold.</p>'
            if "channels_with_full_specific_titles_24h" in q:
                body += '<p>Channels with 24-hour coverage from specific titles: %s / %s.</p>' % (
                    e(q["channels_with_full_specific_titles_24h"]), e(total))
            generic_gaps = q.get("generic_title_gaps", [])
            if generic_gaps:
                body += '<h3>Full schedules with generic listings</h3><table><tr><th>Channel</th><th>Hours with specific titles</th></tr>'
                for row in generic_gaps:
                    body += '<tr><td>%s</td><td>%s h</td></tr>' % (
                        e(row["name"]), e(row["specific_title_hours_24h"]))
                body += '</table>'
            unmatched = q.get("unmatched_canonical_channels")
            if unmatched is not None:
                body += '<p>Channels without a recognised service ID: %s / %s.</p>' % (e(unmatched), e(total))
            body += '<p class="help">Programme text and channel identifiers remain private. Guide source redistribution is disabled until independently licensed.</p></section>'
        if not any_source:
            body += '<section class="card"><p>No successful EPG import yet. Enable an approved guide in Sources and run a refresh.</p></section>'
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
        from . import highlights, match_details, season_fixtures, season_rounds, selfcheck, standings
        on = standings.enabled(config)
        usage = self.store.usage()
        last = (self.store.recent_jobs(1, provider="standings") or [{}])[0]
        form = ('<label><input type="checkbox" name="enabled" value="on" %s> Publish league tables</label>'
                '<label><input type="checkbox" name="api_sports" value="on" %s> Also use API-Sports for tables '
                'football-data.org lacks (needs the API-Sports key; at most %d calls a day)</label>'
                '<button type="submit">Save</button>' % ("checked" if on else "",
                                                          "checked" if config.get("standings_api_sports") else "",
                                                          standings.AS_DAILY_BUDGET))
        rounds_last = (self.store.recent_jobs(1, provider=season_rounds.COUNTER) or [{}])[0]
        fixtures_last = (self.store.recent_jobs(1, provider="fixtures") or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="fixtures" value="on" %s> Publish season '
                            'fixtures and results (Premier League, Champions League and Championship daily, other leagues every '
                            '3 days; at most %d football-data.org calls a day), and of League One, League Two, the National League, the Scottish '
                            'Premiership and Championship and the WSL (a few TheSportsDB calls every ten minutes, at most %d a day). '
                            'Last passes: %s · %s; %s · %s</label><button type="submit">' % (
                                "checked" if season_fixtures.enabled(config) else "", season_fixtures.DAILY_BUDGET,
                                season_rounds.DAILY_BUDGET,
                                e(when(fixtures_last.get("time"))), e(fixtures_last.get("details") or "not run yet"),
                                e(when(rounds_last.get("time"))), e(rounds_last.get("details") or "not run yet")), 1)
        details_last = (self.store.recent_jobs(1, provider="match_details") or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="match_details" value="on" %s> Collect '
                            'scorers, line-ups and statistics for Premier League and Champions League matches (private feed '
                            'only; paced by the requests left today, on match days with Highlightly when it is on). Last pass: %s · %s'
                            '</label><button type="submit">' % (
                                "checked" if match_details.enabled(config) else "",
                                e(when(details_last.get("time"))), e(details_last.get("details") or "not run yet")), 1)
        videos_last = (self.store.recent_jobs(1, provider="highlights") or [{}])[0]
        listings_last = (self.store.recent_jobs(1, provider=guide_supplement.REPORT) or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="guide_supplement" value="on" %s> Fill gaps in '
                            'the TVs&#39; guide from the free guides (private feed only; programme titles, times and short '
                            'descriptions). Last pass: %s · %s</label><button type="submit">' % (
                                "checked" if config.get("publish_guide_supplement", True) else "",
                                e(when(listings_last.get("time"))), e(listings_last.get("details") or "not run yet")), 1)
        adult_last = (self.store.recent_jobs(1, provider=adult_guide.JOB) or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="adult_guide" value="on" %s> Also make a guide '
                            'file of adult stations, for the TVs&#39; adult sections only (private feed only; needs the switch above '
                            'and the channel database). Last pass: %s · %s</label><button type="submit">' % (
                                "checked" if config.get("publish_adult_guide", True) else "",
                                e(when(adult_last.get("time"))), e(adult_last.get("details") or "not run yet")), 1)
        stations_last = (self.store.recent_jobs(1, provider=us_stations.JOB) or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="us_stations" value="on" %s> Add America&#39;s '
                            'local stations by call sign to the US guide file (private feed only; one free guide of about 63 MB, read once '
                            'a day). Last pass: %s · %s</label><button type="submit">' % (
                                "checked" if config.get("publish_us_stations", True) else "",
                                e(when(stations_last.get("time"))), e(stations_last.get("details") or "not run yet")), 1)
        trim_last = (self.store.recent_jobs(1, provider="private_history") or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="trim_private_history" value="on" %s> Once a '
                            'day, remove old copies from the private feed&#39;s history so its repository stays small (never the public '
                            'feed; removed copies cannot be brought back). Last pass: %s · %s</label><button type="submit">' % (
                                "checked" if config.get("trim_private_history", True) else "",
                                e(when(trim_last.get("time"))), e(trim_last.get("details") or "not run yet")), 1)
        repair_last = (self.store.recent_jobs(1, provider="selfcheck") or [{}])[0]
        form = form.replace('<button type="submit">', '<label><input type="checkbox" name="highlights" value="on" %s> Link free '
                            'official highlights videos to matches (private feed only; links, never copies; at most %d requests a '
                            'day to YouTube\'s public listings). Last pass: %s · %s</label><label><input type="checkbox" '
                            'name="self_repair" value="on" %s> Check after each collection what is missing and fetch it again. '
                            'Last repair: %s · %s. Missing now: %s</label><button type="submit">' % (
                                "checked" if highlights.enabled(config) else "", highlights.DAILY_BUDGET,
                                e(when(videos_last.get("time"))), e(videos_last.get("details") or "not run yet"),
                                "checked" if config.get("self_repair", True) else "",
                                e(when(repair_last.get("time"))), e(repair_last.get("details") or "nothing needed yet"),
                                e(selfcheck.summary(self.store))), 1)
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
        body += self._pictures_card(config)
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
