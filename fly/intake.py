"""Imports, JSON paste and AI candidates: everything from outside arrives as a *bundle* (docs/JSON-SCHEMA.md).

    candidate -> schema validation -> logical validation (dry run) -> preview -> human approval -> history

A bundle is validated strictly: unknown fields are rejected, types are checked, dates must be real dates and
airports must exist. Nothing is written until you approve it; approval runs the same services as the forms,
with source 'import' or 'ai'.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET

from . import services
from .services import Invalid

SCHEMA_ID = "fly.bundle/1"
MAX_TRIPS = 500
MAX_SEGMENTS = 40

TRIP_KEYS = {"ref", "name", "status", "start_date", "end_date", "destination_country", "purpose", "notes",
             "confidence", "segments", "connections", "border_events", "evidence"}
SEG_KEYS = {"ref", "kind", "status", "origin", "destination", "origin_place", "destination_place", "departure",
            "arrival", "actual_departure", "actual_arrival", "flight", "confidence", "notes"}
POINT_KEYS = {"date", "time"}
PLACE_KEYS = {"name", "kind", "country", "tz", "lat", "lon"}
FLIGHT_KEYS = {"number", "airline", "operating_number", "operating_airline", "aircraft", "registration", "seat",
               "cabin", "terminal_departure", "gate_departure", "terminal_arrival", "gate_arrival",
               "booking_reference", "ticket_number"}
CONN_KEYS = {"after", "before", "passed_immigration", "left_airport", "overnight", "notes", "confidence"}
EVENT_KEYS = {"kind", "date", "time", "airport", "place", "country", "segment", "side", "status", "confidence",
              "notes"}
EVID_KEYS = {"kind", "title", "reference", "notes", "links"}


# ---------------------------------------------------------------- schema validation

class Problems:
    def __init__(self):
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def err(self, path, msg):
        self.errors.append({"path": path, "message": msg})

    def warn(self, path, msg, code="warning"):
        self.warnings.append({"path": path, "message": msg, "code": code})


def _keys(obj, allowed, path, p: Problems):
    if not isinstance(obj, dict):
        p.err(path, "Must be an object")
        return False
    extra = sorted(set(obj) - allowed)
    if extra:
        p.err(path, f"Unknown field(s): {', '.join(extra)}")
    return True


def _str(obj, key, path, p, maxlen=500, required=False, pattern=None):
    v = obj.get(key)
    if v is None:
        if required:
            p.err(f"{path}.{key}", "Required")
        return None
    if not isinstance(v, str):
        p.err(f"{path}.{key}", "Must be text")
        return None
    if len(v) > maxlen:
        p.err(f"{path}.{key}", f"At most {maxlen} characters")
    if pattern and not re.match(pattern, v):
        p.err(f"{path}.{key}", "Wrong format")
    return v


def _iso(obj, key, path, p, required=False):
    v = _str(obj, key, path, p, 10, required, r"^\d{4}-\d{2}-\d{2}$")
    if v:
        try:
            date.fromisoformat(v)
        except ValueError:
            p.err(f"{path}.{key}", "Not a real date")
    return v


def validate_schema(bundle) -> Problems:
    p = Problems()
    if not isinstance(bundle, dict):
        p.err("$", "The bundle must be a JSON object")
        return p
    extra = set(bundle) - {"schema", "trips", "source_note"}
    if extra:
        p.err("$", f"Unknown field(s): {', '.join(sorted(extra))}")
    if bundle.get("schema") != SCHEMA_ID:
        p.err("$.schema", f'Must be "{SCHEMA_ID}"')
    trips = bundle.get("trips")
    if not isinstance(trips, list) or not trips:
        p.err("$.trips", "A non-empty list of trips")
        return p
    if len(trips) > MAX_TRIPS:
        p.err("$.trips", f"At most {MAX_TRIPS} trips per bundle")
    for i, t in enumerate(trips):
        tp = f"$.trips[{i}]"
        if not _keys(t, TRIP_KEYS, tp, p):
            continue
        _str(t, "ref", tp, p, 40)
        _str(t, "name", tp, p, 160)
        if t.get("status") not in (None, "actual", "planned"):
            p.err(f"{tp}.status", "actual or planned")
        _iso(t, "start_date", tp, p)
        _iso(t, "end_date", tp, p)
        _str(t, "destination_country", tp, p, 2, pattern=r"^[A-Z]{2}$")
        _str(t, "purpose", tp, p, 200)
        _str(t, "notes", tp, p, 8000)
        if t.get("confidence") not in (None,) + services.CONFIDENCE:
            p.err(f"{tp}.confidence", "verified, probable, partial or needs_review")
        segs = t.get("segments") or []
        if not isinstance(segs, list) or len(segs) > MAX_SEGMENTS:
            p.err(f"{tp}.segments", f"A list of at most {MAX_SEGMENTS}")
            segs = []
        refs = set()
        for j, s in enumerate(segs):
            sp = f"{tp}.segments[{j}]"
            if not _keys(s, SEG_KEYS, sp, p):
                continue
            r = _str(s, "ref", sp, p, 40)
            if r:
                if r in refs:
                    p.err(f"{sp}.ref", "Duplicate ref")
                refs.add(r)
            if s.get("kind", "flight") not in services.KINDS:
                p.err(f"{sp}.kind", "flight, train, ferry, bus, car, walk or other")
            if s.get("status") not in (None, "actual", "planned", "cancelled"):
                p.err(f"{sp}.status", "actual, planned or cancelled")
            for k in ("origin", "destination"):
                _str(s, k, sp, p, 3, pattern=r"^[A-Z]{3}$")
            for k in ("origin_place", "destination_place"):
                if s.get(k) is not None and _keys(s[k], PLACE_KEYS, f"{sp}.{k}", p):
                    _str(s[k], "name", f"{sp}.{k}", p, 120, required=True)
                    _str(s[k], "country", f"{sp}.{k}", p, 2, required=True, pattern=r"^[A-Z]{2}$")
                    _str(s[k], "tz", f"{sp}.{k}", p, 64, required=True)
            for k in ("departure", "arrival", "actual_departure", "actual_arrival"):
                pt = s.get(k)
                if pt is None:
                    if k == "departure":
                        p.err(f"{sp}.departure", "Required (at least a date)")
                    continue
                if _keys(pt, POINT_KEYS, f"{sp}.{k}", p):
                    _iso(pt, "date", f"{sp}.{k}", p, required=(k == "departure"))
                    _str(pt, "time", f"{sp}.{k}", p, 5, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
            fl = s.get("flight")
            if fl is not None:
                if _keys(fl, FLIGHT_KEYS, f"{sp}.flight", p):
                    for k in FLIGHT_KEYS - {"cabin"}:
                        _str(fl, k, f"{sp}.flight", p, 40)
                    if fl.get("cabin") not in (None,) + services.CABINS:
                        p.err(f"{sp}.flight.cabin", "economy, premium_economy, business, first or other")
            if s.get("confidence") not in (None,) + services.CONFIDENCE:
                p.err(f"{sp}.confidence", "verified, probable, partial or needs_review")
            _str(s, "notes", sp, p, 8000)
        for j, c in enumerate(t.get("connections") or []):
            cp = f"{tp}.connections[{j}]"
            if not _keys(c, CONN_KEYS, cp, p):
                continue
            for k in ("after", "before"):
                v = _str(c, k, cp, p, 40, required=True)
                if v and v not in refs:
                    p.err(f"{cp}.{k}", f"No segment with ref {v!r} in this trip")
            for k in ("passed_immigration", "left_airport", "overnight"):
                if c.get(k) not in (None,) + services.TRI:
                    p.err(f"{cp}.{k}", "yes, no or unknown")
        for j, e in enumerate(t.get("border_events") or []):
            ep = f"{tp}.border_events[{j}]"
            if not _keys(e, EVENT_KEYS, ep, p):
                continue
            if e.get("kind") not in ("entry", "exit", "none"):
                p.err(f"{ep}.kind", "entry, exit or none")
            _iso(e, "date", ep, p, required=True)
            _str(e, "time", ep, p, 5, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
            _str(e, "airport", ep, p, 3, pattern=r"^[A-Z]{3}$")
            _str(e, "country", ep, p, 2, pattern=r"^[A-Z]{2}$")
            seg = _str(e, "segment", ep, p, 40)
            if seg and seg not in refs:
                p.err(f"{ep}.segment", f"No segment with ref {seg!r} in this trip")
            if seg and e.get("side") not in ("departure", "arrival"):
                p.err(f"{ep}.side", "departure or arrival (with segment)")
            if e.get("confidence") not in (None,) + services.CONFIDENCE:
                p.err(f"{ep}.confidence", "verified, probable, partial or needs_review")
        for j, ev in enumerate(t.get("evidence") or []):
            vp = f"{tp}.evidence[{j}]"
            if not _keys(ev, EVID_KEYS, vp, p):
                continue
            if ev.get("kind") not in services.EVIDENCE_KINDS:
                p.err(f"{vp}.kind", "One of: " + ", ".join(services.EVIDENCE_KINDS))
            _str(ev, "title", vp, p, 200, required=True)
            links = ev.get("links") or []
            if not isinstance(links, list) or any(not isinstance(x, str) or (x != "trip" and x not in refs) for x in links):
                p.err(f"{vp}.links", 'A list of "trip" and/or segment refs')
    return p


# ---------------------------------------------------------------- apply (used for dry runs and approval)

def _seg_data(s: dict, trip_id: int | None, place_ids: dict) -> dict:
    dep, arr = s.get("departure") or {}, s.get("arrival") or {}
    adep, aarr = s.get("actual_departure") or {}, s.get("actual_arrival") or {}
    fl = s.get("flight") or {}
    return {
        "trip_id": trip_id, "kind": s.get("kind", "flight"), "status": s.get("status", "actual"),
        "origin_airport": s.get("origin"), "dest_airport": s.get("destination"),
        "origin_place_id": place_ids.get("origin"), "dest_place_id": place_ids.get("destination"),
        "dep_date": dep.get("date"), "dep_time": dep.get("time"), "arr_date": arr.get("date"),
        "arr_time": arr.get("time"), "actual_dep_date": adep.get("date"), "actual_dep_time": adep.get("time"),
        "actual_arr_date": aarr.get("date"), "actual_arr_time": aarr.get("time"),
        "confidence": s.get("confidence", "verified"), "notes": s.get("notes"),
        "dep_tz": (s.get("origin_place") or {}).get("tz"), "arr_tz": (s.get("destination_place") or {}).get("tz"),
        "flight_number": fl.get("number"), "airline_iata": fl.get("airline"),
        "operating_flight_number": fl.get("operating_number"), "operating_airline_iata": fl.get("operating_airline"),
        "aircraft_type": fl.get("aircraft"), "registration": fl.get("registration"), "seat": fl.get("seat"),
        "cabin": fl.get("cabin"), "dep_terminal": fl.get("terminal_departure"), "dep_gate": fl.get("gate_departure"),
        "arr_terminal": fl.get("terminal_arrival"), "arr_gate": fl.get("gate_arrival"),
        "booking_reference": fl.get("booking_reference"), "ticket_number": fl.get("ticket_number"),
    }


def apply(conn, bundle: dict, source: str, collect: Problems | None = None) -> dict:
    """Write a validated bundle. With ``collect``, record per-item failures instead of stopping at the first."""
    created = {"trips": [], "segments": [], "connections": [], "border_events": [], "evidence": []}
    for i, t in enumerate(bundle["trips"]):
        tp = f"$.trips[{i}]"
        try:
            tid = services.create_trip(conn, {k: t.get(k) for k in ("name", "status", "start_date", "end_date",
                                                                   "destination_country", "purpose", "notes",
                                                                   "confidence")}, source)
        except Invalid as e:
            if collect is None:
                raise
            for k, v in e.errors.items():
                collect.err(f"{tp}.{k}", v)
            continue
        created["trips"].append(tid)
        refs = {}
        for j, s in enumerate(t.get("segments") or []):
            sp = f"{tp}.segments[{j}]"
            place_ids = {}
            try:
                for side, key in (("origin", "origin_place"), ("destination", "destination_place")):
                    if s.get(key):
                        place_ids[side] = _place(conn, s[key], source)
                data = _seg_data(s, tid, place_ids)
                if collect is not None:
                    chk = services.check_segment(conn, data)
                    for w in chk["warnings"]:
                        collect.warn(sp, w["message"], w.get("code", "warning"))
                    for dup in chk["duplicates"]:
                        collect.warn(sp, f"Possible duplicate of #{dup['id']} ({dup['label']}): {', '.join(dup['why'])}",
                                     "duplicate")
                sid = services.create_segment(conn, data, source)
            except Invalid as e:
                if collect is None:
                    raise Invalid({f"{sp}.{k}": v for k, v in e.errors.items()})
                for k, v in e.errors.items():
                    collect.err(f"{sp}.{k}", v)
                continue
            created["segments"].append(sid)
            if s.get("ref"):
                refs[s["ref"]] = sid
        for j, c in enumerate(t.get("connections") or []):
            if c["after"] in refs and c["before"] in refs:
                try:
                    created["connections"].append(services.set_connection(conn, refs[c["after"]], refs[c["before"]], c, source))
                except Invalid as e:
                    if collect is None:
                        raise
                    for k, v in e.errors.items():
                        collect.err(f"{tp}.connections[{j}].{k}", v)
        for j, e in enumerate(t.get("border_events") or []):
            data = {"kind": e["kind"], "local_date": e["date"], "local_time": e.get("time"), "airport": e.get("airport"),
                    "country": e.get("country"), "trip_id": tid, "status": e.get("status") or t.get("status", "actual"),
                    "confidence": e.get("confidence", "verified"), "notes": e.get("notes"),
                    "segment_id": refs.get(e.get("segment")), "segment_side": e.get("side") if e.get("segment") else None}
            if e.get("place"):
                data["place_id"] = _place(conn, e["place"], source) if isinstance(e["place"], dict) else None
            try:
                created["border_events"].append(services.create_event(conn, data, source))
            except Invalid as ex:
                if collect is None:
                    raise
                for k, v in ex.errors.items():
                    collect.err(f"{tp}.border_events[{j}].{k}", v)
        for ev in t.get("evidence") or []:
            links = [("trip", tid) if x == "trip" else ("segment", refs[x]) for x in ev.get("links") or ["trip"]
                     if x == "trip" or x in refs]
            created["evidence"].append(services.add_evidence(conn, ev, None, links, source))
    return created


def _place(conn, p: dict, source) -> int:
    row = conn.execute("SELECT id FROM places WHERE name = ? AND country = ?", (p["name"], p["country"])).fetchone()
    if row:
        return row[0]
    return services.add_place(conn, p, source)


class _Rollback(Exception):
    pass


def check(db, bundle) -> dict:
    """Full check: schema, then a dry run of the whole bundle (rolled back) for logic, duplicates and effect."""
    p = validate_schema(bundle)
    report = {"errors": p.errors, "warnings": p.warnings, "summary": None, "effect": None}
    if p.errors:
        return report
    try:
        with db.tx() as conn:
            before = services.schengen(conn)
            created = apply(conn, bundle, "import", p)
            after = services.schengen(conn, before.today)
            report["effect"] = services.effect_words(before.ledger, after.ledger, before.today)
            report["summary"] = {k: len(v) for k, v in created.items()}
            # Includes items about an existing trip that the new records contradict (stay_conflict).
            new_reviews = [r.__dict__ for r in after.derived.reviews
                           if r.trip_id in created["trips"] or r.related_trip_id in created["trips"]]
            for r in new_reviews:
                p.warn(f"trip {r['trip_id']}", r["message"], r["kind"])
            report["trips"] = [_preview_trip(conn, tid, after) for tid in created["trips"]]
            raise _Rollback()
    except _Rollback:
        pass
    report["errors"], report["warnings"] = p.errors, p.warnings
    return report


def _preview_trip(conn, tid, sch):
    s = services.trip_summary(conn, tid, sch)
    return {"name": s["name"], "start": s["start"], "end": s["end"], "status": s["status"],
            "segments": [services._seg_label(x) for x in s["segments"]], "countries": s["countries"],
            "schengen_days": s["schengen_days"], "schengen_days_high": s["schengen_days_high"],
            "crossings": [f"{c['kind']} {c['day']} {c['where']}" for c in s["crossings"]],
            "events": len(s["events"])}


# ---------------------------------------------------------------- candidates

def submit(db, channel: str, payload: str, label: str | None = None) -> int:
    if len(payload) > 2_000_000:
        raise Invalid({"payload": "Too large (2 MB at most)"})
    try:
        bundle = json.loads(payload)
    except ValueError as e:
        raise Invalid({"payload": f"Not valid JSON: {e.msg} (line {e.lineno}, column {e.colno})"})
    report = check(db, bundle)
    with db.tx() as conn:
        cur = conn.execute("INSERT INTO candidates (channel, label, payload, report) VALUES (?, ?, ?, ?)",
                           (channel, (label or "")[:120] or None, json.dumps(bundle, ensure_ascii=False),
                            json.dumps(report, default=str)))
        return cur.lastrowid


def candidate(conn, cid) -> dict | None:
    r = conn.execute("SELECT * FROM candidates WHERE id = ?", (cid,)).fetchone()
    if not r:
        return None
    r = dict(r)
    for k in ("payload", "edited", "report", "result"):
        r[k] = json.loads(r[k]) if r[k] else None
    return r


def edit(db, cid, payload: str) -> dict:
    try:
        bundle = json.loads(payload)
    except ValueError as e:
        raise Invalid({"payload": f"Not valid JSON: {e.msg} (line {e.lineno})"})
    report = check(db, bundle)
    with db.tx() as conn:
        row = conn.execute("SELECT status FROM candidates WHERE id = ?", (cid,)).fetchone()
        if not row or row[0] != "pending":
            raise Invalid({"candidate": "Only pending candidates can be edited"})
        conn.execute("UPDATE candidates SET edited = ?, report = ? WHERE id = ?",
                     (json.dumps(bundle, ensure_ascii=False), json.dumps(report, default=str), cid))
    return report


def approve(db, cid, override_warnings=False) -> dict:
    with db.tx() as conn:
        c = candidate(conn, cid)
        if not c or c["status"] != "pending":
            raise Invalid({"candidate": "Not pending"})
        bundle = c["edited"] or c["payload"]
        p = validate_schema(bundle)
        if p.errors:
            raise Invalid({"bundle": "Fix the errors first"})
        dup_warnings = [w for w in (c["report"] or {}).get("warnings", []) if w.get("code") == "duplicate"]
        if dup_warnings and not override_warnings:
            raise Invalid({"duplicates": f"{len(dup_warnings)} possible duplicate(s): review, then approve anyway"})
        source = "ai" if c["channel"] == "ai" else "import"
        before = services.schengen(conn)
        created = apply(conn, bundle, source)
        after = services.schengen(conn, before.today)
        effect = services.effect_words(before.ledger, after.ledger, before.today)
        conn.execute("UPDATE candidates SET status = 'approved', result = ?, decided_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                     "WHERE id = ?", (json.dumps(created), cid))
        services.audit(conn, "candidate", cid, "update", {"status": ["pending", "approved"], "created": [None, created]},
                       source, effect)
        return {"created": created, "effect": effect}


def reject(db, cid) -> None:
    with db.tx() as conn:
        c = conn.execute("SELECT status FROM candidates WHERE id = ?", (cid,)).fetchone()
        if not c or c[0] != "pending":
            raise Invalid({"candidate": "Not pending"})
        conn.execute("UPDATE candidates SET status = 'rejected', decided_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                     "WHERE id = ?", (cid,))
        services.audit(conn, "candidate", cid, "update", {"status": ["pending", "rejected"]}, "manual")


# ---------------------------------------------------------------- spreadsheets

def read_table(name: str, data: bytes) -> list[list[str]]:
    """Rows of cells from a CSV/TSV or the first sheet of an XLSX (read with the standard library only)."""
    lower = name.lower()
    if lower.endswith(".xlsx"):
        return _xlsx_rows(data)
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in row)]


def _xlsx_rows(data: bytes) -> list[list[str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Invalid({"file": "Not a readable .xlsx file"})
    names = z.namelist()
    if sum(z.getinfo(n).file_size for n in names) > 50 * 1024 * 1024:
        raise Invalid({"file": "Spreadsheet too large once unpacked"})
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    sheet = "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in names else \
        next((n for n in sorted(names) if n.startswith("xl/worksheets/sheet")), None)
    if not sheet:
        raise Invalid({"file": "No worksheet found"})
    date_styles = _date_styles(z, ns) if "xl/styles.xml" in names else set()
    rows = []
    for row in ET.fromstring(z.read(sheet)).iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            ref = c.get("r", "")
            col = _col(re.match(r"[A-Z]+", ref).group(0)) if re.match(r"[A-Z]+", ref) else len(cells)
            t = c.get("t")
            v = c.find("m:v", ns)
            val = ""
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
            elif v is not None and v.text is not None:
                val = v.text
                if c.get("s") and int(c.get("s")) in date_styles:
                    try:
                        val = (datetime(1899, 12, 30) + timedelta(days=float(val))).date().isoformat()
                    except (ValueError, OverflowError):
                        pass
            cells[col] = val.strip()
        if cells and any(cells.values()):
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
    return rows


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _date_styles(z, ns) -> set[int]:
    root = ET.fromstring(z.read("xl/styles.xml"))
    custom = {}
    nf = root.find("m:numFmts", ns)
    if nf is not None:
        for f in nf.findall("m:numFmt", ns):
            custom[int(f.get("numFmtId"))] = f.get("formatCode", "")
    out = set()
    xfs = root.find("m:cellXfs", ns)
    if xfs is None:
        return out
    for i, xf in enumerate(xfs.findall("m:xf", ns)):
        fid = int(xf.get("numFmtId", "0"))
        code = custom.get(fid, "")
        if 14 <= fid <= 22 or 45 <= fid <= 47 or (code and re.search(r"[dy]", code, re.I) and not re.search(r"\[h", code)):
            out.add(i)
    return out


FIELDS = {
    "entered": ("date entered", "entered", "entry", "arrived", "arrival", "in", "from", "start", "date in"),
    "left": ("date left", "left", "exit", "departed", "departure", "out", "to", "end", "date out"),
    "flights": ("flight", "flights", "flight number", "flight numbers", "flight no", "flight no."),
    "notes": ("notes", "note", "layover", "layovers", "comments", "comment", "remarks"),
    "country": ("country", "destination", "where"),
}


def detect(rows: list[list[str]]) -> dict:
    """Guess which columns mean what. Returns header, mapping {field: column index}, sample rows."""
    if not rows:
        raise Invalid({"file": "The sheet is empty"})
    header = rows[0]
    mapping = {}
    for i, h in enumerate(header):
        hl = re.sub(r"\s+", " ", h.strip().lower())
        for field, names in FIELDS.items():
            if field not in mapping and (hl in names or any(hl.startswith(n) for n in names if len(n) > 3)):
                mapping[field] = i
                break
    has_header = bool(mapping)
    body = rows[1:] if has_header else rows
    if not has_header:
        for i in range(len(rows[0])):
            col = [r[i] for r in rows[:20] if i < len(r)]
            if all(parse_date(c) for c in col if c):
                if "entered" not in mapping:
                    mapping["entered"] = i
                elif "left" not in mapping:
                    mapping["left"] = i
            elif sum(1 for c in col if FLIGHT_IN_TEXT.search(c.upper())) >= max(1, len(col) // 2) and "flights" not in mapping:
                mapping["flights"] = i
    return {"header": header if has_header else None, "mapping": mapping, "rows": len(body),
            "sample": body[:8], "columns": len(max(rows, key=len))}


FLIGHT_IN_TEXT = re.compile(r"\b([A-Z][A-Z0-9]|[0-9][A-Z])\s?(\d{1,4}[A-Z]?)\b")
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_date(s: str, day_first: bool = True) -> str | None:
    """ISO date from common spreadsheet formats. UK day-first for numeric dates. None if not a date."""
    s = (s or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})$", s)
        if m:
            a, b, y = int(m[1]), int(m[2]), int(m[3])
            d, mo = (a, b) if day_first else (b, a)
        else:
            m = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{2,4})$", s)
            if not m:
                m2 = re.match(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{2,4})$", s)
                if not m2:
                    return None
                mo, d, y = MONTHS.get(m2[1].lower()), int(m2[2]), int(m2[3])
            else:
                d, mo, y = int(m[1]), MONTHS.get(m[2].lower()), int(m[3])
            if not mo:
                return None
        if y < 100:
            y += 2000
    try:
        return date(y, mo, d).isoformat()
    except (ValueError, TypeError):
        return None


def sheet_to_bundle(rows: list[list[str]], mapping: dict, has_header: bool, country: str | None,
                    day_first: bool = True) -> tuple[dict, list[dict]]:
    """Each row = one Schengen stay: recorded entry and exit (confidence 'probable', source: your spreadsheet),
    plus flights with only a number and date (airports unknown until you add them). Returns (bundle, row notes)."""
    body = rows[1:] if has_header else rows
    trips, notes = [], []
    for i, r in enumerate(body, start=2 if has_header else 1):
        def cell(field):
            j = mapping.get(field)
            return r[j].strip() if j is not None and j < len(r) else ""
        ent, lft = parse_date(cell("entered"), day_first), parse_date(cell("left"), day_first)
        raw_e, raw_l = cell("entered"), cell("left")
        row_notes = []
        if raw_e and not ent:
            row_notes.append(f"Couldn't read the entry date {raw_e!r}")
        if raw_l and not lft:
            row_notes.append(f"Couldn't read the exit date {raw_l!r}")
        if not ent and not lft:
            notes.append({"row": i, "skipped": True, "notes": row_notes or ["No dates"]})
            continue
        if ent and lft and lft < ent:
            row_notes.append("Exit is before entry: check the row")
        ctry = (cell("country").upper()[:2] if len(cell("country")) == 2 else None) or country
        fns = []
        for m in FLIGHT_IN_TEXT.finditer(cell("flights").upper()):
            try:
                fns.append(services.norm_flight(m.group(0)))
            except Invalid:
                pass
        segs, events = [], []
        if fns:
            if len(fns) > 2:
                row_notes.append(f"{len(fns)} flight numbers: the first is placed on the entry date, the last on "
                                 "the exit date and the others on the entry date; check them")
            for k, fn in enumerate(fns):
                on = lft if (k == len(fns) - 1 and len(fns) > 1 and lft) else ent or lft
                segs.append({"ref": f"f{k + 1}", "kind": "flight", "departure": {"date": on}, "flight": {"number": fn},
                             "confidence": "partial", "notes": f"From spreadsheet row {i}; airports not yet known"})
        if ent:
            events.append({"kind": "entry", "date": ent, "country": ctry, "confidence": "probable",
                           "notes": f"Spreadsheet row {i}"})
        if lft:
            events.append({"kind": "exit", "date": lft, "country": ctry, "confidence": "probable",
                           "notes": f"Spreadsheet row {i}"})
        if not ctry:
            row_notes.append("No country: set a default country for the import, or add it per row")
            events = [e for e in events if e.get("country")]
        t = {"ref": f"row{i}", "status": "actual", "start_date": ent, "end_date": lft, "destination_country": ctry,
             "confidence": "probable", "segments": segs, "border_events": events,
             "evidence": [{"kind": "spreadsheet", "title": f"Spreadsheet row {i}", "links": ["trip"]}]}
        if cell("notes"):
            t["notes"] = cell("notes")[:8000]
            if re.search(r"layover|connect|transit|via", cell("notes"), re.I):
                row_notes.append("Mentions a layover: add it to the trip after import so it can be checked")
        trips.append(t)
        if row_notes:
            notes.append({"row": i, "notes": row_notes})
    return {"schema": SCHEMA_ID, "source_note": "spreadsheet import", "trips": trips}, notes
