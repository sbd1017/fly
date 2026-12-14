# The Fly bundle (`fly.bundle/1`)

The single format for anything entering Fly from outside: JSON pasted in the inbox (written by hand, by a
script or by a chatbot) and, internally, spreadsheet imports. It is validated **strictly**: an unknown field anywhere is an error, as is a wrong type, an
impossible date, an unknown airport or a reference to a segment that isn't in the same trip. A bundle never writes
anything by itself. It becomes a pending candidate and is written only when you approve it.

```json
{
  "schema": "fly.bundle/1",
  "source_note": "optional free text",
  "trips": [ TRIP, ... ]
}
```

## TRIP

| Field | Type | Notes |
|---|---|---|
| `ref` | text ≤ 40 | your own label, unused by Fly |
| `name` | text ≤ 160 | optional; omitted = automatic ("Rovaniemi — September 2026") |
| `status` | `actual` \| `planned` | default `actual` |
| `start_date`, `end_date` | `YYYY-MM-DD` | only needed for a trip with no segments |
| `destination_country` | ISO 3166-1 alpha-2 | e.g. `FI` |
| `purpose`, `notes` | text | |
| `confidence` | `verified` \| `probable` \| `partial` \| `needs_review` | default `verified` |
| `segments` | list of SEGMENT (≤ 40) | |
| `connections` | list of CONNECTION | layovers between two segments of this trip |
| `border_events` | list of EVENT | where immigration actually happened |
| `evidence` | list of EVIDENCE | references only (no files) |

## SEGMENT

| Field | Type | Notes |
|---|---|---|
| `ref` | text ≤ 40 | needed if a connection, event or evidence refers to it |
| `kind` | `flight` `train` `ferry` `bus` `car` `walk` `other` | default `flight` |
| `status` | `actual` \| `planned` \| `cancelled` | default `actual` |
| `origin`, `destination` | IATA code (3 capitals) | airports; optional for an old flight known only by number |
| `origin_place`, `destination_place` | PLACE | non-airport ends (stations, ports, crossings) |
| `departure` | POINT | **required**, at least `date` |
| `arrival`, `actual_departure`, `actual_arrival` | POINT | optional |
| `flight` | FLIGHT | optional |
| `confidence`, `notes` | as for trips | |

POINT: `{"date": "YYYY-MM-DD", "time": "HH:MM"}`. The time is **local at that end** (no zone: it comes from the airport).

PLACE: `{"name", "kind": "station|port|crossing|city|other", "country": "FR", "tz": "Europe/Paris", "lat", "lon"}`
(name, country and tz required). An existing place with the same name and country is reused.

FLIGHT (all optional, text ≤ 40): `number` (e.g. `AY1332`), `airline`, `operating_number`, `operating_airline`,
`aircraft`, `registration`, `seat`, `cabin` (`economy|premium_economy|business|first|other`), `terminal_departure`,
`gate_departure`, `terminal_arrival`, `gate_arrival`, `booking_reference`, `ticket_number`.

## CONNECTION

`{"after": "<segment ref>", "before": "<segment ref>", "passed_immigration": "yes|no|unknown", "left_airport": "yes|no|unknown", "overnight": "yes|no|unknown", "notes", "confidence"}`.
`unknown` is a real answer: it's kept as unknown and shown as needing review.

## EVENT

`{"kind": "entry|exit|none", "date": "YYYY-MM-DD", "time": "HH:MM", "airport": "HEL", "country": "FI", "segment": "<ref>", "side": "departure|arrival", "status", "confidence", "notes"}`.
An event linked to a segment side replaces the crossing Fly would derive there (`none` = no crossing). An event with
no segment (a land crossing, or a stay known only by its dates) needs an airport, a place or at least a country.

## EVIDENCE

`{"kind": "booking_email|boarding_pass|screenshot|pdf|passport_stamp|ees_check|calendar|spreadsheet|memory|note|other", "title", "reference", "notes", "links": ["trip", "<segment ref>"]}`.

## Checks after the schema

The whole bundle is applied in a transaction that is **rolled back** to find: field errors from the normal validation
(the same as the forms use), arrival before departure once zones are applied, possible duplicates (same flight number
and date, or same route and date), overlapping journeys, new review items (unknown layovers), and the Schengen effect
("+12 Schengen days ..."). Approval re-runs the same services for real, with `source = ai` or `import`. Possible
duplicates need an explicit "approve anyway". The submitted payload is immutable (a trigger refuses changes), edits are
stored beside it, and decisions are final.

Example: `GET /fly/api/schema` returns one.
