"""Demo mode: made-up data, no sign-in, nothing can be changed, and it never opens a real database."""
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from fly import services
from fly.config import Settings
from fly.db import Database
from fly.demo import seed
from fly.web import create_app


def _seeded(path, today=None):
    db = Database(path)
    db.migrate()
    from fly import reference
    with db.tx() as conn:
        reference.sync(conn)
        n = seed(conn, today)
    return db, n


@pytest.fixture
def demo(tmp_path):
    s = Settings(env="test", data_dir=tmp_path / "var", secure_cookies=False, public_origins=("http://testserver",),
                 demo=True)
    s.data_dir.mkdir()
    _seeded(s.db_path)
    c = TestClient(create_app(s), base_url="http://testserver")
    page = c.get("/fly/")
    assert page.status_code == 200
    csrf = re.search(r'name="fly-csrf" content="([^"]+)"', page.text).group(1)
    return c, csrf, page.text


def test_seed_is_relative_to_today(tmp_path):
    for i, today in enumerate((date(2026, 12, 14), date(2027, 5, 3))):
        db, n = _seeded(tmp_path / f"{i}.sqlite3", today)
        assert n > 100
        with db.read() as conn:
            assert services.setting(conn, "data_origin") == "demo"
            summ = services.schengen_summary(conn, today)
            assert summ["used_low"] == 50          # the same story, whenever it is seeded
            assert conn.execute("SELECT count(*) FROM segments WHERE origin_airport = 'MAN' OR dest_airport = 'MAN'"
                                ).fetchone()[0] > 40
            countries = {r[0] for r in conn.execute("SELECT DISTINCT a.country FROM segments s JOIN airports a "
                                                    "ON a.iata IN (s.origin_airport, s.dest_airport)")}
            assert {"CA", "MX", "BR", "AR", "IN", "CN", "TW", "AU", "TM"} <= countries
            assert "US" not in countries
            assert conn.execute("SELECT count(*) FROM segments WHERE status = 'planned'").fetchone()[0] > 0


def test_no_sign_in_and_banner(demo):
    c, _, page = demo
    assert "made-up traveller" in page
    r = c.get("/fly/enter", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/fly/"


def test_every_page_loads(demo):
    c, _, _ = demo
    trips = c.get("/fly/api/trips").json()
    tid = trips[0]["id"] if isinstance(trips, list) else trips["trips"][0]["id"]
    sid = c.get("/fly/api/segments").json()
    sid = (sid if isinstance(sid, list) else sid["segments"])[0]["id"]
    for path in ("overview", "schengen/status", "schengen/rules", "schengen/ribbon", "schengen/day/2026-10-10",
                 "trips", f"trips/{tid}", "segments", f"segments/{sid}", "airports/MAN", "routes/MAN/DXB",
                 "countries", "countries/turkmenistan", "map", "timeline", "calendar/2022", "stats", "year/2025",
                 "search?q=Mexico", "settings", "compensation", "compensation/rules", "audit", "review"):
        r = c.get("/fly/api/" + path)
        assert r.status_code == 200, (path, r.status_code, r.text[:200])


def test_changes_are_refused_but_calculations_work(demo):
    c, csrf, _ = demo
    h = {"x-csrf-token": csrf}
    before = c.get("/fly/api/trips").text
    for path in ("/api/trips", "/api/segments", "/api/settings", "/api/evidence/upload", "/api/import/upload",
                 "/leave", "/api/sessions/end-all", "/api/trips/1/delete"):
        r = c.post("/fly" + path, json={"name": "x"}, headers=h)
        assert r.status_code == 403 and "demo" in r.json()["error"], path
    assert c.get("/fly/api/trips").text == before
    r = c.post("/fly/api/segments/check", json={"kind": "flight", "flight_number": "TP1327", "origin_airport": "MAN",
                                                 "dest_airport": "LIS", "dep_date": "2027-03-01"}, headers=h)
    assert r.status_code == 200
    assert c.get("/fly/api/trips").text == before


def test_demo_refuses_real_data(tmp_path):
    s = Settings(env="production", data_dir=tmp_path, demo=True)
    db = Database(s.db_path)
    db.migrate()
    with db.tx() as conn:
        services.set_setting(conn, "data_origin", "real")
    with pytest.raises(SystemExit):
        create_app(s)


def test_production_refuses_demo_data(tmp_path):
    s = Settings(env="production", data_dir=tmp_path)
    _seeded(s.db_path)
    with pytest.raises(SystemExit):
        create_app(s)
