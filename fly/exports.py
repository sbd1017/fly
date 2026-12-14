"""Exports and the full backup. Your history must never be trapped in the app.

* Full backup (JSON): every table that holds your data, plus the schema version and engine version. Restorable
  with ``python -m fly.cli restore-json`` into an empty database. Sessions and the phrase hash are never included.
* Flights CSV, trips CSV, Schengen day-by-day CSV.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta

from . import services
from .config import VERSION
from .schengen import ENGINE_VERSION, LIMIT

BACKUP_TABLES = ("places", "trips", "segments", "flights", "connections", "border_events", "evidence", "evidence_links",
                 "profile_periods", "reconciliations", "candidates", "disruptions", "claims", "audit_log")
CUSTOM_REF = ("SELECT * FROM airports WHERE custom = 1", "SELECT * FROM airlines WHERE custom = 1")
SETTINGS_EXCLUDE = ("reference_hash",)


def full_backup(conn) -> dict:
    out = {"format": "fly.backup/1", "app_version": VERSION, "engine_version": ENGINE_VERSION,
           "schema_version": conn.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],
           "exported_at": services.timeutil.now_iso(), "tables": {}}
    for t in BACKUP_TABLES:
        out["tables"][t] = [dict(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]
    out["tables"]["custom_airports"] = [dict(r) for r in conn.execute(CUSTOM_REF[0])]
    out["tables"]["custom_airlines"] = [dict(r) for r in conn.execute(CUSTOM_REF[1])]
    out["tables"]["settings"] = [dict(r) for r in conn.execute("SELECT key, value, updated_at FROM settings")
                                 if r["key"] not in SETTINGS_EXCLUDE]
    return out


def restore(conn, backup: dict) -> dict:
    """Load a full backup into an empty database (the caller holds the transaction)."""
    if backup.get("format") != "fly.backup/1":
        raise ValueError("Not a Fly backup")
    if conn.execute("SELECT count(*) FROM segments").fetchone()[0] or conn.execute("SELECT count(*) FROM trips").fetchone()[0]:
        raise ValueError("Restore only into an empty database")
    counts = {}
    order = ("custom_airports", "custom_airlines", "places", "trips", "segments", "flights", "connections",
             "border_events", "evidence", "evidence_links", "profile_periods", "reconciliations", "candidates",
             "disruptions", "claims", "audit_log", "settings")
    target = {"custom_airports": "airports", "custom_airlines": "airlines"}
    for name in order:
        rows = backup["tables"].get(name, [])
        table = target.get(name, name)
        for r in rows:
            cols = list(r)
            verb = "INSERT OR REPLACE" if table in ("airports", "airlines", "settings") else "INSERT"
            conn.execute(f"{verb} INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                         [r[c] for c in cols])
        counts[name] = len(rows)
    return counts


FLIGHT_COLS = ("id", "date", "dep_time", "arr_date", "arr_time", "flight_number", "airline", "operating_flight_number",
               "from", "from_name", "from_country", "to", "to_name", "to_country", "kind", "status", "distance_km",
               "aircraft_type", "registration", "seat", "cabin", "booking_reference", "trip_id", "trip", "confidence",
               "notes")


class _SafeWriter:
    """csv.writer that keeps a spreadsheet from running text as a formula: a text cell starting with = + - @ (or a
    tab or return, which spreadsheets skip) gets a leading apostrophe. Numbers are left alone."""

    def __init__(self, buf):
        self.w = csv.writer(buf)

    def writerow(self, row):
        self.w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in row])


def flights_csv(conn, include_all_kinds=False) -> str:
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(FLIGHT_COLS)
    for s in services.segments(conn):
        if not include_all_kinds and s["kind"] != "flight":
            continue
        w.writerow([s["id"], s["dep_date"], s["dep_time"], s["arr_date"], s["arr_time"], s["flight_number"],
                    s["airline_iata"], s["operating_flight_number"], s["origin_label"],
                    s["origin_airport_name"] or s["origin_place_name"], s["origin_country"], s["dest_label"],
                    s["dest_airport_name"] or s["dest_place_name"], s["dest_country"], s["kind"], s["status"],
                    s["distance_km"], s["aircraft_type"], s["registration"], s["seat"], s["cabin"],
                    s["booking_reference"], s["trip_id"], s["trip_name"], s["confidence"], s["notes"]])
    return buf.getvalue()


def trips_csv(conn) -> str:
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(("id", "name", "status", "start", "end", "nights", "countries", "flights", "distance_km",
                "schengen_days", "schengen_days_if_uncertain_counted", "confidence", "notes"))
    sch = services.schengen(conn)
    for t in services.trips(conn):
        s = services.trip_summary(conn, t["id"], sch)
        w.writerow((s["id"], s["name"], s["status"], s["start"], s["end"], s["nights"], " ".join(s["countries"]),
                    s["flights"], s["distance_km"], s["schengen_days"], s["schengen_days_high"], s["confidence"],
                    s["notes"]))
    return buf.getvalue()


def schengen_csv(conn, start: date | None = None, end: date | None = None) -> str:
    """Every counted (or uncertain, or excluded) day with the window total on that day and the reason."""
    sch = services.schengen(conn)
    led = sch.ledger
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(("date", "counted", "planned", "excluded_by", "used_in_window_low", "used_in_window_high",
                "window_start", "trip", "reason", "engine_version"))
    for d in sorted(led.info):
        if (start and d < start) or (end and d > end):
            continue
        i = led.info[d]
        certain, anyc = i.counts(False, True), i.counts(True, True)
        w.writerow((d.isoformat(), "yes" if certain else ("uncertain" if anyc else "no"),
                    "yes" if i.planned and not i.actual else "no", i.excluded_by or "",
                    led.used(d, False, True), led.used(d, True, True), (d - timedelta(days=179)).isoformat(),
                    "; ".join(sorted({r[1] for r in i.refs if r[1]})), " | ".join(sorted({r[2] for r in i.refs if r[2]})),
                    ENGINE_VERSION))
    return buf.getvalue()


def schengen_report(conn) -> dict:
    """Data for the printable Schengen evidence report (rendered by the front end)."""
    sch = services.schengen(conn)
    summ = services.schengen_summary(conn)
    crossings = [c.__dict__ | {"day": c.day.isoformat()} for c in sch.derived.crossings]
    stays = [{"entry": s.entry.isoformat(), "exit": s.exit.isoformat() if s.exit else None, "certain": s.certain,
              "planned": s.planned, "label": s.label, "reason": s.reason,
              "days": ((s.exit or sch.today) - s.entry).days + 1} for s in sch.derived.stays]
    window = sch.ledger.forensic(sch.today)
    evidence = [dict(r) for r in conn.execute(
        "SELECT e.kind, e.title, e.reference, l.entity, l.entity_id FROM evidence e JOIN evidence_links l ON "
        "l.evidence_id = e.id WHERE l.entity IN ('border_event', 'trip', 'segment', 'connection') ORDER BY e.id")]
    return {"summary": summ, "stays": stays, "crossings": crossings, "window": window, "evidence": evidence,
            "reconciliations": services.reconciliations(conn), "engine_version": ENGINE_VERSION, "limit": LIMIT,
            "rule": "90 days in any 180-day period (Regulation (EU) 2016/399, Art. 6)",
            "disclaimer": "A personal record calculated from your own entries. It is not legal proof and not an "
                          "official determination of your authorised stay."}


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, default=str)
