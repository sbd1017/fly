"""Compensation through the API: derived status, user facts and claims (audited), letters, nothing derived stored."""
from tests.test_web import flight


def journey(client, sid):
    r = client.get(f"/api/compensation/{sid}")
    assert r.status_code == 200, r.text
    return r.json()


def test_compensation_page_and_rules_are_served(client):
    assert client.get("/compensation").status_code == 200
    assert client.get("/compensation/12").status_code == 200
    r = client.get("/api/compensation/rules").json()
    assert {x["id"] for x in r["rulesets"]} == {"EU261-2004", "EU261-2027", "UK261"}
    assert any(t["regime"] == "UK261" and t["country"] == "GB" for t in r["territories"])
    assert any(c["iata"] == "AY" and c["licence_country"] == "FI" for c in r["carriers"])
    assert "not legal advice" in r["disclaimer"]


def test_delayed_flight_from_record_to_paid_claim(client):
    t = client.post("/api/trips", {}).json()["id"]
    sid = flight(client, t, "AY1338", "MAN", "HEL", "2025-04-05", "10:00", "15:00", booking_reference="TEST01")["id"]
    j = journey(client, sid)
    assert j["derived_status"] == "needs_info" and any(m["field"] == "actual_arrival" for m in j["missing"])

    # The actual arrival is recorded: 3 h 40 late.
    assert client.post(f"/api/segments/{sid}", {"actual_arr_time": "18:40"}).status_code == 200
    j = journey(client, sid)
    assert j["derived_status"] == "possible" and j["delay_minutes"] == 220
    assert {b["text"] for b in j["best"]} == {"€400", "£350"}
    eu_letter = next(x["text"] for x in j["letters"] if x["ruleset"] == "EU261-2004")
    assert "TEST01" in eu_letter and "€400" in eu_letter and "AY1338" in eu_letter and "[Your name]" in eu_letter
    assert "Finnair" in eu_letter and "3 hours 40 minutes" in eu_letter

    # Claimed, then paid: user state only; the derived status is still recomputed.
    r = client.post("/api/claims", {"segment_id": sid, "regime": "EU261", "status": "claimed",
                                     "claimed_on": "2026-10-21", "currency": "EUR", "amount_claimed": 400})
    assert r.status_code == 201
    cid = r.json()["id"]
    j = journey(client, sid)
    assert j["status"] == "claimed" and j["derived_status"] == "possible"
    bad = client.post(f"/api/claims/{cid}", {"status": "paid"})
    assert bad.status_code == 422 and "amount_paid" in bad.json()["fields"]
    assert client.post(f"/api/claims/{cid}", {"status": "paid", "amount_paid": 400, "outcome_on": "2026-11-30"}).status_code == 200
    lst = client.get("/api/compensation").json()
    assert lst["counts"]["paid"] == 1
    audit = client.get("/api/audit?entity=claim").json()["rows"]
    assert [r["action"] for r in audit] == ["update", "create"]


def test_disruption_facts_are_validated_and_audited(client):
    t = client.post("/api/trips", {}).json()["id"]
    sid = flight(client, t, "AY1337", "HEL", "MAN", "2025-04-12", "16:00", "17:30", status="cancelled")["id"]
    assert journey(client, sid)["kind"] == "cancellation"
    r = client.post(f"/api/disruptions/{sid}", {"notified_on": "2025-06-01"})
    assert r.status_code == 422 and "notified_on" in r.json()["fields"]
    r = client.post(f"/api/disruptions/{sid}", {"rerouted": "maybe"})
    assert r.status_code == 422
    assert client.post(f"/api/disruptions/{sid}", {"disrupted": "yes", "notified_on": "2025-04-09",
                                                    "rerouted": "no"}).status_code == 200
    j = journey(client, sid)
    assert j["derived_status"] == "possible"
    # A partial update keeps the other answers.
    assert client.post(f"/api/disruptions/{sid}", {"airline_reason": "crew shortage"}).status_code == 200
    j = journey(client, sid)
    assert j["legs"][0]["disruption"]["rerouted"] == "no" and j["derived_status"] == "possible"
    audit = client.get("/api/audit?entity=disruption").json()["rows"]
    assert len(audit) == 2


def test_connection_booking_answer_splits_journeys(client):
    t = client.post("/api/trips", {}).json()["id"]
    a = flight(client, t, "AY1", "HEL", "MUC", "2026-06-13", "07:00", "08:50", booking_reference="TEST02")["id"]
    b = flight(client, t, "LH2", "MUC", "TIV", "2026-06-13", "12:00", "13:40")["id"]
    assert client.post("/api/connections", {"in_segment_id": a, "out_segment_id": b,
                                             "passed_immigration": "no"}).status_code in (200, 201)
    j = journey(client, b)
    assert j["segment_ids"] == [a, b] and any(m["field"] == "single_booking" for m in j["missing"])
    assert client.post("/api/connections/booking", {"in_segment_id": a, "out_segment_id": b,
                                                     "single_booking": "no"}).status_code == 200
    assert journey(client, b)["segment_ids"] == [b]
    lay = client.get(f"/api/trips/{t}").json()["layovers"]
    # The Schengen answer on the layover is untouched.
    assert lay[0]["connection"]["passed_immigration"] == "no" and lay[0]["connection"]["single_booking"] == "no"


def test_unrecorded_trips_are_listed(client):
    r = client.post("/api/trips", {"start_date": "2024-08-01", "end_date": "2024-08-06", "destination_country": "FI"})
    assert r.status_code == 201
    lst = client.get("/api/compensation").json()
    assert any(x["start"] == "2024-08-01" for x in lst["unrecorded_trips"])


def test_nothing_derived_is_stored(client):
    t = client.post("/api/trips", {}).json()["id"]
    flight(client, t, "AY1338", "MAN", "HEL", "2025-04-05", "10:00", "15:00", actual_arr_time="19:00")
    client.get("/api/compensation")
    cols = client.c.app.state.db
    with cols.read() as conn:
        for table in ("disruptions", "claims"):
            names = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert not names & {"eligible", "amount", "regime_applies", "delay_minutes", "outcome"}
        assert conn.execute("SELECT count(*) FROM disruptions").fetchone()[0] == 0


def test_backup_includes_owner_compensation_state(client):
    t = client.post("/api/trips", {}).json()["id"]
    sid = flight(client, t, "AY1338", "MAN", "HEL", "2025-04-05", "10:00", "15:00")["id"]
    client.post(f"/api/disruptions/{sid}", {"disrupted": "no"})
    client.post("/api/claims", {"segment_id": sid, "regime": "UK261", "status": "withdrawn"})
    data = client.get("/api/export/backup.json").json()
    assert len(data["tables"]["disruptions"]) == 1 and len(data["tables"]["claims"]) == 1
