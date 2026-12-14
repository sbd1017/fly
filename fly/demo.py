"""Demo data: eleven years of made-up travel for the public demo (``FLY_DEMO=1``, ``python -m fly.cli demo-seed``).

The traveller is invented. They live near Manchester and fly from there: Canada, Mexico, South America, India, China,
Taiwan, Japan, Australia and New Zealand, Central Asia, the Middle East and Africa, plus plenty of shorter trips into the
Schengen area. Some details are deliberately left unknown (a hub where they can't remember passport control, a trip
known only by its dates) so the demo shows how Fly handles uncertainty.

The history is written as if today were ANCHOR and moved forward by however many days have passed since, so the demo
always looks current: they are on a trip right now, have used part of their 90 days, and have trips planned. Rule dates
(the UK leaving the EU, countries joining Schengen) are real and are not moved.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import services, timeutil

ANCHOR = date(2026, 12, 14)


def seed(conn, today: date | None = None) -> int:
    today = today or timeutil.today_in("Europe/London")
    shift = timedelta(days=(today - ANCHOR).days)
    n = 0

    def d(s: str) -> str:
        return (date.fromisoformat(s) + shift).isoformat()

    services.set_setting(conn, "data_origin", "demo", "seed")
    services.set_setting(conn, "nationality", "GB", "seed")
    services.set_setting(conn, "home_country", "GB", "seed")
    services.set_setting(conn, "home_tz", "Europe/London", "seed")
    services.add_profile_period(conn, {"kind": "free_movement", "valid_from": "1990-01-01", "valid_to": "2020-12-31",
                                       "note": "EU free movement until the end of the Brexit transition period"}, "seed")
    services.add_profile_period(conn, {"kind": "short_stay_rule_applies", "valid_from": "2021-01-01",
                                       "note": "British citizen, visa-exempt short stays"}, "seed")

    tzs: dict[str, str] = {}

    def tz(code: str) -> str:
        if code not in tzs:
            row = services.airport(conn, code)
            if not row or not row.get("tz"):
                raise ValueError(f"demo data uses an airport Fly doesn't know: {code}")
            tzs[code] = row["tz"]
        return tzs[code]

    def place(name, kind, country, zone, lat, lon):
        return services.add_place(conn, {"name": name, "kind": kind, "country": country, "tz": zone, "lat": lat,
                                          "lon": lon}, "seed")

    def trip(**kw):
        for k in ("start_date", "end_date"):
            if kw.get(k):
                kw[k] = d(kw[k])
        return services.create_trip(conn, kw, "seed")

    def fly(tid, fn, o, a, dep, at, minutes, status=None, late=None, **kw):
        """One flight. Arrival comes from the block time and both airports' time zones, so it is always consistent."""
        nonlocal n
        n += 1
        start = datetime.fromisoformat(f"{d(dep)}T{at}").replace(tzinfo=ZoneInfo(tz(o)))
        end = (start + timedelta(minutes=minutes)).astimezone(ZoneInfo(tz(a)))
        if status is None:
            status = "planned" if date.fromisoformat(d(dep)) > today else "actual"
        data = {"trip_id": tid, "kind": "flight", "status": status, "flight_number": fn, "origin_airport": o,
                "dest_airport": a, "dep_date": d(dep), "dep_time": at, "arr_date": end.date().isoformat(),
                "arr_time": end.strftime("%H:%M"), **kw}
        if late:
            real = end + timedelta(minutes=late)
            data["actual_arr_date"], data["actual_arr_time"] = real.date().isoformat(), real.strftime("%H:%M")
        return services.create_segment(conn, data, "seed")

    def ground(tid, kind, frm, to, dep, at, minutes, zone_from, zone_to, notes=None):
        nonlocal n
        n += 1
        start = datetime.fromisoformat(f"{d(dep)}T{at}").replace(tzinfo=ZoneInfo(zone_from))
        end = (start + timedelta(minutes=minutes)).astimezone(ZoneInfo(zone_to))
        status = "planned" if date.fromisoformat(d(dep)) > today else "actual"
        return services.create_segment(conn, {"trip_id": tid, "kind": kind, "status": status, "origin_place_id": frm,
                                              "dest_place_id": to, "dep_date": d(dep), "dep_time": at,
                                              "arr_date": end.date().isoformat(), "arr_time": end.strftime("%H:%M"),
                                              "notes": notes}, "seed")

    def link(a, b, **kw):
        services.set_connection(conn, a, b, {"passed_immigration": "no", **kw}, "seed")

    def note(tid, kind, title, ref=None):
        services.add_evidence(conn, {"kind": kind, "title": title, "reference": ref}, None, [("trip", tid)], "seed")

    # ------------------------------------------------------------------ 2016

    t = trip(name="Amsterdam weekend", purpose="Weekend away")
    fly(t, "KL1070", "MAN", "AMS", "2016-01-22", "06:00", 75)
    fly(t, "KL1085", "AMS", "MAN", "2016-01-24", "19:40", 80)

    t = trip(name="Toronto and Montreal", purpose="Holiday", notes="Toronto, then the train along the lake to Montreal")
    tor = place("Toronto Union Station", "station", "CA", "America/Toronto", 43.6453, -79.3806)
    mtl = place("Montréal Central Station", "station", "CA", "America/Toronto", 45.4999, -73.5664)
    fly(t, "TS233", "MAN", "YYZ", "2016-04-09", "12:30", 495, seat="31A")
    ground(t, "train", tor, mtl, "2016-04-16", "09:30", 310, "America/Toronto", "America/Toronto", notes="VIA Rail 62")
    fly(t, "TS282", "YUL", "MAN", "2016-04-23", "21:40", 405)

    t = trip(name="Berlin")
    fly(t, "EW9343", "MAN", "BER", "2016-09-15", "07:10", 110)
    fly(t, "EW9342", "BER", "MAN", "2016-09-19", "18:30", 115)

    # ------------------------------------------------------------------ 2017

    t = trip(name="India", purpose="Holiday", notes="Mumbai, Goa, Delhi")
    a = fly(t, "EK18", "MAN", "DXB", "2017-02-03", "21:15", 415, seat="44K")
    b = fly(t, "EK500", "DXB", "BOM", "2017-02-04", "09:45", 180)
    link(a, b)
    fly(t, "6E345", "BOM", "GOI", "2017-02-09", "11:20", 75)
    fly(t, "AI884", "GOI", "DEL", "2017-02-16", "14:05", 155)
    a = fly(t, "EK511", "DEL", "DXB", "2017-02-24", "04:20", 225)
    b = fly(t, "EK17", "DXB", "MAN", "2017-02-24", "08:00", 480)
    link(a, b)
    note(t, "boarding_pass", "Emirates boarding passes, out and back")

    t = trip(name="Split", purpose="Holiday")
    fly(t, "LS891", "MAN", "SPU", "2017-06-10", "06:30", 170)
    fly(t, "LS892", "SPU", "MAN", "2017-06-24", "10:40", 180)

    t = trip(name="Iceland", purpose="Northern lights")
    fly(t, "FI441", "MAN", "KEF", "2017-10-27", "13:35", 165)
    back = fly(t, "FI440", "KEF", "MAN", "2017-11-01", "08:40", 150, late=262)
    services.set_disruption(conn, back, {"disrupted": "yes", "airline_reason": "Late inbound aircraft"}, "seed")
    services.add_claim(conn, {"segment_id": back, "regime": "EU261", "status": "paid", "claimed_on": d("2017-11-06"),
                              "outcome_on": d("2018-01-19"), "against": "Icelandair", "currency": "EUR",
                              "amount_claimed": 400, "amount_paid": 400}, "seed")

    # ------------------------------------------------------------------ 2018

    t = trip(name="Hong Kong, Taiwan and China", purpose="Holiday", notes="Hong Kong, Taipei, Beijing, then the fast train to Shanghai")
    bj = place("Beijing South", "station", "CN", "Asia/Shanghai", 39.8652, 116.3786)
    sh = place("Shanghai Hongqiao", "station", "CN", "Asia/Shanghai", 31.1945, 121.3200)
    fly(t, "CX216", "MAN", "HKG", "2018-03-02", "13:25", 715, seat="57A")
    fly(t, "CX564", "HKG", "TPE", "2018-03-06", "10:05", 105)
    fly(t, "CA186", "TPE", "PEK", "2018-03-12", "13:40", 210)
    ground(t, "train", bj, sh, "2018-03-17", "09:00", 288, "Asia/Shanghai", "Asia/Shanghai", notes="G1")
    a = fly(t, "CX365", "PVG", "HKG", "2018-03-21", "08:35", 165)
    b = fly(t, "CX215", "HKG", "MAN", "2018-03-21", "13:20", 800)
    link(a, b)

    t = trip(name="Santorini", purpose="Holiday")
    a = fly(t, "A3609", "MAN", "ATH", "2018-07-14", "07:50", 230)
    b = fly(t, "A3360", "ATH", "JTR", "2018-07-14", "14:30", 45)
    link(a, b, passed_immigration="yes")
    c = fly(t, "A3361", "JTR", "ATH", "2018-07-25", "15:25", 45)
    e = fly(t, "A3608", "ATH", "MAN", "2018-07-25", "18:20", 240)
    link(c, e, passed_immigration="yes")

    t = trip(name="Turkmenistan and Uzbekistan", purpose="Silk Road", notes="Ashgabat and the Darvaza crater, then Tashkent and Samarkand")
    tas = place("Tashkent Central", "station", "UZ", "Asia/Tashkent", 41.2925, 69.2861)
    skd = place("Samarkand", "station", "UZ", "Asia/Samarkand", 39.6762, 66.9311)
    a = fly(t, "TK1994", "MAN", "IST", "2018-10-05", "11:55", 240)
    b = fly(t, "TK370", "IST", "ASB", "2018-10-05", "20:25", 230)
    link(a, b)
    fly(t, "T5721", "ASB", "TAS", "2018-10-11", "10:00", 90)
    ground(t, "train", tas, skd, "2018-10-13", "08:00", 130, "Asia/Tashkent", "Asia/Samarkand", notes="Afrosiyob")
    ground(t, "train", skd, tas, "2018-10-16", "17:00", 130, "Asia/Samarkand", "Asia/Tashkent", notes="Afrosiyob")
    a = fly(t, "TK371", "TAS", "IST", "2018-10-18", "07:35", 330)
    b = fly(t, "TK1993", "IST", "MAN", "2018-10-18", "12:10", 255)
    link(a, b)
    note(t, "screenshot", "Turkmen visa letter of invitation")

    # ------------------------------------------------------------------ 2019

    t = trip(name="Australia and New Zealand", purpose="Holiday", notes="Sydney, Melbourne, then three weeks in New Zealand")
    a = fly(t, "EK18", "MAN", "DXB", "2019-01-11", "21:15", 415)
    b = fly(t, "EK412", "DXB", "SYD", "2019-01-12", "10:15", 830, seat="68A")
    link(a, b)
    fly(t, "QF409", "SYD", "MEL", "2019-01-18", "09:00", 95)
    fly(t, "NZ124", "MEL", "AKL", "2019-01-24", "07:10", 205)
    fly(t, "NZ609", "AKL", "ZQN", "2019-01-30", "08:30", 115)
    fly(t, "NZ624", "ZQN", "AKL", "2019-02-08", "13:10", 110)
    a = fly(t, "EK449", "AKL", "DXB", "2019-02-14", "22:00", 1050)
    b = fly(t, "EK17", "DXB", "MAN", "2019-02-15", "14:30", 480)
    link(a, b)

    t = trip(name="Marrakesh", purpose="Holiday")
    fly(t, "FR3218", "MAN", "RAK", "2019-05-04", "06:20", 225)
    out = fly(t, "FR3219", "RAK", "MAN", "2019-05-11", "10:45", 230, status="cancelled")
    services.set_disruption(conn, out, {"disrupted": "yes", "extraordinary_claimed": "yes", "rerouted": "yes",
                                        "notified_on": d("2019-05-11"), "airline_reason": "Air traffic control strike",
                                        "reroute_dep_date": d("2019-05-12"), "reroute_dep_time": "10:45"}, "seed")
    services.add_claim(conn, {"segment_id": out, "regime": "EU261", "status": "rejected", "claimed_on": d("2019-05-20"),
                              "outcome_on": d("2019-06-28"), "against": "Ryanair", "currency": "EUR",
                              "amount_claimed": 400, "notes": "Turned down: extraordinary circumstances"}, "seed")
    fly(t, "FR3219", "RAK", "MAN", "2019-05-12", "10:45", 230)

    t = trip(name="Prague, Vienna and Budapest", purpose="Holiday", notes="Prague, Vienna and Budapest by train")
    prg = place("Praha hlavní nádraží", "station", "CZ", "Europe/Prague", 50.0831, 14.4353)
    vie = place("Wien Hauptbahnhof", "station", "AT", "Europe/Vienna", 48.1850, 16.3760)
    bud = place("Budapest-Keleti", "station", "HU", "Europe/Budapest", 47.5003, 19.0839)
    fly(t, "LS827", "MAN", "PRG", "2019-09-06", "08:15", 125)
    ground(t, "train", prg, vie, "2019-09-10", "10:12", 240, "Europe/Prague", "Europe/Vienna", notes="Railjet 75")
    ground(t, "train", vie, bud, "2019-09-14", "11:42", 160, "Europe/Vienna", "Europe/Budapest", notes="Railjet 45")
    fly(t, "W62203", "BUD", "MAN", "2019-09-18", "19:05", 160)

    # ------------------------------------------------------------------ 2020 to 2021

    t = trip(name="Paphos", purpose="Winter sun")
    fly(t, "LS897", "MAN", "PFO", "2020-02-14", "07:00", 280)
    fly(t, "LS898", "PFO", "MAN", "2020-02-21", "13:25", 300)

    t = trip(name="Dublin", purpose="Family wedding")
    fly(t, "EI203", "MAN", "DUB", "2021-09-10", "07:30", 55)
    fly(t, "EI206", "DUB", "MAN", "2021-09-13", "17:20", 55)

    # ------------------------------------------------------------------ 2022

    t = trip(name="Mexico", purpose="Holiday", notes="Cancún and the Yucatán, then Mexico City")
    fly(t, "BY116", "MAN", "CUN", "2022-03-05", "10:30", 650, seat="22K")
    fly(t, "AM532", "CUN", "MEX", "2022-03-16", "12:15", 150)
    a = fly(t, "IB6400", "MEX", "MAD", "2022-03-22", "21:35", 650)
    b = fly(t, "IB3664", "MAD", "MAN", "2022-03-23", "17:10", 140)
    link(a, b)

    t = trip(name="South America", purpose="Career break", notes="Six weeks: Brazil, Argentina, Chile, Peru and Colombia")
    a = fly(t, "TP1327", "MAN", "LIS", "2022-08-06", "06:00", 165)
    b = fly(t, "TP101", "LIS", "GRU", "2022-08-06", "12:00", 640)
    link(a, b, passed_immigration="unknown", notes="Can't remember whether there was passport control in Lisbon")
    fly(t, "G31014", "CGH", "SDU", "2022-08-11", "08:30", 60)
    fly(t, "AR1271", "GIG", "AEP", "2022-08-16", "11:40", 200)
    fly(t, "AR1888", "AEP", "USH", "2022-08-22", "06:15", 215)
    fly(t, "AR1897", "USH", "AEP", "2022-08-27", "13:30", 215)
    fly(t, "LA442", "EZE", "SCL", "2022-08-30", "08:05", 130)
    fly(t, "LA2368", "SCL", "LIM", "2022-09-04", "06:45", 225)
    fly(t, "LA2025", "LIM", "CUZ", "2022-09-07", "05:30", 80)
    fly(t, "LA2026", "CUZ", "LIM", "2022-09-12", "09:25", 85)
    fly(t, "AV40", "LIM", "BOG", "2022-09-14", "12:10", 195)
    a = fly(t, "AV26", "BOG", "MAD", "2022-09-18", "17:20", 600)
    b = fly(t, "IB3666", "MAD", "MAN", "2022-09-19", "14:45", 140)
    link(a, b)
    note(t, "spreadsheet", "Trip budget and route plan")

    # ------------------------------------------------------------------ 2023

    t = trip(name="Dubrovnik", purpose="Holiday", notes="First visit since Croatia joined Schengen")
    fly(t, "LS889", "MAN", "DBV", "2023-06-03", "06:40", 175)
    fly(t, "LS890", "DBV", "MAN", "2023-06-13", "11:30", 185)

    t = trip(name="Japan", purpose="Cherry blossom", notes="Tokyo, then the Shinkansen to Kyoto")
    tyo = place("Tokyo Station", "station", "JP", "Asia/Tokyo", 35.6812, 139.7671)
    kyo = place("Kyoto Station", "station", "JP", "Asia/Tokyo", 34.9858, 135.7588)
    a = fly(t, "EK18", "MAN", "DXB", "2023-03-24", "21:15", 415)
    b = fly(t, "EK318", "DXB", "NRT", "2023-03-25", "10:40", 580)
    link(a, b)
    ground(t, "train", tyo, kyo, "2023-04-01", "09:30", 135, "Asia/Tokyo", "Asia/Tokyo", notes="Nozomi 215")
    a = fly(t, "EK317", "KIX", "DXB", "2023-04-07", "23:30", 690)
    b = fly(t, "EK17", "DXB", "MAN", "2023-04-08", "07:45", 475)
    link(a, b)

    t = trip(name="Jordan and Egypt", purpose="Holiday", notes="Petra and Wadi Rum, then Cairo")
    fly(t, "RJ112", "MAN", "AMM", "2023-10-14", "09:30", 300)
    fly(t, "RJ503", "AMM", "CAI", "2023-10-21", "15:00", 95)
    fly(t, "MS777", "CAI", "MAN", "2023-10-26", "09:15", 330)

    # ------------------------------------------------------------------ 2024

    t = trip(name="Vancouver and Whistler", purpose="Skiing", notes="Vancouver and Whistler")
    a = fly(t, "FI441", "MAN", "KEF", "2024-02-02", "13:35", 165)
    b = fly(t, "FI681", "KEF", "YVR", "2024-02-02", "17:00", 485)
    link(a, b)
    a = fly(t, "FI680", "YVR", "KEF", "2024-02-13", "16:20", 445)
    b = fly(t, "FI440", "KEF", "MAN", "2024-02-14", "07:40", 150)
    link(a, b)

    t = trip(name="Romania", purpose="Holiday", notes="Bucharest and Transylvania, a few months after Romania joined Schengen by air")
    fly(t, "W63462", "MAN", "OTP", "2024-06-08", "11:55", 210)
    fly(t, "W63461", "OTP", "MAN", "2024-06-17", "08:40", 225)

    t = trip(name="Kerala", purpose="Holiday", notes="Kerala backwaters")
    a = fly(t, "QR22", "MAN", "DOH", "2024-09-06", "21:20", 410)
    b = fly(t, "QR516", "DOH", "COK", "2024-09-07", "08:05", 270)
    link(a, b)
    a = fly(t, "QR517", "COK", "DOH", "2024-09-21", "04:10", 285)
    b = fly(t, "QR27", "DOH", "MAN", "2024-09-21", "08:00", 445)
    link(a, b)

    t = trip(name="Malta", purpose="Weekend away")
    fly(t, "FR1891", "MAN", "MLA", "2024-11-15", "06:25", 215)
    fly(t, "FR1892", "MLA", "MAN", "2024-11-18", "10:05", 225)

    # ------------------------------------------------------------------ 2025

    t = trip(name="Taiwan", purpose="Holiday", notes="Taipei and Taichung, a stop in Singapore on the way home")
    a = fly(t, "SQ51", "MAN", "SIN", "2025-01-10", "11:40", 795, seat="47K")
    b = fly(t, "SQ878", "SIN", "TPE", "2025-01-11", "14:40", 280)
    link(a, b)
    tpe = place("Taipei Main Station", "station", "TW", "Asia/Taipei", 25.0478, 121.5170)
    txg = place("Taichung HSR", "station", "TW", "Asia/Taipei", 24.1121, 120.6158)
    ground(t, "train", tpe, txg, "2025-01-15", "10:00", 50, "Asia/Taipei", "Asia/Taipei", notes="THSR 621")
    ground(t, "train", txg, tpe, "2025-01-18", "16:30", 50, "Asia/Taipei", "Asia/Taipei", notes="THSR 652")
    fly(t, "SQ879", "TPE", "SIN", "2025-01-22", "08:05", 290)
    fly(t, "SQ52", "SIN", "MAN", "2025-01-26", "23:55", 840)

    t = trip(name="Paris by train", purpose="Weekend away", notes="Down to London, then the Eurostar")
    pic = place("Manchester Piccadilly", "station", "GB", "Europe/London", 53.4774, -2.2309)
    eus = place("London Euston", "station", "GB", "Europe/London", 51.5282, -0.1337)
    stp = place("London St Pancras", "station", "GB", "Europe/London", 51.5312, -0.1260)
    nord = place("Paris Gare du Nord", "station", "FR", "Europe/Paris", 48.8809, 2.3553)
    ground(t, "train", pic, eus, "2025-04-11", "06:15", 130, "Europe/London", "Europe/London")
    ground(t, "train", stp, nord, "2025-04-11", "09:31", 137, "Europe/London", "Europe/Paris", notes="Eurostar 9014")
    ground(t, "train", nord, stp, "2025-04-14", "18:13", 137, "Europe/Paris", "Europe/London", notes="Eurostar 9047")
    ground(t, "train", eus, pic, "2025-04-14", "20:40", 135, "Europe/London", "Europe/London")

    t = trip(name="Istanbul and Cappadocia", purpose="Holiday", notes="Istanbul, then a balloon flight in Cappadocia")
    fly(t, "TK1994", "MAN", "IST", "2025-06-06", "11:55", 240)
    fly(t, "TK2008", "IST", "NAV", "2025-06-11", "07:50", 80)
    a = fly(t, "TK2011", "NAV", "IST", "2025-06-15", "09:40", 85)
    b = fly(t, "TK1993", "IST", "MAN", "2025-06-15", "14:20", 255)
    link(a, b)

    t = trip(name="Kenya and Zanzibar", purpose="Safari", notes="Nairobi, the Masai Mara and Zanzibar")
    a = fly(t, "QR28", "MAN", "DOH", "2025-08-15", "08:50", 410)
    b = fly(t, "QR1341", "DOH", "NBO", "2025-08-15", "19:35", 315)
    link(a, b)
    fly(t, "KQ480", "NBO", "ZNZ", "2025-08-24", "07:00", 90)
    a = fly(t, "QR1356", "ZNZ", "DOH", "2025-08-30", "18:45", 360)
    b = fly(t, "QR23", "DOH", "MAN", "2025-08-31", "02:15", 450)
    link(a, b)

    t = trip(name="Copenhagen", purpose="Weekend away", notes="Copenhagen, and over the bridge to Malmö")
    fly(t, "SK2548", "MAN", "CPH", "2025-11-07", "10:40", 110)
    fly(t, "SK2547", "CPH", "MAN", "2025-11-10", "08:55", 115)

    # ------------------------------------------------------------------ 2026

    t = trip(name="Sri Lanka", purpose="Holiday")
    a = fly(t, "EK18", "MAN", "DXB", "2026-02-06", "21:15", 415)
    b = fly(t, "EK650", "DXB", "CMB", "2026-02-07", "09:20", 260)
    link(a, b)
    a = fly(t, "EK651", "CMB", "DXB", "2026-02-21", "10:15", 300)
    b = fly(t, "EK17", "DXB", "MAN", "2026-02-21", "14:30", 480)
    link(a, b)

    t = trip(name="Seville", purpose="Holiday")
    fly(t, "FR3271", "MAN", "SVQ", "2026-04-10", "06:30", 175)
    fly(t, "FR3272", "SVQ", "MAN", "2026-04-20", "10:10", 180)

    t = trip(name="Lisbon and Porto", purpose="Holiday", notes="Lisbon, then the train up to Porto")
    lis = place("Lisboa Santa Apolónia", "station", "PT", "Europe/Lisbon", 38.7139, -9.1225)
    opo = place("Porto Campanhã", "station", "PT", "Europe/Lisbon", 41.1486, -8.5854)
    fly(t, "TP1327", "MAN", "LIS", "2026-07-03", "06:00", 165)
    ground(t, "train", lis, opo, "2026-07-10", "09:00", 175, "Europe/Lisbon", "Europe/Lisbon", notes="Alfa Pendular")
    fly(t, "TP1328", "OPO", "MAN", "2026-07-17", "19:15", 150)

    t = trip(name="Lofoten", purpose="Hiking", notes="Lofoten and Tromsø")
    a = fly(t, "DY1347", "MAN", "OSL", "2026-09-05", "11:15", 125)
    b = fly(t, "DY382", "OSL", "TOS", "2026-09-05", "16:40", 110)
    link(a, b, passed_immigration="yes")
    fly(t, "WF866", "TOS", "SVJ", "2026-09-09", "08:10", 55)
    c = fly(t, "WF867", "SVJ", "BOO", "2026-09-17", "12:30", 30)
    e = fly(t, "DY349", "BOO", "OSL", "2026-09-17", "15:05", 90)
    link(c, e, passed_immigration="no")
    e2 = fly(t, "DY1346", "OSL", "MAN", "2026-09-19", "09:20", 130)
    link(e, e2, passed_immigration="yes", left_airport="yes", overnight="yes", notes="Two nights in Oslo")

    t = trip(name="Rome and Florence", purpose="Holiday", notes="Rome and Florence")
    fly(t, "FR1513", "MAN", "FCO", "2026-10-08", "07:05", 170)
    back = fly(t, "FR1514", "PSA", "MAN", "2026-10-22", "11:20", 150, late=205)
    services.set_disruption(conn, back, {"disrupted": "yes", "airline_reason": "Crew shortage"}, "seed")

    t = trip(name="Iceland again", purpose="Northern lights", notes="Second try. Clear skies this time")
    fly(t, "FI441", "MAN", "KEF", "2026-11-12", "13:35", 165)
    fly(t, "FI440", "KEF", "MAN", "2026-11-16", "08:40", 150)

    t = trip(name="Mexico City and Oaxaca", purpose="Christmas away", notes="Mexico City and Oaxaca; home just before Christmas")
    a = fly(t, "IB3665", "MAN", "MAD", "2026-12-02", "06:10", 140)
    b = fly(t, "IB6401", "MAD", "MEX", "2026-12-02", "12:05", 745)
    link(a, b)
    fly(t, "AM2511", "MEX", "OAX", "2026-12-09", "08:30", 75)
    fly(t, "AM2520", "OAX", "MEX", "2026-12-17", "18:05", 75)
    a = fly(t, "AM1", "MEX", "MAD", "2026-12-21", "21:30", 640)
    b = fly(t, "IB3664", "MAD", "MAN", "2026-12-22", "17:10", 140)
    link(a, b)
    note(t, "booking_email", "Iberia booking confirmation")

    # ------------------------------------------------------------------ planned

    t = trip(name="Innsbruck", status="planned", purpose="Skiing", notes="Innsbruck, booked")
    fly(t, "LS1645", "MAN", "INN", "2027-02-06", "07:00", 125)
    fly(t, "LS1646", "INN", "MAN", "2027-02-20", "10:55", 140)

    trip(status="planned", start_date="2027-04-02", end_date="2027-04-25", destination_country="VN",
         name="Vietnam, north to south")

    t = trip(name="Greek islands", status="planned", purpose="Island hopping", notes="Flights home not booked yet")
    a = fly(t, "A3609", "MAN", "ATH", "2027-06-12", "07:50", 230)
    b = fly(t, "A3350", "ATH", "JMK", "2027-06-12", "14:00", 40)
    link(a, b, passed_immigration="yes")

    # An entry known only by its dates: an old trip with no flight details.
    t = trip(name="Spain", confidence="probable", notes="From an old diary: dates only")
    services.create_event(conn, {"trip_id": t, "kind": "entry", "local_date": d("2016-06-24"), "country": "ES",
                                 "confidence": "probable", "notes": "Diary"}, "seed")
    services.create_event(conn, {"trip_id": t, "kind": "exit", "local_date": d("2016-07-01"), "country": "ES",
                                 "confidence": "probable", "notes": "Diary"}, "seed")
    return n
