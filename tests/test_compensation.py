"""EU261 / UK261 compensation engine: regimes, bands, thresholds, connections, cancellations, unknowns, deadlines."""
from datetime import date

import pytest

from fly import timeutil
from fly.compensation import Disruption, Journey, Leg, Reference, assess
from fly.compensation.engine import RULESETS, _band, rulesets_for
from fly.compensation.journeys import build

AIRPORTS = {  # lat, lon, zone, country (from fly/data/airports.csv)
    "HEL": (60.318363, 24.963341, "Europe/Helsinki", "FI"), "MAN": (53.349375, -2.279521, "Europe/London", "GB"),
    "MUC": (48.353802, 11.7861, "Europe/Berlin", "DE"), "TIV": (42.404701, 18.723301, "Europe/Podgorica", "ME"),
    "FRA": (50.026706, 8.55835, "Europe/Berlin", "DE"), "JFK": (40.639447, -73.779317, "America/New_York", "US"),
    "LPA": (27.9319, -15.3866, "Atlantic/Canary", "ES"), "RVN": (66.563327, 25.829751, "Europe/Helsinki", "FI"),
    "GVA": (46.238098, 6.10895, "Europe/Zurich", "CH"), "OSL": (60.193901, 11.1004, "Europe/Oslo", "NO"),
}
EU = [(c, f, None) for c, f in (("FI", "1995-01-01"), ("DE", "1958-01-01"), ("ES", "1986-01-01"), ("IE", "1973-01-01"),
                                ("FR", "1958-01-01"), ("NL", "1958-01-01"), ("AT", "1995-01-01"))] + \
     [("GB", "1973-01-01", "2020-02-01")]
TERR = [("EU261", "GB", "2020-02-01", "2021-01-01"), ("UK261", "GB", "2021-01-01", None),
        ("EU261", "NO", "2005-02-17", None), ("EU261", "CH", "2006-12-01", None)]
CARRIERS = [("AY", "FI", None, None), ("LH", "DE", None, None), ("BA", "GB", None, None), ("JU", "RS", None, None),
            ("LX", "CH", None, None), ("DY", "NO", None, None)]
REF = Reference(EU, TERR, CARRIERS)
TODAY = date(2026, 10, 20)


def leg(o, d, day, dep, arr, *, actual=None, actual_day=None, carrier="AY", sid=1, status="actual", arr_day=None,
        fn=None, ref="ABC123", disruption=None, assumed=False):
    a, b = AIRPORTS[o], AIRPORTS[d]
    return Leg(segment_id=sid, origin=o, dest=d, origin_country=a[3], dest_country=b[3],
               dep_date=date.fromisoformat(day), status=status,
               sched_dep_utc=timeutil.to_utc(day, dep, a[2]), sched_arr_utc=timeutil.to_utc(arr_day or day, arr, b[2]),
               actual_arr_utc=timeutil.to_utc(actual_day or arr_day or day, actual, b[2]) if actual else None,
               arr_tz=b[2], origin_lat=a[0], origin_lon=a[1], dest_lat=b[0], dest_lon=b[1],
               flight_number=fn or f"{carrier}{sid}", carrier=carrier, carrier_assumed=assumed, booking_reference=ref,
               disruption=disruption)


def one(*legs, links=None):
    return Journey(list(legs), links if links is not None else ["yes"] * (len(legs) - 1))


def by(a, regime):
    return next(r for r in a.regimes if r.ruleset == regime)


# ---------------------------------------------------------------- which rules, when

def test_rulesets_are_effective_dated():
    assert [r.id for r in rulesets_for(date(2005, 2, 16))] == []
    assert [r.id for r in rulesets_for(date(2019, 6, 1))] == ["EU261-2004"]
    assert [r.id for r in rulesets_for(date(2020, 12, 31))] == ["EU261-2004"]
    assert [r.id for r in rulesets_for(date(2021, 1, 1))] == ["EU261-2004", "UK261"]
    assert [r.id for r in rulesets_for(date(2027, 10, 22))] == ["EU261-2004", "UK261"]
    assert {r.id for r in rulesets_for(date(2027, 10, 23))} == {"EU261-2027", "UK261"}
    # Amounts unchanged by Regulation (EU) 2026/2202.
    eu = {r.id: r.amounts for r in RULESETS}
    assert eu["EU261-2004"] == eu["EU261-2027"] == (250, 400, 600) and eu["UK261"] == (220, 350, 520)


