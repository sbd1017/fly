"""The Fly web app: the SPA shell for every deep link, and the JSON API.

Boundary (``boundary`` middleware, runs before every route):
  * Anything outside /fly/ -> 404.
  * Without a live session, every path except the entrance (and its assets) gets the SAME answer whether or not
    it exists: GET -> 303 to /fly/enter, anything else -> 401. No handler runs.
  * Site-login mode (FLY_SITE_AUTH=1): a request that nginx vouches for (the shared secret in X-Fly-Site-Auth, from
    the trusted proxy, with X-Site-User: owner) gets a Fly session without the phrase. Otherwise as above.
  * Demo mode (FLY_DEMO=1): every visitor gets a session without the phrase, and only the POSTs that calculate
    without saving are allowed (DEMO_POSTS). The app refuses to start on a database that doesn't hold demo data.
  * Every POST needs a same-site Origin/Referer (when sent) and the session's CSRF token.
  * Every response: strict CSP (scripts, styles, data from this origin only), no-store, noindex, no framing.
No third-party requests of any kind: map shapes, fonts and scripts are served from /fly/static.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth, compensation, exports, intake, presence, reference, services, stats, timeutil
from .compensation import present as comp_present
from .config import VERSION, Settings, load_settings
from .db import Database
from .schengen import ENGINE_VERSION, LIMIT, RULE_FROM, WINDOW, Ledger, Stay
from .services import Invalid

log = logging.getLogger("fly")
HERE = Path(__file__).parent
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; "
       "font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
SPA = re.compile(r"^/(|overview|trips(/\d+)?|flights(/\d+)?|airports/[A-Z]{3}|routes/[A-Z]{3}-[A-Z]{3}|countries/[a-z0-9-]+"
                 r"|map|timeline|calendar(/\d{4})?|schengen(/day/\d{4}-\d{2}-\d{2}|/rules|/report)?|planner|stats"
                 r"|year(/\d{4})?|add|import|inbox(/\d+)?|export|audit|settings|search|review|compensation(/\d+|/rules)?)$")
# The only POSTs a demo visitor can make: they calculate and show the result, and save nothing.
DEMO_POSTS = ("/api/planner/simulate", "/api/planner/query", "/api/segments/check", "/api/connections/check")
RULES = {
    "rule": "90 days in any 180-day period",
    "rule_set": "Schengen short stay (Regulation (EU) 2016/399, Schengen Borders Code, Art. 6)",
    "consolidated_text": "02016R0399-20240710 (EUR-Lex)",
    "window": "For each day D: D and the 179 days before it",
    "entry_exit": "The date of entry and the date of exit both count (Art. 6(2)), in the local calendar at the border",
    "single_period": "One period for all states operating the EES (Art. 6(1a)); Cyprus (not in Schengen or the EES) "
                     "is counted separately and is not part of this zone",
    "not_counted": "Stays under a residence permit or long-stay visa (Art. 6(2))",
    "historical": f"Before {RULE_FROM.isoformat()} the rule read '3 months in a 6-month period from the date of first "
                  "entry'; those days are calculated with today's rule and flagged",
    "ees": "Entry/Exit System fully operational since 10 Apr 2026; its official stay checker ignores stays that began "
           "before that date. No public API: comparisons are entered by hand.",
    "engine_version": ENGINE_VERSION,
    "verified_against_official_sources": "2026-10-19",
    "sources": [
        "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02016R0399-20240710",
        "https://home-affairs.ec.europa.eu/policies/schengen/border-crossing/short-stay-calculator_en",
        "https://travel-europe.europa.eu/en/ees/check-how-long-you-can-stay",
        "https://eur-lex.europa.eu/eli/dec/2024/210/oj", "https://eur-lex.europa.eu/eli/dec/2024/3212",
    ],
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = Database(settings.db_path)
    db.migrate()
    with db.tx() as conn:
        reference.sync(conn)
        origin = services.setting(conn, "data_origin")
        has_data = conn.execute("SELECT count(*) FROM segments").fetchone()[0] > 0
    if settings.demo:
        if origin != "demo" and (has_data or origin):
            raise SystemExit("Demo mode refuses a database that doesn't hold demo data")
    elif settings.is_production and origin in ("synthetic", "demo"):
        raise SystemExit(f"Refusing to start in production on a database that contains {origin} data")
    sessions = auth.Sessions(db, settings.session_idle_minutes, settings.session_absolute_hours)
    limiter = auth.EntranceLimiter(settings.entrance_max_failures, settings.entrance_window_seconds,
                                   settings.entrance_overall_failures)
    state = {"index": None, "index_count": -1}

    site_key = settings.site_auth_key() if settings.site_auth else None
    if settings.site_auth and not site_key:
        log.warning("FLY_SITE_AUTH=1 but no site-auth key: falling back to the phrase entrance")
    BASE = settings.base_path
    COOKIE = ("__Secure-" if settings.secure_cookies else "") + auth.COOKIE
    ENTRANCE, ENTRANCE_ASSETS = BASE + "/enter", BASE + "/static/entrance/"

    def static_version() -> str:
        h = hashlib.sha256()
        for p in sorted((HERE / "static").rglob("*")):
            if p.is_file():
                h.update(p.name.encode())
                h.update(p.read_bytes())
        return h.hexdigest()[:10]

    STATIC_V = static_version()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.settings, app.state.db = settings, db
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(u=lambda p="/": BASE + p, V=STATIC_V, VERSION=VERSION, ENV=settings.env,
                                 DEMO=settings.demo)
    app.mount(BASE + "/static", StaticFiles(directory=str(HERE / "static")), name="static")

    # ------------------------------------------------------------ boundary

    def client_ip(request: Request) -> str:
        peer = request.client.host if request.client else ""
        if peer == settings.trusted_proxy:
            return request.headers.get("x-real-ip", peer)
        return peer

    def origin_problem(request: Request) -> bool:
        if request.headers.get("sec-fetch-site") == "cross-site":
            return True
        origin = request.headers.get("origin")
        if origin == "null":
            return True
        origin = origin or request.headers.get("referer")
        if not origin:
            return False
        parts = urlsplit(origin)
        here = f"{parts.scheme}://{parts.netloc}"
        allowed = set(settings.public_origins)
        if not settings.is_production:
            allowed.add(f"http://{request.headers.get('host', '')}")
        return here not in allowed

    def headers(response: Response, path: str = "") -> Response:
        h = response.headers
        h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "same-origin"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        h["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        if path.startswith(BASE + "/static/vendor/") and response.status_code in (200, 304):
            h["Cache-Control"] = "private, max-age=604800"      # map shapes and libraries: versioned files
        elif path.startswith(BASE + "/static/") and response.status_code in (200, 304):
            h["Cache-Control"] = "private, no-cache"
        else:
            h["Cache-Control"] = "no-store"
        return response

    def site_trusted(request: Request) -> bool:
        if not site_key:
            return False
        peer = request.client.host if request.client else ""
        if peer != settings.trusted_proxy:
            return False
        token = request.headers.get("x-fly-site-auth", "")
        return bool(token) and hmac.compare_digest(token, site_key) and request.headers.get("x-site-user") == "owner"

    def not_signed_in(request: Request) -> Response:
        if request.method in ("GET", "HEAD"):
            return RedirectResponse(ENTRANCE, status_code=303)
        return JSONResponse({"error": "Not signed in"}, status_code=401)

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        path = request.url.path
        if path == BASE:
            return headers(RedirectResponse(BASE + "/", status_code=308))
        if not path.startswith(BASE + "/"):
            return headers(PlainTextResponse("Not found", status_code=404))
        if request.method not in ("GET", "HEAD", "POST"):
            return headers(PlainTextResponse("Not allowed", status_code=405))
        session = sessions.lookup(request.cookies.get(COOKIE))
        new_cookie = None
        if session is None and request.method in ("GET", "HEAD") and (settings.demo or site_trusted(request)):
            new_cookie, session = sessions.create()
        request.state.session = session
        public = path == ENTRANCE or (path.startswith(ENTRANCE_ASSETS) and ".." not in path)
        if session is None and not public:
            return headers(not_signed_in(request))
        if request.method == "POST" and settings.demo and path[len(BASE):] not in DEMO_POSTS:
            return headers(JSONResponse({"error": "This is a demo, so changes aren't saved."}, status_code=403))
        if request.method == "POST":
            limit = settings.max_upload_bytes if path.endswith("/upload") else 2_100_000
            if int(request.headers.get("content-length") or 0) > limit:
                return headers(PlainTextResponse("Request too large", status_code=413))
            body = await request.body()
            if len(body) > limit:
                return headers(PlainTextResponse("Request too large", status_code=413))
            if origin_problem(request):
                return headers(PlainTextResponse("Cross-site request blocked", status_code=403))
            if path != ENTRANCE:
                token = request.headers.get("x-csrf-token", "")
                if not token and request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
                    token = (parse_qs(body.decode("utf-8", "replace")).get("csrf_token") or [""])[0]
                if not (token and hmac.compare_digest(token, session["csrf"])):
                    return headers(JSONResponse({"error": "Security token missing or expired. Reload the page."},
                                                status_code=403))
        try:
            response = await call_next(request)
        except Invalid as e:
            response = JSONResponse({"error": "Please check the highlighted fields", "fields": e.errors}, status_code=422)
        except Exception as exc:
            log.exception("request failed: %s", type(exc).__name__)
            response = JSONResponse({"error": "Something went wrong on the server."}, status_code=500)
        if new_cookie:
            response.set_cookie(COOKIE, new_cookie, httponly=True, secure=settings.secure_cookies, samesite="strict",
                                path=BASE, max_age=settings.session_absolute_hours * 3600)
        return headers(response, path)

    # ------------------------------------------------------------ helpers

    async def body(request: Request) -> dict:
        try:
            data = json.loads(await request.body() or b"{}")
        except ValueError:
            raise Invalid({"body": "Not valid JSON"})
        if not isinstance(data, dict):
            raise Invalid({"body": "Expected an object"})
        return data

    def ok(data=None, status=200):
        return JSONResponse(data if data is not None else {"ok": True}, status_code=status)

    def airport_index(conn) -> reference.AirportIndex:
        n = conn.execute("SELECT count(*) || ':' || COALESCE(sum(custom), 0) FROM airports").fetchone()[0]
        if state["index"] is None or state["index_count"] != n:
            state["index"] = reference.AirportIndex(conn.execute("SELECT * FROM airports"))
            state["index_count"] = n
        return state["index"]

    def used_airports(conn) -> Counter:
        c = Counter()
        for r in conn.execute("SELECT origin_airport a, dest_airport b FROM segments"):
            for x in r:
                if x:
                    c[x] += 1
        return c

    def world(conn):
        segs = services.segments(conn)
        home = services.setting(conn, "home_country")
        today, _ = services.now_here(conn)
        locs = presence.locations(segs, home, today)
        return segs, locs, home, today

    def country_names(conn) -> dict:
        return {r["code"]: {"name": r["name"], "slug": r["slug"]} for r in conn.execute("SELECT * FROM countries")}

    def sched_by_year(sch) -> dict:
        out = Counter()
        for d in sch.ledger.counted(False, False):
            out[d.year] += 1
        return dict(out)

    def zone_flags(conn, codes, on: date) -> dict:
        m = services.membership(conn)
        return {c: {"schengen": m.member(c, on), "eu": m.member(c, on, "EU")} for c in codes}

    # ------------------------------------------------------------ entrance

    @app.get(ENTRANCE, response_class=HTMLResponse)
    def enter_page(request: Request):
        if request.state.session:
            return RedirectResponse(BASE + "/", status_code=303)
        return templates.TemplateResponse(request, "enter.html", {"miss": "miss" in request.query_params})

    @app.post(ENTRANCE)
    async def enter(request: Request):
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        phrase = (form.get("phrase") or [""])[0]
        ip = client_ip(request)
        wants_json = "application/json" in request.headers.get("accept", "")
        stored = auth.load_phrase_hash(settings.phrase_file)
        good = auth.verify_phrase(phrase, stored)
        if limiter.blocked(ip) or not good:
            if not good:
                limiter.fail(ip)
            return JSONResponse({"ok": False}, status_code=401) if wants_json else \
                RedirectResponse(ENTRANCE + "?miss", status_code=303)
        limiter.reset(ip)
        token, _ = sessions.create()
        resp = JSONResponse({"ok": True, "next": BASE + "/"}) if wants_json else RedirectResponse(BASE + "/", status_code=303)
        resp.set_cookie(COOKIE, token, httponly=True, secure=settings.secure_cookies, samesite="strict", path=BASE,
                        max_age=settings.session_absolute_hours * 3600)
        return resp

    @app.post(BASE + "/leave")
    def leave(request: Request):
        sessions.end(request.cookies.get(COOKIE))
        resp = JSONResponse({"ok": True, "next": ENTRANCE})
        resp.delete_cookie(COOKIE, path=BASE)
        return resp

    @app.post(BASE + "/api/sessions/end-all")
    def end_all(request: Request):
        n = sessions.end_all()
        return ok({"ended": n, "next": ENTRANCE})

    # ------------------------------------------------------------ shell

    @app.get(BASE + "/{rest:path}", response_class=HTMLResponse)
    def shell(request: Request, rest: str):
        path = "/" + rest
        if path.startswith("/api/") or not SPA.match(path):
            if not path.startswith("/api/") and "text/html" in request.headers.get("accept", ""):   # mistyped address: dark page
                return HTMLResponse(
                    '<!doctype html>\n<html lang="en-GB"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<meta name="color-scheme" content="dark"><meta name="theme-color" content="#070b12"><title>Not found · Fly</title>'
                    f'<link rel="stylesheet" href="{BASE}/static/app/app.css?v={STATIC_V}"></head>'
                    f'<body><main id="view"><p>Not found. <a href="{BASE}/">Back to Fly</a></p></main></body></html>\n',
                    status_code=404)
            return PlainTextResponse("Not found", status_code=404)
        s = request.state.session
        return templates.TemplateResponse(request, "app.html", {"csrf": s["csrf"]})

    # Specific API routes are registered on the router before the catch-all above is matched (FastAPI matches in
    # order of registration), so the API is defined in a separate router included first.
    from fastapi import APIRouter
    api = APIRouter()

    # ------------------------------------------------------------ overview and Schengen

    @api.get(BASE + "/api/overview")
    def overview():
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            sch = services.schengen(conn)
            summ = services.schengen_summary(conn)
            st = stats.summary(segs, locs, home, sched_by_year(sch))
            trip_rows = [services.trip_summary(conn, t["id"], sch) for t in services.trips(conn)]
            past = sorted((t for t in trip_rows if t["status"] == "actual" and t["start"]), key=lambda t: t["start"])
            future = sorted((t for t in trip_rows if t["status"] == "planned" and t["start"] and t["start"] >= today.isoformat()),
                            key=lambda t: t["start"])
            upcoming_segs = [s for s in segs if s["status"] == "planned" and s["dep_date"] >= today.isoformat()][:6]
            return ok({
                "today": today.isoformat(), "home_country": home, "stats": st, "schengen": summ,
                "latest_trip": _trip_card(past[-1]) if past else None,
                "recent_trips": [_trip_card(t) for t in past[-6:][::-1]],
                "next_trip": _trip_card(future[0]) if future else None,
                "upcoming": [_trip_card(t) for t in future[:4]],
                "upcoming_segments": [stats._row_brief(s) for s in upcoming_segs],
                "dna": stats.dna(segs, locs, home, today),
                "countries": country_names(conn),
                "has_data": bool(segs) or bool(trip_rows),
                "candidates_pending": conn.execute("SELECT count(*) FROM candidates WHERE status = 'pending'").fetchone()[0],
            })

    def _trip_card(t):
        return {"id": t["id"], "name": t["name"], "start": t["start"], "end": t["end"], "status": t["status"],
                "countries": t["countries"], "flights": t["flights"], "schengen_days": t["schengen_days"],
                "schengen_days_high": t["schengen_days_high"], "nights": t["nights"],
                "route": _route_codes(t["segments"]), "reviews": len(t["reviews"])}

    def _route_codes(segs):
        out = []
        for s in segs:
            if s["status"] == "cancelled":
                continue
            for x in (s["origin_label"], s["dest_label"]):
                if x and (not out or out[-1] != x):
                    out.append(x)
        return out

    @api.get(BASE + "/api/schengen/status")
    def schengen_status():
        with db.read() as conn:
            return ok(services.schengen_summary(conn))

    @api.get(BASE + "/api/schengen/rules")
    def schengen_rules():
        with db.read() as conn:
            members = [dict(r) for r in conn.execute(
                "SELECT z.*, c.name FROM zone_memberships z JOIN countries c ON c.code = z.country ORDER BY zone, valid_from, country")]
            return ok({**RULES, "memberships": members, "reconciliations": services.reconciliations(conn)})

    @api.get(BASE + "/api/schengen/day/{day}")
    def schengen_day(day: str):
        d = _parse_day(day)
        with db.read() as conn:
            sch = services.schengen(conn)
            f = sch.ledger.forensic(d, planned=d > sch.today)
            f["present"] = sch.ledger.present(d, True, True)
            f["today"] = sch.today.isoformat()
            # Where you were that day, and why the day did or didn't count.
            segs, locs, home, today = world(conn)
            f["locations"] = locs.get(d, [])
            f["segments"] = [stats._row_brief(s) for s in segs if s["dep_date"] == d.isoformat() or
                             (s.get("arr_date") == d.isoformat())]
            info = sch.ledger.info.get(d)
            if info:
                f["day_refs"] = [{"ref": r, "label": l, "reason": why, "certain": c, "planned": p}
                                 for r, l, why, c, p in info.refs]
                f["day_counted"] = "yes" if info.counts(False, True) else ("uncertain" if info.counts(True, True) else "no")
                f["day_excluded_by"] = info.excluded_by or None
            else:
                f["day_refs"], f["day_counted"], f["day_excluded_by"] = [], "no", None
            f["reviews"] = [r.__dict__ for r in sch.derived.reviews if r.day and
                            date.fromisoformat(r.day) <= d and date.fromisoformat(r.day) >= d - timedelta(days=179)]
            return ok(f)

    @api.get(BASE + "/api/schengen/ribbon")
    def schengen_ribbon(request: Request):
        q = request.query_params
        with db.read() as conn:
            sch = services.schengen(conn)
            end = _parse_day(q["end"]) if q.get("end") else sch.today + timedelta(days=120)
            start = _parse_day(q["start"]) if q.get("start") else end - timedelta(days=WINDOW + 180)
            if (end - start).days > 1500:
                raise Invalid({"range": "At most about four years at a time"})
            led = sch.ledger
            out = []
            d = start
            while d <= end:
                i = led.info.get(d)
                st = "none"
                if i:
                    if i.excluded_by:
                        st = "excluded"
                    elif i.counts(False, False):
                        st = "counted"
                    elif i.counts(True, False):
                        st = "uncertain"
                    elif i.counts(True, True):
                        st = "planned"
                out.append({"d": d.isoformat(), "s": st, "lo": led.used(d), "hi": led.used(d, True),
                            "pl": led.used(d, True, True), "t": (i.refs[0][1] if i and i.refs else None)})
                d += timedelta(days=1)
            return ok({"today": sch.today.isoformat(), "start": start.isoformat(), "end": end.isoformat(),
                       "days": out, "limit": LIMIT, "window": WINDOW,
                       "stays": [{"entry": s.entry.isoformat(), "exit": (s.exit or sch.today).isoformat(),
                                  "label": s.label, "certain": s.certain, "planned": s.planned, "ref": s.ref}
                                 for s in sch.derived.stays]})

    @api.post(BASE + "/api/planner/simulate")
    async def planner_simulate(request: Request):
        data = await body(request)
        rows = data.get("trips") or []
        if not isinstance(rows, list) or len(rows) > 20:
            raise Invalid({"trips": "A list of up to 20 trips"})
        include_saved = bool(data.get("include_saved_plans", True))
        with db.read() as conn:
            sch = services.schengen(conn)
            m = services.membership(conn)
            extra, errors = [], {}
            parsed = []
            for i, r in enumerate(rows):
                try:
                    a, b = _parse_day(r.get("start")), _parse_day(r.get("end"))
                except Invalid:
                    errors[f"trips[{i}]"] = "Start and end dates are needed"
                    continue
                if b < a:
                    errors[f"trips[{i}]"] = "Ends before it starts"
                    continue
                country = (r.get("country") or "").upper() or None
                in_zone = m.member(country, a) if country else bool(r.get("in_schengen", True))
                parsed.append((i, a, b, country, in_zone, (r.get("label") or "")[:80]))
                if in_zone:
                    extra.append(Stay(a, b, True, True, f"sim:{i}", r.get("label") or f"Plan {i + 1}", "Simulated"))
            if errors:
                raise Invalid(errors)
            base_stays = [s for s in sch.derived.stays if include_saved or not s.planned]
            led = Ledger(base_stays + extra, services.exemptions(conn), today=sch.today)
            base = Ledger(base_stays, services.exemptions(conn), today=sch.today)
            results = []
            for i, a, b, country, in_zone, label in parsed:
                days = (b - a).days + 1
                worst = max((led.used(x, True, True) for x in timeutil.days(a, b)), default=0)
                viol = [(x.isoformat(), u) for x, u in led.violations(True, True) if a <= x <= b]
                prior = Ledger([s for s in base_stays + extra if not s.ref.startswith("sim:") or int(s.ref[4:]) < i],
                               services.exemptions(conn), today=sch.today)
                ms = prior.max_stay(a, True, True)
                returning = [(k.isoformat(), v) for k, v in led.returning(a - timedelta(days=1), True, True) if a <= k <= b]
                results.append({
                    "index": i, "label": label, "start": a.isoformat(), "end": b.isoformat(), "days": days,
                    "country": country, "in_schengen": in_zone,
                    "schengen_days": days if in_zone else 0,
                    "available_on_entry": LIMIT - prior.used(a - timedelta(days=1), True, True) if in_zone else None,
                    "used_on_entry": prior.used(a, True, True) + (0 if not in_zone else 0),
                    "peak_used": worst, "available_after": LIMIT - led.used(b, True, True),
                    "compliant": not viol, "violations": viol[:10], "first_violation": viol[0][0] if viol else None,
                    "max_stay_from_start": ms, "max_safe_extension": (ms - days) if in_zone else None,
                    "latest_safe_exit": (a + timedelta(days=ms - 1)).isoformat() if ms else None,
                    "days_returning_during": returning,
                })
            later = [(x.isoformat(), u) for x, u in led.violations(True, True)
                     if not any(a <= x <= b for _, a, b, *_ in parsed) and x > sch.today]
            return ok({"today": sch.today.isoformat(), "results": results, "other_violations": later[:10],
                       "all_compliant": all(r["compliant"] for r in results) and not later,
                       "uncertain_counted": True, "engine_version": ENGINE_VERSION,
                       "base_used_today": base.used(sch.today, True)})

    @api.post(BASE + "/api/planner/query")
    async def planner_query(request: Request):
        data = await body(request)
        kind = data.get("kind")
        include_saved = bool(data.get("include_saved_plans", True))
        with db.read() as conn:
            sch = services.schengen(conn)
            stays = [s for s in sch.derived.stays if include_saved or not s.planned]
            led = Ledger(stays, services.exemptions(conn), today=sch.today)
            if kind == "longest_from":
                d = _parse_day(data.get("date"))
                lo, hi = led.max_stay(d, True, True), led.max_stay(d, False, True)
                return ok({"kind": kind, "date": d.isoformat(), "days_low": lo, "days_high": hi,
                           "latest_exit": (d + timedelta(days=lo - 1)).isoformat() if lo else None,
                           "answer": f"Up to {lo} days" + (f" (up to {hi} if the uncertain days don't count)" if hi != lo else "")})
            if kind == "earliest_start":
                n = int(data.get("days") or 0)
                if not 1 <= n <= LIMIT:
                    raise Invalid({"days": "Between 1 and 90"})
                frm = _parse_day(data["from"]) if data.get("from") else sch.today
                d = led.earliest_start(n, frm, True, True)
                return ok({"kind": kind, "days": n, "from": frm.isoformat(), "date": d.isoformat() if d else None,
                           "answer": f"{d.strftime('%-d %B %Y')}" if d else "Not within three years"})
            if kind == "can_enter":
                d = _parse_day(data.get("date"))
                lo = led.max_stay(d, True, True)
                return ok({"kind": kind, "date": d.isoformat(), "allowed": lo > 0, "days_low": lo,
                           "answer": (f"Yes: up to {lo} days, until {(d + timedelta(days=lo - 1)).strftime('%-d %B %Y')}"
                                      if lo else "No: the 180-day window ending that day is already full")})
            if kind == "extend_current":
                n = int(data.get("days") or 0)
                ld = led.latest_departure_current(True)
                if ld is None:
                    return ok({"kind": kind, "answer": "You are not inside the Schengen area now (according to your records)."})
                cur = led.open_stay()
                planned_exit = sch.today
                for s in sch.derived.stays:
                    if s.planned and cur and s.entry == sch.today + timedelta(days=1):
                        planned_exit = s.exit or planned_exit
                target = planned_exit + timedelta(days=n)
                return ok({"kind": kind, "latest_departure": ld.isoformat(), "target": target.isoformat(),
                           "allowed": target <= ld,
                           "answer": (f"Yes: leaving by {target.strftime('%-d %B %Y')} keeps you within the limit "
                                      f"(latest {ld.strftime('%-d %B %Y')})" if target <= ld else
                                      f"No: the latest compliant departure is {ld.strftime('%-d %B %Y')}")})
            raise Invalid({"kind": "longest_from, earliest_start, can_enter or extend_current"})

    # ------------------------------------------------------------ trips

    @api.get(BASE + "/api/trips")
    def list_trips(request: Request):
        q = request.query_params
        with db.read() as conn:
            sch = services.schengen(conn)
            rows = [services.trip_summary(conn, t["id"], sch) for t in services.trips(conn)]
            if q.get("status"):
                rows = [t for t in rows if t["status"] == q["status"]]
            if q.get("year"):
                rows = [t for t in rows if (t["start"] or "").startswith(q["year"]) or (t["end"] or "").startswith(q["year"])]
            if q.get("country"):
                rows = [t for t in rows if q["country"].upper() in t["countries"]]
            if q.get("schengen") == "1":
                rows = [t for t in rows if t["schengen_days_high"]]
            rows.sort(key=lambda t: t["start"] or "9999", reverse=True)
            return ok({"trips": [_trip_card(t) | {"confidence": t["confidence"], "purpose": t["purpose"]} for t in rows],
                       "countries": country_names(conn)})

    @api.get(BASE + "/api/trips/{tid:int}")
    def get_trip(tid: int):
        with db.read() as conn:
            t = services.trip_summary(conn, tid)
            if not t:
                return JSONResponse({"error": "Not found"}, status_code=404)
            t["layovers"] = [_layover(l) for l in services.layovers(conn, tid)]
            t["countries_info"] = {c: country_names(conn).get(c) for c in t["countries"]}
            t["zone_flags"] = zone_flags(conn, t["countries"], date.fromisoformat(t["start"]) if t["start"] else date.today())
            return ok(t)

    def _layover(l):
        return {"trip_id": l["trip_id"], "where": l["where"], "minutes": l["minutes"], "overnight": l["overnight"],
                "in": stats._row_brief(l["in"]), "out": stats._row_brief(l["out"]), "connection": l["connection"]}

    @api.post(BASE + "/api/trips")
    async def new_trip(request: Request):
        data = await body(request)
        with db.tx() as conn:
            tid, effect = services.tracked(conn, services.create_trip, data)
            return ok({"id": tid, "effect": effect}, 201)

    @api.post(BASE + "/api/trips/{tid:int}")
    async def edit_trip(tid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.update_trip, tid, data)
            return ok({"id": tid, "effect": effect})

    @api.post(BASE + "/api/trips/{tid:int}/delete")
    async def remove_trip(tid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.delete_trip, tid, "manual", bool(data.get("with_segments")))
            return ok({"effect": effect})

    @api.post(BASE + "/api/trips/{tid:int}/split")
    async def split_trip(tid: int, request: Request):
        """Move the chosen segments (and their connections/events) to a new trip."""
        data = await body(request)
        ids = [int(x) for x in data.get("segment_ids") or []]
        if not ids:
            raise Invalid({"segment_ids": "Choose the journeys to move"})
        with db.tx() as conn:
            def go(conn):
                t = conn.execute("SELECT status FROM trips WHERE id = ?", (tid,)).fetchone()
                if not t:
                    raise Invalid({"trip": "Not found"})
                new = services.create_trip(conn, {"status": t[0]})
                for sid in ids:
                    services.update_segment(conn, sid, {"trip_id": new})
                    conn.execute("UPDATE border_events SET trip_id = ? WHERE segment_id = ?", (new, sid))
                services.refresh_trip_name(conn, tid)
                return new
            new, effect = services.tracked(conn, go)
            return ok({"id": new, "effect": effect})

    @api.post(BASE + "/api/trips/{tid:int}/merge")
    async def merge_trip(tid: int, request: Request):
        """Merge another trip into this one."""
        data = await body(request)
        other = int(data.get("other_id") or 0)
        with db.tx() as conn:
            def go(conn):
                if other == tid or not conn.execute("SELECT 1 FROM trips WHERE id = ?", (other,)).fetchone():
                    raise Invalid({"other_id": "Choose another trip"})
                for (sid,) in conn.execute("SELECT id FROM segments WHERE trip_id = ?", (other,)).fetchall():
                    services.update_segment(conn, sid, {"trip_id": tid})
                conn.execute("UPDATE border_events SET trip_id = ? WHERE trip_id = ?", (tid, other))
                conn.execute("UPDATE evidence_links SET entity_id = ? WHERE entity = 'trip' AND entity_id = ? AND NOT "
                             "EXISTS (SELECT 1 FROM evidence_links x WHERE x.entity = 'trip' AND x.entity_id = ? AND "
                             "x.evidence_id = evidence_links.evidence_id)", (tid, other, tid))
                services.delete_trip(conn, other)
                services.refresh_trip_name(conn, tid)
            _, effect = services.tracked(conn, go)
            return ok({"id": tid, "effect": effect})

    # ------------------------------------------------------------ segments and flights

    @api.get(BASE + "/api/segments")
    def list_segments(request: Request):
        q = request.query_params
        with db.read() as conn:
            segs = services.segments(conn)
            if q.get("kind"):
                segs = [s for s in segs if s["kind"] == q["kind"]]
            segs = stats.filt(segs, year=q.get("year") or None, airline=q.get("airline") or None,
                              country=q.get("country") or None, airport=q.get("airport") or None,
                              trip=q.get("trip") or None)
            if q.get("status"):
                segs = [s for s in segs if s["status"] == q["status"]]
            if q.get("confidence"):
                segs = [s for s in segs if s["confidence"] == q["confidence"]]
            if q.get("schengen") == "1":
                sch = services.schengen(conn)
                ids = {c.segment_id for c in sch.derived.crossings}
                segs = [s for s in segs if s["id"] in ids]
            segs.sort(key=lambda s: s["order"], reverse=q.get("order") != "asc")
            airlines = {r["iata"]: r["name"] for r in conn.execute(
                "SELECT iata, name FROM airlines WHERE active = 1 GROUP BY iata")}
            years = sorted({int(s["dep_date"][:4]) for s in services.segments(conn)}, reverse=True)
            return ok({"segments": [_seg_out(s) for s in segs], "airlines": airlines, "years": years})

    def _seg_out(s):
        keep = ("id", "trip_id", "trip_name", "kind", "status", "origin_airport", "dest_airport", "origin_label",
                "dest_label", "origin_city", "dest_city", "origin_country", "dest_country", "origin_airport_name",
                "dest_airport_name", "origin_place_name", "dest_place_name", "dep_date", "dep_time", "dep_tz",
                "arr_date", "arr_time", "arr_tz", "actual_dep_date", "actual_dep_time", "actual_arr_date",
                "actual_arr_time", "dep_utc", "arr_utc", "distance_km", "confidence", "notes", "source",
                "origin_place_id", "dest_place_id", "created_at", "updated_at") + services.FLIGHT_FIELDS
        out = {k: s.get(k) for k in keep}
        m, est = stats.minutes(s)
        out["minutes"], out["minutes_estimated"] = m, est
        if s.get("dep_tz") and s.get("dep_date"):
            out["dep_offset"] = timeutil.offset_label(s["dep_date"], s["dep_tz"])
        if s.get("arr_tz") and (s.get("arr_date") or s.get("dep_date")):
            out["arr_offset"] = timeutil.offset_label(s.get("arr_date") or s["dep_date"], s["arr_tz"])
        return out

    @api.get(BASE + "/api/segments/{sid:int}")
    def get_segment(sid: int):
        with db.read() as conn:
            s = services.segment(conn, sid)
            if not s:
                return JSONResponse({"error": "Not found"}, status_code=404)
            sch = services.schengen(conn)
            out = _seg_out(s)
            out["crossings"] = [c.__dict__ | {"day": c.day.isoformat()} for c in sch.derived.crossings if c.segment_id == sid]
            out["reviews"] = [r.__dict__ for r in sch.derived.reviews if r.segment_id == sid]
            out["events"] = services.events(conn, "e.segment_id = ?", (sid,))
            out["evidence"] = services.evidence_for(conn, "segment", sid)
            out["duplicates"] = services.duplicates(conn, s, sid)
            out["same_route"] = [stats._row_brief(x) for x in services.segments(
                conn, "s.origin_airport = ? AND s.dest_airport = ? AND s.id <> ?",
                (s["origin_airport"], s["dest_airport"], sid))][-10:] if s["origin_airport"] else []
            out["audit"] = [dict(r) for r in conn.execute(
                "SELECT * FROM audit_log WHERE entity = 'segment' AND entity_id = ? ORDER BY id DESC LIMIT 30", (sid,))]
            return ok(out)

    @api.post(BASE + "/api/segments/check")
    async def check_segment(request: Request):
        """Validate a new or edited journey and preview its Schengen effect, without saving anything."""
        data = await body(request)
        sid = data.pop("id", None)
        overrides = tuple(data.pop("overrides", ()) or ())
        with db.read() as conn:
            res = services.check_segment(conn, data, sid, overrides)
        if not res["errors"]:
            if sid:
                pv = services.preview(db, services.update_segment, int(sid), data, "manual", overrides)
            else:
                pv = services.preview(db, services.create_segment, data, "manual", overrides)
            res["effect"] = pv.get("effect")
        res.pop("fields", None)
        return ok(res)

    @api.post(BASE + "/api/segments")
    async def new_segment(request: Request):
        data = await body(request)
        overrides = tuple(data.pop("overrides", ()) or ())
        with db.tx() as conn:
            sid, effect = services.tracked(conn, services.create_segment, data, "manual", overrides)
            return ok({"id": sid, "effect": effect}, 201)

    @api.post(BASE + "/api/segments/{sid:int}")
    async def edit_segment(sid: int, request: Request):
        data = await body(request)
        overrides = tuple(data.pop("overrides", ()) or ())
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.update_segment, sid, data, "manual", overrides)
            return ok({"id": sid, "effect": effect})

    @api.post(BASE + "/api/segments/{sid:int}/delete")
    def remove_segment(sid: int):
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.delete_segment, sid)
            return ok({"effect": effect})

    @api.post(BASE + "/api/segments/merge")
    async def merge_segments(request: Request):
        data = await body(request)
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.merge_duplicate, int(data["keep_id"]), int(data["drop_id"]))
            return ok({"effect": effect})

    @api.get(BASE + "/api/flight-suggest")
    def flight_suggest(request: Request):
        """What your own history says about a flight number. Nothing is looked up elsewhere or invented."""
        q = request.query_params
        try:
            fn = services.norm_flight(q.get("flight_number"))
        except Invalid:
            return ok({"suggestions": []})
        if not fn:
            return ok({"suggestions": []})
        with db.read() as conn:
            rows = services.segments(conn, "f.flight_number = ?", (fn,))
            seen = {}
            for r in rows:
                key = (r["origin_airport"], r["dest_airport"], r["dep_time"], r["arr_time"])
                if not r["origin_airport"]:
                    continue
                e = seen.setdefault(key, {"origin_airport": r["origin_airport"], "dest_airport": r["dest_airport"],
                                          "dep_time": r["dep_time"], "arr_time": r["arr_time"],
                                          "times": 0, "last": r["dep_date"], "aircraft_type": r["aircraft_type"]})
                e["times"] += 1
                e["last"] = max(e["last"], r["dep_date"])
            airline = conn.execute("SELECT name FROM airlines WHERE iata = ? ORDER BY active DESC LIMIT 1",
                                   (fn[:2],)).fetchone()
            return ok({"flight_number": fn, "airline": airline[0] if airline else None,
                       "suggestions": sorted(seen.values(), key=lambda e: (-e["times"], e["last"])),
                       "source": "your own recorded flights"})

    # ------------------------------------------------------------ connections and border events

    @api.post(BASE + "/api/connections")
    async def save_connection(request: Request):
        data = await body(request)
        with db.tx() as conn:
            cid, effect = services.tracked(conn, services.set_connection, int(data["in_segment_id"]),
                                           int(data["out_segment_id"]), data)
            return ok({"id": cid, "effect": effect})

    @api.post(BASE + "/api/connections/check")
    async def check_connection(request: Request):
        data = await body(request)
        pv = services.preview(db, services.set_connection, int(data["in_segment_id"]), int(data["out_segment_id"]), data)
        return ok({"effect": pv.get("effect"), "errors": pv.get("errors")})

    @api.post(BASE + "/api/events")
    async def new_event(request: Request):
        data = await body(request)
        with db.tx() as conn:
            eid, effect = services.tracked(conn, services.create_event, data)
            return ok({"id": eid, "effect": effect}, 201)

    @api.post(BASE + "/api/events/{eid:int}")
    async def edit_event(eid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.update_event, eid, data)
            return ok({"id": eid, "effect": effect})

    @api.post(BASE + "/api/events/{eid:int}/delete")
    def remove_event(eid: int):
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.delete_event, eid)
            return ok({"effect": effect})

    @api.post(BASE + "/api/crossings/confirm")
    async def confirm_crossing(request: Request):
        data = await body(request)
        if data.get("kind") not in ("entry", "exit", "none") or data.get("side") not in ("departure", "arrival"):
            raise Invalid({"kind": "entry, exit or none, with a side"})
        with db.tx() as conn:
            eid, effect = services.tracked(conn, services.confirm_crossing, int(data["segment_id"]), data["side"],
                                           data["kind"])
            return ok({"id": eid, "effect": effect})

    # ------------------------------------------------------------ places, airports, routes, countries

    @api.get(BASE + "/api/airports/search")
    def airport_search(request: Request):
        q = request.query_params.get("q", "")[:60]
        with db.read() as conn:
            idx = airport_index(conn)
            used = used_airports(conn)
            res = idx.search(q, int(request.query_params.get("limit", 10)), used)
            for r in res:
                r["used"] = used.get(r["iata"], 0)
            return ok({"airports": res})

    @api.get(BASE + "/api/places")
    def list_places(request: Request):
        q = (request.query_params.get("q") or "").strip()
        with db.read() as conn:
            rows = conn.execute("SELECT * FROM places WHERE name LIKE ? ORDER BY name LIMIT 20", (f"%{q}%",)).fetchall()
            return ok({"places": [dict(r) for r in rows]})

    @api.post(BASE + "/api/places")
    async def new_place(request: Request):
        data = await body(request)
        with db.tx() as conn:
            return ok({"id": services.add_place(conn, data)}, 201)

    @api.get(BASE + "/api/airports/{code}")
    def airport_page(code: str):
        code = code.upper()
        with db.read() as conn:
            a = services.airport(conn, code)
            if not a:
                return JSONResponse({"error": "Not found"}, status_code=404)
            segs = services.segments(conn)
            d = stats.airport_detail(code, segs, services.layovers(conn))
            names = country_names(conn)
            return ok({"airport": a, **d, "country_name": names.get(a["country"], {}).get("name"),
                       "zone": zone_flags(conn, [a["country"]], date.today())[a["country"]],
                       "offset": timeutil.offset_label(date.today().isoformat(), a["tz"])})

    @api.get(BASE + "/api/routes/{a}/{b}")
    def route_page(a: str, b: str):
        a, b = a.upper(), b.upper()
        with db.read() as conn:
            pa, pb = services.airport(conn, a), services.airport(conn, b)
            if not pa or not pb:
                return JSONResponse({"error": "Not found"}, status_code=404)
            d = stats.route_detail(a, b, services.segments(conn))
            d["km_each"] = d["km_each"] or round(timeutil.great_circle_km(pa["lat"], pa["lon"], pb["lat"], pb["lon"]))
            return ok({"a": pa, "b": pb, **d})

    @api.get(BASE + "/api/countries")
    def countries_list():
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            states = stats.country_states(segs, locs, home)
            names = country_names(conn)
            days = stats.country_days(locs)
            flags = zone_flags(conn, list(names), today)
            return ok({"countries": [{"code": c, **names[c], "status": s, "days": days.get(c, 0), **flags.get(c, {})}
                                     for c, s in sorted(states.items(), key=lambda kv: -days.get(kv[0], 0)) if c in names],
                       "all": names, "flags": flags})

    @api.get(BASE + "/api/countries/{key}")
    def country_page(key: str):
        with db.read() as conn:
            row = conn.execute("SELECT * FROM countries WHERE slug = ? OR code = ?", (key.lower(), key.upper())).fetchone()
            if not row:
                return JSONResponse({"error": "Not found"}, status_code=404)
            segs, locs, home, today = world(conn)
            sch = services.schengen(conn)
            trip_rows = [services.trip_summary(conn, t["id"], sch) for t in services.trips(conn)]
            d = stats.country_detail(row["code"], segs, locs, trip_rows, home)
            members = [dict(r) for r in conn.execute("SELECT * FROM zone_memberships WHERE country = ? ORDER BY valid_from",
                                                     (row["code"],))]
            return ok({"country": dict(row), **d, "memberships": members,
                       "zone": zone_flags(conn, [row["code"]], today)[row["code"]], "home": home == row["code"]})

    # ------------------------------------------------------------ map, timeline, calendar, stats

    @api.get(BASE + "/api/map")
    def map_api(request: Request):
        q = request.query_params
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            codes = {s.get(k) for s in segs for k in ("origin_airport", "dest_airport")} - {None}
            aps = {r["iata"]: dict(r) for r in conn.execute(
                f"SELECT iata, name, city, country FROM airports WHERE iata IN ({','.join('?' * len(codes))})", list(codes))} if codes else {}
            m = stats.map_data(segs, aps, year=q.get("year") or None, airline=q.get("airline") or None,
                               country=q.get("country") or None, trip=q.get("trip") or None,
                               planned=q.get("planned") == "1")
            pool = stats.filt(stats.actual(segs), year=q.get("year") or None)
            m["countries"] = stats.country_states(pool, locs, home)
            m["home"] = home
            m["schengen"] = [c for c in country_names(conn) if services.membership(conn).member(c, today)]
            m["airlines"] = sorted({s["airline_iata"] for s in segs if s.get("airline_iata")})
            return ok(m)

    @api.get(BASE + "/api/timeline")
    def timeline(request: Request):
        q = request.query_params
        with db.read() as conn:
            sch = services.schengen(conn)
            rows = [services.trip_summary(conn, t["id"], sch) for t in services.trips(conn)]
            if q.get("year"):
                rows = [t for t in rows if (t["start"] or "").startswith(q["year"]) or (t["end"] or "").startswith(q["year"])]
            if q.get("status"):
                rows = [t for t in rows if t["status"] == q["status"]]
            rows.sort(key=lambda t: t["start"] or "0000", reverse=q.get("order") != "asc")
            lays = services.layovers(conn)
            out = []
            for t in rows:
                out.append({**{k: t[k] for k in ("id", "name", "status", "start", "end", "countries", "flights",
                                                 "distance_km", "schengen_days", "schengen_days_high", "nights",
                                                 "confidence", "notes")},
                            "segments": [_seg_out(s) for s in t["segments"]],
                            "crossings": t["crossings"], "reviews": t["reviews"],
                            "layovers": [_layover(l) for l in lays if l["trip_id"] == t["id"]],
                            "events": t["events"]})
            loose = [_seg_out(s) for s in services.segments(conn, "s.trip_id IS NULL")]
            years = sorted({int(s["dep_date"][:4]) for s in services.segments(conn)}, reverse=True)
            return ok({"trips": out, "unassigned": loose, "years": years, "countries": country_names(conn)})

    @api.get(BASE + "/api/calendar/{year}")
    def calendar(year: int):
        if not 1950 <= year <= 2100:
            raise Invalid({"year": "Out of range"})
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            sch = services.schengen(conn)
            sd = {}
            planned = set()
            for d, i in sch.ledger.info.items():
                if d.year != year:
                    continue
                if i.counts(False, False):
                    sd[d] = {"counted": True}
                elif i.counts(True, False):
                    sd[d] = {"counted": True, "uncertain": True}
                elif i.counts(True, True):
                    planned.add(d)
            for s in segs:
                if s["status"] == "planned":
                    planned.add(date.fromisoformat(s["dep_date"]))
            travel = Counter(date.fromisoformat(s["dep_date"]) for s in segs if s["status"] == "actual")
            days = stats.calendar(year, locs, home, sd, planned, travel, today)
            years = sorted({int(s["dep_date"][:4]) for s in segs} | {today.year})
            return ok({"year": year, "days": days, "home": home, "today": today.isoformat(), "years": years,
                       "countries": country_names(conn)})

    @api.get(BASE + "/api/stats")
    def stats_api(request: Request):
        y = request.query_params.get("year")
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            sch = services.schengen(conn)
            summ = stats.summary(segs, locs, home, sched_by_year(sch), int(y) if y else None)
            trip_rows = [services.trip_summary(conn, t["id"], sch) for t in services.trips(conn)]
            longest = stats.trips_ranked([t for t in trip_rows if t["status"] == "actual" and
                                          (not y or (t["start"] or "").startswith(y))])[:5]
            visits = Counter()
            for t in trip_rows:
                if t["status"] == "actual":
                    for c in t["countries"]:
                        if c != home:
                            visits[c] += 1
            airline_names = {r["iata"]: r["name"] for r in conn.execute(
                "SELECT iata, name FROM airlines WHERE active = 1 GROUP BY iata")}
            return ok({**summ, "longest_trips": [{"id": t["id"], "name": t["name"], "nights": t["nights"]} for t in longest],
                       "countries_by_trips": visits.most_common(), "dna": stats.dna(segs, locs, home, today),
                       "countries": country_names(conn), "airline_names": airline_names, "home": home,
                       "years": sorted({int(s["dep_date"][:4]) for s in segs}, reverse=True)})

    @api.get(BASE + "/api/year/{y}")
    def year_api(y: int):
        with db.read() as conn:
            segs, locs, home, today = world(conn)
            sch = services.schengen(conn)
            r = stats.year_review(y, segs, locs, home, sched_by_year(sch))
            airline_names = {x["iata"]: x["name"] for x in conn.execute(
                "SELECT iata, name FROM airlines WHERE active = 1 GROUP BY iata")}
            r["years"] = sorted({int(s["dep_date"][:4]) for s in segs}, reverse=True)
            r["countries_info"] = country_names(conn)
            r["airline_names"] = airline_names
            return ok(r)

    # ------------------------------------------------------------ search

    @api.get(BASE + "/api/search")
    def search(request: Request):
        q = (request.query_params.get("q") or "").strip()[:80]
        if len(q) < 2:
            return ok({"q": q, "results": []})
        res = []
        with db.read() as conn:
            segs = services.segments(conn)
            up = q.upper().replace(" ", "")
            try:
                fn = services.norm_flight(q)
            except Invalid:
                fn = None
            if fn:
                for s in segs:
                    if s.get("flight_number") == fn or s.get("operating_flight_number") == fn:
                        res.append({"type": "flight", "id": s["id"], "title": services._seg_label(s),
                                    "sub": s.get("trip_name"), "href": f"/flights/{s['id']}"})
            idx = airport_index(conn)
            used = used_airports(conn)
            for a in idx.search(q, 6, used):
                res.append({"type": "airport", "id": a["iata"], "title": f"{a['iata']} · {a['name']}",
                            "sub": f"{a['city'] or ''} · used {used.get(a['iata'], 0)}×", "href": f"/airports/{a['iata']}",
                            "used": used.get(a["iata"], 0)})
            for c in conn.execute("SELECT * FROM countries WHERE name LIKE ? OR code = ? ORDER BY name LIMIT 5",
                                  (f"{q}%", up[:2] if len(up) == 2 else "--")):
                res.append({"type": "country", "id": c["code"], "title": c["name"], "sub": c["code"],
                            "href": f"/countries/{c['slug']}"})
            like = f"%{q}%"
            for t in conn.execute("SELECT * FROM trips WHERE name LIKE ? OR notes LIKE ? OR purpose LIKE ? LIMIT 10",
                                  (like, like, like)):
                res.append({"type": "trip", "id": t["id"], "title": t["name"], "sub": t["status"],
                            "href": f"/trips/{t['id']}"})
            for s in segs:
                if s.get("notes") and q.lower() in s["notes"].lower():
                    res.append({"type": "note", "id": s["id"], "title": services._seg_label(s),
                                "sub": s["notes"][:90], "href": f"/flights/{s['id']}"})
            for e in conn.execute("SELECT * FROM evidence WHERE title LIKE ? OR reference LIKE ? OR notes LIKE ? LIMIT 10",
                                  (like, like, like)):
                link = conn.execute("SELECT entity, entity_id FROM evidence_links WHERE evidence_id = ? LIMIT 1",
                                    (e["id"],)).fetchone()
                href = (f"/trips/{link['entity_id']}" if link and link["entity"] == "trip" else
                        f"/flights/{link['entity_id']}" if link and link["entity"] == "segment" else "/export")
                res.append({"type": "evidence", "id": e["id"], "title": e["title"], "sub": e["kind"], "href": href})
            when = _parse_when(q)
            if when:
                a, b, label = when
                hits = [s for s in segs if a <= s["dep_date"] <= b]
                trip_ids = []
                for s in hits:
                    if s.get("trip_id") and s["trip_id"] not in trip_ids:
                        trip_ids.append(s["trip_id"])
                for t in conn.execute(f"SELECT * FROM trips WHERE id IN ({','.join('?' * len(trip_ids))}) OR "
                                      "(start_date <= ? AND COALESCE(end_date, start_date) >= ?)",
                                      trip_ids + [b, a]) if trip_ids else conn.execute(
                        "SELECT * FROM trips WHERE start_date <= ? AND COALESCE(end_date, start_date) >= ?", (b, a)):
                    res.append({"type": "trip", "id": t["id"], "title": t["name"], "sub": label,
                                "href": f"/trips/{t['id']}"})
                for s in hits[:20]:
                    res.append({"type": "flight", "id": s["id"], "title": services._seg_label(s), "sub": label,
                                "href": f"/flights/{s['id']}"})
                res.append({"type": "day", "id": a, "title": f"Calendar: {label}", "sub": "",
                            "href": f"/calendar/{a[:4]}"})
        seen, out = set(), []
        for r in res:
            k = (r["type"], r["id"])
            if k not in seen:
                seen.add(k)
                out.append(r)
        return ok({"q": q, "results": out[:60]})

    # ------------------------------------------------------------ evidence

    @api.post(BASE + "/api/evidence")
    async def new_evidence(request: Request):
        data = await body(request)
        links = [(x["entity"], int(x["id"])) for x in data.get("links") or []]
        with db.tx() as conn:
            return ok({"id": services.add_evidence(conn, data, None, links)}, 201)

    @api.post(BASE + "/api/evidence/upload")
    async def upload_evidence(request: Request):
        """multipart: file + kind + title + entity + entity_id. Stored once by SHA-256, never served publicly."""
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise Invalid({"file": "Choose a file"})
        data = await f.read()
        if not data or len(data) > settings.max_upload_bytes:
            raise Invalid({"file": "Empty or too large (15 MB at most)"})
        kind = _sniff(data)
        if not kind:
            raise Invalid({"file": "Only PDF, PNG, JPEG, HEIC, WebP, .eml or text files"})
        digest = hashlib.sha256(data).hexdigest()
        settings.evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = settings.evidence_dir / digest
        if not path.exists():
            import os
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(data)
        name = re.sub(r"[^\w.\- ]+", "_", (getattr(f, "filename", "") or "file"))[:120]
        links = []
        if form.get("entity") and form.get("entity_id"):
            links.append((form.get("entity"), int(form.get("entity_id"))))
        with db.tx() as conn:
            eid = services.add_evidence(conn, {"kind": form.get("kind") or "other", "title": form.get("title") or name,
                                               "reference": form.get("reference"), "notes": form.get("notes")},
                                        {"sha256": digest, "name": name, "type": kind, "size": len(data)}, links)
        return ok({"id": eid, "sha256": digest}, 201)

    @api.get(BASE + "/api/evidence/{eid:int}/file")
    def evidence_file(eid: int):
        with db.read() as conn:
            e = conn.execute("SELECT * FROM evidence WHERE id = ?", (eid,)).fetchone()
        if not e or not e["file_sha256"]:
            return JSONResponse({"error": "Not found"}, status_code=404)
        path = settings.evidence_dir / e["file_sha256"]
        if not path.is_file():
            return JSONResponse({"error": "File missing"}, status_code=404)
        safe_inline = e["file_type"] in ("application/pdf", "image/png", "image/jpeg", "image/webp")
        return Response(path.read_bytes(), media_type=e["file_type"] if safe_inline else "application/octet-stream",
                        headers={"Content-Disposition": f'{"inline" if safe_inline else "attachment"}; filename="{e["file_name"]}"'})

    @api.post(BASE + "/api/evidence/{eid:int}/link")
    async def evidence_link(eid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            services.link_evidence(conn, eid, data.get("entity"), int(data.get("entity_id")))
        return ok()

    # ------------------------------------------------------------ settings, profile, reconciliation, audit

    @api.get(BASE + "/api/settings")
    def get_settings():
        with db.read() as conn:
            return ok({
                "nationality": services.setting(conn, "nationality"), "home_country": services.setting(conn, "home_country"),
                "home_tz": services.setting(conn, "home_tz", "Europe/London"),
                "profile": [dict(r) for r in conn.execute("SELECT * FROM profile_periods ORDER BY valid_from")],
                "rule": services.rule_applies(conn), "countries": country_names(conn),
                "data_origin": services.setting(conn, "data_origin"), "env": settings.env, "version": VERSION,
                "engine_version": ENGINE_VERSION, "sessions": sessions.count(),
                "counts": {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                           for t in ("trips", "segments", "flights", "border_events", "evidence", "candidates")},
            })

    @api.post(BASE + "/api/settings")
    async def save_settings(request: Request):
        data = await body(request)
        errors = {}
        with db.tx() as conn:
            for k in ("nationality", "home_country"):
                if k in data:
                    v = (data[k] or "").upper()
                    if v and not conn.execute("SELECT 1 FROM countries WHERE code = ?", (v,)).fetchone():
                        errors[k] = "Unknown country code"
                    elif v:
                        services.set_setting(conn, k, v)
            if "home_tz" in data:
                if not timeutil.valid_zone(data["home_tz"]):
                    errors["home_tz"] = "Unknown time zone"
                else:
                    services.set_setting(conn, "home_tz", data["home_tz"])
            if errors:
                raise Invalid(errors)
        return ok()

    @api.post(BASE + "/api/profile")
    async def add_profile(request: Request):
        data = await body(request)
        with db.tx() as conn:
            pid, effect = services.tracked(conn, services.add_profile_period, data)
            return ok({"id": pid, "effect": effect}, 201)

    @api.post(BASE + "/api/profile/{pid:int}/delete")
    def del_profile(pid: int):
        with db.tx() as conn:
            _, effect = services.tracked(conn, services.delete_profile_period, pid)
            return ok({"effect": effect})

    @api.post(BASE + "/api/reconciliations")
    async def add_recon(request: Request):
        data = await body(request)
        with db.tx() as conn:
            return ok({"id": services.add_reconciliation(conn, data)}, 201)

    # ------------------------------------------------------------ compensation (EU261 / UK261)

    def comp_all(conn, today):
        ref = services.compensation_reference(conn)
        names = {r["iata"]: r["name"] for r in conn.execute("SELECT iata, name FROM carriers")}
        names.update({k: v for k, v in ((r["iata"], r["name"]) for r in conn.execute(
            "SELECT iata, name FROM airlines WHERE active = 1 GROUP BY iata")) if k not in names})
        out = []
        for j, gaps in services.compensation_journeys(conn):
            a = compensation.assess(j, ref, today, gaps)
            out.append((j, a, services.claims_for(conn, [l.segment_id for l in j.legs])))
        return out, names

    def unrecorded_trips(conn) -> list[dict]:
        """Past trips with dates but no flights recorded: flights to add before anything can be checked."""
        rows = []
        for t in conn.execute(
                "SELECT t.* FROM trips t WHERE t.status = 'actual' AND NOT EXISTS (SELECT 1 FROM segments s "
                "WHERE s.trip_id = t.id AND s.kind = 'flight') AND (t.start_date IS NOT NULL OR EXISTS "
                "(SELECT 1 FROM border_events e WHERE e.trip_id = t.id)) ORDER BY COALESCE(t.start_date, '')"):
            t = dict(t)
            ev = conn.execute("SELECT min(local_date), max(local_date) FROM border_events WHERE trip_id = ?",
                              (t["id"],)).fetchone()
            refs = [r[0] for r in conn.execute(
                "SELECT DISTINCT e.reference FROM evidence e JOIN evidence_links l ON l.evidence_id = e.id "
                "WHERE l.entity = 'trip' AND l.entity_id = ? AND e.reference IS NOT NULL", (t["id"],))]
            rows.append({"id": t["id"], "name": t["name"], "start": t["start_date"] or ev[0],
                         "end": t["end_date"] or ev[1], "references": refs})
        return rows

    @api.get(BASE + "/api/compensation")
    def compensation_list():
        with db.read() as conn:
            today, _ = services.now_here(conn)
            items, names = comp_all(conn, today)
            journeys = [comp_present.journey_dict(j, a, c, names) for j, a, c in items]
            journeys.sort(key=lambda x: x["date"], reverse=True)
            counts = Counter(x["status"] for x in journeys)
            return ok({"journeys": journeys, "counts": counts, "unrecorded_trips": unrecorded_trips(conn),
                       "disclaimer": comp_present.DISCLAIMER, "rules_version": compensation.RULES_VERSION,
                       "today": today.isoformat()})

    @api.get(BASE + "/api/compensation/rules")
    def compensation_rules():
        with db.read() as conn:
            return ok({"rulesets": [{"id": r.id, "regime": r.regime, "title": r.title,
                                     "valid_from": r.valid_from.isoformat(),
                                     "valid_to": r.valid_to.isoformat() if r.valid_to else None,
                                     "currency": r.currency, "amounts": r.amounts,
                                     "threshold": "3 hours or more" if r.delay_threshold_inclusive else "more than 3 hours",
                                     "arrival": r.arrival_definition, "sources": r.sources}
                                    for r in compensation.RULESETS],
                       "territories": [dict(r) for r in conn.execute(
                           "SELECT t.*, c.name FROM comp_territories t JOIN countries c ON c.code = t.country "
                           "ORDER BY regime, valid_from, country")],
                       "carriers": [dict(r) for r in conn.execute(
                           "SELECT k.*, c.name AS country_name FROM carriers k JOIN countries c "
                           "ON c.code = k.licence_country ORDER BY k.name")],
                       "rules_version": compensation.RULES_VERSION, "disclaimer": comp_present.DISCLAIMER})

    @api.get(BASE + "/api/compensation/{sid:int}")
    def compensation_journey(sid: int):
        with db.read() as conn:
            today, _ = services.now_here(conn)
            items, names = comp_all(conn, today)
            for j, a, c in items:
                if sid in [l.segment_id for l in j.legs]:
                    out = comp_present.journey_dict(j, a, c, names, with_letter=True)
                    out["connections"] = [dict(r) for r in conn.execute(
                        "SELECT id, in_segment_id, out_segment_id, single_booking FROM connections WHERE in_segment_id IN "
                        f"({', '.join('?' * len(out['segment_ids']))})", out["segment_ids"])]
                    out["disruption_rows"] = {r["segment_id"]: dict(r) for r in conn.execute(
                        f"SELECT * FROM disruptions WHERE segment_id IN ({', '.join('?' * len(out['segment_ids']))})",
                        out["segment_ids"])}
                    out["disclaimer"] = comp_present.DISCLAIMER
                    out["today"] = today.isoformat()
                    return ok(out)
            return JSONResponse({"error": "Not found"}, status_code=404)

    @api.post(BASE + "/api/disruptions/{sid:int}")
    async def save_disruption(sid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            services.set_disruption(conn, sid, data)
        return ok()

    @api.post(BASE + "/api/connections/booking")
    async def save_single_booking(request: Request):
        """Whether two connected flights were one booking. Changes nothing about the layover's Schengen answers."""
        data = await body(request)
        try:
            a, b = int(data["in_segment_id"]), int(data["out_segment_id"])
        except (KeyError, TypeError, ValueError):
            raise Invalid({"segment": "Which flights?"})
        with db.tx() as conn:
            cid, effect = services.tracked(conn, services.set_connection, a, b,
                                           {"single_booking": data.get("single_booking")})
        return ok({"id": cid, "effect": effect})

    @api.post(BASE + "/api/claims")
    async def new_claim(request: Request):
        data = await body(request)
        with db.tx() as conn:
            return ok({"id": services.add_claim(conn, data)}, 201)

    @api.post(BASE + "/api/claims/{cid:int}")
    async def edit_claim(cid: int, request: Request):
        data = await body(request)
        with db.tx() as conn:
            services.update_claim(conn, cid, data)
        return ok()

    @api.post(BASE + "/api/claims/{cid:int}/delete")
    def remove_claim(cid: int):
        with db.tx() as conn:
            services.delete_claim(conn, cid)
        return ok()

    @api.get(BASE + "/api/audit")
    def audit_api(request: Request):
        q = request.query_params
        with db.read() as conn:
            rows = conn.execute("SELECT * FROM audit_log WHERE (? = '' OR entity = ?) AND (? = '' OR schengen_effect IS NOT NULL) "
                                "ORDER BY id DESC LIMIT 300", (q.get("entity", ""), q.get("entity", ""),
                                                               "1" if q.get("schengen") == "1" else "")).fetchall()
            return ok({"rows": [dict(r) | {"changes": json.loads(r["changes"])} for r in rows]})

    @api.get(BASE + "/api/review")
    def review_api():
        """Everything that needs a decision: unknown transits, unpaired crossings, records marked needs_review."""
        with db.read() as conn:
            sch = services.schengen(conn)
            items = [r.__dict__ for r in sch.derived.reviews]
            for s in services.segments(conn, "s.confidence IN ('needs_review', 'partial')"):
                items.append({"kind": s["confidence"], "message": f"{services._seg_label(s)} is marked "
                              f"{s['confidence'].replace('_', ' ')}", "trip_id": s["trip_id"], "segment_id": s["id"],
                              "day": s["dep_date"]})
            for s in services.segments(conn, "s.kind = 'flight' AND (s.origin_airport IS NULL OR s.dest_airport IS NULL)"):
                items.append({"kind": "missing_airports", "message": f"{services._seg_label(s)}: airports missing",
                              "trip_id": s["trip_id"], "segment_id": s["id"], "day": s["dep_date"]})
            pending = conn.execute("SELECT count(*) FROM candidates WHERE status = 'pending'").fetchone()[0]
            return ok({"items": items, "candidates_pending": pending, "layovers": [
                _layover(l) for l in services.layovers(conn) if not l["connection"] or
                l["connection"]["passed_immigration"] == "unknown"]})

    # ------------------------------------------------------------ intake

    @api.get(BASE + "/api/candidates")
    def list_candidates(request: Request):
        with db.read() as conn:
            rows = conn.execute("SELECT id, channel, label, status, report, created_at, decided_at FROM candidates "
                                "ORDER BY status = 'pending' DESC, id DESC LIMIT 200").fetchall()
            out = []
            for r in rows:
                rep = json.loads(r["report"]) if r["report"] else {}
                out.append({k: r[k] for k in ("id", "channel", "label", "status", "created_at", "decided_at")} |
                           {"errors": len(rep.get("errors") or []), "warnings": len(rep.get("warnings") or []),
                            "summary": rep.get("summary"), "effect": rep.get("effect")})
            return ok({"candidates": out})

    @api.get(BASE + "/api/candidates/{cid:int}")
    def get_candidate(cid: int):
        with db.read() as conn:
            c = intake.candidate(conn, cid)
            if not c:
                return JSONResponse({"error": "Not found"}, status_code=404)
            return ok(c)

    @api.post(BASE + "/api/candidates")
    async def new_candidate(request: Request):
        data = await body(request)
        payload = data.get("payload")
        if not isinstance(payload, str):
            payload = json.dumps(payload)
        channel = data.get("channel") if data.get("channel") in ("json", "ai") else "json"
        cid = intake.submit(db, channel, payload, data.get("label"))
        with db.read() as conn:
            return ok(intake.candidate(conn, cid), 201)

    @api.post(BASE + "/api/candidates/{cid:int}/edit")
    async def edit_candidate(cid: int, request: Request):
        data = await body(request)
        payload = data.get("payload")
        if not isinstance(payload, str):
            payload = json.dumps(payload)
        return ok(intake.edit(db, cid, payload))

    @api.post(BASE + "/api/candidates/{cid:int}/approve")
    async def approve_candidate(cid: int, request: Request):
        data = await body(request)
        return ok(intake.approve(db, cid, bool(data.get("override_warnings"))))

    @api.post(BASE + "/api/candidates/{cid:int}/reject")
    def reject_candidate(cid: int):
        intake.reject(db, cid)
        return ok()

    @api.post(BASE + "/api/candidates/approve-many")
    async def approve_many(request: Request):
        """Batch approval: only candidates with no errors and no duplicate warnings are approved."""
        data = await body(request)
        done, skipped = [], []
        for cid in [int(x) for x in data.get("ids") or []][:100]:
            with db.read() as conn:
                c = intake.candidate(conn, cid)
            rep = (c or {}).get("report") or {}
            if not c or c["status"] != "pending" or rep.get("errors") or any(
                    w.get("code") == "duplicate" for w in rep.get("warnings") or []):
                skipped.append(cid)
                continue
            try:
                intake.approve(db, cid)
                done.append(cid)
            except Invalid:
                skipped.append(cid)
        return ok({"approved": done, "skipped": skipped})

    @api.post(BASE + "/api/import/upload")
    async def import_upload(request: Request):
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise Invalid({"file": "Choose a CSV or XLSX file"})
        data = await f.read()
        name = getattr(f, "filename", "") or "upload.csv"
        if not name.lower().endswith((".csv", ".tsv", ".txt", ".xlsx")):
            raise Invalid({"file": "CSV, TSV or XLSX"})
        rows = intake.read_table(name, data)
        det = intake.detect(rows)
        token = hashlib.sha256(data).hexdigest()[:16]
        tmp = settings.data_dir / "imports"
        tmp.mkdir(mode=0o700, exist_ok=True)
        (tmp / f"{token}.json").write_text(json.dumps({"name": name, "rows": rows}))
        return ok({"token": token, "name": name, **det})

    @api.post(BASE + "/api/import/preview")
    async def import_preview(request: Request):
        data = await body(request)
        rows, name = _import_rows(data.get("token"))
        mapping = {k: int(v) for k, v in (data.get("mapping") or {}).items() if v not in (None, "")}
        country = (data.get("country") or "").upper() or None
        bundle, notes = intake.sheet_to_bundle(rows, mapping, bool(data.get("has_header", True)), country,
                                               data.get("date_order", "dmy") == "dmy")
        report = intake.check(db, bundle) if bundle["trips"] else {"errors": [{"path": "$", "message": "No usable rows"}]}
        return ok({"bundle": bundle, "row_notes": notes, "report": report})

    @api.post(BASE + "/api/import/submit")
    async def import_submit(request: Request):
        data = await body(request)
        rows, name = _import_rows(data.get("token"))
        mapping = {k: int(v) for k, v in (data.get("mapping") or {}).items() if v not in (None, "")}
        bundle, notes = intake.sheet_to_bundle(rows, mapping, bool(data.get("has_header", True)),
                                               (data.get("country") or "").upper() or None,
                                               data.get("date_order", "dmy") == "dmy")
        cid = intake.submit(db, "spreadsheet", json.dumps(bundle), f"Spreadsheet: {name}")
        (settings.data_dir / "imports" / f"{data.get('token')}.json").unlink(missing_ok=True)
        return ok({"id": cid}, 201)

    def _import_rows(token):
        if not token or not re.match(r"^[0-9a-f]{16}$", str(token)):
            raise Invalid({"token": "Upload the file again"})
        p = settings.data_dir / "imports" / f"{token}.json"
        if not p.exists():
            raise Invalid({"token": "Upload the file again"})
        d = json.loads(p.read_text())
        return d["rows"], d["name"]

    @api.get(BASE + "/api/schema")
    def schema_doc():
        return ok({"schema": intake.SCHEMA_ID, "doc": "docs/JSON-SCHEMA.md", "example": EXAMPLE_BUNDLE})

    # ------------------------------------------------------------ exports

    @api.get(BASE + "/api/export/{what}")
    def export(what: str):
        with db.read() as conn:
            stamp = date.today().isoformat()
            if what == "backup.json":
                return Response(exports.dumps(exports.full_backup(conn)), media_type="application/json",
                                headers={"Content-Disposition": f'attachment; filename="fly-backup-{stamp}.json"'})
            if what == "flights.csv":
                return Response(exports.flights_csv(conn), media_type="text/csv; charset=utf-8",
                                headers={"Content-Disposition": f'attachment; filename="fly-flights-{stamp}.csv"'})
            if what == "journeys.csv":
                return Response(exports.flights_csv(conn, True), media_type="text/csv; charset=utf-8",
                                headers={"Content-Disposition": f'attachment; filename="fly-journeys-{stamp}.csv"'})
            if what == "trips.csv":
                return Response(exports.trips_csv(conn), media_type="text/csv; charset=utf-8",
                                headers={"Content-Disposition": f'attachment; filename="fly-trips-{stamp}.csv"'})
            if what == "schengen.csv":
                return Response(exports.schengen_csv(conn), media_type="text/csv; charset=utf-8",
                                headers={"Content-Disposition": f'attachment; filename="fly-schengen-{stamp}.csv"'})
            if what == "schengen-report.json":
                return ok(exports.schengen_report(conn))
        return JSONResponse({"error": "Not found"}, status_code=404)

    app.include_router(api)
    # Move the catch-all shell to the end so API routes win.
    shell_route = next(r for r in app.router.routes if getattr(r, "endpoint", None) is shell)
    app.router.routes.remove(shell_route)
    app.router.routes.append(shell_route)
    return app


