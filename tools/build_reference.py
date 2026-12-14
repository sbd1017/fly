"""Build the reference CSVs in fly/data/ from downloaded open data (run it on a workstation, not on the server).

    python tools/build_reference.py <ourairports airports.csv> <ourairports countries.csv> <openflights airlines.dat>

Sources
  * OurAirports (public domain): https://davidmegginson.github.io/ourairports-data/
  * OpenFlights airlines (Open Database License): https://github.com/jpatokal/openflights
  * Timezones: IANA zone names derived from each airport's coordinates with timezonefinder (build-time only).

Only airports with an IATA code are kept (about 9,000). The output is sorted, so a rebuild diffs cleanly.
"""
from __future__ import annotations

import csv
import sys
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "fly" / "data"
TYPES = {"large_airport": "large", "medium_airport": "medium", "small_airport": "small",
         "seaplane_base": "seaplane", "heliport": "heliport"}


def main(airports_csv: str, countries_csv: str, airlines_dat: str) -> None:
    from timezonefinder import TimezoneFinder

    tf = TimezoneFinder()
    OUT.mkdir(parents=True, exist_ok=True)

    rows = []
    for r in csv.DictReader(open(airports_csv, encoding="utf-8")):
        iata = (r["iata_code"] or "").strip().upper()
        if len(iata) != 3 or not iata.isalpha() or r["type"] not in TYPES:
            continue
        lat, lon = float(r["latitude_deg"]), float(r["longitude_deg"])
        tz = tf.timezone_at(lat=lat, lng=lon) or tf.closest_timezone_at(lat=lat, lng=lon) or ""
        rows.append({
            "iata": iata, "icao": (r["icao_code"] or r["gps_code"] or "").strip().upper(),
            "name": r["name"].strip(), "city": (r["municipality"] or "").strip(), "country": r["iso_country"],
            "region": r["iso_region"], "lat": f"{lat:.6f}", "lon": f"{lon:.6f}", "tz": tz, "kind": TYPES[r["type"]],
            "scheduled": "1" if r["scheduled_service"] == "yes" else "0",
            "keywords": (r["keywords"] or "").strip()[:200],
        })
    # One row per IATA code: prefer scheduled service, then the bigger airport.
    rank = {"large": 0, "medium": 1, "small": 2, "seaplane": 3, "heliport": 4}
    best: dict[str, dict] = {}
    for r in rows:
        cur = best.get(r["iata"])
        key = (r["scheduled"] != "1", rank[r["kind"]])
        if cur is None or key < (cur["scheduled"] != "1", rank[cur["kind"]]):
            best[r["iata"]] = r
    fields = ["iata", "icao", "name", "city", "country", "region", "lat", "lon", "tz", "kind", "scheduled", "keywords"]
    with open(OUT / "airports.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for k in sorted(best):
            w.writerow(best[k])
    missing_tz = [k for k, v in best.items() if not v["tz"]]

    with open(OUT / "countries.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["code", "name", "continent"])
        for r in sorted(csv.DictReader(open(countries_csv, encoding="utf-8")), key=lambda r: r["code"]):
            w.writerow([r["code"], r["name"], r["continent"]])

    seen = set()
    airlines = []
    for r in csv.reader(open(airlines_dat, encoding="utf-8")):
        if len(r) < 8:
            continue
        name, iata, icao, country, active = r[1], r[3], r[4], r[6], r[7]
        iata = "" if iata in ("\\N", "-") else iata.strip().upper()
        icao = "" if icao in ("\\N", "N/A") else icao.strip().upper()
        if not (len(iata) == 2 and iata.isalnum()) or name in ("Unknown", "Private flight"):
            continue
        key = (iata, icao, name)
        if key in seen:
            continue
        seen.add(key)
        airlines.append([iata, icao, name.strip(), "" if country == "\\N" else country.strip(), "1" if active == "Y" else "0"])
    with open(OUT / "airlines.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["iata", "icao", "name", "country", "active"])
        w.writerows(sorted(airlines, key=lambda a: (a[0], a[4] != "1", a[2])))

    (OUT / "SOURCES.txt").write_text(
        f"Built {date.today().isoformat()} by tools/build_reference.py\n"
        "airports.csv  OurAirports (public domain) https://davidmegginson.github.io/ourairports-data/ ; "
        "tz from coordinates (timezonefinder)\n"
        "countries.csv OurAirports countries (public domain)\n"
        "airlines.csv  OpenFlights airlines.dat (Open Database License, https://openflights.org/data)\n")
    print(f"airports {len(best)} (no tz: {len(missing_tz)} {missing_tz[:10]}), airlines {len(airlines)}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
