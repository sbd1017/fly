"""SYNTHETIC development data. Never run in production (cli refuses, and the app refuses to start on it there).

The journeys are invented but shaped like real ones: a Schengen hub connection with unknown immigration, an
overnight landside layover, a pre-accession Croatia trip, a train to Paris, trips recorded only as entry/exit dates
(as from a spreadsheet import), and planned trips.
"""
from __future__ import annotations

from . import services


def seed(conn) -> int:
    services.set_setting(conn, "data_origin", "synthetic", "seed")
    services.set_setting(conn, "nationality", "GB", "seed")
    services.set_setting(conn, "home_country", "GB", "seed")
    services.set_setting(conn, "home_tz", "Europe/London", "seed")
    services.add_profile_period(conn, {"kind": "free_movement", "valid_from": "1990-01-01", "valid_to": "2020-12-31",
                                       "note": "EU free movement until the end of the Brexit transition period"}, "seed")
    services.add_profile_period(conn, {"kind": "short_stay_rule_applies", "valid_from": "2021-01-01",
                                       "note": "British citizen, visa-exempt short stays"}, "seed")
    stpancras = services.add_place(conn, {"name": "London St Pancras", "kind": "station", "country": "GB",
                                          "tz": "Europe/London", "lat": 51.5312, "lon": -0.1260}, "seed")
    nord = services.add_place(conn, {"name": "Paris Gare du Nord", "kind": "station", "country": "FR",
                                     "tz": "Europe/Paris", "lat": 48.8809, "lon": 2.3553}, "seed")
    n = 0

    def trip(**kw):
        return services.create_trip(conn, kw, "seed")

    def fly(tid, fn, o, d, dep, dt=None, arr=None, at=None, status="actual", **kw):
        nonlocal n
        n += 1
        return services.create_segment(conn, {"trip_id": tid, "kind": "flight", "status": status, "flight_number": fn,
                                              "origin_airport": o, "dest_airport": d, "dep_date": dep, "dep_time": dt,
                                              "arr_date": arr, "arr_time": at, **kw}, "seed")

    t = trip()
    fly(t, "AC849", "LHR", "YYZ", "2019-08-10", "11:25", "2019-08-10", "14:10", aircraft_type="B789", seat="34K")
    fly(t, "AC856", "YYZ", "LHR", "2019-08-24", "21:55", "2019-08-25", "09:45", aircraft_type="B789")

    t = trip()
    fly(t, "OU491", "LHR", "ZAG", "2022-08-01", "12:00", "2022-08-01", "15:25")
    fly(t, "OU490", "ZAG", "LHR", "2022-08-08", "09:40", "2022-08-08", "11:15")

    t = trip(confidence="probable", notes="Imported from a spreadsheet: dates and flight numbers only")
    services.create_event(conn, {"trip_id": t, "kind": "entry", "local_date": "2023-07-10", "country": "FI",
                                 "confidence": "probable", "notes": "Spreadsheet row"}, "seed")
    services.create_event(conn, {"trip_id": t, "kind": "exit", "local_date": "2023-07-24", "country": "FI",
                                 "confidence": "probable", "notes": "Spreadsheet row"}, "seed")
    fly(t, "AY1332", None, None, "2023-07-10", confidence="partial")
    fly(t, "AY1331", None, None, "2023-07-24", confidence="partial")

    t = trip()
    # Compensation examples: a long delay (doors opened 3 h 45 min late), and a flight recorded as on time.
    fly(t, "AY1332", "LHR", "HEL", "2024-07-05", "07:25", "2024-07-05", "12:20", seat="21A", actual_arr_time="16:05",
        booking_reference="SYNTH0")
    back = fly(t, "AY1331", "HEL", "LHR", "2024-07-19", "17:10", "2024-07-19", "18:20")
    services.set_disruption(conn, back, {"disrupted": "no"}, "seed")

    t = trip()
    a = fly(t, "SK502", "LHR", "CPH", "2025-03-02", "07:25", "2025-03-02", "10:20")
    b = fly(t, "SK1201", "CPH", "AAL", "2025-03-02", "11:40", "2025-03-02", "12:25")
    c = fly(t, "SK1202", "AAL", "CPH", "2025-03-16", "06:10", "2025-03-16", "06:55")
    d = fly(t, "SK501", "CPH", "LHR", "2025-03-16", "08:30", "2025-03-16", "09:30")
    services.set_connection(conn, a, b, {"passed_immigration": "yes"}, "seed")
    services.set_connection(conn, c, d, {"passed_immigration": "yes"}, "seed")

    t = trip(purpose="Holiday")
    a = fly(t, "LH903", "LHR", "FRA", "2025-06-01", "06:30", "2025-06-01", "09:05")
    b = fly(t, "LH1430", "FRA", "TGD", "2025-06-01", "13:10", "2025-06-01", "15:00")
    c = fly(t, "LH1431", "TGD", "FRA", "2025-06-10", "16:00", "2025-06-10", "17:55")
    d = fly(t, "LH900", "FRA", "LHR", "2025-06-11", "07:00", "2025-06-11", "07:40")
    services.set_connection(conn, a, b, {"passed_immigration": "unknown",
                                         "notes": "Can't remember whether this was the non-Schengen pier"}, "seed")
    services.set_connection(conn, c, d, {"passed_immigration": "yes", "left_airport": "yes", "overnight": "yes",
                                         "notes": "Airport hotel overnight"}, "seed")

    t = trip()
    for dep, frm, to, num in (("2026-02-12", stpancras, nord, "ES9010"), ("2026-02-15", nord, stpancras, "ES9047")):
        n += 1
        services.create_segment(conn, {"trip_id": t, "kind": "train", "origin_place_id": frm, "dest_place_id": to,
                                       "dep_date": dep, "dep_time": "08:01" if frm == stpancras else "19:13",
                                       "arr_time": "11:20" if frm == stpancras else "20:30",
                                       "notes": f"Eurostar {num}"}, "seed")

    t = trip()
    vy = fly(t, "VY7821", "LHR", "BCN", "2026-04-03", "06:45", "2026-04-03", "09:55", cabin="economy")
    services.set_disruption(conn, vy, {"disrupted": "yes", "denied_boarding": "yes",
                                       "notes": "Overbooked (synthetic example)"}, "seed")
    fly(t, "VY7822", "BCN", "LHR", "2026-04-10", "10:35", "2026-04-10", "11:55")

    t = trip(purpose="Hiking")
    a = fly(t, "KL1000", "LHR", "AMS", "2026-09-04", "07:25", "2026-09-04", "09:45", seat="12F", aircraft_type="E190",
            booking_reference="SYNTH1")
    b = fly(t, "KL1183", "AMS", "BGO", "2026-09-04", "11:00", "2026-09-04", "12:35", aircraft_type="E175")
    c = fly(t, "KL1184", "BGO", "AMS", "2026-09-15", "13:20", "2026-09-15", "14:55")
    d = fly(t, "KL1031", "AMS", "LHR", "2026-09-15", "16:00", "2026-09-15", "16:25")
    services.set_connection(conn, a, b, {"passed_immigration": "yes"}, "seed")
    services.set_connection(conn, c, d, {"passed_immigration": "yes"}, "seed")
    services.add_evidence(conn, {"kind": "booking_email", "title": "KLM booking confirmation (synthetic)",
                                 "reference": "search mail for: KL1000 September"}, None, [("trip", t)], "seed")

    t = trip(status="planned")
    fly(t, "TP1353", "LHR", "LIS", "2027-03-05", "10:20", "2027-03-05", "13:05", status="planned")
    fly(t, "TP1352", "LIS", "LHR", "2027-03-19", "16:00", "2027-03-19", "18:40", status="planned")

    trip(status="planned", start_date="2027-01-03", end_date="2027-01-07", destination_country="FR", name="Paris weekend")
    return n