def test_uk_to_finland_on_finnair_is_covered_by_both():
    a = assess(one(leg("MAN", "HEL", "2025-04-05", "10:00", "15:00", actual="18:30")), REF, TODAY)
    eu, uk = by(a, "EU261-2004"), by(a, "UK261")
    assert eu.applies == "yes" and "3(1)(b)" in eu.scope           # into the EU on an EU airline
    assert uk.applies == "yes" and "3(1)(a)" in uk.scope           # departs the UK
    assert (eu.amount, uk.amount) == (400, 350)                    # 1,812 km: 1,500 to 3,500 km band
    assert a.status == "possible" and any("Claim under one only" in n for n in a.notes)


def test_finland_to_uk_on_a_non_eu_airline():
    a = assess(one(leg("HEL", "MAN", "2025-04-12", "16:00", "17:30", actual="21:00", carrier="JU")), REF, TODAY)
    assert by(a, "EU261-2004").applies == "yes"                     # departs the EU: any airline
    assert by(a, "UK261").applies == "no"                           # into the UK, not a UK or EU airline


def test_uk_to_finland_on_a_non_eu_airline():
    a = assess(one(leg("MAN", "HEL", "2025-04-05", "10:00", "15:00", actual="19:00", carrier="JU")), REF, TODAY)
    assert by(a, "EU261-2004").applies == "no"
    assert by(a, "UK261").applies == "yes"


def test_before_brexit_the_uk_was_inside_eu261_and_intra_eu():
    j = one(leg("MAN", "HEL", "2019-06-01", "10:00", "15:00", actual="18:10", carrier="BA"))
    a = assess(j, REF, TODAY)
    assert [r.ruleset for r in a.regimes] == ["EU261-2004"]
    r = a.regimes[0]
    assert r.applies == "yes" and "3(1)(a)" in r.scope
    assert r.band == "b" and r.amount == 400 and r.outcome == "possible"
    # Transition period (Feb to Dec 2020): still EU261.
    a = assess(one(leg("MAN", "HEL", "2020-06-01", "10:00", "15:00", actual="18:10", carrier="BA")), REF, TODAY)
    assert a.regimes[0].applies == "yes" and a.regimes[0].band_name == "within the EU, over 1,500 km"


def test_into_the_eu_from_outside_needs_an_eu_airline_and_unknown_stays_unknown():
    a = assess(one(leg("JFK", "HEL", "2025-03-01", "18:00", "09:30", arr_day="2025-03-02", actual="14:00",
                       carrier="AY")), REF, TODAY)
    assert by(a, "EU261-2004").applies == "yes"
    a = assess(one(leg("JFK", "HEL", "2025-03-01", "18:00", "09:30", arr_day="2025-03-02", actual="14:00",
                       carrier="XX")), REF, TODAY)
    eu = by(a, "EU261-2004")
    assert eu.applies == "unknown" and eu.outcome == "needs_info"
    assert any(m.field == "carrier_licence" for m in a.missing)
    # The user's answer about the licensing state settles it.
    l = leg("JFK", "HEL", "2025-03-01", "18:00", "09:30", arr_day="2025-03-02", actual="14:00", carrier="XX",
            disruption=Disruption(carrier_licence_country="FI"))
    assert by(assess(one(l), REF, TODAY), "EU261-2004").applies == "yes"


def test_eea_and_swiss_airlines():
    a = assess(one(leg("JFK", "OSL", "2025-03-01", "18:00", "08:00", arr_day="2025-03-02", actual="12:00",
                       carrier="DY")), REF, TODAY)
    assert by(a, "EU261-2004").applies == "yes"                     # Norway: EU261 via the EEA
    # UK261's "Community carrier" means an EU licence: a Swiss airline into the UK stays unknown.
    a = assess(one(leg("GVA", "MAN", "2025-03-01", "10:00", "11:00", actual="15:00", carrier="LX")), REF, TODAY)
    assert by(a, "UK261").applies == "unknown"
    assert by(a, "EU261-2004").applies == "yes"                     # departs Switzerland


