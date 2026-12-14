"""Deriving Schengen stays from journeys, connections and recorded border events."""
import csv
from datetime import date
from pathlib import Path

from fly import presence
from fly.presence import Membership, derive, locations
from fly.schengen import Ledger

D = date.fromisoformat
ZONES = Path(__file__).resolve().parent.parent / "fly" / "data" / "zones.csv"
MEM = Membership([(r["zone"], r["country"], r["valid_from"], r["valid_to"] or None)
                  for r in csv.DictReader(open(ZONES))])
CC = {"LHR": "GB", "HEL": "FI", "RVN": "FI", "FRA": "DE", "TGD": "ME", "ZAG": "HR", "SOF": "BG", "LCA": "CY",
      "CDG": "FR", "MUC": "DE", "YYZ": "CA", "Paris Nord": "FR", "London St Pancras": "GB", "MAN": "GB",
      "ZRH": "CH", "SIN": "SG", "PEN": "MY", "BKK": "TH", "BCN": "ES"}
TODAY = D("2026-10-19")


def seg(i, o, d, dep, arr=None, trip=1, status="actual", kind="flight", order=None):
    return {"id": i, "trip_id": trip, "kind": kind, "status": status, "dep_date": dep, "arr_date": arr or dep,
            "origin_label": o, "dest_label": d, "origin_country": CC.get(o), "dest_country": CC.get(d),
            "order": order or f"{dep}T{i:04d}"}


def run(segments, connections=(), events=(), trips=None, today=TODAY):
    trips = trips if trips is not None else [{"id": 1, "name": "Trip one", "status": "actual"}]
    return derive(list(segments), list(connections), list(events), trips, MEM, today)


def spans(res, planned=None):
    return [(s.entry.isoformat(), s.exit.isoformat() if s.exit else None, s.certain)
            for s in res.stays if planned is None or s.planned == planned]


def test_internal_flights_create_no_border_and_hub_is_entry_point():
    res = run([seg(1, "LHR", "HEL", "2026-09-04"), seg(2, "HEL", "RVN", "2026-09-04"),
               seg(3, "RVN", "HEL", "2026-09-15"), seg(4, "HEL", "LHR", "2026-09-15")])
    assert spans(res) == [("2026-09-04", "2026-09-15", True)]
    kinds = [(c.kind, c.where) for c in res.crossings]
    assert kinds == [("entry", "HEL"), ("exit", "HEL")]
    assert res.reviews == []


def test_external_entry_through_germany_then_internal_to_finland():
    res = run([seg(1, "LHR", "FRA", "2026-05-01"), seg(2, "FRA", "HEL", "2026-05-01"),
               seg(3, "HEL", "LHR", "2026-05-08")])
    assert spans(res) == [("2026-05-01", "2026-05-08", True)]
    assert res.crossings[0].where == "FRA"


def test_transit_with_unknown_immigration_is_uncertain_and_flagged():
    segs = [seg(1, "LHR", "FRA", "2025-06-01"), seg(2, "FRA", "TGD", "2025-06-01")]
    res = run(segs, [{"id": 7, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "unknown"}])
    assert spans(res) == [("2025-06-01", "2025-06-01", False)]
    assert [r.kind for r in res.reviews] == ["unknown_transit"] and res.reviews[0].connection_id == 7
    led = Ledger(res.stays, today=TODAY)
    assert (led.used(D("2025-06-01")), led.used(D("2025-06-01"), uncertain=True)) == (0, 1)


def test_airside_transit_counts_nothing():
    segs = [seg(1, "LHR", "FRA", "2025-06-01"), seg(2, "FRA", "TGD", "2025-06-01")]
    res = run(segs, [{"id": 7, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "no"}])
    assert res.stays == [] and res.reviews == []


