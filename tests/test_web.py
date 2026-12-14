"""Security boundary, CRUD through the API, Schengen effects, intake and exports."""
import json

from tests.conftest import PHRASE


def test_every_path_looks_the_same_without_a_session(anon):
    for p in ("/fly/", "/fly/trips/1", "/fly/api/overview", "/fly/does-not-exist", "/fly/static/app/app.css"):
        r = anon.get(p, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, "/fly/enter"), p
    r = anon.post("/fly/api/trips", json={}, follow_redirects=False)
    assert r.status_code == 401
    assert anon.get("/elsewhere").status_code == 404
    assert anon.get("/fly/enter").status_code == 200
    assert "default-src 'none'" in anon.get("/fly/enter").headers["content-security-policy"]


def test_wrong_phrase_and_lockout(anon):
    for _ in range(5):
        assert anon.post("/fly/enter", data={"phrase": "nope nope nope"}, follow_redirects=False).headers["location"] == "/fly/enter?miss"
    # Locked out: even the right phrase gets the same answer.
    r = anon.post("/fly/enter", data={"phrase": PHRASE}, follow_redirects=False)
    assert r.headers["location"] == "/fly/enter?miss"


def test_post_needs_csrf_and_same_origin(client):
    c = client.c
    assert c.post("/fly/api/trips", json={}).status_code == 403
    r = c.post("/fly/api/trips", json={}, headers={"x-csrf-token": client.csrf, "origin": "https://evil.example"})
    assert r.status_code == 403


def test_deep_links_serve_the_shell(client):
    for p in ("/", "/trips/3", "/airports/HEL", "/routes/LHR-HEL", "/countries/finland", "/schengen/day/2026-10-19",
              "/calendar/2026", "/planner"):
        r = client.get(p)
        assert r.status_code == 200 and 'id="view"' in r.text, p
    assert client.get("/nonsense/path").status_code == 404


