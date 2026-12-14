"""Every read model and every write for Fly.

Writes go through here only (web forms, imports, AI approvals), each inside one transaction, each with an audit
row. A write that changes the Schengen count records the effect in plain words ("+1 day: 15 Sep 2026").
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta

from . import presence, reference, timeutil
from .schengen import ENGINE_VERSION, LIMIT, Ledger
from .schengen.engine import Period

CONFIDENCE = ("verified", "probable", "partial", "needs_review")
SOURCES = ("manual", "import", "ai", "seed", "system")
KINDS = ("flight", "train", "ferry", "bus", "car", "walk", "other")
TRI = ("yes", "no", "unknown")
CABINS = ("economy", "premium_economy", "business", "first", "other")
EEA_CH = ("IS", "LI", "NO", "CH")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
FLIGHT_RE = re.compile(r"^([A-Z][A-Z0-9]|[0-9][A-Z])\s*0*(\d{1,4})([A-Z]?)$")


class Invalid(ValueError):
    """Validation failure with field-level messages."""

    def __init__(self, errors: dict):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


# ---------------------------------------------------------------- small helpers

def norm_flight(s: str | None) -> str | None:
    """'ay 1332' -> 'AY1332'; 'BA0007' -> 'BA7'. None for blank. Raises for something that isn't a flight number."""
    if s is None or not str(s).strip():
        return None
    m = FLIGHT_RE.match(str(s).strip().upper())
    if not m:
        raise Invalid({"flight_number": "Use the airline code and number, for example AY1332"})
    return f"{m.group(1)}{int(m.group(2))}{m.group(3)}"


def airline_of(flight_number: str | None) -> str | None:
    return flight_number[:2] if flight_number else None


def _date(v, field_name, errors, required=False):
    if v in (None, ""):
        if required:
            errors[field_name] = "Required"
        return None
    v = str(v).strip()
    if not DATE_RE.match(v):
        errors[field_name] = "Use YYYY-MM-DD"
        return None
    try:
        date.fromisoformat(v)
    except ValueError:
        errors[field_name] = "Not a real date"
        return None
    return v


def _time(v, field_name, errors):
    if v in (None, ""):
        return None
    v = str(v).strip()
    if re.match(r"^\d:\d\d$", v):
        v = "0" + v
    if not TIME_RE.match(v):
        errors[field_name] = "Use HH:MM (24-hour)"
        return None
    return v


def _choice(v, allowed, field_name, errors, default=None):
    if v in (None, ""):
        return default
    if v not in allowed:
        errors[field_name] = f"One of: {', '.join(allowed)}"
        return default
    return v


def _text(v, limit=2000):
    if v is None:
        return None
    v = str(v).strip()
    return v[:limit] or None


def setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(conn, key, value, source="manual"):
    old = setting(conn, key)
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                 "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now')", (key, value))
    if old != value and not key.startswith("reference_"):
        audit(conn, "setting", None, "update", {key: [old, value]}, source)


def audit(conn, entity, entity_id, action, changes, source="manual", effect=None):
    conn.execute("INSERT INTO audit_log (entity, entity_id, action, changes, source, schengen_effect) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (entity, entity_id, action, json.dumps(changes, default=str, ensure_ascii=False), source, effect))


def _row(conn, sql, *args):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


# ---------------------------------------------------------------- world model (for derivation and views)

SEGMENT_SQL = """
SELECT s.*, f.flight_number, f.airline_iata, f.operating_flight_number, f.operating_airline_iata, f.aircraft_type,
       f.registration, f.seat, f.cabin, f.dep_terminal, f.dep_gate, f.arr_terminal, f.arr_gate, f.booking_reference,
       f.ticket_number,
       oa.name AS origin_airport_name, oa.city AS origin_city, oa.lat AS origin_lat, oa.lon AS origin_lon,
       da.name AS dest_airport_name, da.city AS dest_city, da.lat AS dest_lat, da.lon AS dest_lon,
       op.name AS origin_place_name, dp.name AS dest_place_name,
       COALESCE(oa.country, op.country) AS origin_country, COALESCE(da.country, dp.country) AS dest_country,
       COALESCE(s.origin_airport, op.name) AS origin_label, COALESCE(s.dest_airport, dp.name) AS dest_label,
       COALESCE(op.lat, oa.lat) AS o_lat, COALESCE(op.lon, oa.lon) AS o_lon,
       COALESCE(dp.lat, da.lat) AS d_lat, COALESCE(dp.lon, da.lon) AS d_lon,
       t.name AS trip_name
FROM segments s
LEFT JOIN flights f ON f.segment_id = s.id
LEFT JOIN airports oa ON oa.iata = s.origin_airport
LEFT JOIN airports da ON da.iata = s.dest_airport
LEFT JOIN places op ON op.id = s.origin_place_id
LEFT JOIN places dp ON dp.id = s.dest_place_id
LEFT JOIN trips t ON t.id = s.trip_id
"""


def segments(conn, where="1=1", args=()) -> list[dict]:
    rows = [dict(r) for r in conn.execute(SEGMENT_SQL + f" WHERE {where} "
                                          "ORDER BY COALESCE(s.dep_utc, s.dep_date || 'T' || COALESCE(s.dep_time, '00:00')), s.id",
                                          args)]
    for r in rows:
        r["order"] = r["dep_utc"] or f"{r['dep_date']}T{r['dep_time'] or '00:00'}"
    return rows


def segment(conn, sid) -> dict | None:
    rows = segments(conn, "s.id = ?", (sid,))
    return rows[0] if rows else None


def events(conn, where="1=1", args=()) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT e.*, p.name AS place_name FROM border_events e LEFT JOIN places p ON p.id = e.place_id "
        f"WHERE {where} ORDER BY e.local_date, COALESCE(e.local_time, ''), e.id", args)]


def connections(conn, where="1=1", args=()) -> list[dict]:
    return [dict(r) for r in conn.execute(f"SELECT * FROM connections WHERE {where}", args)]


def trips(conn, where="1=1", args=()) -> list[dict]:
    return [dict(r) for r in conn.execute(f"SELECT * FROM trips WHERE {where} ORDER BY id", args)]


def membership(conn) -> presence.Membership:
    return presence.Membership(reference.memberships(conn))


def now_here(conn) -> tuple[date, str]:
    """Today's date where you are: the zone of the latest actual arrival up to now, else the home zone."""
    home_tz = setting(conn, "home_tz", "Europe/London")
    today = timeutil.today_in(home_tz)
    row = conn.execute("SELECT arr_tz, dep_tz FROM segments WHERE status = 'actual' AND dep_date <= ? "
                       "ORDER BY COALESCE(dep_utc, dep_date || 'T' || COALESCE(dep_time, '00:00')) DESC, id DESC LIMIT 1",
                       (today.isoformat(),)).fetchone()
    tz = (row and (row["arr_tz"] or row["dep_tz"])) or home_tz
    return timeutil.today_in(tz), tz


def exemptions(conn) -> list[Period]:
    out = []
    for r in conn.execute("SELECT * FROM profile_periods WHERE kind <> 'short_stay_rule_applies'"):
        out.append(Period(date.fromisoformat(r["valid_from"]),
                          date.fromisoformat(r["valid_to"]) if r["valid_to"] else None, r["kind"], r["note"] or ""))
    return out


