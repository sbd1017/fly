# The Schengen calculation

This calculation is the most important code in Fly. It lives in `fly/schengen/engine.py` (the arithmetic) and
`fly/presence.py` (from travel records to stays). Neither touches the database or the UI.

## The rule (checked against official sources on 19 Oct 2026)

| | Source |
|---|---|
| Short stays of **no more than 90 days in any 180-day period**, "which entails considering the 180-day period preceding each day of stay" | Regulation (EU) 2016/399 (Schengen Borders Code), Art. 6(1); consolidated text 02016R0399-20240710 on EUR-Lex |
| The 90/180 period is calculated **as one period for all the states operating the EES**, and separately for each state that doesn't | Art. 6(1a), added with the EES |
| **The date of entry is the first day of stay and the date of exit is the last**: both count | Art. 6(2) |
| Stays under a **residence permit or long-stay visa are not counted** | Art. 6(2); the Commission's short-stay calculator page says the same |
| Bulgaria and Romania: acquis in full, air and sea checks lifted **31 Mar 2024**; land checks lifted **1 Jan 2025** | Council Decisions (EU) 2024/210 and 2024/3212 |
| Croatia: member from **1 Jan 2023** | Council Decision (EU) 2022/2451 |
| Cyprus: EU but not yet Schengen, and doesn't operate the EES (the government expects 2027) | Commission Schengen page; Cyprus government statements, Oct 2026 |
| EES fully operational since **10 Apr 2026**. The official "Check how long you can stay" tool **ignores any stay that began before 10 Apr 2026** | travel-europe.europa.eu/en/ees/check-how-long-you-can-stay |
| Before **18 Oct 2013** the rule read "3 months in a 6-month period from the date of first entry" | Regulation (EU) No 610/2013 |

When a rule changes, update `fly/data/zones.csv` (membership dates) or the engine and its `ENGINE_VERSION`, update the
table above and `RULES` in `fly/web.py`, and add tests. Never edit history to make a number come out right.

## Definitions the engine uses

* **Window for day D** = D and the 179 days before it: `[D − 179, D]`, always 180 calendar days (leap years included).
* **Days used on D** = counted days in D's window.
* A day **stops counting** on `day + 180`. "Days returning" lists those dates.
* **Compliant** = every counted day's window holds at most 90 days. A violation is any day with 91 or more.
* **Max stay from E** = the longest run of consecutive days E, E+1, … that can be added while every day stays compliant,
  including days already in the ledger after E (a later planned trip can limit an earlier one). It is never more than 90.
* **Latest compliant departure** (inside now) = today plus the largest number of further days that keeps every day compliant.
* **Earliest start for N days** = the first date from a given day whose max stay is at least N.

The engine stores nothing. Every page recomputes from records. `days_remaining` is never stored anywhere.

## From records to stays (`presence.derive`)

1. **Recorded border events win.** A `border_events` row linked to a segment side replaces what would be derived there.
   `kind = 'none'` records that no crossing happened. Standalone events (land crossings, spreadsheet dates) are used as they are.
2. Each end of a journey is in or out of the zone **according to membership on that local date** (`zone_memberships`,
   effective-dated; `valid_to` is the first day outside). There is no timeless `schengen = true`.
3. outside → inside: an **entry on the arrival's local date** at the arrival point. inside → outside: an **exit on the
   departure's local date**. inside → inside: internal, no border. outside → outside: not a Schengen movement.
4. **Hub connections between two outside legs** (LHR → FRA → TGD). There is an entry and an exit at the hub only if
   immigration was passed. If `passed_immigration = unknown`, or no layover was recorded for a same-day or next-day
   connection, the hub days become an **uncertain stay** plus a review item. Unknown is never turned into "no".
5. A recorded event marked `needs_review` or `partial` makes its stay uncertain; `verified` and `probable` are certain.
6. Actual and planned crossings are paired in one sequence. A stay with an actual entry and a planned exit (inside now,
   flight home booked) is split: actual up to today, planned from tomorrow.
7. A trip with dates and a destination but no journeys or events (a planned "Portugal 1 to 22 Dec") is a stay when the
   destination is in the zone on its start date.
8. Inconsistencies (two entries in a row, an exit with no entry, a future date marked actual) become review items. The
   stay is still built conservatively from what is there.
9. **Stays the journeys contradict** become review items (`stay_conflict`, naming both records): a journey end outside
   the zone on its own date, or a transit through a zone hub between two outside legs, strictly between a stay's entry
   and exit (or after an entry with no exit). This catches a stay recorded only as dates (a spreadsheet row) that
   flights show you were not on. Nothing counted changes; you decide which record is wrong. The import dry run
   shows the same item as a warning.

## Local dates and time zones

Times are stored as local wall time plus the IANA zone of the airport or place. UTC is derived from them for ordering
and durations (`timeutil.to_utc`). Border days always use the **local calendar date at the border**: a 22:30 departure
from London arriving in Helsinki at 03:20 is an entry on the Helsinki date. A gap or ambiguous wall time (DST
changes) resolves to its first occurrence.

## Uncertainty

Every query can run with uncertain days left out ("low") or counted ("high"). When the two differ, the UI shows a range
("42–44 / 90") and says why. The planner counts uncertain days, to stay on the safe side.

## Exemptions and profile

`profile_periods` holds only what the rule needs: periods when the short-stay rule applies, and periods under a
residence permit, a long-stay visa or free movement (those days are excluded). Nationality decides whether the rule
applies at all (EU, EEA and Swiss citizens are not subject to it). Until a nationality or an "applies" period is set,
the status panel asks for it instead of showing a number.

## Reconciliation with the EES

There is no public API and Fly never contacts official services. You check the official tool by hand and record
the answer on the Rules & checks page. Fly stores what it calculated for the same question then, so a match or a mismatch
can be shown later. A mismatch on a check before 7 Oct 2026 may be explained by the EES tool ignoring stays that began
before 10 Apr 2026.

## Tests

`tests/test_schengen_engine.py` covers: a single trip, several trips, exactly 90 and day 91, the 180-day boundary
(including leap years), days leaving the window, no six-month reset, rolling re-entry, max stay with days returning
during the stay, latest departure while inside, same-day entry and exit, same-day exit and re-entry, New Year, uncertain
ranges, planned versus actual, planned trips constraining each other, residence-permit exclusion, the pre-2013 flag,
changes to old records, and a randomised cross-check against a deliberately naive implementation.

`tests/test_presence.py` covers internal flights, external entry through a hub, airside, landside and unknown transits,
a missing layover record, arrivals after local midnight, accession dates (Croatia 2023, Bulgaria 2024), Cyprus, recorded
overrides, spreadsheet-style events, planned trips, a planned flight home while inside, unpaired crossings, trains,
cancelled journeys, day-by-day locations, and recorded stays contradicted by journeys (flagged, never recounted).