# ---------------------------------------------------------------- distance bands

@pytest.mark.parametrize("km,band,amount", [(1500.0, "a", 250), (1500.1, "b", 400), (3500.0, "b", 400),
                                            (3500.1, "c", 600)])
def test_band_edges(km, band, amount):
    j = one(leg("HEL", "JFK", "2025-03-01", "10:00", "12:00"))
    b, amt, _ = _band(RULESETS[0], j, REF, km)
    assert (b, amt) == (band, amount)


def test_intra_eu_over_3500_km_stays_400():
    a = assess(one(leg("HEL", "LPA", "2025-03-01", "07:00", "11:30", actual="15:00")), REF, TODAY)
    r = by(a, "EU261-2004")
    assert a.distance_km > 4600 and r.band == "b" and r.amount == 400 and r.reduced_amount is None


def test_long_haul_three_to_four_hours_may_be_halved():
    a = assess(one(leg("HEL", "JFK", "2025-03-01", "10:00", "12:00", actual="15:30")), REF, TODAY)
    r = by(a, "EU261-2004")
    assert (r.band, r.amount, r.reduced_amount) == ("c", 600, 300)
    a = assess(one(leg("HEL", "JFK", "2025-03-01", "10:00", "12:00", actual="16:00")), REF, TODAY)
    assert by(a, "EU261-2004").reduced_amount is None                # 4 hours: the full amount


def test_short_flight_band_a():
    a = assess(one(leg("HEL", "RVN", "2025-03-01", "10:00", "11:00", actual="14:00")), REF, TODAY)
    assert by(a, "EU261-2004").amount == 250


# ---------------------------------------------------------------- delay thresholds

@pytest.mark.parametrize("actual,eu2004,uk", [("17:59", "no", "no"), ("18:00", "yes", "yes"), ("18:01", "yes", "yes")])
def test_three_hours_or_more_today(actual, eu2004, uk):
    a = assess(one(leg("MAN", "HEL", "2025-04-05", "10:00", "15:00", actual=actual)), REF, TODAY)
    assert by(a, "EU261-2004").eligible == eu2004 and by(a, "UK261").eligible == uk


def test_revised_eu261_needs_more_than_three_hours():
    today = date(2028, 1, 1)
    exact = assess(one(leg("HEL", "RVN", "2027-11-01", "10:00", "11:00", actual="14:00")), REF, today)
    assert by(exact, "EU261-2027").eligible == "no"
    over = assess(one(leg("HEL", "RVN", "2027-11-01", "10:00", "11:00", actual="14:01")), REF, today)
    r = by(over, "EU261-2027")
    assert r.eligible == "yes" and r.amount == 250 and "on-block" in " ".join(r.reasons)
    assert any("12 months" in d["label"] for d in over.deadlines)


def test_early_arrival_and_negative_delay():
    a = assess(one(leg("HEL", "RVN", "2025-03-01", "10:00", "11:00", actual="10:50")), REF, TODAY)
    assert a.status == "not_eligible" and "early" in by(a, "EU261-2004").reasons[0]


def test_arrival_after_midnight_counts_the_next_day():
    a = assess(one(leg("MAN", "HEL", "2025-04-05", "19:00", "23:50", actual="03:10", actual_day="2025-04-06")),
               REF, TODAY)
    assert a.delay_minutes == 200 and a.status == "possible"


# ---------------------------------------------------------------- connections

def test_connection_counts_the_delay_at_the_final_destination_only():
    first = leg("HEL", "MUC", "2026-06-13", "07:00", "08:50", actual="10:50", sid=1)    # 2 h late at the hub
    second = leg("MUC", "TIV", "2026-06-13", "12:00", "13:40", actual="14:00", sid=2, carrier="LH")
    a = assess(one(first, second), REF, TODAY)
    assert a.delay_minutes == 20 and a.status == "not_eligible"
    second = leg("MUC", "TIV", "2026-06-13", "12:00", "13:40", actual="16:45", sid=2, carrier="LH")
    a = assess(one(first, second), REF, TODAY)
    r = by(a, "EU261-2004")
    assert a.delay_minutes == 185 and r.eligible == "yes"
    assert 2000 < a.distance_km < 2100 and r.band == "b" and r.amount == 400   # HEL to TIV, not HEL-MUC + MUC-TIV
    assert by(a, "UK261").applies == "no"