def rule_applies(conn) -> dict:
    """Does the short-stay rule apply to you? Decided by the travel profile only, never assumed."""
    nat = setting(conn, "nationality")
    rows = [dict(r) for r in conn.execute("SELECT * FROM profile_periods ORDER BY valid_from")]
    applies = [r for r in rows if r["kind"] == "short_stay_rule_applies"]
    free = [r for r in rows if r["kind"] == "free_movement"]
    if not nat and not applies:
        return {"state": "unknown", "message": "Set your nationality in Settings so the allowance can be shown."}
    if free and not applies:
        return {"state": "not_applicable", "message": "Your profile says free movement applies, so no 90/180 count."}
    if nat and not applies and (nat in EEA_CH or presence.Membership(reference.memberships(conn)).member(
            nat, date.today(), "EU")):
        return {"state": "not_applicable", "nationality": nat,
                "message": "EU, EEA and Swiss citizens are not subject to the 90/180 rule."}
    return {"state": "applies", "nationality": nat}


@dataclass
class Schengen:
    today: date
    tz: str
    derived: presence.Derived
    ledger: Ledger
    profile: dict


def schengen(conn, today: date | None = None, extra_stays=()) -> Schengen:
    t, tz = now_here(conn)
    today = today or t
    segs = segments(conn)
    d = presence.derive(segs, connections(conn), events(conn), trips(conn), membership(conn), today)
    led = Ledger(list(d.stays) + list(extra_stays), exemptions(conn), today=today)
    return Schengen(today, tz, d, led, rule_applies(conn))


def schengen_summary(conn, today: date | None = None) -> dict:
    """Everything the status panel needs. Every number comes from the engine; ranges when anything is uncertain."""
    s = schengen(conn, today)
    led, today = s.ledger, s.today
    low, high = led.used(today), led.used(today, uncertain=True)
    inside = led.open_stay()
    out = {
        "today": today.isoformat(), "tz": s.tz, "profile": s.profile, "engine_version": ENGINE_VERSION,
        "limit": LIMIT, "used_low": low, "used_high": high,
        "available_low": LIMIT - high, "available_high": LIMIT - low,
        "inside": inside is not None, "reviews": [r.__dict__ for r in s.derived.reviews],
        "uncertain_days": high - low,
        "confidence": "verified" if not s.derived.reviews and high == low else "needs_review",
    }
    if inside:
        out["current_stay"] = {"entry": inside.entry.isoformat(), "day": (today - inside.entry).days + 1,
                               "label": inside.label, "certain": inside.certain}
        ld = led.latest_departure_current()
        ld_hi = led.latest_departure_current(uncertain=True)
        out["latest_departure"] = ld.isoformat() if ld else None
        out["latest_departure_if_uncertain_counted"] = ld_hi.isoformat() if ld_hi else None
    else:
        n_low = led.max_stay(today, uncertain=True)
        n_high = led.max_stay(today)
        out["max_stay_if_entering_today"] = {"days_low": n_low, "days_high": n_high,
                                             "until": (today + timedelta(days=n_low - 1)).isoformat() if n_low else None}
    out["returning"] = [{"date": k.isoformat(), "days": v} for k, v in led.returning(today, uncertain=True)
                        if k > today][:40]
    out["violations"] = [{"date": k.isoformat(), "used": v} for k, v in led.violations()]
    out["planned_violations"] = [{"date": k.isoformat(), "used": v} for k, v in led.violations(planned=True)
                                 if k > today]
    return out


def effect_words(before: Ledger, after: Ledger, today: date) -> str | None:
    """'+1 Schengen day (15 Sep 2026)' style description of what changed between two ledgers."""
    bd = set(before.counted(True, True))
    ad = set(after.counted(True, True))
    added, removed = sorted(ad - bd), sorted(bd - ad)
    if not added and not removed:
        return None
    parts = []
    if added:
        parts.append(f"+{len(added)} Schengen day{'s' if len(added) != 1 else ''} ({_span(added)})")
    if removed:
        parts.append(f"-{len(removed)} Schengen day{'s' if len(removed) != 1 else ''} ({_span(removed)})")
    u0, u1 = before.used(today, True), after.used(today, True)
    if u0 != u1:
        parts.append(f"used today {u0} -> {u1}")
    return "; ".join(parts)


def _span(days: list[date]) -> str:
    if len(days) == 1:
        return days[0].strftime("%-d %b %Y")
    return f"{days[0].strftime('%-d %b %Y')} to {days[-1].strftime('%-d %b %Y')}"


class _Rollback(Exception):
    pass


def preview(db, fn, *args, **kwargs) -> dict:
    """Run a write in a transaction that is always rolled back, and report its Schengen effect and result."""
    out = {}
    try:
        with db.tx() as conn:
            before = schengen(conn)
            try:
                out["result"] = fn(conn, *args, **kwargs)
            except Invalid as e:
                out["errors"] = e.errors
                raise _Rollback()
            after = schengen(conn, before.today)
            out["effect"] = effect_words(before.ledger, after.ledger, before.today)
            out["reviews_after"] = len(after.derived.reviews)
            raise _Rollback()
    except _Rollback:
        pass
    return out


def tracked(conn, fn, *args, **kwargs):
    """Run a write and return (result, effect words)."""
    before = schengen(conn)
    result = fn(conn, *args, **kwargs)
    after = schengen(conn, before.today)
    effect = effect_words(before.ledger, after.ledger, before.today)
    if effect:
        # The audit log is append-only, so the effect is its own row pointing at the change that caused it.
        last = conn.execute("SELECT max(id) FROM audit_log").fetchone()[0]
        audit(conn, "schengen", last, "update", {"caused_by_audit_id": [None, last]}, "system", effect)
    return result, effect


# ---------------------------------------------------------------- places and airports

def airport(conn, iata) -> dict | None:
    return _row(conn, "SELECT * FROM airports WHERE iata = ?", (iata or "").upper())