def test_landside_overnight_transit_counts_both_days():
    segs = [seg(1, "LHR", "FRA", "2025-06-01"), seg(2, "FRA", "TGD", "2025-06-02"),
            seg(3, "TGD", "FRA", "2025-06-10"), seg(4, "FRA", "LHR", "2025-06-10")]
    res = run(segs, [{"id": 1, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "yes"},
                     {"id": 2, "in_segment_id": 3, "out_segment_id": 4, "passed_immigration": "yes"}])
    assert spans(res) == [("2025-06-01", "2025-06-02", True), ("2025-06-10", "2025-06-10", True)]
    assert Ledger(res.stays, today=TODAY).used(D("2025-06-30")) == 3


def test_transit_without_any_layover_record_is_flagged_not_guessed():
    res = run([seg(1, "LHR", "MUC", "2025-07-01"), seg(2, "MUC", "TGD", "2025-07-01")])
    assert spans(res) == [("2025-07-01", "2025-07-01", False)]
    assert res.reviews[0].kind == "unknown_transit"


def test_border_date_is_the_local_arrival_date_after_midnight():
    # LHR 22:30 (UK date Sep 4) -> HEL 03:20 local on Sep 5: entry is Sep 5 in Finland.
    res = run([seg(1, "LHR", "HEL", "2026-09-04", "2026-09-05"), seg(2, "HEL", "LHR", "2026-09-15")])
    assert spans(res) == [("2026-09-05", "2026-09-15", True)]


def test_departure_just_after_local_midnight_counts_the_local_date():
    # HEL 00:30 on Sep 15 local is still Sep 14 in London; the exit date is Sep 15.
    res = run([seg(1, "LHR", "HEL", "2026-09-04"), seg(2, "HEL", "LHR", "2026-09-15", "2026-09-15")])
    assert spans(res)[0][1] == "2026-09-15"


def test_membership_is_applied_as_of_the_travel_date():
    hr_2022 = run([seg(1, "LHR", "ZAG", "2022-08-01"), seg(2, "ZAG", "LHR", "2022-08-05")])
    hr_2023 = run([seg(1, "LHR", "ZAG", "2023-08-01"), seg(2, "ZAG", "LHR", "2023-08-05")])
    assert hr_2022.stays == [] and spans(hr_2023) == [("2023-08-01", "2023-08-05", True)]
    bg_before = run([seg(1, "LHR", "SOF", "2024-03-30"), seg(2, "SOF", "LHR", "2024-03-30")])
    bg_after = run([seg(1, "LHR", "SOF", "2024-03-31"), seg(2, "SOF", "LHR", "2024-03-31")])
    assert bg_before.stays == [] and len(bg_after.stays) == 1


def test_cyprus_is_not_in_the_zone():
    assert run([seg(1, "LHR", "LCA", "2026-04-01"), seg(2, "LCA", "LHR", "2026-04-08")]).stays == []


def test_recorded_none_overrides_a_derived_entry():
    segs = [seg(1, "LHR", "FRA", "2025-06-01"), seg(2, "FRA", "LHR", "2025-06-01")]
    ev = [{"id": 1, "segment_id": 1, "segment_side": "arrival", "kind": "none", "local_date": "2025-06-01",
           "trip_id": 1, "status": "actual"},
          {"id": 2, "segment_id": 2, "segment_side": "departure", "kind": "none", "local_date": "2025-06-01",
           "trip_id": 1, "status": "actual"}]
    assert run(segs, events=ev).stays == []


def test_standalone_recorded_entry_and_exit_from_a_spreadsheet():
    ev = [{"id": 1, "kind": "entry", "local_date": "2025-06-01", "airport": "HEL", "country": "FI", "trip_id": 1,
           "status": "actual", "confidence": "probable"},
          {"id": 2, "kind": "exit", "local_date": "2025-06-10", "airport": "HEL", "country": "FI", "trip_id": 1,
           "status": "actual", "confidence": "probable"}]
    res = run([], events=ev)
    assert spans(res) == [("2025-06-01", "2025-06-10", True)]


def test_needs_review_recorded_event_makes_the_stay_uncertain():
    ev = [{"id": 1, "kind": "entry", "local_date": "2025-06-01", "airport": "HEL", "trip_id": 1, "status": "actual",
           "confidence": "needs_review"},
          {"id": 2, "kind": "exit", "local_date": "2025-06-10", "airport": "HEL", "trip_id": 1, "status": "actual",
           "confidence": "verified"}]
    assert spans(run([], events=ev)) == [("2025-06-01", "2025-06-10", False)]