def test_missed_connection_rerouted_arrival_counts():
    dz = Disruption(disrupted="yes", rerouted="yes",
                    reroute_arr_utc=timeutil.to_utc("2026-06-13", "18:00", "Europe/Podgorica"))
    first = leg("HEL", "MUC", "2026-06-13", "07:00", "08:50", actual="11:50", sid=1, disruption=dz)
    second = leg("MUC", "TIV", "2026-06-13", "10:00", "11:40", sid=2, carrier="LH")
    a = assess(one(first, second), REF, TODAY)
    assert a.delay_minutes == 380 and a.status == "possible"


def test_third_country_via_the_eu_to_the_uk_is_uk261():
    first = leg("TIV", "FRA", "2026-06-21", "11:00", "13:00", sid=3, carrier="LH")
    second = leg("FRA", "MAN", "2026-06-21", "15:00", "15:50", actual="19:20", sid=4, carrier="LH")
    a = assess(one(first, second), REF, TODAY)
    eu, uk = by(a, "EU261-2004"), by(a, "UK261")
    assert eu.applies == "no"                                       # journey judged on first departure and final destination
    assert uk.applies == "yes" and "3(1A)" in uk.scope and uk.amount == 350 and a.status == "possible"


def test_unknown_booking_link_is_asked_not_assumed():
    first = leg("HEL", "MUC", "2026-06-13", "07:00", "08:50", sid=1, ref=None)
    second = leg("MUC", "TIV", "2026-06-13", "12:00", "13:40", sid=2, ref=None, carrier="LH")
    a = assess(one(first, second, links=["unknown"]), REF, TODAY)
    assert any(m.field == "single_booking" for m in a.missing)
    # TIV-FRA-MAN as one booking is outside EU261, but as separate bookings each leg would be inside: not a "no".
    first = leg("TIV", "FRA", "2026-06-21", "11:00", "13:00", sid=3, carrier="LH")
    second = leg("FRA", "MAN", "2026-06-21", "15:00", "15:50", actual="19:20", sid=4, carrier="LH")
    eu = by(assess(one(first, second, links=["unknown"]), REF, TODAY), "EU261-2004")
    assert eu.applies == "unknown" and eu.outcome == "needs_info" and "booked separately" in eu.scope
    eu = by(assess(one(first, second, links=["yes"]), REF, TODAY), "EU261-2004")
    assert eu.applies == "no"


# ---------------------------------------------------------------- cancellations

def cancelled(notified, *, rerouted="unknown", dep=None, arr=None, day="2025-04-05", rule_day=None):
    d = Disruption(disrupted="yes", notified_on=date.fromisoformat(notified) if notified else None, rerouted=rerouted,
                   reroute_dep_utc=timeutil.to_utc(day, dep, "Europe/London") if dep else None,
                   reroute_arr_utc=timeutil.to_utc(day, arr, "Europe/Helsinki") if arr else None)
    return one(leg("MAN", "HEL", day, "10:00", "15:00", status="cancelled", disruption=d))


@pytest.mark.parametrize("notified,rerouted,dep,arr,eu", [
    ("2025-03-16", "no", None, None, "no"),           # 20 days: no compensation
    ("2025-03-22", "no", None, None, "no"),           # exactly 14 days
    ("2025-03-26", "yes", "08:30", "18:30", "no"),    # 10 days: left 1 h 30 early, 3 h 30 late: inside the 2 h / 4 h window
    ("2025-03-26", "yes", "08:30", "19:30", "yes"),   # 10 days: 4 h 30 late
    ("2025-03-26", "yes", "07:30", "16:00", "yes"),   # 10 days: left 2 h 30 early
    ("2025-03-31", "yes", "09:30", "16:50", "no"),    # 5 days: 30 min early, 1 h 50 late: inside 1 h / 2 h
    ("2025-03-31", "yes", "09:30", "17:10", "yes"),   # 5 days: 2 h 10 late
    ("2025-04-02", "no", None, None, "yes"),          # 3 days, nothing offered
    (None, "no", None, None, "unknown"),              # when were you told?
])
def test_cancellation_notice_ladder(notified, rerouted, dep, arr, eu):
    a = assess(cancelled(notified, rerouted=rerouted, dep=dep, arr=arr), REF, TODAY)
    assert a.kind == "cancellation"
    assert by(a, "EU261-2004").eligible == eu
    assert by(a, "UK261").eligible == eu                             # UK261 kept the 2004 ladder
    if notified is None:
        assert any(m.field == "notified_on" for m in a.missing) and a.status == "needs_info"