def add_place(conn, data, source="manual") -> int:
    errors = {}
    name = _text(data.get("name"), 120)
    if not name:
        errors["name"] = "Required"
    kind = _choice(data.get("kind"), ("station", "port", "crossing", "city", "other"), "kind", errors, "other")
    country = (data.get("country") or "").upper()
    if not conn.execute("SELECT 1 FROM countries WHERE code = ?", (country,)).fetchone():
        errors["country"] = "Unknown country code"
    tz = data.get("tz")
    if not timeutil.valid_zone(tz):
        errors["tz"] = "Unknown time zone"
    lat, lon = data.get("lat"), data.get("lon")
    try:
        lat = float(lat) if lat not in (None, "") else None
        lon = float(lon) if lon not in (None, "") else None
    except (TypeError, ValueError):
        errors["lat"] = "Numbers only"
    if errors:
        raise Invalid(errors)
    cur = conn.execute("INSERT INTO places (name, kind, country, lat, lon, tz, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (name, kind, country, lat, lon, tz, _text(data.get("notes"))))
    audit(conn, "place", cur.lastrowid, "create", {"name": [None, name]}, source)
    return cur.lastrowid


# ---------------------------------------------------------------- trips

def auto_trip_name(conn, trip_id) -> str | None:
    t = _row(conn, "SELECT * FROM trips WHERE id = ?", trip_id)
    if not t:
        return None
    segs = [s for s in segments(conn, "s.trip_id = ?", (trip_id,)) if s["status"] != "cancelled"]
    when = None
    place = None
    if segs:
        when = date.fromisoformat(segs[0]["dep_date"])
        # Where the most time was spent: the arrival with the longest gap before the next departure.
        best, best_gap = None, -1
        for a, b in zip(segs, segs[1:] + [None]):
            arr = date.fromisoformat(a["actual_arr_date"] or a["arr_date"] or a["dep_date"])
            nxt = date.fromisoformat(b["dep_date"]) if b else arr
            gap = (nxt - arr).days if b else -1
            if gap > best_gap:
                best, best_gap = a, gap
        if best is not None and (best.get("dest_airport") or best.get("dest_place_id")):
            place = _place_name(best)
    if not place:
        ev = conn.execute("SELECT e.*, a.city, a.name AS airport_name FROM border_events e LEFT JOIN airports a ON "
                          "a.iata = e.airport WHERE e.trip_id = ? AND e.kind = 'entry' ORDER BY local_date LIMIT 1",
                          (trip_id,)).fetchone()
        if ev:
            when = when or date.fromisoformat(ev["local_date"])
            if ev["airport"]:
                place = _airport_city(ev["airport_name"], ev["city"])
            elif ev["country"]:
                row = conn.execute("SELECT name FROM countries WHERE code = ?", (ev["country"],)).fetchone()
                place = row[0] if row else ev["country"]
    if not place and t["destination_country"]:
        row = conn.execute("SELECT name FROM countries WHERE code = ?", (t["destination_country"],)).fetchone()
        place = row[0] if row else t["destination_country"]
    if not when and t["start_date"]:
        when = date.fromisoformat(t["start_date"])
    if not place:
        return None
    return f"{place} — {when.strftime('%B %Y')}" if when else place


def _city(s: str | None) -> str | None:
    if not s:
        return None
    s = re.split(r"\s*[/(]", s)[0].strip()
    return s or None


def _airport_city(name: str | None, city: str | None) -> str | None:
    """The city people would say: 'Helsinki (Vantaa)' -> Helsinki; ZAG's municipality is Velika Gorica, but its
    name starts with Zagreb, so the name's leading word wins when the municipality isn't in the name."""
    c = _city(city)
    if name and c and c.lower() not in name.lower():
        first = re.split(r"\s+", name.strip())[0]
        if first and first[0].isupper() and first.lower() not in ("international", "aeropuerto", "aeroporto", "aéroport",
                                                                   "flughafen", "lotnisko", "aerodrom", "airport"):
            return first
    return c or (name.split()[0] if name else None)


def _place_name(seg: dict) -> str | None:
    if seg.get("dest_airport"):
        return _airport_city(seg.get("dest_airport_name"), seg.get("dest_city"))
    nm = seg.get("dest_place_name") or ""
    return nm.split()[0] if nm else None


def _trip_fields(data, errors):
    status = _choice(data.get("status"), ("actual", "planned"), "status", errors, "actual")
    start = _date(data.get("start_date"), "start_date", errors)
    end = _date(data.get("end_date"), "end_date", errors)
    if start and end and end < start:
        errors["end_date"] = "Ends before it starts"
    return {
        "name": _text(data.get("name"), 160), "status": status, "start_date": start, "end_date": end,
        "destination_country": (data.get("destination_country") or "").upper() or None,
        "purpose": _text(data.get("purpose"), 200), "notes": _text(data.get("notes"), 8000),
        "confidence": _choice(data.get("confidence"), CONFIDENCE, "confidence", errors, "verified"),
    }


def create_trip(conn, data, source="manual") -> int:
    errors = {}
    f = _trip_fields(data, errors)
    if f["destination_country"] and not conn.execute("SELECT 1 FROM countries WHERE code = ?",
                                                     (f["destination_country"],)).fetchone():
        errors["destination_country"] = "Unknown country code"
    if errors:
        raise Invalid(errors)
    auto = not f["name"]
    cur = conn.execute(
        "INSERT INTO trips (name, name_is_auto, status, start_date, end_date, destination_country, purpose, notes, "
        "confidence, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f["name"] or "New trip", 1 if auto else 0, f["status"], f["start_date"], f["end_date"],
         f["destination_country"], f["purpose"], f["notes"], f["confidence"], source))
    tid = cur.lastrowid
    if auto:
        refresh_trip_name(conn, tid)
    audit(conn, "trip", tid, "create", {k: [None, v] for k, v in f.items() if v is not None}, source)
    return tid


def update_trip(conn, tid, data, source="manual") -> None:
    old = _row(conn, "SELECT * FROM trips WHERE id = ?", tid)
    if not old:
        raise Invalid({"trip": "Not found"})
    merged = {**old, **{k: v for k, v in data.items() if k in old}}
    errors = {}
    f = _trip_fields(merged, errors)
    if errors:
        raise Invalid(errors)
    auto = old["name_is_auto"]
    if "name" in data:
        auto = 0 if f["name"] else 1
    conn.execute("UPDATE trips SET name = ?, name_is_auto = ?, status = ?, start_date = ?, end_date = ?, "
                 "destination_country = ?, purpose = ?, notes = ?, confidence = ?, "
                 "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id = ?",
                 (f["name"] or old["name"], auto, f["status"], f["start_date"], f["end_date"],
                  f["destination_country"], f["purpose"], f["notes"], f["confidence"], tid))
    if auto:
        refresh_trip_name(conn, tid)
    changes = {k: [old[k], f[k]] for k in f if old.get(k) != f[k] and not (k == "name" and auto)}
    if changes:
        audit(conn, "trip", tid, "update", changes, source)


def refresh_trip_name(conn, tid) -> None:
    t = _row(conn, "SELECT name_is_auto FROM trips WHERE id = ?", tid)
    if t and t["name_is_auto"]:
        name = auto_trip_name(conn, tid)
        if name:
            conn.execute("UPDATE trips SET name = ? WHERE id = ?", (name, tid))


def delete_trip(conn, tid, source="manual", with_segments=False) -> None:
    old = _row(conn, "SELECT * FROM trips WHERE id = ?", tid)
    if not old:
        raise Invalid({"trip": "Not found"})
    segs = [r[0] for r in conn.execute("SELECT id FROM segments WHERE trip_id = ?", (tid,))]
    if with_segments:
        for sid in segs:
            delete_segment(conn, sid, source)
    conn.execute("DELETE FROM trips WHERE id = ?", (tid,))
    audit(conn, "trip", tid, "delete", {"row": old, "segments": segs if with_segments else "kept, unassigned"}, source)


def trip_summary(conn, tid, sch: Schengen | None = None) -> dict | None:
    t = _row(conn, "SELECT * FROM trips WHERE id = ?", tid)
    if not t:
        return None
    segs = segments(conn, "s.trip_id = ?", (tid,))
    live = [s for s in segs if s["status"] != "cancelled"]
    sch = sch or schengen(conn)
    ref = f"trip:{tid}"
    days = sorted(d for d, i in sch.ledger.info.items() if any(r[0] == ref for r in i.refs))
    counted = [d for d in days if sch.ledger.info[d].counts(True, True)]
    certain = [d for d in days if sch.ledger.info[d].counts(False, True)]
    countries = []
    for s in live:
        for c in (s["origin_country"], s["dest_country"]):
            if c and c not in countries:
                countries.append(c)
    if t["destination_country"] and t["destination_country"] not in countries:
        countries.append(t["destination_country"])
    start = live[0]["dep_date"] if live else t["start_date"]
    end = (live[-1]["actual_arr_date"] or live[-1]["arr_date"] or live[-1]["dep_date"]) if live else t["end_date"]
    crossings = [c.__dict__ | {"day": c.day.isoformat()} for c in sch.derived.crossings if c.trip_id == tid]
    reviews = [r.__dict__ for r in sch.derived.reviews if tid in (r.trip_id, r.related_trip_id)]
    return {
        **t, "start": start, "end": end, "segments": segs, "countries": countries,
        "flights": sum(1 for s in live if s["kind"] == "flight"),
        "distance_km": round(sum(s["distance_km"] or 0 for s in live)),
        "schengen_days": len(certain), "schengen_days_high": len(counted),
        "schengen_dates": [d.isoformat() for d in counted],
        "crossings": crossings, "reviews": reviews,
        "connections": connections(conn, "in_segment_id IN (SELECT id FROM segments WHERE trip_id = ?)", (tid,)),
        "events": events(conn, "e.trip_id = ?", (tid,)),
        "evidence": evidence_for(conn, "trip", tid),
        "nights": (date.fromisoformat(end) - date.fromisoformat(start)).days if start and end else None,
    }


