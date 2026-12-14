"""Travel statistics, all computed from stored records (nothing here is stored or invented).

Inputs are enriched segment dicts from services.segments(). Only actual (not planned or cancelled) segments
count, unless a function says otherwise. Where a figure needs data that may be missing (flight hours, for example),
the result says how many records it rests on.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta

from . import timeutil

CRUISE_KMH = 800          # used only for an *estimated* duration when no times are recorded, and labelled as such
TAXI_MIN = 30


def actual(segs):
    return [s for s in segs if s["status"] == "actual"]


def flights(segs):
    return [s for s in actual(segs) if s["kind"] == "flight"]


def year_of(s) -> int:
    return int(s["dep_date"][:4])


def filt(segs, year=None, airline=None, country=None, airport=None, trip=None):
    out = []
    for s in segs:
        if year and year_of(s) != int(year):
            continue
        if airline and (s.get("airline_iata") or "") != airline and (s.get("operating_airline_iata") or "") != airline:
            continue
        if country and country not in (s.get("origin_country"), s.get("dest_country")):
            continue
        if airport and airport not in (s.get("origin_airport"), s.get("dest_airport")):
            continue
        if trip and s.get("trip_id") != int(trip):
            continue
        out.append(s)
    return out


def minutes(s) -> tuple[int | None, bool]:
    """(duration, is_estimate)."""
    m = timeutil.minutes_between(s.get("dep_utc"), s.get("arr_utc"))
    if m is not None and m >= 0:
        return m, False
    if s.get("distance_km"):
        return int(s["distance_km"] / CRUISE_KMH * 60 + TAXI_MIN), True
    return None, False


def connection_pairs(segs):
    """Consecutive actual flights in one trip at the same airport within 24 h (or next day without times)."""
    by_trip = defaultdict(list)
    for s in actual(segs):
        if s.get("trip_id"):
            by_trip[s["trip_id"]].append(s)
    out = []
    for ss in by_trip.values():
        for a, b in zip(ss, ss[1:]):
            if not a.get("dest_label") or a["dest_label"] != b.get("origin_label"):
                continue
            mins = timeutil.minutes_between(a.get("arr_utc"), b.get("dep_utc"))
            arr_day = a.get("actual_arr_date") or a.get("arr_date") or a["dep_date"]
            gap = (date.fromisoformat(b["dep_date"]) - date.fromisoformat(arr_day)).days
            if (mins is not None and 0 <= mins <= 24 * 60) or (mins is None and gap <= 1):
                out.append((a, b, mins))
    return out


def stays_by_place(segs):
    """[(place label, city, country, arrival date, departure date, nights, trip id)] for non-connection stops."""
    segs = actual(segs)
    conn_ids = {a["id"] for a, _, _ in connection_pairs(segs)}
    out = []
    for a, b in zip(segs, segs[1:]):
        if a["id"] in conn_ids or not a.get("dest_label") or a["dest_label"] != b.get("origin_label"):
            continue
        arr = date.fromisoformat(a.get("actual_arr_date") or a.get("arr_date") or a["dep_date"])
        dep = date.fromisoformat(b.get("actual_dep_date") or b["dep_date"])
        out.append((a["dest_label"], a.get("dest_city") or a.get("dest_place_name") or a["dest_label"],
                    a.get("dest_country"), arr, dep, max(0, (dep - arr).days), a.get("trip_id")))
    return out


def country_days(locs: dict, home: str | None = None) -> Counter:
    c = Counter()
    for d, cs in locs.items():
        for x in cs:
            c[x] += 1
    return c


def summary(segs, locs: dict, home: str | None, sched_days: dict | None = None, year: int | None = None) -> dict:
    fl = flights(segs)
    if year:
        fl = [s for s in fl if year_of(s) == year]
        locs = {d: v for d, v in locs.items() if d.year == year}
    segs_y = filt(actual(segs), year=year) if year else actual(segs)
    ap = Counter()
    for s in fl:
        for k in ("origin_airport", "dest_airport"):
            if s.get(k):
                ap[s[k]] += 1
    countries = set()
    for s in segs_y:
        for k in ("origin_country", "dest_country"):
            if s.get(k):
                countries.add(s[k])
    routes = Counter()
    for s in fl:
        if s.get("origin_airport") and s.get("dest_airport"):
            routes[tuple(sorted((s["origin_airport"], s["dest_airport"])))] += 1
    airlines = Counter(s["airline_iata"] for s in fl if s.get("airline_iata"))
    dist = [s for s in fl if s.get("distance_km")]
    mins_known, mins_est, n_known, n_est = 0, 0, 0, 0
    for s in fl:
        m, est = minutes(s)
        if m is None:
            continue
        if est:
            mins_est += m
            n_est += 1
        else:
            mins_known += m
            n_known += 1
    by_year = Counter(year_of(s) for s in fl)
    by_month = Counter(int(s["dep_date"][5:7]) for s in fl)
    cdays = country_days(locs)
    abroad_by_year = Counter()
    for d, cs in locs.items():
        if home and any(c != home for c in cs):
            abroad_by_year[d.year] += 1
    longest = max(dist, key=lambda s: s["distance_km"], default=None)
    shortest = min(dist, key=lambda s: s["distance_km"], default=None)
    return {
        "flights": len(fl), "segments": len(segs_y),
        "countries": len(countries), "country_codes": sorted(countries),
        "airports": len(ap), "routes": len(routes), "airlines": len(airlines),
        "distance_km": round(sum(s["distance_km"] for s in dist)),
        "distance_based_on": len(dist),
        "hours": {"known_minutes": mins_known, "known_flights": n_known, "estimated_minutes": mins_est,
                  "estimated_flights": n_est, "no_data": len(fl) - n_known - n_est},
        "top_airports": ap.most_common(10), "top_airlines": airlines.most_common(10),
        "top_routes": [([a, b], n) for (a, b), n in routes.most_common(10)],
        "longest_flight": _brief(longest), "shortest_flight": _brief(shortest),
        "by_year": sorted(by_year.items()), "by_month": sorted(by_month.items()),
        "country_days": cdays.most_common(), "abroad_by_year": sorted(abroad_by_year.items()),
        "schengen_days_by_year": sorted((sched_days or {}).items()),
    }


def _brief(s):
    if not s:
        return None
    return {"id": s["id"], "date": s["dep_date"], "flight_number": s.get("flight_number"),
            "from": s.get("origin_airport"), "to": s.get("dest_airport"), "km": round(s.get("distance_km") or 0)}


def trips_ranked(trip_rows):
    return sorted((t for t in trip_rows if t.get("nights") is not None), key=lambda t: -t["nights"])


def dna(segs, locs, home, today: date) -> list[dict]:
    """Playful facts. Each appears only when the data supports it (at least a couple of records)."""
    out = []
    fl = flights(segs)
    if not fl:
        return out
    cdays = country_days(locs)
    abroad = [(c, n) for c, n in cdays.most_common() if c != home]
    if abroad:
        out.append({"key": "most_visited_country", "label": "Most visited country", "value": abroad[0][0],
                    "detail": f"{abroad[0][1]} recorded days", "kind": "country"})
    stays = stays_by_place(segs)
    nights = Counter()
    for label, city, country, a, b, n, tid in stays:
        if country != home and n > 0:
            nights[(city, label)] += n
    if nights:
        (city, label), n = nights.most_common(1)[0]
        out.append({"key": "home_away", "label": "Home away from home", "value": _clean_city(city),
                    "detail": f"{n} nights", "kind": "airport", "ref": label})
    hubs = Counter(a["dest_label"] for a, b, _ in connection_pairs(segs))
    if hubs and hubs.most_common(1)[0][1] >= 2:
        h, n = hubs.most_common(1)[0]
        out.append({"key": "gateway", "label": "Main gateway", "value": h, "detail": f"{n} connections",
                    "kind": "airport", "ref": h})
    ap = Counter()
    for s in fl:
        for k in ("origin_airport", "dest_airport"):
            if s.get(k):
                ap[s[k]] += 1
    if ap:
        a, n = ap.most_common(1)[0]
        out.append({"key": "top_airport", "label": "Most used airport", "value": a, "detail": f"{n} flights",
                    "kind": "airport", "ref": a})
    months = Counter(int(s["dep_date"][5:7]) for s in fl)
    if len(fl) >= 4:
        m, n = months.most_common(1)[0]
        out.append({"key": "month", "label": "Most travelled month", "value": date(2000, m, 1).strftime("%B"),
                    "detail": f"{n} flights"})
    routes = Counter((s["origin_airport"], s["dest_airport"]) for s in fl if s.get("origin_airport") and s.get("dest_airport"))
    if routes and routes.most_common(1)[0][1] >= 2:
        (a, b), n = routes.most_common(1)[0]
        out.append({"key": "route", "label": "Favourite route", "value": f"{a} → {b}", "detail": f"{n} times",
                    "kind": "route", "ref": f"{a}-{b}"})
    this_year = sum(1 for s in fl if year_of(s) == today.year)
    out.append({"key": "this_year", "label": f"Flights in {today.year}", "value": str(this_year)})
    return out


def _clean_city(s):
    import re
    return re.split(r"\s*[/(]", s or "")[0].strip() or s


def airport_detail(code, segs, layover_rows) -> dict:
    fl = [s for s in flights(segs) if code in (s.get("origin_airport"), s.get("dest_airport"))]
    allseg = [s for s in actual(segs) if code in (s.get("origin_airport"), s.get("dest_airport"))]
    arr = [s for s in fl if s.get("dest_airport") == code]
    dep = [s for s in fl if s.get("origin_airport") == code]
    routes = Counter()
    for s in fl:
        other = s["dest_airport"] if s["origin_airport"] == code else s["origin_airport"]
        if other:
            routes[other] += 1
    airlines = Counter(s["airline_iata"] for s in fl if s.get("airline_iata"))
    countries = Counter()
    for s in fl:
        other_c = s["dest_country"] if s["origin_airport"] == code else s["origin_country"]
        if other_c:
            countries[other_c] += 1
    conns = [l for l in layover_rows if l["where"] == code and l["minutes"] is not None]
    avg = round(sum(l["minutes"] for l in conns) / len(conns)) if len(conns) >= 2 else None
    trips = []
    for s in allseg:
        if s.get("trip_id") and s["trip_id"] not in [t["id"] for t in trips]:
            trips.append({"id": s["trip_id"], "name": s.get("trip_name")})
    dates = sorted(s["dep_date"] for s in allseg)
    return {
        "iata": code, "flights": len(fl), "arrivals": len(arr), "departures": len(dep),
        "first": dates[0] if dates else None, "latest": dates[-1] if dates else None,
        "routes": routes.most_common(), "airlines": airlines.most_common(), "countries": countries.most_common(),
        "connections": len(conns), "avg_connection_minutes": avg, "trips": trips,
        "segments": [_row_brief(s) for s in sorted(allseg, key=lambda s: s["order"], reverse=True)],
        "planned": [_row_brief(s) for s in segs if s["status"] == "planned" and code in (s.get("origin_airport"), s.get("dest_airport"))],
    }


def route_detail(a, b, segs) -> dict:
    fl = [s for s in flights(segs) if s.get("origin_airport") == a and s.get("dest_airport") == b]
    rev = [s for s in flights(segs) if s.get("origin_airport") == b and s.get("dest_airport") == a]
    airlines = Counter(s["airline_iata"] for s in fl if s.get("airline_iata"))
    trips = []
    for s in fl:
        if s.get("trip_id") and s["trip_id"] not in [t["id"] for t in trips]:
            trips.append({"id": s["trip_id"], "name": s.get("trip_name")})
    dates = sorted(s["dep_date"] for s in fl)
    durations = [m for m, est in (minutes(s) for s in fl) if m is not None and not est]
    return {
        "from": a, "to": b, "times": len(fl), "reverse_times": len(rev),
        "first": dates[0] if dates else None, "latest": dates[-1] if dates else None,
        "airlines": airlines.most_common(), "km_each": round(fl[0]["distance_km"]) if fl and fl[0].get("distance_km") else None,
        "km_total": round(sum(s.get("distance_km") or 0 for s in fl)),
        "avg_minutes": round(sum(durations) / len(durations)) if durations else None,
        "flights": [_row_brief(s) for s in sorted(fl, key=lambda s: s["order"], reverse=True)],
        "trips": trips,
    }


def country_detail(code, segs, locs, trip_rows, home) -> dict:
    allseg = [s for s in actual(segs) if code in (s.get("origin_country"), s.get("dest_country"))]
    fl = [s for s in allseg if s["kind"] == "flight"]
    days = sorted(d for d, cs in locs.items() if code in cs)
    airports = Counter()
    for s in fl:
        for k, c in (("origin_airport", "origin_country"), ("dest_airport", "dest_country")):
            if s.get(c) == code and s.get(k):
                airports[s[k]] += 1
    routes = Counter()
    for s in fl:
        if s.get("origin_airport") and s.get("dest_airport"):
            routes[(s["origin_airport"], s["dest_airport"])] += 1
    trips = [t for t in trip_rows if code in (t.get("countries") or [])]
    # Transit only: every arrival in the country was a connection.
    conn_ids = {x["id"] for x, _, _ in connection_pairs(segs)}
    arrivals = [s for s in allseg if s.get("dest_country") == code]
    if code == home:
        kind = "home"
    elif not allseg:
        kind = "never"
    elif arrivals and all(s["id"] in conn_ids for s in arrivals):
        kind = "transit"
    elif len({t["id"] for t in trips}) >= 2:
        kind = "repeat"
    else:
        kind = "visited"
    return {
        "code": code, "status": kind, "days": len(days), "first": days[0].isoformat() if days else None,
        "latest": days[-1].isoformat() if days else None, "flights": len(fl),
        "airports": airports.most_common(), "routes": [([a, b], n) for (a, b), n in routes.most_common(20)],
        "trips": [{"id": t["id"], "name": t["name"], "start": t.get("start"), "end": t.get("end")} for t in trips],
        "days_by_year": sorted(Counter(d.year for d in days).items()),
        "segments": [_row_brief(s) for s in sorted(allseg, key=lambda s: s["order"], reverse=True)][:200],
    }


def country_states(segs, locs, home) -> dict:
    """Code -> 'home' | 'transit' | 'visited' | 'repeat' for every country touched."""
    conn_ids = {x["id"] for x, _, _ in connection_pairs(segs)}
    out = {}
    arrivals = defaultdict(list)
    trip_sets = defaultdict(set)
    touched = set()
    for s in actual(segs):
        for c in (s.get("origin_country"), s.get("dest_country")):
            if c:
                touched.add(c)
                if s.get("trip_id"):
                    trip_sets[c].add(s["trip_id"])
        if s.get("dest_country"):
            arrivals[s["dest_country"]].append(s)
    for c in touched:
        if c == home:
            out[c] = "home"
        elif arrivals[c] and all(s["id"] in conn_ids for s in arrivals[c]):
            out[c] = "transit"
        elif not arrivals[c]:
            out[c] = "transit"
        elif len(trip_sets[c]) >= 2:
            out[c] = "repeat"
        else:
            out[c] = "visited"
    return out


def map_data(segs, airports_by_code: dict, year=None, airline=None, country=None, trip=None, planned=False) -> dict:
    pool = [s for s in segs if s["status"] == "actual" or (planned and s["status"] == "planned")]
    pool = filt(pool, year=year, airline=airline, country=country, trip=trip)
    nodes: dict[str, dict] = {}
    edges: dict[tuple, dict] = {}
    for s in pool:
        ends = []
        for k in ("origin", "dest"):
            code = s.get(f"{k}_airport")
            lat, lon = s.get(f"{'o' if k == 'origin' else 'd'}_lat"), s.get(f"{'o' if k == 'origin' else 'd'}_lon")
            label = code or s.get(f"{k}_place_name")
            if label is None or lat is None:
                ends.append(None)
                continue
            key = code or f"place:{s.get(f'{k}_place_id')}"
            n = nodes.setdefault(key, {"id": key, "code": code, "label": label, "lat": lat, "lon": lon,
                                       "country": s.get(f"{k}_country"), "visits": 0, "first": s["dep_date"],
                                       "last": s["dep_date"], "kind": "airport" if code else "place",
                                       "name": airports_by_code.get(code, {}).get("name") if code else label,
                                       "planned_only": True})
            n["visits"] += 1
            n["first"] = min(n["first"], s["dep_date"])
            n["last"] = max(n["last"], s["dep_date"])
            if s["status"] == "actual":
                n["planned_only"] = False
            ends.append(key)
        if ends[0] and ends[1] and ends[0] != ends[1]:
            k = tuple(sorted(ends))
            e = edges.setdefault(k, {"a": k[0], "b": k[1], "count": 0, "years": set(), "kinds": set(),
                                     "km": round(s.get("distance_km") or 0), "planned_only": True})
            e["count"] += 1
            e["years"].add(year_of(s))
            e["kinds"].add(s["kind"])
            if s["status"] == "actual":
                e["planned_only"] = False
    years = sorted({year_of(s) for s in actual(segs)})
    for e in edges.values():
        e["years"] = sorted(e["years"])
        e["kinds"] = sorted(e["kinds"])
    return {"nodes": list(nodes.values()), "edges": list(edges.values()), "years": years}


def calendar(year: int, locs: dict, home: str | None, sch_days: dict, planned_days: set, travel_days: dict,
             today: date) -> list[dict]:
    """One entry per day: state and the facts behind it (detail is fetched per day)."""
    out = []
    d = date(year, 1, 1)
    while d.year == year:
        cs = locs.get(d, [])
        info = sch_days.get(d)
        if info and info.get("counted"):
            state = "schengen"
        elif d in planned_days:
            state = "planned"
        elif cs and home and any(c != home for c in cs):
            state = "abroad"
        elif cs and home and all(c == home for c in cs):
            state = "home"
        elif d > today:
            state = "future"
        else:
            state = "unknown"
        out.append({"d": d.isoformat(), "s": state, "c": cs, "t": travel_days.get(d, 0),
                    "u": bool(info and info.get("uncertain"))})
        d += timedelta(days=1)
    return out


def _row_brief(s):
    return {"id": s["id"], "date": s["dep_date"], "time": s.get("dep_time"), "kind": s["kind"],
            "flight_number": s.get("flight_number"), "airline": s.get("airline_iata"),
            "from": s.get("origin_label"), "to": s.get("dest_label"), "trip_id": s.get("trip_id"),
            "trip_name": s.get("trip_name"), "status": s["status"], "km": round(s.get("distance_km") or 0),
            "confidence": s.get("confidence")}


def year_review(y: int, segs, locs, home, sched_days_by_year: dict) -> dict:
    fl_y = [s for s in flights(segs) if year_of(s) == y]
    before = [s for s in actual(segs) if year_of(s) < y]
    prev_ap = {s.get(k) for s in before for k in ("origin_airport", "dest_airport")} - {None}
    prev_c = {s.get(k) for s in before for k in ("origin_country", "dest_country")} - {None}
    seg_y = [s for s in actual(segs) if year_of(s) == y]
    ap_y = {s.get(k) for s in fl_y for k in ("origin_airport", "dest_airport")} - {None}
    c_y = {s.get(k) for s in seg_y for k in ("origin_country", "dest_country")} - {None}
    airlines = Counter(s["airline_iata"] for s in fl_y if s.get("airline_iata"))
    months = Counter(int(s["dep_date"][5:7]) for s in fl_y)
    abroad = sum(1 for d, cs in locs.items() if d.year == y and home and any(c != home for c in cs))
    return {
        "year": y, "flights": len(fl_y), "km": round(sum(s.get("distance_km") or 0 for s in fl_y)),
        "airports": sorted(ap_y), "countries": sorted(c_y),
        "new_airports": sorted(ap_y - prev_ap), "new_countries": sorted(c_y - prev_c),
        "top_airline": airlines.most_common(1)[0] if airlines else None,
        "busiest_month": (date(2000, months.most_common(1)[0][0], 1).strftime("%B"), months.most_common(1)[0][1]) if months else None,
        "by_month": [months.get(m, 0) for m in range(1, 13)],
        "days_abroad": abroad if home else None, "schengen_days": sched_days_by_year.get(y, 0),
        "longest": _brief(max((s for s in fl_y if s.get("distance_km")), key=lambda s: s["distance_km"], default=None)),
    }