def test_exactly_fourteen_days_is_flagged():
    a = assess(cancelled("2025-03-22", rerouted="no"), REF, TODAY)
    assert any("Exactly 14 days" in n for n in by(a, "EU261-2004").notes)


def test_revised_rule_has_one_window_under_14_days():
    # 10 days' notice, replacement left 1 h 30 early and arrived 1 h late: fine in 2004 (2 h / 4 h), not after 2027.
    j = cancelled("2027-10-22", rerouted="yes", dep="08:30", arr="16:00", day="2027-11-01")
    a = assess(j, REF, date(2028, 1, 1))
    assert by(a, "EU261-2027").eligible == "yes"
    assert by(a, "UK261").eligible == "no"


def test_reroute_close_to_schedule_may_halve():
    j = cancelled("2025-04-02", rerouted="yes", dep="11:00", arr="17:30")    # 3 days, 2 h 30 late, band b (3 h limit)
    r = by(assess(j, REF, TODAY), "EU261-2004")
    assert r.eligible == "yes" and r.reduced_amount == 200


# ---------------------------------------------------------------- denied boarding, unknowns, upcoming

def test_denied_boarding():
    def db(vol):
        return one(leg("HEL", "MAN", "2025-04-12", "16:00", "17:30",
                       disruption=Disruption(disrupted="yes", denied_boarding="yes", volunteered=vol)))
    assert assess(db("no"), REF, TODAY).status == "possible"
    assert assess(db("yes"), REF, TODAY).status == "not_eligible"
    a = assess(db("unknown"), REF, TODAY)
    assert a.status == "needs_info" and any(m.field == "volunteered" for m in a.missing)


def test_missing_actual_arrival_is_needs_info_and_on_time_answer_closes_it():
    a = assess(one(leg("HEL", "MAN", "2025-04-12", "16:00", "17:30")), REF, TODAY)
    assert a.status == "needs_info" and any(m.field == "actual_arrival" for m in a.missing)
    a = assess(one(leg("HEL", "MAN", "2025-04-12", "16:00", "17:30", disruption=Disruption(disrupted="no"))), REF, TODAY)
    assert a.status == "not_eligible"


def test_missing_scheduled_time_and_flight_number_are_listed():
    l = leg("HEL", "MAN", "2025-04-12", "16:00", "17:30", actual="22:00")
    l.sched_arr_utc, l.flight_number = None, None
    a = assess(one(l), REF, TODAY)
    fields = {m.field for m in a.missing}
    assert {"scheduled_arrival", "flight_number"} <= fields and a.status == "needs_info"


def test_extraordinary_circumstances_are_flagged_not_decided():
    l = leg("HEL", "MAN", "2025-04-12", "16:00", "17:30", actual="22:00",
            disruption=Disruption(disrupted="yes", extraordinary_claimed="yes", airline_reason="technical"))
    r = by(assess(one(l), REF, TODAY), "EU261-2004")
    assert r.outcome == "possible" and any("Wallentin-Hermann" in n for n in r.notes)


def test_upcoming_flight_shows_what_would_be_due():
    a = assess(one(leg("MAN", "HEL", "2026-12-01", "10:00", "15:00", status="planned")), REF, TODAY)
    assert a.status == "upcoming"
    eu = by(a, "EU261-2004")
    assert eu.outcome == "upcoming" and "€400" in eu.reasons[0]