def _finland_rows(entry="2024-06-07", exit_="2024-08-03", trip=2):
    ev = [{"id": 11, "kind": "entry", "local_date": entry, "country": "FI", "trip_id": trip, "status": "actual",
           "confidence": "probable"}]
    if exit_:
        ev.append({"id": 12, "kind": "exit", "local_date": exit_, "country": "FI", "trip_id": trip, "status": "actual",
                   "confidence": "probable"})
    return ev


def _without_conflict_check(monkeypatch, *args, **kw):
    with monkeypatch.context() as m:
        m.setattr(presence, "_conflicts", lambda *a: [])
        return run(*args, **kw)


TWO_TRIPS = [{"id": 1, "name": "Bangkok", "status": "actual"}, {"id": 2, "name": "Finland 2024", "status": "actual"}]


def test_journeys_outside_the_zone_inside_a_recorded_stay_are_flagged_not_counted_differently(monkeypatch):
    # Spreadsheet: Finland 7 Jun 2024 to 3 Aug 2024. Flights: Bangkok in between, home to London via Frankfurt.
    segs = [seg(1, "LHR", "FRA", "2024-06-03"), seg(2, "FRA", "SIN", "2024-06-03", "2024-06-04"),
            seg(3, "SIN", "BKK", "2024-06-04"), seg(4, "BKK", "SIN", "2024-06-13"),
            seg(5, "SIN", "FRA", "2024-06-13", "2024-06-14"), seg(6, "FRA", "LHR", "2024-06-14")]
    conns = [{"id": 1, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "unknown"},
             {"id": 2, "in_segment_id": 5, "out_segment_id": 6, "passed_immigration": "unknown"}]
    res = run(segs, conns, _finland_rows(), trips=TWO_TRIPS)
    before = _without_conflict_check(monkeypatch, segs, conns, _finland_rows(), trips=TWO_TRIPS)
    conflicts = [r for r in res.reviews if r.kind == "stay_conflict"]
    assert len(conflicts) == 1
    r = conflicts[0]
    assert (r.trip_id, r.related_trip_id, r.segment_id, r.day) == (2, 1, 4, "2024-06-13")
    assert "7 Jun 2024 to 3 Aug 2024" in r.message and "recorded border event" in r.message
    assert "Bangkok" in r.message and "BKK → SIN" in r.message and "outside Schengen" in r.message
    assert "nothing has been changed" in r.message
    # Review only: stays and counted days are exactly what they were without the check.
    assert res.stays == before.stays and [x for x in res.reviews if x.kind != "stay_conflict"] == before.reviews
    assert Ledger(res.stays, today=TODAY).used(D("2024-08-03"), uncertain=True) == 59   # the recorded stay + the FRA transit day before it


def test_airside_transit_inside_a_recorded_stay_is_flagged():
    segs = [seg(1, "LHR", "FRA", "2024-06-21"), seg(2, "FRA", "TGD", "2024-06-21")]
    res = run(segs, [{"id": 7, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "no"}],
              _finland_rows(), trips=TWO_TRIPS)
    assert [r.kind for r in res.reviews] == ["stay_conflict"]


def test_transit_inside_an_open_recorded_stay_is_flagged(monkeypatch):
    segs = [seg(1, "LHR", "FRA", "2026-10-10"), seg(2, "FRA", "TGD", "2026-10-10")]
    res = run(segs, [{"id": 7, "in_segment_id": 1, "out_segment_id": 2, "passed_immigration": "yes"}],
              _finland_rows("2026-10-01", None), trips=TWO_TRIPS)
    r = [r for r in res.reviews if r.kind == "stay_conflict"]
    assert len(r) == 1 and "since 1 Oct 2026 (no exit recorded)" in r[0].message
    before = _without_conflict_check(monkeypatch, segs, [{"id": 7, "in_segment_id": 1, "out_segment_id": 2,
                                                         "passed_immigration": "yes"}],
                                     _finland_rows("2026-10-01", None), trips=TWO_TRIPS)
    assert res.stays == before.stays