def _parse_day(v) -> date:
    try:
        return date.fromisoformat(str(v))
    except (TypeError, ValueError):
        raise Invalid({"date": "Use YYYY-MM-DD"})


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")


def _parse_when(q: str):
    """'2026', 'September 2026', 'sep 2026', '4 Sep 2026', '2026-09-04' -> (start, end, label)."""
    s = q.strip().lower()
    m = re.match(r"^(\d{4})$", s)
    if m:
        y = int(m[1])
        return f"{y}-01-01", f"{y}-12-31", str(y)
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        return s, s, s
    m = re.match(r"^([a-z]{3,9})\s+(\d{4})$", s)
    if m:
        mo = next((i for i, n in enumerate(MONTHS, 1) if n.startswith(m[1])), None)
        if mo:
            y = int(m[2])
            end = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)).isoformat()
            return f"{y}-{mo:02d}-01", end, f"{MONTHS[mo - 1].title()} {y}"
    m = re.match(r"^(\d{1,2})\s+([a-z]{3,9})\s+(\d{4})$", s)
    if m:
        mo = next((i for i, n in enumerate(MONTHS, 1) if n.startswith(m[2])), None)
        if mo:
            try:
                d = date(int(m[3]), mo, int(m[1])).isoformat()
                return d, d, d
            except ValueError:
                return None
    return None


def _sniff(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1"):
        return "image/heic"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    try:
        text = data[:4096].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if re.search(r"^(Received|From|Subject|Date|Message-ID|MIME-Version):", text, re.M | re.I):
        return "message/rfc822"
    return "text/plain"


EXAMPLE_BUNDLE = {
    "schema": "fly.bundle/1",
    "trips": [{
        "ref": "bergen", "status": "actual", "confidence": "verified",
        "segments": [
            {"ref": "out1", "kind": "flight", "origin": "LHR", "destination": "AMS",
             "departure": {"date": "2026-09-04", "time": "07:25"}, "arrival": {"date": "2026-09-04", "time": "09:45"},
             "flight": {"number": "KL1000"}},
            {"ref": "out2", "kind": "flight", "origin": "AMS", "destination": "BGO",
             "departure": {"date": "2026-09-04", "time": "11:00"}, "arrival": {"date": "2026-09-04", "time": "12:35"},
             "flight": {"number": "KL1183"}},
        ],
        "connections": [{"after": "out1", "before": "out2", "passed_immigration": "yes"}],
        "evidence": [{"kind": "booking_email", "title": "KLM booking confirmation", "reference": "search: KL1000",
                      "links": ["trip"]}],
    }],
}
