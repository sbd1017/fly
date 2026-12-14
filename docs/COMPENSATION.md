# Flight-disruption compensation (EU261 / UK261)

Fly flags past and future flights that may qualify for compensation, says what it still needs to decide, and writes
a claim letter you can copy. It is **guidance, not legal advice**: the airline, an ADR body or a court decides.
Fly never sends anything and makes no network requests.

Code: `fly/compensation/engine.py` (the rules, pure and effective-dated), `journeys.py` (records → journeys),
`letter.py`, `present.py`; reads and audited writes in `fly/services.py`; API in `fly/web.py`; the page is
`fly/static/app/views/compensation.js` (Travel → Compensation, `/fly/compensation`). Tests: `tests/test_compensation.py`
(engine) and `tests/test_compensation_web.py` (API).

## Rules that must not be broken

1. **Eligibility is derived, never stored.** Regime, delay, band, amount, outcome and deadlines are recomputed on every
   request. Only your facts (`disruptions`) and actions (`claims`) are stored.
2. **Unknown stays unknown.** A missing time, carrier, cancellation notice date or booking link gives "needs
   information", never "not eligible".
3. **Rules have dates.** Each journey is judged by the rule sets in force on its scheduled departure date and by the
   territory and carrier rows valid on that date. A rule change is a new rule set (and a new `RULES_VERSION`), never an
   edit of an old one.
4. **Official sources only** (EUR-Lex, the Commission, legislation.gov.uk, the CAA, national statute databases).
5. **Every write through `services.py`** with an audit row; schema changes as new numbered migrations (`0002_compensation.sql`).

## The rules (checked against official sources on 20 Oct 2026)

### Which rule set applies

| Rule set | Applies to journeys departing | Source |
|---|---|---|
| EU261-2004 | 17 Feb 2005 to 22 Oct 2027 | Regulation (EC) No 261/2004, Art. 19 (CELEX 32004R0261) |
| EU261-2027 | from **23 Oct 2027** | Regulation (EU) 2026/2202 of 16 Sep 2026, OJ L 2.10.2026, Art. 3: in force on the twentieth day after publication; "It shall apply from 23 October 2027" |
| UK261 | from 1 Jan 2021 | Regulation (EC) No 261/2004 as retained in UK law, amended by S.I. 2019/278 at the end of the transition period (legislation.gov.uk/eur/2004/261) |

**The EU revision has been adopted.** Procedure 2013/0072(COD): Council first-reading position 29 Sep 2025; Parliament
second reading 21 Jan 2026; Council rejected Parliament's amendments 24 Mar 2026; conciliation 20 Apr and 2 Jun 2026,
joint text approved 15 Jun 2026 (PE-CONS 39/26); Parliament third reading 7 Jul 2026 (P10_TA(2026)0238);
Council third reading 13 Jul 2026; signed 16 Sep 2026; published as **Regulation (EU) 2026/2202**, OJ L 2 Oct 2026
(sources: Council information note ST 11801/26; Legislative Observatory procedure file; EUR-Lex ELI
`http://data.europa.eu/eli/reg/2026/2202/oj`).

What it changes, as far as Fly's checks go (final text on EUR-Lex):

* **Thresholds and amounts unchanged**: compensation for "a delay at arrival exceeding three hours" (new Art. 6(4),
  6b(3)); EUR 250 / 400 / 600 with the same 1,500 km and 3,500 km bands and the intra-EU rule (new Art. 7(1)).
