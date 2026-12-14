"""Data-quality checks found while entering real history: stays the journeys contradict, layover answers keeping notes.

Synthetic data only.
"""
import json


def _finland_stay(client):
    """A stay recorded only as entry/exit dates, the way the spreadsheet import writes it."""
    t = client.post("/api/trips", {"name": "Finland 2024", "confidence": "probable"}).json()["id"]
    for kind, day in (("entry", "2024-06-07"), ("exit", "2024-08-03")):
        assert client.post("/api/events", {"trip_id": t, "kind": kind, "local_date": day, "country": "FI",
                                           "confidence": "probable"}).status_code == 201
    return t


BANGKOK = {"schema": "fly.bundle/1", "trips": [{
    "name": "Bangkok", "status": "actual",
    "segments": [
        {"ref": "a", "kind": "flight", "origin": "BKK", "destination": "SIN",
         "departure": {"date": "2024-06-13", "time": "08:00"}, "arrival": {"date": "2024-06-13", "time": "11:25"}},
        {"ref": "b", "kind": "flight", "origin": "SIN", "destination": "FRA",
         "departure": {"date": "2024-06-13", "time": "23:30"}, "arrival": {"date": "2024-06-14", "time": "06:40"}},
        {"ref": "c", "kind": "flight", "origin": "FRA", "destination": "LHR",
         "departure": {"date": "2024-06-14", "time": "09:40"}, "arrival": {"date": "2024-06-14", "time": "10:30"}},
    ],
    "connections": [{"after": "b", "before": "c", "passed_immigration": "unknown"}],
}]}


def test_import_dry_run_warns_when_flights_contradict_a_recorded_stay(client):
    fin = _finland_stay(client)
    days_before = client.get(f"/api/trips/{fin}").json()["schengen_days"]
    c = client.post("/api/candidates", {"payload": json.dumps(BANGKOK), "channel": "ai"}).json()
    warn = [w for w in c["report"]["warnings"] if w["code"] == "stay_conflict"]
    assert len(warn) == 1
    assert "7 Jun 2024 to 3 Aug 2024" in warn[0]["message"] and "BKK" in warn[0]["message"]
    # Approving writes the flights; the conflict becomes a review item on both trips, and no day is recounted.
    client.post(f"/api/candidates/{c['id']}/approve")
    items = [i for i in client.get("/api/review").json()["items"] if i["kind"] == "stay_conflict"]
    assert len(items) == 1 and items[0]["trip_id"] == fin
    pen = items[0]["related_trip_id"]
    assert any(r["kind"] == "stay_conflict" for r in client.get(f"/api/trips/{pen}").json()["reviews"])
    assert any(r["kind"] == "stay_conflict" for r in client.get(f"/api/trips/{fin}").json()["reviews"])
    assert client.get(f"/api/trips/{fin}").json()["schengen_days"] <= days_before


def test_spreadsheet_stay_imported_after_the_flights_is_also_flagged(client):
    c = client.post("/api/candidates", {"payload": json.dumps(BANGKOK)}).json()
    client.post(f"/api/candidates/{c['id']}/approve")
    sheet = {"schema": "fly.bundle/1", "trips": [{"name": "Finland 2024", "border_events": [
        {"kind": "entry", "date": "2024-06-07", "country": "FI", "confidence": "probable"},
        {"kind": "exit", "date": "2024-08-03", "country": "FI", "confidence": "probable"}]}]}
    c2 = client.post("/api/candidates", {"payload": json.dumps(sheet), "channel": "spreadsheet"}).json()
    assert c2["report"]["errors"] == []
    assert any(w["code"] == "stay_conflict" for w in c2["report"]["warnings"])


def test_answering_a_layover_question_keeps_the_other_fields(client):
    t = client.post("/api/trips", {}).json()["id"]
    a = client.post("/api/segments", {"trip_id": t, "kind": "flight", "origin_airport": "LHR", "dest_airport": "FRA",
                                      "dep_date": "2025-06-01", "dep_time": "06:30", "arr_time": "09:05"}).json()["id"]
    b = client.post("/api/segments", {"trip_id": t, "kind": "flight", "origin_airport": "FRA", "dest_airport": "TGD",
                                      "dep_date": "2025-06-01", "dep_time": "13:10", "arr_time": "15:00"}).json()["id"]
    client.post("/api/connections", {"in_segment_id": a, "out_segment_id": b, "notes": "Booking says change terminals",
                                     "confidence": "probable", "overnight": "no"})
    # What the layover card on the trip page sends: the two questions and the overnight flag, nothing else.
    r = client.post("/api/connections", {"in_segment_id": a, "out_segment_id": b, "passed_immigration": "yes",
                                         "left_airport": "unknown", "overnight": "no"})
    assert r.status_code == 200, r.text
    c = next(c for c in client.get(f"/api/trips/{t}").json()["connections"] if c["in_segment_id"] == a)
    assert (c["passed_immigration"], c["notes"], c["confidence"]) == ("yes", "Booking says change terminals", "probable")
    audit = client.get("/api/audit?entity=connection").json()["rows"]
    update = next(r for r in audit if r["action"] == "update")
    changes = update["changes"] if isinstance(update["changes"], dict) else json.loads(update["changes"])
    assert set(changes) == {"passed_immigration"}
    # Clearing the notes on purpose still works.
    client.post("/api/connections", {"in_segment_id": a, "out_segment_id": b, "notes": None})
    c = next(c for c in client.get(f"/api/trips/{t}").json()["connections"] if c["in_segment_id"] == a)
    assert c["notes"] is None and c["passed_immigration"] == "yes"