def test_flight_outside_both_regimes():
    a = assess(one(leg("JFK", "TIV", "2025-03-01", "18:00", "12:00", arr_day="2025-03-02", actual="18:00",
                       carrier="JU")), REF, TODAY)
    assert a.status == "not_eligible" and all(r.applies == "no" for r in a.regimes)


# ---------------------------------------------------------------- deadlines

def test_deadlines_by_jurisdiction():
    a = assess(one(leg("HEL", "MAN", "2026-06-13", "16:00", "17:30", actual="22:00")), REF, TODAY)
    got = {(d["country"], d["label"]): d["until"] for d in a.deadlines}
    assert got[("FI", "Finland: 3 years")] == "2029-06-13"
    assert got[("GB", "England and Wales: 6 years")] == "2032-06-13"
    assert got[("GB", "Scotland: 5 years")] == "2031-06-13"
    a = assess(one(leg("MUC", "TIV", "2026-06-13", "12:00", "13:40", carrier="LH")), REF, TODAY)
    got = {d["country"]: d for d in a.deadlines}
    assert got["DE"]["until"] == "2029-12-31" and got["ME"]["until"] is None


# ---------------------------------------------------------------- building journeys from records

def seg(sid, o, d, day, dep, arr, *, ref=None, actual=None, actual_day=None, fn="AY1"):
    a, b = AIRPORTS[o], AIRPORTS[d]
    return {"id": sid, "kind": "flight", "status": "actual", "origin_airport": o, "dest_airport": d,
            "origin_country": a[3], "dest_country": b[3], "origin_lat": a[0], "origin_lon": a[1], "dest_lat": b[0],
            "dest_lon": b[1], "dep_date": day, "dep_time": dep, "dep_tz": a[2], "arr_date": day, "arr_time": arr,
            "arr_tz": b[2], "actual_arr_date": actual_day, "actual_arr_time": actual, "flight_number": fn,
            "airline_iata": fn[:2], "operating_airline_iata": None, "operating_flight_number": None,
            "booking_reference": ref, "dep_utc": timeutil.to_utc(day, dep, a[2]),
            "arr_utc": timeutil.to_utc(day, arr, b[2])}


def test_builder_joins_splits_and_infers():
    a = seg(1, "HEL", "MUC", "2026-06-13", "07:00", "08:50", ref="TEST02")
    b = seg(2, "MUC", "TIV", "2026-06-13", "12:00", "13:40", ref="TEST02", fn="LH1")
    # No layover recorded, same reference, same airport, same day: inferred as one booking.
    out = build([a, b], [], {})
    assert len(out) == 1 and out[0][0].links == ["inferred"]
    # The user said no: two journeys.
    out = build([a, b], [{"in_segment_id": 1, "out_segment_id": 2, "single_booking": "no"}], {})
    assert len(out) == 2
    # A layover with no answer and no shared reference: one journey, link unknown.
    b2 = dict(b, booking_reference=None)
    out = build([a, b2], [{"in_segment_id": 1, "out_segment_id": 2, "single_booking": "unknown"}], {})
    assert len(out) == 1 and out[0][0].links == ["unknown"]
    # Different references on a recorded layover: separate bookings.
    b3 = dict(b, booking_reference="OTHER1")
    assert len(build([a, b3], [{"in_segment_id": 1, "out_segment_id": 2, "single_booking": "unknown"}], {})) == 2


def test_builder_asks_for_the_date_of_an_actual_time_before_the_schedule():
    s = seg(1, "MAN", "HEL", "2025-04-05", "19:00", "23:50", actual="01:10")
    (j, gaps), = build([s], [], {})
    assert j.last.actual_arr_utc is None and gaps[0].field == "actual_arrival_date"
    s = seg(1, "MAN", "HEL", "2025-04-05", "19:00", "23:50", actual="01:10", actual_day="2025-04-06")
    (j, gaps), = build([s], [], {})
    assert gaps == [] and assess(j, REF, TODAY, gaps).delay_minutes == 80


def test_assumed_operating_airline_is_noted():
    l = leg("HEL", "MAN", "2025-04-12", "16:00", "17:30", actual="22:00", assumed=True)
    assert any("operated by" in n for n in assess(one(l), REF, TODAY).notes)
