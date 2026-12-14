"""Reference data: countries, zone memberships, airports, airlines, and for compensation the territories of EU261
and UK261 and the state that licensed each airline (fly/data/*.csv, see SOURCES.txt).

Loaded into the database at start-up whenever the CSVs change (their hash is kept in settings). Airports and
airlines added by hand (custom = 1) are never touched by a reload.
"""
from __future__ import annotations

import csv
import hashlib
import re
import unicodedata
from pathlib import Path

DATA = Path(__file__).parent / "data"
FILES = ("countries.csv", "zones.csv", "airports.csv", "airlines.csv", "comp_territories.csv", "carriers.csv")


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _hash() -> str:
    h = hashlib.sha256()
    for f in FILES:
        h.update((DATA / f).read_bytes())
    return h.hexdigest()


def sync(conn) -> bool:
    """Load or refresh reference tables. Returns True when something was (re)loaded. Caller holds a transaction."""
    digest = _hash()
    row = conn.execute("SELECT value FROM settings WHERE key = 'reference_hash'").fetchone()
    if row and row[0] == digest:
        return False
    seen = set()
    for r in csv.DictReader(open(DATA / "countries.csv", encoding="utf-8")):
        slug = slugify(r["name"])
        if slug in seen:
            slug = f"{slug}-{r['code'].lower()}"
        seen.add(slug)
        conn.execute("INSERT INTO countries (code, name, continent, slug) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(code) DO UPDATE SET name = excluded.name, continent = excluded.continent, "
                     "slug = excluded.slug", (r["code"], r["name"], r["continent"], slug))
    conn.execute("DELETE FROM zone_memberships")
    for r in csv.DictReader(open(DATA / "zones.csv", encoding="utf-8")):
        conn.execute("INSERT INTO zone_memberships (zone, country, valid_from, valid_to, basis, note) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (r["zone"], r["country"], r["valid_from"], r["valid_to"] or None, r["basis"], r["note"] or None))
    for r in csv.DictReader(open(DATA / "airports.csv", encoding="utf-8")):
        conn.execute(
            "INSERT INTO airports (iata, icao, name, city, country, region, lat, lon, tz, kind, scheduled, keywords) "
            "VALUES (:iata, :icao, :name, :city, :country, :region, :lat, :lon, :tz, :kind, :scheduled, :keywords) "
            "ON CONFLICT(iata) DO UPDATE SET icao = excluded.icao, name = excluded.name, city = excluded.city, "
            "country = excluded.country, region = excluded.region, lat = excluded.lat, lon = excluded.lon, "
            "tz = excluded.tz, kind = excluded.kind, scheduled = excluded.scheduled, keywords = excluded.keywords "
            "WHERE airports.custom = 0", r)
    conn.execute("DELETE FROM airlines WHERE custom = 0")
    for r in csv.DictReader(open(DATA / "airlines.csv", encoding="utf-8")):
        conn.execute("INSERT OR IGNORE INTO airlines (iata, icao, name, country, active) VALUES (?, ?, ?, ?, ?)",
                     (r["iata"], r["icao"] or None, r["name"], r["country"] or None, int(r["active"])))
    conn.execute("DELETE FROM comp_territories")
    for r in csv.DictReader(open(DATA / "comp_territories.csv", encoding="utf-8")):
        conn.execute("INSERT INTO comp_territories (regime, country, valid_from, valid_to, basis, note) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (r["regime"], r["country"], r["valid_from"], r["valid_to"] or None, r["basis"], r["note"] or None))
    conn.execute("DELETE FROM carriers WHERE custom = 0")
    for r in csv.DictReader(open(DATA / "carriers.csv", encoding="utf-8")):
        conn.execute("INSERT OR IGNORE INTO carriers (iata, name, licence_country, valid_from, valid_to, basis, note) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (r["iata"], r["name"], r["licence_country"], r["valid_from"] or None,
                                                      r["valid_to"] or None, r["basis"], r["note"] or None))
    conn.execute("INSERT INTO settings (key, value) VALUES ('reference_hash', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now')",
                 (digest,))
    return True


def memberships(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute("SELECT zone, country, valid_from, valid_to FROM zone_memberships")]


# ---------------------------------------------------------------- airport search

class AirportIndex:
    """In-memory airport search (about 9,000 rows), rebuilt when airports change."""

    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]
        self.by_iata = {r["iata"]: r for r in self.rows}
        for r in self.rows:
            r["_n"] = _fold(" ".join(x for x in (r["name"], r["city"] or "", r["keywords"] or "") if x))
            r["_c"] = _fold(r["city"] or "")

    def search(self, q: str, limit: int = 12, used: dict | None = None) -> list[dict]:
        """Ranked: exact IATA, exact ICAO, city prefix, name/keyword word prefix, substring.
        Airports you have used rank higher within a tier; then scheduled and bigger airports."""
        qf = _fold(q)
        if not qf:
            return []
        used = used or {}
        up = q.strip().upper()
        size = {"large": 0, "medium": 1, "small": 2, "seaplane": 3, "heliport": 4}
        scored = []
        for r in self.rows:
            if r["iata"] == up:
                tier = 0
            elif r["icao"] and r["icao"] == up:
                tier = 1
            elif r["_c"].startswith(qf):
                tier = 2
            elif any(w.startswith(qf) for w in r["_n"].split()):
                tier = 3
            elif qf in r["_n"]:
                tier = 4
            else:
                continue
            scored.append((tier, -used.get(r["iata"], 0), r["scheduled"] != 1, size.get(r["kind"], 9), r["iata"], r))
        scored.sort(key=lambda t: t[:5])
        return [public(t[5]) for t in scored[:limit]]


def public(r: dict) -> dict:
    return {k: r[k] for k in ("iata", "icao", "name", "city", "country", "lat", "lon", "tz", "kind")}


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()
