# Fly

A self-hosted travel log with a Schengen 90/180 calculator.

You record flights, trains and other journeys, group them into trips, and Fly works out how many days you have used
in the Schengen area on any date, how long you can stay on your next trip, and when days come back. It also keeps the
usual travel-log things: a globe of your routes, airports, countries, statistics and a year in review. There is a
checker for EU261 / UK261 delay and cancellation compensation too.

It runs as a small Python web app with a SQLite database. Everything stays on your own server: no map tiles, fonts,
analytics or flight APIs are fetched from anywhere else.

**Live demo** with eleven years of a made-up traveller (read-only, resets every night): <https://mubar.uk/fly/>

![The overview page of the demo: a globe of routes flown, 50 of 90 Schengen days used, and totals for flights, airports, countries and distance](docs/demo.png)

## Why it exists

The official EES tool tells you your remaining days, but it only knows about stays from when the system started, it
can't plan ahead, and it can't explain its answer. I wanted a record of every trip I could trust, with the arithmetic
shown day by day, and with gaps in the record shown as gaps instead of guesses.

## What it does

- **Schengen 90/180.** Every figure is recomputed from your records on each request. Unknowns (a layover where you
  don't remember passing passport control, a stay recorded only as dates) give a range, not a guess. Membership changes
  are dated, so Croatia before 2023 and Bulgaria and Romania before March 2024 count as outside. The rules and the tests are
  in [docs/SCHENGEN.md](docs/SCHENGEN.md).
- **Planner.** Test one or more future trips against the rule, find the longest trip you can start on a given date or
  the earliest date you can start a trip of a given length, and see the latest safe exit while you're inside.
- **Compensation.** Flags flights that may qualify under EU261 or UK261, says what information is still missing, and
  writes a claim letter you can send yourself. Guidance only, not legal advice. See
  [docs/COMPENSATION.md](docs/COMPENSATION.md).
- **Import.** A spreadsheet (CSV or XLSX), or JSON in a documented format ([docs/JSON-SCHEMA.md](docs/JSON-SCHEMA.md)).
  Imports are checked and shown as a preview first, and nothing is written until you approve it.
- **Evidence.** Attach booking emails, boarding passes or passport stamp photos to trips and flights.
- **Export.** Full JSON backup and restore, CSV, and a printable Schengen report.

## Running it locally

Python 3.11 or later.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
scripts/dev.sh
```

Then open http://127.0.0.1:8784/fly/ and enter the passphrase `correct horse battery staple`. The dev server uses
invented sample trips in `var-dev/`; delete that folder to start again.

`scripts/demo.sh` runs the demo version instead (http://127.0.0.1:8789/fly/): no passphrase, a fresh copy of the
made-up traveller in `var-demo/` each time, and nothing can be changed. On a server, set `FLY_DEMO=1` and seed an
empty data folder with `python -m fly.cli demo-seed`; demo mode refuses to open a database with real data in it.

To run it on a server, see [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md).

## Data sources

- Airports and countries: [OurAirports](https://ourairports.com/data/) (public domain). Time zones added from
  coordinates with timezonefinder.
- Airline names: [OpenFlights](https://openflights.org/data) (Open Database License).
- Map: Natural Earth via [world-atlas](https://github.com/topojson/world-atlas), drawn with d3-geo and topojson-client
  (ISC). The libraries are vendored in `fly/static/vendor/` with their licences.
- Schengen membership dates and EU261 / UK261 territories were written by hand from the legal texts; each row cites
  its source. `fly/data/carriers.csv` (which country licensed each airline) has not been checked against the official
  registers yet, so treat anything that depends on it as provisional.

## Licence

MIT. See [LICENSE](LICENSE). The bundled data and libraries keep their own licences (above).
