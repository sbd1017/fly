# Architecture

```
nginx -> location ^~ /fly/ -> fly (uvicorn) 127.0.0.1:8784
                                   |
         var/fly.sqlite3 (0600, service user, dir 0700), var/evidence/<sha256>, var/backups/
```

Stack: Python 3.11, FastAPI, Jinja2 (two templates), stdlib `sqlite3`, uvicorn.
Front end: one HTML shell for every deep link plus vanilla ES modules (`fly/static/app`). The map uses `d3-geo`,
`d3-array` and `topojson-client` (ISC) and Natural Earth country shapes (`world-atlas`, public domain), all vendored in
`fly/static/vendor/` and loaded only when a map is shown. **There are no third-party requests**: no tiles, no fonts, no
analytics, and no flight APIs. The service has `IPAddressDeny=any`.

## Code map

| File | Role |
|---|---|
| `fly/schengen/engine.py` | the 90/180 arithmetic: pure, deterministic, versioned (`ENGINE_VERSION`). See SCHENGEN.md |
| `fly/presence.py` | records → crossings → stays; review items; day-by-day locations |
| `fly/services.py` | **every write** (validation, audit, Schengen effect) and the read models |
| `fly/compensation/` | EU261 / UK261 guidance: `engine.py` (effective-dated rules, pure), `journeys.py`, `letter.py`, `present.py`. See COMPENSATION.md |
| `fly/stats.py` | statistics, patterns, map data, airport, route and country pages, calendar, year in review |
| `fly/intake.py` | the bundle schema, validation, dry run, candidates, spreadsheet parsing (CSV, and XLSX with the stdlib only) |
| `fly/exports.py` | full JSON backup and restore, CSVs, Schengen report data |
| `fly/reference.py` | loads `fly/data/*.csv`; airport search |
| `fly/web.py` | routes, the security boundary, JSON API |
| `fly/auth.py`, `fly/db.py` | phrase entrance and sessions, SQLite migrations |
| `fly/cli.py` | set-phrase, backup, export-json, restore-json, check, seed-dev |
| `fly/static/app/` | `main.js` router and search, `globe.js`, `schengenui.js` (status, ribbon, days returning), `forms.js`, `views/*.js` |
| `tools/build_reference.py` | rebuilds the reference CSVs from OurAirports and OpenFlights |

## Data model (`fly/migrations/0001_initial.sql`)

| Concept | Table | Notes |
|---|---|---|
| Trip | `trips` | a broader journey; name automatic until edited; optional dates and destination for trips without journeys |
| Journey segment | `segments` | flight, train, ferry, bus, car, walk, other; local dates and times plus zone; derived UTC and distance |
| Flight details | `flights` | 1:1 with a flight segment; every field optional |
| Layover | `connections` | between two consecutive segments; `passed_immigration`, `left_airport`, `overnight` are yes/no/unknown |
| Border event | `border_events` | recorded entry, exit or "none", linked to a segment side or standalone; overrides derivation |
| Places | `places` | stations, ports, crossings (airports are reference data) |
| Evidence | `evidence`, `evidence_links` | references and optional files, stored once by SHA-256 outside any served folder |
| Rules profile | `profile_periods` + settings `nationality` | only what the rule needs; no passport numbers |
| EES checks | `reconciliations` | the official answer and what Fly said at the time |
| Intake | `candidates` | immutable payload, optional edit, report, final decision |
| Reference | `countries`, `zone_memberships`, `airports`, `airlines` | membership has effective dates |
| Compensation (`0002_compensation.sql`) | `comp_territories`, `carriers` (reference, dated), `disruptions` (1:1 segment), `claims`, `connections.single_booking` | your facts and claims only; eligibility is derived |
| Housekeeping | `audit_log` (append-only, triggers), `settings`, `sessions`, `schema_migrations` | |

Rules: actual and planned records are separated by `status`; unknown is stored as `unknown`; nothing derived (days
used, stays, statistics) is stored; schema changes are new numbered migrations only.

## Reference data (`fly/data`, see SOURCES.txt)

* `airports.csv`: OurAirports (public domain), the 9,051 airports with an IATA code (one row per code: scheduled
  service and size win). IANA time zones are added from coordinates with timezonefinder at build time.
* `countries.csv`: OurAirports countries. `airlines.csv`: OpenFlights (Open Database License), used only to name airline codes.
* `zones.csv`: Schengen and EU membership with dates and their legal basis (see SCHENGEN.md).
* Airports and airlines added by hand (`custom = 1`) survive reloads.

## Security

The app has its own phrase entrance (scrypt, server-side sessions, the cookie Path=/fly, HttpOnly, Secure, SameSite=Strict), CSRF on every POST, a same-origin check, and the
identical 303 to /fly/enter for any path without a session. A strict CSP (`default-src 'none'`, scripts and styles from
self only), no-store and noindex. Access logs record the path only. Uploads are sniffed by content, capped at 15 MB,
written `O_EXCL|O_NOFOLLOW` 0600 under a hash name, and served back as a download unless they are a PDF or a plain image.
Anything pasted or imported arrives only as a candidate that you approve.

## Performance

Each page makes a few small JSON calls. Every Schengen figure is recomputed per request (milliseconds for a lifetime of
travel). The map libraries plus the 50m country file are about 820 KB (about 300 KB compressed), fetched once when a
map is shown and cached for a week.