def flight(client, trip, fn, o, d, dep, dt=None, at=None, **kw):
    r = client.post("/api/segments", {"trip_id": trip, "kind": "flight", "flight_number": fn, "origin_airport": o,
                                      "dest_airport": d, "dep_date": dep, "dep_time": dt, "arr_time": at, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_trip_with_flights_counts_schengen_days_and_reports_effects(client):
    t = client.post("/api/trips", {}).json()["id"]
    out = flight(client, t, "AY 1332", "LHR", "HEL", "2026-09-04", "07:25", "12:20")
    assert out["effect"].startswith("+")
    a = out["id"]
    b = flight(client, t, "AY531", "HEL", "RVN", "2026-09-04", "13:30", "14:35")["id"]
    flight(client, t, "AY532", "RVN", "HEL", "2026-09-15", "06:00", "07:05")
    back = flight(client, t, "AY1331", "HEL", "LHR", "2026-09-15", "08:30", "09:35")
    assert "+" in back["effect"] or "-" in back["effect"]
    trip = client.get(f"/api/trips/{t}").json()
    assert trip["name"] == "Rovaniemi — September 2026"
    assert trip["schengen_days"] == 12 and trip["flights"] == 4
    seg = client.get(f"/api/segments/{a}").json()
    assert seg["flight_number"] == "AY1332" and seg["airline_iata"] == "AY"
    assert seg["dep_utc"] == "2026-09-04T06:25:00Z" and seg["arr_utc"] == "2026-09-04T09:20:00Z"
    assert seg["minutes"] == 175 and round(seg["distance_km"]) in range(1820, 1850)
    # Changing the return date by a day shows its consequence before saving.
    chk = client.post("/api/segments/check", {"id": back["id"], "dep_date": "2026-09-16"}).json()
    assert chk["errors"] == {} and chk["effect"].startswith("+1 Schengen day (16 Sep 2026)")
    # Nothing saved by the check.
    assert client.get(f"/api/trips/{t}").json()["schengen_days"] == 12
    st = client.get("/api/schengen/status").json()
    assert st["profile"]["state"] == "applies"


def test_arrival_before_departure_is_refused_unless_overridden(client):
    # HEL 08:30 -> LHR 07:00 is fine (05:30Z -> 06:00Z), but LHR 08:30 -> HEL 07:00 the same day is impossible.
    ok = client.post("/api/segments", {"kind": "flight", "origin_airport": "HEL", "dest_airport": "LHR",
                                       "dep_date": "2026-09-15", "dep_time": "08:30", "arr_time": "07:00",
                                       "arr_date": "2026-09-15"})
    assert ok.status_code == 201
    r = client.post("/api/segments", {"kind": "flight", "origin_airport": "LHR", "dest_airport": "HEL",
                                      "dep_date": "2026-09-16", "dep_time": "08:30", "arr_time": "07:00",
                                      "arr_date": "2026-09-16"})
    assert r.status_code == 422 and "arr_time" in r.json()["fields"]
    r = client.post("/api/segments", {"kind": "flight", "origin_airport": "LHR", "dest_airport": "HEL",
                                      "dep_date": "2026-09-16", "dep_time": "08:30", "arr_time": "07:00",
                                      "arr_date": "2026-09-16", "overrides": ["arrival_before_departure"]})
    assert r.status_code == 201


def test_unknown_airport_and_bad_flight_number(client):
    r = client.post("/api/segments", {"kind": "flight", "origin_airport": "ZZZ", "dest_airport": "HEL",
                                      "dep_date": "2026-01-01", "flight_number": "hello"})
    f = r.json()["fields"]
    assert "origin_airport" in f and "flight_number" in f


def test_duplicate_detection_never_deletes(client):
    a = flight(client, None, "AY1332", "LHR", "HEL", "2026-09-04")["id"]
    chk = client.post("/api/segments/check", {"kind": "flight", "flight_number": "AY1332", "origin_airport": "LHR",
                                              "dest_airport": "HEL", "dep_date": "2026-09-04"}).json()
    assert chk["duplicates"][0]["id"] == a
    b = flight(client, None, "AY1332", None, None, "2026-09-04", seat="12F")["id"]
    r = client.post("/api/segments/merge", {"keep_id": a, "drop_id": b})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/segments/{a}").json()["seat"] == "12F"
    audit = client.get("/api/audit?entity=segment").json()["rows"]
    assert any(r["action"] == "delete" and r["entity_id"] == b for r in audit)


def test_layover_unknown_then_answered(client):
    t = client.post("/api/trips", {}).json()["id"]
    a = flight(client, t, "LH903", "LHR", "FRA", "2025-06-01", "06:30", "09:05")["id"]
    b = flight(client, t, "LH1430", "FRA", "TGD", "2025-06-01", "13:10", "15:00")["id"]
    rv = client.get("/api/review").json()
    assert any(i["kind"] == "unknown_transit" for i in rv["items"])
    assert rv["layovers"][0]["where"] == "FRA"
    pv = client.post("/api/connections/check", {"in_segment_id": a, "out_segment_id": b, "passed_immigration": "no"}).json()
    assert pv["effect"].startswith("-1 Schengen day (1 Jun 2025)")   # the uncertain day would go
    r = client.post("/api/connections", {"in_segment_id": a, "out_segment_id": b, "passed_immigration": "yes"}).json()
    assert client.get(f"/api/trips/{t}").json()["schengen_days"] == 1
    assert not any(i["kind"] == "unknown_transit" for i in client.get("/api/review").json()["items"])


def test_forensic_day_and_ribbon(client):
    t = client.post("/api/trips", {}).json()["id"]
    flight(client, t, "AY1332", "LHR", "HEL", "2026-09-04")
    flight(client, t, "AY1331", "HEL", "LHR", "2026-09-15")
    f = client.get("/api/schengen/day/2026-10-01").json()
    assert f["used_low"] == 12 and f["window_start"] == "2026-04-05"
    assert f["days"][0]["refs"][0]["label"].startswith("Helsinki")
    rib = client.get("/api/schengen/ribbon?start=2026-09-01&end=2026-09-30").json()
    assert sum(1 for d in rib["days"] if d["s"] == "counted") == 12


def test_planner_simulation_and_queries(client):
    r = client.post("/api/planner/simulate", {"trips": [{"start": "2026-12-01", "end": "2026-12-14", "country": "FI"},
                                                        {"start": "2027-01-03", "end": "2027-01-07", "country": "FR"},
                                                        {"start": "2027-02-12", "end": "2027-05-19", "country": "ES"}]}).json()
    assert r["results"][0]["compliant"] and r["results"][0]["schengen_days"] == 14
    assert not r["results"][2]["compliant"] and r["results"][2]["first_violation"]
    q = client.post("/api/planner/query", {"kind": "longest_from", "date": "2027-03-01"}).json()
    assert q["days_low"] == 90
    q = client.post("/api/planner/query", {"kind": "earliest_start", "days": 30, "from": "2026-11-01"}).json()
    assert q["date"] == "2026-11-01"
    q = client.post("/api/planner/query", {"kind": "can_enter", "date": "2026-11-01"}).json()
    assert q["allowed"]


def test_border_events_from_spreadsheet_style(client):
    t = client.post("/api/trips", {"confidence": "probable"}).json()["id"]
    assert client.post("/api/events", {"trip_id": t, "kind": "entry", "local_date": "2026-06-01", "country": "FI"}).status_code == 201
    assert client.post("/api/events", {"trip_id": t, "kind": "exit", "local_date": "2026-06-10", "country": "FI"}).status_code == 201
    assert client.get(f"/api/trips/{t}").json()["schengen_days"] == 10
    assert client.post("/api/events", {"trip_id": t, "kind": "entry", "local_date": "2026-06-01"}).status_code == 422


def test_json_candidate_flow(client):
    bundle = client.get("/api/schema").json()["example"]
    c = client.post("/api/candidates", {"payload": json.dumps(bundle), "channel": "ai", "label": "test"}).json()
    assert c["status"] == "pending" and c["report"]["errors"] == []
    assert c["report"]["summary"]["segments"] == 2
    # Nothing written before approval.
    assert client.get("/api/trips").json()["trips"] == []
    r = client.post(f"/api/candidates/{c['id']}/approve").json()
    assert len(r["created"]["segments"]) == 2
    trips = client.get("/api/trips").json()["trips"]
    assert len(trips) == 1
    # Decisions are final; the same bundle again is flagged as a duplicate.
    assert client.post(f"/api/candidates/{c['id']}/reject").status_code == 422
    c2 = client.post("/api/candidates", {"payload": json.dumps(bundle)}).json()
    assert any(w["code"] == "duplicate" for w in c2["report"]["warnings"])
    assert client.post(f"/api/candidates/{c2['id']}/approve").status_code == 422


def test_strict_schema_rejects_unknown_fields(client):
    bad = {"schema": "fly.bundle/1", "trips": [{"segments": [{"origin": "LHR", "departure": {"date": "2026-02-30"},
                                                              "colour": "red"}]}]}
    c = client.post("/api/candidates", {"payload": json.dumps(bad)}).json()
    msgs = " ".join(e["message"] for e in c["report"]["errors"])
    assert "Unknown field" in msgs and "Not a real date" in msgs


def test_spreadsheet_import(client):
    csv = "Date entered,Date left,Flight number,Notes\n03/09/2026,17/09/2026,AY1332 / AY1331,\n10/06/2025,20/06/2025,LH903,layover FRA\n"
    r = client.c.post("/fly/api/import/upload", files={"file": ("trips.csv", csv, "text/csv")},
                      headers={"x-csrf-token": client.csrf}).json()
    assert r["mapping"] == {"entered": 0, "left": 1, "flights": 2, "notes": 3}
    pv = client.post("/api/import/preview", {"token": r["token"], "mapping": r["mapping"], "country": "FI"}).json()
    assert pv["report"]["errors"] == []
    assert pv["report"]["trips"][0]["schengen_days"] == 15
    assert any("layover" in " ".join(n["notes"]).lower() for n in pv["row_notes"])
    cid = client.post("/api/import/submit", {"token": r["token"], "mapping": r["mapping"], "country": "FI"}).json()["id"]
    client.post(f"/api/candidates/{cid}/approve")
    flights = client.get("/api/segments").json()["segments"]
    assert {s["flight_number"] for s in flights} == {"AY1332", "AY1331", "LH903"}
    assert next(s for s in flights if s["flight_number"] == "AY1331")["dep_date"] == "2026-09-17"


def test_exports_and_backup_roundtrip(client, tmp_path):
    t = client.post("/api/trips", {}).json()["id"]
    flight(client, t, "AY1332", "LHR", "HEL", "2026-09-04")
    b = client.get("/api/export/backup.json")
    assert b.status_code == 200 and "attachment" in b.headers["content-disposition"]
    data = b.json()
    assert data["format"] == "fly.backup/1" and len(data["tables"]["segments"]) == 1
    assert "sessions" not in data["tables"]
    assert "AY1332" in client.get("/api/export/flights.csv").text
    assert "2026-09-04" in client.get("/api/export/schengen.csv").text
    # Restore into a fresh database.
    from fly import exports
    from fly.db import Database
    from fly import reference
    db2 = Database(tmp_path / "restore.sqlite3")
    db2.migrate()
    with db2.tx() as conn:
        reference.sync(conn)
        counts = exports.restore(conn, data)
    assert counts["segments"] == 1


def test_search(client):
    t = client.post("/api/trips", {}).json()["id"]
    flight(client, t, "AY1332", "LHR", "HEL", "2026-09-04")
    types = lambda q: {r["type"] for r in client.get(f"/api/search?q={q}").json()["results"]}
    assert "flight" in types("AY1332") and "airport" in types("HEL") and "country" in types("Finland")
    assert "trip" in types("September 2026")
    hel = client.get("/api/airports/search?q=Rovaniemi").json()["airports"]
    assert hel[0]["iata"] == "RVN"
    assert client.get("/api/airports/search?q=HEL").json()["airports"][0]["iata"] == "HEL"


def test_pages_have_data(client):
    t = client.post("/api/trips", {}).json()["id"]
    flight(client, t, "AY1332", "LHR", "HEL", "2026-09-04")
    flight(client, t, "AY1331", "HEL", "LHR", "2026-09-15")
    assert client.get("/api/airports/HEL").json()["flights"] == 2
    assert client.get("/api/routes/LHR/HEL").json()["times"] == 1
    fi = client.get("/api/countries/finland").json()
    assert fi["days"] == 12 and fi["zone"]["schengen"]
    m = client.get("/api/map?year=2026").json()
    assert {n["code"] for n in m["nodes"]} == {"LHR", "HEL"} and len(m["edges"]) == 1
    cal = client.get("/api/calendar/2026").json()
    assert next(d for d in cal["days"] if d["d"] == "2026-09-10")["s"] == "schengen"
    assert client.get("/api/stats").json()["flights"] == 2
    assert client.get("/api/year/2026").json()["new_airports"] == ["HEL", "LHR"]
    assert client.get("/api/overview").json()["has_data"]


def test_site_login_mode_trusts_only_nginx_vouched_owner(tmp_path):
    from fastapi.testclient import TestClient
    from fly.config import Settings
    from fly.web import create_app
    key = tmp_path / "site.key"
    key.write_text("k" * 48)
    s = Settings(env="test", data_dir=tmp_path / "var", secure_cookies=False, public_origins=("http://testserver",),
                 site_auth=True, site_auth_key_file=key, trusted_proxy="testclient")
    c = TestClient(create_app(s), base_url="http://testserver")
    good = {"x-fly-site-auth": "k" * 48, "x-site-user": "owner"}
    assert c.get("/fly/", follow_redirects=False).status_code == 303                       # no header: entrance
    assert c.get("/fly/", headers={**good, "x-fly-site-auth": "wrong" * 10}, follow_redirects=False).status_code == 303
    assert c.get("/fly/", headers={"x-fly-site-auth": "k" * 48}, follow_redirects=False).status_code == 303   # no owner
    assert c.post("/fly/api/trips", json={}, headers=good).status_code == 401                 # POST never creates one
    r = c.get("/fly/", headers=good, follow_redirects=False)
    assert r.status_code == 200 and "fly_session" in r.headers.get("set-cookie", "")
    assert c.get("/fly/api/overview").status_code == 200                                     # the cookie now works
    # From any other peer the header means nothing.
    s2 = Settings(env="test", data_dir=tmp_path / "var2", secure_cookies=False, site_auth=True, site_auth_key_file=key)
    c2 = TestClient(create_app(s2), base_url="http://testserver")
    assert c2.get("/fly/", headers=good, follow_redirects=False).status_code == 303


def test_csv_cells_cannot_become_spreadsheet_formulas():
    import csv, io
    from fly.exports import _SafeWriter
    buf = io.StringIO()
    _SafeWriter(buf).writerow(["=HYPERLINK(1)", "+1", "-1", "@x", "\tx", "fine", 12, -3, None, ""])
    assert next(csv.reader(io.StringIO(buf.getvalue()))) == ["'=HYPERLINK(1)", "'+1", "'-1", "'@x", "'\tx", "fine", "12", "-3", "", ""]