# ---------------------------------------------------------------- segments and flights

FLIGHT_FIELDS = ("flight_number", "airline_iata", "operating_flight_number", "operating_airline_iata", "aircraft_type",
                 "registration", "seat", "cabin", "dep_terminal", "dep_gate", "arr_terminal", "arr_gate",
                 "booking_reference", "ticket_number")
SEG_FIELDS = ("trip_id", "kind", "status", "origin_airport", "origin_place_id", "dest_airport", "dest_place_id",
              "dep_date", "dep_time", "dep_tz", "arr_date", "arr_time", "arr_tz", "actual_dep_date", "actual_dep_time",
              "actual_arr_date", "actual_arr_time", "confidence", "notes")


def _segment_fields(conn, data, errors, warnings, overrides=()):
    kind = _choice(data.get("kind"), KINDS, "kind", errors, "flight")
    f = {"kind": kind,
         "status": _choice(data.get("status"), ("actual", "planned", "cancelled"), "status", errors, "actual"),
         "confidence": _choice(data.get("confidence"), CONFIDENCE, "confidence", errors, "verified"),
         "notes": _text(data.get("notes"), 8000)}
    tid = data.get("trip_id")
    if tid not in (None, ""):
        try:
            tid = int(tid)
        except (TypeError, ValueError):
            errors["trip_id"] = "Not a trip"
            tid = None
        if tid and not conn.execute("SELECT 1 FROM trips WHERE id = ?", (tid,)).fetchone():
            errors["trip_id"] = "Trip not found"
    f["trip_id"] = tid or None

    ends = {}
    for side in ("origin", "dest"):
        code = (data.get(f"{side}_airport") or "").strip().upper() or None
        pid = data.get(f"{side}_place_id")
        pid = int(pid) if pid not in (None, "") and str(pid).isdigit() else None
        info = None
        if code:
            info = airport(conn, code)
            if not info:
                errors[f"{side}_airport"] = f"Unknown airport {code}"
        elif pid:
            info = _row(conn, "SELECT * FROM places WHERE id = ?", pid)
            if not info:
                errors[f"{side}_place_id"] = "Unknown place"
            elif kind == "flight":
                errors[f"{side}_place_id"] = "A flight starts and ends at airports"
        f[f"{side}_airport"], f[f"{side}_place_id"] = code, (pid if not code else None)
        ends[side] = info
    if not ends.get("origin") and not ends.get("dest") and kind == "flight" and not errors:
        warnings.append({"code": "no_airports", "message": "No airports yet: the flight won't appear on the map "
                         "and can't be used for Schengen until they are added"})

    f["dep_date"] = _date(data.get("dep_date"), "dep_date", errors, required=True)
    f["dep_time"] = _time(data.get("dep_time"), "dep_time", errors)
    f["arr_date"] = _date(data.get("arr_date"), "arr_date", errors)
    f["arr_time"] = _time(data.get("arr_time"), "arr_time", errors)
    for k in ("actual_dep_date", "actual_arr_date"):
        f[k] = _date(data.get(k), k, errors)
    for k in ("actual_dep_time", "actual_arr_time"):
        f[k] = _time(data.get(k), k, errors)
    f["dep_tz"] = (ends.get("origin") or {}).get("tz") or _text(data.get("dep_tz"), 64)
    f["arr_tz"] = (ends.get("dest") or {}).get("tz") or _text(data.get("arr_tz"), 64)
    for k in ("dep_tz", "arr_tz"):
        if f[k] and not timeutil.valid_zone(f[k]):
            errors[k] = "Unknown time zone"
    if f["arr_time"] and not f["arr_date"] and f["dep_date"]:
        f["arr_date"] = f["dep_date"]
        if f["dep_time"] and f["arr_time"] < f["dep_time"] and f["dep_tz"] == f["arr_tz"]:
            f["arr_date"] = (date.fromisoformat(f["dep_date"]) + timedelta(days=1)).isoformat()
    if errors:
        return f, ends

    dep_utc = timeutil.to_utc(f["actual_dep_date"] or f["dep_date"], f["actual_dep_time"] or f["dep_time"], f["dep_tz"])
    arr_utc = timeutil.to_utc(f["actual_arr_date"] or f["arr_date"], f["actual_arr_time"] or f["arr_time"], f["arr_tz"])
    f["dep_utc"], f["arr_utc"] = dep_utc, arr_utc
    if f["arr_date"] and f["dep_date"] and f["arr_date"] < f["dep_date"]:
        if (date.fromisoformat(f["dep_date"]) - date.fromisoformat(f["arr_date"])).days > 1:
            errors["arr_date"] = "Arrives more than a day before it departs"
    if dep_utc and arr_utc:
        mins = timeutil.minutes_between(dep_utc, arr_utc)
        if mins < 0 and "arrival_before_departure" not in overrides:
            errors["arr_time"] = ("Arrives before it departs once time zones are applied "
                                  f"({f['dep_tz']} to {f['arr_tz']})")
        elif mins > 22 * 60:
            warnings.append({"code": "long_duration", "message": f"{mins // 60} h {mins % 60} min is unusually long"})
    o, d = ends.get("origin"), ends.get("dest")
    if o and d and o is not None and d is not None and o.get("lat") is not None and d.get("lat") is not None:
        f["distance_km"] = round(timeutil.great_circle_km(o["lat"], o["lon"], d["lat"], d["lon"]), 1)
        if f["origin_airport"] and f["origin_airport"] == f["dest_airport"]:
            errors["dest_airport"] = "Same airport at both ends"
    else:
        f["distance_km"] = None
    return f, ends


def _flight_fields(data, errors):
    f = {}
    try:
        f["flight_number"] = norm_flight(data.get("flight_number"))
    except Invalid as e:
        errors.update(e.errors)
        f["flight_number"] = None
    try:
        f["operating_flight_number"] = norm_flight(data.get("operating_flight_number"))
    except Invalid:
        errors["operating_flight_number"] = "Use the airline code and number"
        f["operating_flight_number"] = None
    f["airline_iata"] = (_text(data.get("airline_iata"), 3) or airline_of(f["flight_number"]) or "").upper() or None
    f["operating_airline_iata"] = ((_text(data.get("operating_airline_iata"), 3) or airline_of(f["operating_flight_number"])
                                    or "").upper() or None)
    for k in ("aircraft_type", "registration", "seat", "dep_terminal", "dep_gate", "arr_terminal", "arr_gate",
              "booking_reference", "ticket_number"):
        f[k] = _text(data.get(k), 40)
    if f["registration"]:
        f["registration"] = f["registration"].upper()
    f["cabin"] = _choice(data.get("cabin"), CABINS, "cabin", errors)
    return f


