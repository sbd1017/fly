"""Time zones, distances, airport search, spreadsheets (XLSX via the stdlib), uploads, statistics."""
import io
import zipfile
from datetime import date

from fly import intake, reference, stats, timeutil


def test_to_utc_keeps_local_meaning_across_dst():
    assert timeutil.to_utc("2026-07-01", "12:00", "Europe/London") == "2026-07-01T11:00:00Z"
    assert timeutil.to_utc("2026-01-01", "12:00", "Europe/London") == "2026-01-01T12:00:00Z"
    assert timeutil.to_utc("2026-03-29", "01:30", "Europe/London") is not None      # in the spring-forward gap
    assert timeutil.to_utc("2026-09-04", "12:20", "Europe/Helsinki") == "2026-09-04T09:20:00Z"
    assert timeutil.to_utc("2026-09-04", None, "Europe/Helsinki") is None
    assert timeutil.offset_label("2026-09-04", "Europe/Helsinki") == "UTC+3"
    assert timeutil.offset_label("2026-09-04", "Asia/Kolkata") == "UTC+5:30"


def test_great_circle_distance():
    assert round(timeutil.great_circle_km(51.4707, -0.4599, 60.3184, 24.9633)) in range(1840, 1855)   # LHR-HEL
    assert timeutil.great_circle_km(10, 10, 10, 10) == 0


def test_airport_index_ranking():
    import csv
    rows = list(csv.DictReader(open(reference.DATA / "airports.csv")))
    for r in rows:
        r["scheduled"] = int(r["scheduled"])
    idx = reference.AirportIndex(rows)
    assert idx.search("HEL")[0]["iata"] == "HEL"
    assert idx.search("Rovaniemi")[0]["iata"] == "RVN"
    assert idx.search("EFHK")[0]["iata"] == "HEL"
    assert idx.search("podgorica")[0]["iata"] == "TGD"
    assert idx.search("heathrow")[0]["iata"] == "LHR"


def _xlsx(rows):
    """A minimal workbook: inline strings and a date-styled number."""
    buf = io.BytesIO()
    z = zipfile.ZipFile(buf, "w")
    sheet = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for i, r in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(r):
            ref = f"{'ABCD'[j]}{i}"
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}" s="1"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>')
        sheet.append(f'<row r="{i}">{"".join(cells)}</row>')
    sheet.append("</sheetData></worksheet>")
    z.writestr("xl/worksheets/sheet1.xml", "".join(sheet))
    z.writestr("xl/styles.xml", '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>')
    z.close()
    return buf.getvalue()


def test_xlsx_dates_and_strings():
    data = _xlsx([["Date entered", "Date left", "Flight"], [46269, 46280, "AY1332, AY1331"]])
    rows = intake.read_table("t.xlsx", data)
    assert rows[1][:2] == ["2026-09-04", "2026-09-15"]
    det = intake.detect(rows)
    assert det["mapping"] == {"entered": 0, "left": 1, "flights": 2}


def test_parse_date_formats():
    p = intake.parse_date
    assert p("03/09/2026") == "2026-09-03" and p("03/09/2026", day_first=False) == "2026-03-09"
    assert p("4 Sep 2026") == "2026-09-04" and p("Sep 4, 2026") == "2026-09-04" and p("2026-09-04") == "2026-09-04"
    assert p("31/02/2026") is None and p("hello") is None and p("4/9/26") == "2026-09-04"


def test_spreadsheet_never_invents_airports():
    bundle, notes = intake.sheet_to_bundle([["in", "out", "flight"], ["2026-09-04", "2026-09-15", "AY1332"]],
                                           {"entered": 0, "left": 1, "flights": 2}, True, "FI")
    seg = bundle["trips"][0]["segments"][0]
    assert "origin" not in seg and "destination" not in seg and seg["flight"]["number"] == "AY1332"
    assert bundle["trips"][0]["border_events"][0]["confidence"] == "probable"


def test_evidence_upload_is_sniffed_and_stored_once(client, settings):
    pdf = b"%PDF-1.4\n%fake\n"
    t = client.post("/api/trips", {}).json()["id"]
    up = lambda name, data: client.c.post("/fly/api/evidence/upload", headers={"x-csrf-token": client.csrf},
                                          files={"file": (name, data)}, data={"kind": "pdf", "entity": "trip", "entity_id": str(t)})
    r1, r2 = up("a.pdf", pdf), up("b.pdf", pdf)
    assert r1.status_code == 201 and r1.json()["sha256"] == r2.json()["sha256"]
    assert len(list(settings.evidence_dir.iterdir())) == 1
    assert up("x.bin", b"\x00\x01\x02\xff" * 10).status_code == 422
    f = client.get(f"/api/evidence/{r1.json()['id']}/file")
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf"


def test_stats_handle_missing_data():
    segs = [{"id": 1, "trip_id": 1, "kind": "flight", "status": "actual", "dep_date": "2026-09-04", "dep_utc": None,
             "arr_utc": None, "distance_km": None, "origin_airport": None, "dest_airport": None, "airline_iata": "AY",
             "origin_country": None, "dest_country": None, "origin_label": None, "dest_label": None, "order": "1"}]
    s = stats.summary(segs, {}, "GB")
    assert s["flights"] == 1 and s["distance_km"] == 0 and s["distance_based_on"] == 0
    assert s["hours"]["no_data"] == 1 and s["longest_flight"] is None