def test_journeys_that_agree_with_a_recorded_stay_are_not_flagged():
    # In on the entry day, an internal trip to Barcelona, out on the exit day (arriving home the next morning).
    segs = [seg(1, "LHR", "HEL", "2024-06-06", "2024-06-07", trip=2), seg(2, "HEL", "BCN", "2024-07-02", trip=2),
            seg(3, "BCN", "HEL", "2024-07-06", trip=2), seg(4, "HEL", "YYZ", "2024-08-03", "2024-08-04", trip=2)]
    ev = [dict(e, segment_id=None) for e in _finland_rows()]
    res = run(segs, events=ev, trips=TWO_TRIPS)
    assert not [r for r in res.reviews if r.kind == "stay_conflict"]


def test_planned_trip_with_dates_only():
    trips = [{"id": 5, "name": "Finland December", "status": "planned", "start_date": "2026-12-01",
              "end_date": "2026-12-22", "destination_country": "FI"}]
    res = run([], trips=trips)
    assert [(s.entry.isoformat(), s.exit.isoformat(), s.planned) for s in res.stays] == [
        ("2026-12-01", "2026-12-22", True)]


def test_current_stay_with_a_planned_flight_home_is_split_at_today():
    res = run([seg(1, "LHR", "HEL", "2026-10-10"), seg(2, "HEL", "LHR", "2026-10-25", status="planned")])
    got = [(s.entry.isoformat(), s.exit.isoformat() if s.exit else None, s.planned) for s in res.stays]
    assert got == [("2026-10-10", "2026-10-19", False), ("2026-10-20", "2026-10-25", True)]


def test_currently_inside_with_no_return_recorded():
    res = run([seg(1, "LHR", "HEL", "2026-10-10")])
    assert spans(res) == [("2026-10-10", None, True)]
    assert Ledger(res.stays, today=TODAY).used() == 10


def test_unpaired_exit_and_double_entry_are_reported():
    res = run([seg(1, "HEL", "LHR", "2025-01-05"), seg(2, "LHR", "HEL", "2025-02-01", trip=2),
               seg(3, "LHR", "CDG", "2025-02-10", trip=2)])
    kinds = sorted(r.kind for r in res.reviews)
    assert kinds == ["unpaired_entry", "unpaired_exit"]


def test_train_exit_from_paris():
    res = run([seg(1, "London St Pancras", "Paris Nord", "2026-03-01", kind="train"),
               seg(2, "Paris Nord", "London St Pancras", "2026-03-04", kind="train")])
    assert spans(res) == [("2026-03-01", "2026-03-04", True)]


def test_same_day_exit_and_reentry_pairs_correctly():
    segs = [seg(1, "LHR", "HEL", "2026-06-01"), seg(2, "HEL", "LHR", "2026-06-05"),
            seg(3, "LHR", "CDG", "2026-06-05", trip=2), seg(4, "CDG", "LHR", "2026-06-08", trip=2)]
    res = run(segs, trips=[{"id": 1, "name": "a", "status": "actual"}, {"id": 2, "name": "b", "status": "actual"}])
    assert spans(res) == [("2026-06-01", "2026-06-05", True), ("2026-06-05", "2026-06-08", True)]
    assert Ledger(res.stays, today=TODAY).used(D("2026-06-08")) == 8


def test_cancelled_segments_are_ignored():
    s = seg(1, "LHR", "HEL", "2026-06-01")
    s["status"] = "cancelled"
    assert run([s]).stays == []


def test_locations_by_day():
    segs = [seg(1, "LHR", "HEL", "2026-09-04"), seg(2, "HEL", "RVN", "2026-09-04"),
            seg(3, "RVN", "LHR", "2026-09-07")]
    loc = locations(segs, "GB", D("2026-09-08"))
    assert loc[D("2026-09-04")] == ["GB", "FI"]
    assert loc[D("2026-09-06")] == ["FI"]
    assert loc[D("2026-09-07")] == ["FI", "GB"]
    assert loc[D("2026-09-08")] == ["GB"]