def merge_edit(old: dict, data: dict) -> dict:
    """An edit applied to a stored journey. Moving the departure date moves an unchanged arrival date with it."""
    merged = {k: old.get(k) for k in SEG_FIELDS + FLIGHT_FIELDS}
    merged.update({k: v for k, v in data.items() if k in SEG_FIELDS + FLIGHT_FIELDS})
    if data.get("dep_date") and "arr_date" not in data and old.get("arr_date") and old.get("dep_date") \
            and DATE_RE.match(str(data["dep_date"])):
        try:
            delta = date.fromisoformat(data["dep_date"]) - date.fromisoformat(old["dep_date"])
            merged["arr_date"] = (date.fromisoformat(old["arr_date"]) + delta).isoformat()
        except ValueError:
            pass
    return merged


def check_segment(conn, data, exclude_id=None, overrides=()) -> dict:
    """Validate without writing: errors (must fix), warnings (may override), duplicates, normalised fields."""
    if exclude_id:
        old = segment(conn, int(exclude_id))
        if old:
            data = merge_edit(old, data)
    errors, warnings = {}, []
    f, _ = _segment_fields(conn, data, errors, warnings, overrides)
    fl = _flight_fields(data, errors) if f.get("kind") == "flight" else {}
    dups = [] if errors else duplicates(conn, {**f, **fl}, exclude_id)
    if not errors:
        warnings.extend(overlaps(conn, f, exclude_id))
    return {"errors": errors, "warnings": warnings, "duplicates": dups, "fields": {**f, **fl}}


def duplicates(conn, f, exclude_id=None) -> list[dict]:
    """Likely duplicates: same flight number on the same date, or same route on the same date."""
    out = []
    args = [f["dep_date"], exclude_id or -1]
    rows = segments(conn, "s.dep_date = ? AND s.id <> ?", args)
    for r in rows:
        why = []
        if f.get("flight_number") and r.get("flight_number") == f.get("flight_number"):
            why.append("same flight number and date")
        if f.get("origin_airport") and r["origin_airport"] == f.get("origin_airport") and \
                r["dest_airport"] == f.get("dest_airport"):
            why.append("same route and date")
        if why:
            out.append({"id": r["id"], "why": why, "label": _seg_label(r), "trip_id": r["trip_id"]})
    return out


def overlaps(conn, f, exclude_id=None) -> list[dict]:
    if not (f.get("dep_utc") and f.get("arr_utc")) or f.get("status") == "cancelled":
        return []
    rows = conn.execute("SELECT id FROM segments WHERE id <> ? AND status <> 'cancelled' AND dep_utc IS NOT NULL "
                        "AND arr_utc IS NOT NULL AND dep_utc < ? AND arr_utc > ?",
                        (exclude_id or -1, f["arr_utc"], f["dep_utc"])).fetchall()
    return [{"code": "overlap", "message": f"Overlaps another journey (#{r[0]})", "id": r[0]} for r in rows]


def _seg_label(r) -> str:
    fn = r.get("flight_number")
    return f"{r['dep_date']} {fn + ' ' if fn else ''}{r.get('origin_label') or '?'} → {r.get('dest_label') or '?'}"


def create_segment(conn, data, source="manual", overrides=()) -> int:
    errors, warnings = {}, []
    f, _ = _segment_fields(conn, data, errors, warnings, overrides)
    fl = _flight_fields(data, errors) if f.get("kind") == "flight" else {}
    if errors:
        raise Invalid(errors)
    cols = list(SEG_FIELDS) + ["dep_utc", "arr_utc", "distance_km", "source"]
    vals = [f.get(c) for c in SEG_FIELDS] + [f["dep_utc"], f["arr_utc"], f["distance_km"], source]
    cur = conn.execute(f"INSERT INTO segments ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
    sid = cur.lastrowid
    if f["kind"] == "flight":
        conn.execute(f"INSERT INTO flights (segment_id, {', '.join(FLIGHT_FIELDS)}) "
                     f"VALUES (?, {', '.join('?' * len(FLIGHT_FIELDS))})", [sid] + [fl.get(k) for k in FLIGHT_FIELDS])
    if f["trip_id"]:
        refresh_trip_name(conn, f["trip_id"])
        _touch_trip(conn, f["trip_id"])
    audit(conn, "segment", sid, "create", {k: [None, v] for k, v in {**f, **fl}.items() if v not in (None, "")}, source)
    return sid


def update_segment(conn, sid, data, source="manual", overrides=()) -> None:
    old = segment(conn, sid)
    if not old:
        raise Invalid({"segment": "Not found"})
    merged = merge_edit(old, data)
    errors, warnings = {}, []
    f, _ = _segment_fields(conn, merged, errors, warnings, overrides)
    fl = _flight_fields(merged, errors) if f.get("kind") == "flight" else {}
    if errors:
        raise Invalid(errors)
    sets = ", ".join(f"{c} = ?" for c in list(SEG_FIELDS) + ["dep_utc", "arr_utc", "distance_km"])
    conn.execute(f"UPDATE segments SET {sets}, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id = ?",
                 [f.get(c) for c in SEG_FIELDS] + [f["dep_utc"], f["arr_utc"], f["distance_km"], sid])
    if f["kind"] == "flight":
        conn.execute(f"INSERT INTO flights (segment_id, {', '.join(FLIGHT_FIELDS)}) "
                     f"VALUES (?, {', '.join('?' * len(FLIGHT_FIELDS))}) ON CONFLICT(segment_id) DO UPDATE SET "
                     + ", ".join(f"{k} = excluded.{k}" for k in FLIGHT_FIELDS),
                     [sid] + [fl.get(k) for k in FLIGHT_FIELDS])
    else:
        conn.execute("DELETE FROM flights WHERE segment_id = ?", (sid,))
    new = {**f, **fl}
    changes = {k: [old.get(k), new.get(k)] for k in new if k in old and old.get(k) != new.get(k)
               and k not in ("dep_utc", "arr_utc", "distance_km")}
    for t in {old["trip_id"], f["trip_id"]} - {None}:
        refresh_trip_name(conn, t)
        _touch_trip(conn, t)
    if changes:
        audit(conn, "segment", sid, "update", changes, source)


def delete_segment(conn, sid, source="manual") -> None:
    old = segment(conn, sid)
    if not old:
        raise Invalid({"segment": "Not found"})
    conn.execute("DELETE FROM segments WHERE id = ?", (sid,))
    if old["trip_id"]:
        refresh_trip_name(conn, old["trip_id"])
    audit(conn, "segment", sid, "delete", {"row": {k: v for k, v in old.items() if not k.startswith(("o_", "d_"))}},
          source)


def _touch_trip(conn, tid):
    conn.execute("UPDATE trips SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id = ?", (tid,))


def merge_duplicate(conn, keep_id, drop_id, source="manual") -> None:
    """Keep one record of a duplicated journey. Fills empty fields of the kept one from the other first;
    the dropped one is deleted with its full row in the audit log (nothing is lost)."""
    keep, drop = segment(conn, keep_id), segment(conn, drop_id)
    if not keep or not drop:
        raise Invalid({"segment": "Not found"})
    fill = {k: drop[k] for k in SEG_FIELDS + FLIGHT_FIELDS if keep.get(k) in (None, "") and drop.get(k) not in (None, "")}
    if fill:
        update_segment(conn, keep_id, fill, source)
    for row in conn.execute("SELECT * FROM evidence_links WHERE entity = 'segment' AND entity_id = ?", (drop_id,)).fetchall():
        conn.execute("INSERT OR IGNORE INTO evidence_links (evidence_id, entity, entity_id) VALUES (?, 'segment', ?)",
                     (row["evidence_id"], keep_id))
    conn.execute("UPDATE border_events SET segment_id = ? WHERE segment_id = ? AND NOT EXISTS (SELECT 1 FROM "
                 "border_events b WHERE b.segment_id = ? AND b.segment_side = border_events.segment_side)",
                 (keep_id, drop_id, keep_id))
    delete_segment(conn, drop_id, source)
    audit(conn, "segment", keep_id, "update", {"merged_from": [None, drop_id], "filled": [None, list(fill)]}, source)


# ---------------------------------------------------------------- connections (layovers)

def set_connection(conn, in_id, out_id, data, source="manual") -> int:
    errors = {}
    a, b = segment(conn, in_id), segment(conn, out_id)
    if not a or not b:
        raise Invalid({"segment": "Not found"})
    if a["dest_label"] != b["origin_label"]:
        errors["out_segment_id"] = "The onward journey must leave from where the first one arrived"
    old = _row(conn, "SELECT * FROM connections WHERE in_segment_id = ?", in_id)
    f = {k: _choice(data.get(k, (old or {}).get(k)), TRI, k, errors, "unknown")
         for k in ("passed_immigration", "left_airport", "overnight", "single_booking")}
    # A field left out of the request keeps its stored value (the compensation page sends single_booking alone).
    f["notes"] = _text(data["notes"], 4000) if "notes" in data else (old or {}).get("notes")
    f["confidence"] = _choice(data.get("confidence", (old or {}).get("confidence")), CONFIDENCE, "confidence", errors,
                              "verified")
    if f["left_airport"] == "yes" and f["passed_immigration"] == "no":
        errors["left_airport"] = "Leaving the airport means passing immigration"
    if errors:
        raise Invalid(errors)
    if old:
        conn.execute("UPDATE connections SET out_segment_id = ?, passed_immigration = ?, left_airport = ?, overnight = ?, "
                     "single_booking = ?, notes = ?, confidence = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                     "WHERE id = ?",
                     (out_id, f["passed_immigration"], f["left_airport"], f["overnight"], f["single_booking"], f["notes"],
                      f["confidence"], old["id"]))
        audit(conn, "connection", old["id"], "update", {k: [old[k], v] for k, v in f.items() if old[k] != v}, source)
        return old["id"]
    cur = conn.execute("INSERT INTO connections (in_segment_id, out_segment_id, passed_immigration, left_airport, "
                       "overnight, single_booking, notes, confidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (in_id, out_id, f["passed_immigration"], f["left_airport"], f["overnight"], f["single_booking"],
                        f["notes"], f["confidence"]))
    audit(conn, "connection", cur.lastrowid, "create", {k: [None, v] for k, v in f.items()}, source)
    return cur.lastrowid