* **"Exceeding three hours"**: exactly 3 h 00 min no longer qualifies (the Court's test was "3 hours or more").
* **Time of arrival = on-block** ("the aircraft reaches the arrival stand and its parking brakes are engaged", new
  Art. 2(x)), replacing the Court's "a door opens" (C-452/13 Germanwings).
* **Delay at arrival** is measured from the arrival time on the ticket as issued at booking, unless the flight was
  rescheduled at least 14 days before departure (new Art. 2(o)).
* **Missed connections** (new Art. 6b): delay counted at the final destination against the original ticket.
* **Cancellations**: no compensation if told at least 14 days before, or if told later and rerouted to leave no more
  than 1 h early and arrive less than 2 h late (one window, replacing the 2-week / 7-day ladder; new Art. 5).
* **Halving (new Art. 7(2))** only for band c (over 3,500 km, not intra-EU) when arrival is at most 4 h late.
* **Complaints to the airline within 12 months** of the flight, or 3 months after asking for compensation if later
  (new Art. 15a(2)); airlines must send compensation information within 96 hours (new Art. 7(4)).
* There is **no transitional provision**. Fly applies the new rules to journeys scheduled to depart on or after
  23 Oct 2027 and labels that as its reading.

### Where each regulation applies (scope)

The whole journey (one booking, possibly several flights) is judged by its **first departure and final destination**
(EU: C-537/17 Wegener; Commission Interpretative Guidelines C/2024/5687, 2.1.2; UK261: Art. 3(1A), inserted by
S.I. 2023/1370: "a flight comprised of more than one leg shall be treated as a whole, if it was booked as a single
unit, and as departing from the point of departure of the first leg").

| Regime | Covered | Source |
|---|---|---|
| EU261 | departing from the territory of a Member State: any airline | Art. 3(1)(a) |
| EU261 | from a third country into a Member State on a **Community (Union) carrier**, unless compensated there | Art. 3(1)(b) |
| UK261 | departing from the UK: any airline | UK261 Art. 3(1)(a) |
| UK261 | into the UK on a **UK or EU** airline | UK261 Art. 3(1)(b)(i) |
| UK261 | into the EU on a **UK** airline | UK261 Art. 3(1)(b)(ii) |

Territory with dates (`fly/data/comp_territories.csv` plus the EU rows of `zones.csv`):

* EU members from accession (and never before 17 Feb 2005).
* Iceland, Liechtenstein, Norway from 17 Feb 2005: EEA Joint Committee Decision No 171/2004 (EFTA EEA-Lex 32004R0261).
* Switzerland: listed in the Annex to the EU–Switzerland Air Transport Agreement (consolidated 1 Nov 2024). Fly uses
  1 Dec 2006 (Decision No 1/2006 in force); **that start date is not confirmed** from the decision text.
* The UK inside EU261 until 31 Dec 2020 (Withdrawal Agreement Art. 127); UK261 from 1 Jan 2021.
* French outermost regions with their own codes (GP, GF, MQ, RE; YT from 1 Jan 2014). Canary Islands, Madeira and the
  Azores are inside ES/PT. Not covered by Fly: Saint-Martin (MF), the Crown Dependencies, Gibraltar.

**Carriers** (`fly/data/carriers.csv`): the state that licensed each airline decides "Community/Union carrier" (EU,
EEA and Swiss licences for EU261) and "UK air carrier" (CAA licence). UK261 Art. 2(c) defines a Community carrier as
one licensed by a Member State, so EEA and Swiss airlines are left **unknown** for UK261 inbound flights. The list is
written from general knowledge and **not yet checked against the official registers**; on any flight you can
record the licensing state instead. If only the marketing flight number is known, the airline in it is assumed to
operate the flight and the page says so.

### Delay, cancellation, denied boarding

* **Delay**: compensation when the passenger reaches the **final destination** 3 hours or more late (EU261-2004:
  C-402/07 and C-432/07 Sturgeon, C-581/10 Nelson; UK261 Art. 6(3) "a delay of three hours or more in reaching the
  final destination"); more than 3 hours under EU261-2027. Connections and rerouting count at the final destination
  (C-11/11 Folkerts). Arrival = a door opens (C-452/13 Germanwings; UK261 Art. 2(n) "the time passengers are
  permitted to exit the aircraft"); on-block from 23 Oct 2027.
* **Cancellation** (`segments.status = 'cancelled'`), 2004 and UK261 ladder (Art. 5(1)(c)): no compensation if told at
  least two weeks before; told 7–14 days before and rerouted to leave at most 2 h early and arrive less than 4 h late;
  told less than 7 days before and rerouted at most 1 h early, less than 2 h late. Fly counts calendar days from the
  date told to the scheduled departure date and flags exactly 14 days.
* **Denied boarding** against one's will (Art. 4(3)): compensation, unless the passenger volunteered.
* **Extraordinary circumstances**: recorded as what the airline says, never decided by Fly. The airline must prove the
  event and that it was unavoidable with all reasonable measures (Art. 5(3); Commission guidelines). Technical faults
  are usually not extraordinary (C-549/07 Wallentin-Hermann); strikes by the airline's own staff are not (C-28/20 Airhelp).

### Amounts and distance

Distance = great circle from the first departure to the final destination (Art. 7(4); C-559/16 Bossen), not the sum of
legs. Bands: ≤ 1,500 km; > 1,500 to ≤ 3,500 km; > 3,500 km. Within 0.5% of a boundary the page warns that the
airline's figure may differ.

| | ≤ 1,500 km | 1,500–3,500 km, or **intra-EU over 1,500 km** | > 3,500 km |
|---|---|---|---|
| EU261 (both rule sets) | EUR 250 | EUR 400 | EUR 600 (may be halved to 300 if 3–4 h late) |
| UK261 | GBP 220 | GBP 350 (no intra-EU rule) | GBP 520 (GBP 260 if 3–4 h late, CAA) |

Rerouting after a cancellation or denied boarding (Art. 7(2)): the airline may halve the amount when the rerouted
arrival is within 2 / 3 / 4 h by band (2004 and UK261), or within 4 h for band c only (2027).

Where both EU261 and UK261 cover a journey (UK–EU flights on EU or UK airlines), Fly shows both and says to claim
under one only (EU261 Art. 3(1)(b): not if compensated under the other country's law).

### Time limits (guidance)

There is no EU-wide limit; national limitation rules apply (C-139/11 Cuadrench Moré; Your Europe). Fly shows the
rules it has for the departure and destination countries and the airline's licensing state:

| Where | Limit | Source |
|---|---|---|
| England and Wales | 6 years | UK261 Art. 3(9) (S.I. 2023/1370): "determined in accordance with section 9 of the Limitation Act 1980" |
| Scotland | 5 years | CAA guidance |
| Finland | 3 years | Act on the Limitation of Debts 728/2003, s. 4 (Fly counts from the flight date, the cautious reading) |
| Germany | 3 years from the end of the year | BGB ss. 195, 199(1) |
| Elsewhere | "Set by that country's law" | |
| EU261-2027 journeys | complaint to the airline within 12 months | new Art. 15a(2) |

Escalation (shown on the page): UK261, the airline's ADR scheme or the CAA's PACT after 8 weeks; EU261, the national
enforcement body of the departure country (of arrival for flights into the EU), per the Commission guidelines.

## Model

| Table | What | Who writes |
|---|---|---|
| `comp_territories` | EU261/UK261 territory with dates and legal basis | reference CSV, reloaded at start |
| `carriers` | airline IATA code → licensing state, with dates | reference CSV (`custom = 1` for rows added by hand) |
| `connections.single_booking` | yes / no / unknown: were two connected flights one booking? | you |
| `disruptions` (1:1 segment) | disrupted, denied boarding, volunteered, date told of cancellation, rerouting times, airline's reason, extraordinary claimed, licensing state override, notes | you |
| `claims` | regime, status (claimed / paid / rejected / withdrawn), dates, sent to, reference, amounts, notes | you |

Scheduled and actual times stay on `segments` (`arr_*` scheduled, `actual_arr_*` doors open). An actual arrival time
before the schedule with no actual date is not guessed to be the next day: Fly asks for the date.

**Journeys** (`journeys.build`): flights joined by a layover answered "one booking", or carrying the same booking
reference (marked "inferred"), or consecutive at the same airport within 24 h with the same reference. A layover with
no answer and no shared reference stays joined and is listed as missing information.

**Status** shown per journey: the claim status you entered, if any (claimed / paid / rejected / not pursuing), else
the derived one: **possible** (a regime applies and compensation looks due), **needs information**, **not eligible**,
or **upcoming** (shows what would be due if disrupted).

API: `GET /api/compensation`, `GET /api/compensation/{segment_id}` (with letters), `GET /api/compensation/rules`,
`POST /api/disruptions/{segment_id}`, `POST /api/connections/booking`, `POST /api/claims`, `POST /api/claims/{id}`,
`POST /api/claims/{id}/delete`. Disruptions and claims are in the full JSON backup.

## Where actual arrival times come from

Fly makes no network requests, so scheduled and actual times are whatever you enter. Notes from looking at the
options in October 2026:

* **The airline** is the best source. The Commission's guidelines say the operating carrier should record the time of
  arrival and provide it free of charge to passengers on request (Interpretative Guidelines C/2024/5687).
* **Booking emails** have the flight numbers, operating carrier and scheduled times.
* **OpenSky Network** times are the first and last ADS-B positions received, not gate or doors-open times. Its terms
  allow non-profit research and education only, and any use in a product or automated system needs their written
  agreement, so Fly doesn't use it.
* **Commercial APIs**: the free tiers of FlightAware AeroAPI and Aviationstack have no history. AeroDataBox's free
  tier goes back 365 days, but its times are scheduled, revised or runway times rather than doors-open, and its terms
  would need checking first.

## Sources

* Regulation (EC) No 261/2004: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32004R0261
* Regulation (EU) 2026/2202: http://data.europa.eu/eli/reg/2026/2202/oj ; procedure 2013/0072(COD):
  https://oeil.europarl.europa.eu/oeil/en/procedure-file?reference=2013/0072(COD) ; Council ST 11801/26 and PE-CONS 39/26
  (data.consilium.europa.eu)
* Commission Interpretative Guidelines: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:52024XC05687
* Your Europe, air passenger rights: https://europa.eu/youreurope/citizens/travel/passenger-rights/air/index_en.htm
* UK261: https://www.legislation.gov.uk/eur/2004/261 (Arts 2, 3, 6, 7); S.I. 2023/1370; S.I. 2019/278
* CAA delays: https://www.caa.co.uk/passengers-and-public/resolving-travel-problems/delays-and-cancellations/delays/ ;
  how the CAA can help (time limits): https://www.caa.co.uk/passengers-and-public/resolving-travel-problems/how-the-caa-can-help/how-the-caa-can-help/
* EEA: https://www.efta.int/eea-lex/32004r0261 ; EU–Switzerland agreement:
  https://eur-lex.europa.eu/eli/agree_internation/2002/309(2)/2024-11-01/eng
* Finland: https://www.finlex.fi/en/legislation/translations/2003/eng/728 ; Germany:
  https://www.gesetze-im-internet.de/englisch_bgb/englisch_bgb.html
* OpenSky: https://openskynetwork.github.io/opensky-api/rest.html ; https://openskynetwork.github.io/opensky-api/python.html ;
  https://opensky-network.org/about/terms-of-use
* FlightAware AeroAPI: https://www.flightaware.com/commercial/aeroapi/ ; Aviationstack: https://aviationstack.com/pricing ;
  AeroDataBox: https://aerodatabox.com/pricing/

Court of Justice cases are cited as listed in the Commission guidelines: C-402/07 and C-432/07 Sturgeon, C-581/10
Nelson, C-452/13 Germanwings, C-11/11 Folkerts, C-559/16 Bossen, C-537/17 Wegener, C-139/11 Cuadrench Moré,
C-549/07 Wallentin-Hermann, C-28/20 Airhelp.