def layovers(conn, trip_id=None) -> list[dict]:
    """Consecutive segment pairs at the same place within a trip, with their connection row if any."""
    segs = [s for s in segments(conn, "s.trip_id = ?" if trip_id else "s.trip_id IS NOT NULL",
                                (trip_id,) if trip_id else ()) if s["status"] != "cancelled"]
    by_trip: dict = {}
    for s in segs:
        by_trip.setdefault(s["trip_id"], []).append(s)
    conns = {c["in_segment_id"]: c for c in connections(conn)}
    out = []
    for tid, ss in by_trip.items():
        for a, b in zip(ss, ss[1:]):
            if a["dest_label"] and a["dest_label"] == b["origin_label"]:
                mins = timeutil.minutes_between(a["arr_utc"], b["dep_utc"])
                arr_day = a["actual_arr_date"] or a["arr_date"] or a["dep_date"]
                gap_days = (date.fromisoformat(b["dep_date"]) - date.fromisoformat(arr_day)).days
                if (mins is not None and mins > 24 * 60) or (mins is None and gap_days > 1):
                    continue
                out.append({"trip_id": tid, "in": a, "out": b, "where": a["dest_label"], "minutes": mins,
                            "overnight": gap_days >= 1, "connection": conns.get(a["id"])})
    return out


# ---------------------------------------------------------------- border events

def _event_fields(conn, data, errors):
    f = {
        "kind": _choice(data.get("kind"), ("entry", "exit", "none"), "kind", errors),
        "local_date": _date(data.get("local_date"), "local_date", errors, required=True),
        "local_time": _time(data.get("local_time"), "local_time", errors),
        "status": _choice(data.get("status"), ("actual", "planned"), "status", errors, "actual"),
        "confidence": _choice(data.get("confidence"), CONFIDENCE, "confidence", errors, "verified"),
        "notes": _text(data.get("notes"), 4000),
        "verified_on": _date(data.get("verified_on"), "verified_on", errors),
    }
    if not f["kind"]:
        errors["kind"] = "entry, exit or none"
    ap = (data.get("airport") or "").strip().upper() or None
    pid = data.get("place_id")
    pid = int(pid) if pid not in (None, "") and str(pid).isdigit() else None
    country = (data.get("country") or "").strip().upper() or None
    tz = _text(data.get("tz"), 64)
    if ap:
        a = airport(conn, ap)
        if not a:
            errors["airport"] = f"Unknown airport {ap}"
        else:
            country, tz = country or a["country"], tz or a["tz"]
    elif pid:
        p = _row(conn, "SELECT * FROM places WHERE id = ?", pid)
        if not p:
            errors["place_id"] = "Unknown place"
        else:
            country, tz = country or p["country"], tz or p["tz"]
    if country and not conn.execute("SELECT 1 FROM countries WHERE code = ?", (country,)).fetchone():
        errors["country"] = "Unknown country code"
    f.update(airport=ap, place_id=pid if not ap else None, country=country, tz=tz)
    tid = data.get("trip_id")
    f["trip_id"] = int(tid) if tid not in (None, "") and str(tid).isdigit() else None
    sid = data.get("segment_id")
    f["segment_id"] = int(sid) if sid not in (None, "") and str(sid).isdigit() else None
    f["segment_side"] = _choice(data.get("segment_side"), ("departure", "arrival"), "segment_side", errors)
    if f["segment_id"]:
        s = segment(conn, f["segment_id"])
        if not s:
            errors["segment_id"] = "Unknown journey"
        elif not f["segment_side"]:
            errors["segment_side"] = "departure or arrival"
        else:
            f["trip_id"] = f["trip_id"] or s["trip_id"]
    elif f["kind"] == "none":
        errors["kind"] = "'none' only makes sense for a specific journey"
    else:
        f["segment_side"] = None
    if f["kind"] in ("entry", "exit") and not (ap or pid or country):
        errors["airport"] = "Where did it happen? An airport, a place or at least a country"
    return f


def create_event(conn, data, source="manual") -> int:
    errors = {}
    f = _event_fields(conn, data, errors)
    if errors:
        raise Invalid(errors)
    cols = list(f) + ["source"]
    cur = conn.execute(f"INSERT INTO border_events ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                       [f[k] for k in f] + [source])
    audit(conn, "border_event", cur.lastrowid, "create", {k: [None, v] for k, v in f.items() if v is not None}, source)
    return cur.lastrowid


def update_event(conn, eid, data, source="manual") -> None:
    old = _row(conn, "SELECT * FROM border_events WHERE id = ?", eid)
    if not old:
        raise Invalid({"event": "Not found"})
    errors = {}
    f = _event_fields(conn, {**old, **data}, errors)
    if errors:
        raise Invalid(errors)
    conn.execute(f"UPDATE border_events SET {', '.join(f'{k} = ?' for k in f)}, "
                 "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id = ?", [f[k] for k in f] + [eid])
    changes = {k: [old[k], v] for k, v in f.items() if old.get(k) != v}
    if changes:
        audit(conn, "border_event", eid, "update", changes, source)


def delete_event(conn, eid, source="manual") -> None:
    old = _row(conn, "SELECT * FROM border_events WHERE id = ?", eid)
    if not old:
        raise Invalid({"event": "Not found"})
    conn.execute("DELETE FROM border_events WHERE id = ?", (eid,))
    audit(conn, "border_event", eid, "delete", {"row": old}, source)


def confirm_crossing(conn, segment_id, side, kind, source="manual") -> int:
    """Turn a derived crossing into a recorded, verified one (or record that none happened)."""
    s = segment(conn, segment_id)
    if not s:
        raise Invalid({"segment": "Not found"})
    day = (s["actual_dep_date"] or s["dep_date"]) if side == "departure" else (s["actual_arr_date"] or s["arr_date"] or s["dep_date"])
    tm = (s["actual_dep_time"] or s["dep_time"]) if side == "departure" else (s["actual_arr_time"] or s["arr_time"])
    ap = s["origin_airport"] if side == "departure" else s["dest_airport"]
    pid = s["origin_place_id"] if side == "departure" else s["dest_place_id"]
    existing = _row(conn, "SELECT id FROM border_events WHERE segment_id = ? AND segment_side = ?", segment_id, side)
    data = {"kind": kind, "local_date": day, "local_time": tm, "airport": ap, "place_id": pid,
            "segment_id": segment_id, "segment_side": side, "trip_id": s["trip_id"],
            "status": "planned" if s["status"] == "planned" else "actual", "confidence": "verified",
            "verified_on": date.today().isoformat()}
    if existing:
        update_event(conn, existing["id"], data, source)
        return existing["id"]
    return create_event(conn, data, source)


# ---------------------------------------------------------------- evidence

EVIDENCE_KINDS = ("booking_email", "boarding_pass", "screenshot", "pdf", "passport_stamp", "ees_check", "calendar",
                  "spreadsheet", "memory", "note", "other")


def add_evidence(conn, data, file_info=None, links=(), source="manual") -> int:
    errors = {}
    kind = _choice(data.get("kind"), EVIDENCE_KINDS, "kind", errors, "note")
    title = _text(data.get("title"), 200)
    if not title:
        errors["title"] = "Required"
    if errors:
        raise Invalid(errors)
    fi = file_info or {}
    cur = conn.execute("INSERT INTO evidence (kind, title, reference, file_sha256, file_name, file_type, file_size, notes) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (kind, title, _text(data.get("reference"), 1000), fi.get("sha256"), fi.get("name"),
                        fi.get("type"), fi.get("size"), _text(data.get("notes"), 4000)))
    eid = cur.lastrowid
    for entity, entity_id in links:
        link_evidence(conn, eid, entity, entity_id)
    audit(conn, "evidence", eid, "create", {"title": [None, title], "kind": [None, kind]}, source)
    return eid


def link_evidence(conn, eid, entity, entity_id) -> None:
    if entity not in ("trip", "segment", "border_event", "connection", "reconciliation"):
        raise Invalid({"entity": "Unknown record type"})
    conn.execute("INSERT OR IGNORE INTO evidence_links (evidence_id, entity, entity_id) VALUES (?, ?, ?)",
                 (eid, entity, int(entity_id)))


def evidence_for(conn, entity, entity_id) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT e.* FROM evidence e JOIN evidence_links l ON l.evidence_id = e.id WHERE l.entity = ? AND l.entity_id = ? "
        "ORDER BY e.id", (entity, entity_id))]


# ---------------------------------------------------------------- profile, reconciliation

def add_profile_period(conn, data, source="manual") -> int:
    errors = {}
    kind = _choice(data.get("kind"), ("short_stay_rule_applies", "residence_permit", "long_stay_visa", "free_movement",
                                      "other_exempt"), "kind", errors)
    if not kind:
        errors["kind"] = "Required"
    a = _date(data.get("valid_from"), "valid_from", errors, required=True)
    b = _date(data.get("valid_to"), "valid_to", errors)
    if a and b and b < a:
        errors["valid_to"] = "Ends before it starts"
    country = (data.get("country") or "").upper() or None
    if errors:
        raise Invalid(errors)
    cur = conn.execute("INSERT INTO profile_periods (kind, country, valid_from, valid_to, note) VALUES (?, ?, ?, ?, ?)",
                       (kind, country, a, b, _text(data.get("note"), 500)))
    audit(conn, "profile_period", cur.lastrowid, "create", {"kind": [None, kind], "valid_from": [None, a],
                                                            "valid_to": [None, b]}, source)
    return cur.lastrowid


def delete_profile_period(conn, pid, source="manual") -> None:
    old = _row(conn, "SELECT * FROM profile_periods WHERE id = ?", pid)
    if not old:
        raise Invalid({"period": "Not found"})
    conn.execute("DELETE FROM profile_periods WHERE id = ?", (pid,))
    audit(conn, "profile_period", pid, "delete", {"row": old}, source)


def add_reconciliation(conn, data, source="manual") -> int:
    errors = {}
    checked = _date(data.get("checked_on"), "checked_on", errors, required=True)
    qk = _choice(data.get("query_kind"), ("remaining_today", "entry_on", "stay_between"), "query_kind", errors,
                 "remaining_today")
    entry = _date(data.get("entry_date"), "entry_date", errors)
    exit_ = _date(data.get("exit_date"), "exit_date", errors)
    ans = _choice(data.get("official_answer"), ("ok", "not_ok"), "official_answer", errors)
    days = data.get("official_days")
    try:
        days = int(days) if days not in (None, "") else None
        if days is not None and not 0 <= days <= LIMIT:
            errors["official_days"] = "Between 0 and 90"
    except (TypeError, ValueError):
        errors["official_days"] = "A whole number"
    if errors:
        raise Invalid(errors)
    # What Fly said for the same question on the day it was checked.
    s = schengen(conn, date.fromisoformat(checked))
    ref_day = date.fromisoformat(exit_ or entry or checked)
    if qk == "stay_between" and entry and exit_:
        from .schengen import Stay
        led = Ledger(list(s.derived.stays) + [Stay(date.fromisoformat(entry), date.fromisoformat(exit_), planned=True)],
                     exemptions(conn), today=s.today)
        low, high = LIMIT - led.used(ref_day, True, True), LIMIT - led.used(ref_day, False, True)
    else:
        low, high = LIMIT - s.ledger.used(ref_day, True), LIMIT - s.ledger.used(ref_day, False)
    cur = conn.execute("INSERT INTO reconciliations (checked_on, query_kind, entry_date, exit_date, official_answer, "
                       "official_days, fly_days_low, fly_days_high, engine_version, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (checked, qk, entry, exit_, ans, days, low, high, ENGINE_VERSION, _text(data.get("notes"), 2000)))
    audit(conn, "reconciliation", cur.lastrowid, "create", {"official_days": [None, days],
                                                             "fly": [None, [low, high]]}, source)
    return cur.lastrowid


def reconciliations(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM reconciliations ORDER BY checked_on DESC, id DESC"):
        r = dict(r)
        if r["official_days"] is None:
            r["match"] = None
        else:
            r["match"] = r["fly_days_low"] <= r["official_days"] <= r["fly_days_high"]
        # The official EES tool ignores any stay that began before 10 Apr 2026. Its 180-day windows can contain
        # such days until 6 Oct 2026, so earlier checks may differ for that reason alone.
        r["pre_ees_note"] = r["checked_on"] <= "2026-10-06"
        out.append(r)
    return out


# ---------------------------------------------------------------- compensation (EU261 / UK261)
# Eligibility is derived on every request (fly/compensation); only your facts (disruptions) and actions
# (claims) are stored, each write with an audit row.

DISRUPTION_TRI = ("disrupted", "denied_boarding", "volunteered", "rerouted", "extraordinary_claimed")
CLAIM_STATUS = ("claimed", "paid", "rejected", "withdrawn")
CLAIM_REGIMES = ("EU261", "UK261", "other")


def compensation_reference(conn):
    from .compensation import Reference
    return Reference(
        eu_members=[tuple(r) for r in conn.execute(
            "SELECT country, valid_from, valid_to FROM zone_memberships WHERE zone = 'EU'")],
        territories=[tuple(r) for r in conn.execute(
            "SELECT regime, country, valid_from, valid_to FROM comp_territories")],
        carriers=[tuple(r) for r in conn.execute(
            "SELECT iata, licence_country, valid_from, valid_to FROM carriers ORDER BY custom DESC, id")])


def compensation_journeys(conn):
    """[(Journey, builder gaps)] for every flight, from your records."""
    from .compensation import journeys
    disruptions = {r["segment_id"]: dict(r) for r in conn.execute("SELECT * FROM disruptions")}
    return journeys.build(segments(conn), connections(conn), disruptions)


def disruption(conn, sid) -> dict | None:
    return _row(conn, "SELECT * FROM disruptions WHERE segment_id = ?", sid)


def set_disruption(conn, sid, data, source="manual") -> None:
    """What happened to one flight, as you remember it. Fields left out keep their stored value."""
    seg = segment(conn, sid)
    if not seg:
        raise Invalid({"segment": "Not found"})
    if seg["kind"] != "flight":
        raise Invalid({"segment": "Compensation rules cover flights only"})
    old = disruption(conn, sid) or {}
    errors = {}
    f = {k: _choice(data.get(k, old.get(k)), TRI, k, errors, "unknown") for k in DISRUPTION_TRI}
    for k in ("notified_on", "reroute_dep_date", "reroute_arr_date"):
        f[k] = _date(data.get(k, old.get(k)), k, errors)
    for k in ("reroute_dep_time", "reroute_arr_time"):
        f[k] = _time(data.get(k, old.get(k)), k, errors)
    f["airline_reason"] = _text(data.get("airline_reason", old.get("airline_reason")), 2000)
    f["notes"] = _text(data.get("notes", old.get("notes")), 4000)
    lic = (data.get("carrier_licence_country", old.get("carrier_licence_country")) or "").strip().upper() or None
    if lic and not conn.execute("SELECT 1 FROM countries WHERE code = ?", (lic,)).fetchone():
        errors["carrier_licence_country"] = "Use a two-letter country code, for example FI"
    f["carrier_licence_country"] = lic
    if f["notified_on"] and f["notified_on"] > seg["dep_date"]:
        errors["notified_on"] = "After the scheduled departure"
    if (f["reroute_arr_time"] and not f["reroute_arr_date"]) or (f["reroute_dep_time"] and not f["reroute_dep_date"]):
        errors["reroute_arr_date" if f["reroute_arr_time"] and not f["reroute_arr_date"] else "reroute_dep_date"] = \
            "Add the date as well"
    if f["volunteered"] == "yes" and f["denied_boarding"] == "no":
        errors["volunteered"] = "Volunteering applies only when boarding was denied"
    if errors:
        raise Invalid(errors)
    cols = list(f)
    if old:
        conn.execute(f"UPDATE disruptions SET {', '.join(c + ' = ?' for c in cols)}, "
                     "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE segment_id = ?", [f[c] for c in cols] + [sid])
        changes = {k: [old.get(k), v] for k, v in f.items() if old.get(k) != v}
        if changes:
            audit(conn, "disruption", sid, "update", changes, source)
    else:
        conn.execute(f"INSERT INTO disruptions (segment_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                     [sid] + [f[c] for c in cols])
        audit(conn, "disruption", sid, "create", {k: [None, v] for k, v in f.items() if v not in (None, "unknown")},
              source)


def _claim_fields(conn, data, errors, old=None) -> dict:
    old = old or {}
    f = {"regime": _choice(data.get("regime", old.get("regime")), CLAIM_REGIMES, "regime", errors),
         "status": _choice(data.get("status", old.get("status")), CLAIM_STATUS, "status", errors, "claimed"),
         "claimed_on": _date(data.get("claimed_on", old.get("claimed_on")), "claimed_on", errors),
         "outcome_on": _date(data.get("outcome_on", old.get("outcome_on")), "outcome_on", errors),
         "against": _text(data.get("against", old.get("against")), 200),
         "reference": _text(data.get("reference", old.get("reference")), 100),
         "notes": _text(data.get("notes", old.get("notes")), 4000)}
    if not f["regime"]:
        errors["regime"] = "Required"
    cur = data.get("currency", old.get("currency"))
    f["currency"] = _choice(cur, ("EUR", "GBP"), "currency", errors)
    for k in ("amount_claimed", "amount_paid"):
        v = data.get(k, old.get(k))
        try:
            f[k] = None if v in (None, "") else round(float(v), 2)
            if f[k] is not None and f[k] < 0:
                errors[k] = "Not negative"
        except (TypeError, ValueError):
            errors[k] = "A number"
            f[k] = None
    if f["status"] == "paid" and f["amount_paid"] is None:
        errors["amount_paid"] = "How much was paid?"
    if f["claimed_on"] and f["outcome_on"] and f["outcome_on"] < f["claimed_on"]:
        errors["outcome_on"] = "Before the claim was made"
    return f


def add_claim(conn, data, source="manual") -> int:
    errors = {}
    sid = data.get("segment_id")
    try:
        sid = int(sid)
    except (TypeError, ValueError):
        errors["segment_id"] = "Which flight?"
        sid = None
    if sid and not segment(conn, sid):
        errors["segment_id"] = "Flight not found"
    f = _claim_fields(conn, data, errors)
    if errors:
        raise Invalid(errors)
    cols = list(f)
    cur = conn.execute(f"INSERT INTO claims (segment_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                       [sid] + [f[c] for c in cols])
    audit(conn, "claim", cur.lastrowid, "create", {"segment_id": [None, sid]} |
          {k: [None, v] for k, v in f.items() if v is not None}, source)
    return cur.lastrowid


def update_claim(conn, cid, data, source="manual") -> None:
    old = _row(conn, "SELECT * FROM claims WHERE id = ?", cid)
    if not old:
        raise Invalid({"claim": "Not found"})
    errors = {}
    f = _claim_fields(conn, data, errors, old)
    if errors:
        raise Invalid(errors)
    conn.execute(f"UPDATE claims SET {', '.join(c + ' = ?' for c in f)}, "
                 "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id = ?", [f[c] for c in f] + [cid])
    changes = {k: [old.get(k), v] for k, v in f.items() if old.get(k) != v}
    if changes:
        audit(conn, "claim", cid, "update", changes, source)


def delete_claim(conn, cid, source="manual") -> None:
    old = _row(conn, "SELECT * FROM claims WHERE id = ?", cid)
    if not old:
        raise Invalid({"claim": "Not found"})
    conn.execute("DELETE FROM claims WHERE id = ?", (cid,))
    audit(conn, "claim", cid, "delete", {"row": old}, source)


def claims_for(conn, segment_ids) -> list[dict]:
    ids = list(segment_ids)
    if not ids:
        return []
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM claims WHERE segment_id IN ({', '.join('?' * len(ids))}) ORDER BY updated_at DESC, id DESC", ids)]
