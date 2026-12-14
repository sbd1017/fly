"""From Fly records (plain dicts) to journeys: one booking, one or more connected flights.

Pure: no database. services.compensation_* reads the rows and calls build(). Two flights are one journey when the
user said so on the layover (connections.single_booking = 'yes'), or, unless they said no, when both carry the
same booking reference (marked "inferred"). A recorded layover with no answer and no shared reference stays one
journey marked "unknown" and is listed as missing information; it is never silently split or joined.
"""
from __future__ import annotations

from datetime import date, timedelta

from .. import timeutil
from .engine import Disruption, Journey, Leg, Missing, UNKNOWN

MAX_CONNECTION = timedelta(hours=24)


def build(segs: list[dict], connections: list[dict], disruptions: dict[int, dict]) -> list[tuple[Journey, list[Missing]]]:
    """segs: services.segments() rows (any kind; only flights are used), in time order."""
    flights = [s for s in segs if s["kind"] == "flight"]
    by_id = {s["id"]: s for s in flights}
    link: dict[int, tuple[int, str]] = {}           # in segment -> (out segment, 'yes' | 'inferred' | 'unknown')
    for c in connections:
        a, b = by_id.get(c["in_segment_id"]), by_id.get(c["out_segment_id"])
        if not a or not b:
            continue
        answer = c.get("single_booking") or UNKNOWN
        if answer == "no":
            continue
        if answer == "yes":
            link[a["id"]] = (b["id"], "yes")
        elif _same_ref(a, b) is True:
            link[a["id"]] = (b["id"], "inferred")
        elif _same_ref(a, b) is False:
            continue
        else:
            link[a["id"]] = (b["id"], UNKNOWN)
    # Consecutive flights with no layover recorded but the same booking reference, at the same airport, within 24 h.
    answered_no = {c["in_segment_id"] for c in connections if c.get("single_booking") == "no"}
    for a, b in zip(flights, flights[1:]):
        if a["id"] in link or a["id"] in answered_no or b["id"] in {v[0] for v in link.values()}:
            continue
        if a["dest_airport"] and a["dest_airport"] == b["origin_airport"] and _same_ref(a, b) is True \
                and _gap_ok(a, b):
            link[a["id"]] = (b["id"], "inferred")
    targets = {v[0] for v in link.values()}
    out = []
    for s in flights:
        if s["id"] in targets:
            continue
        chain, links = [s], []
        seen = {s["id"]}
        while chain[-1]["id"] in link:
            nxt, how = link[chain[-1]["id"]]
            if nxt in seen:
                break
            seen.add(nxt)
            chain.append(by_id[nxt])
            links.append(how)
        out.append(_journey(chain, links, disruptions))
    out.sort(key=lambda jm: (jm[0].first.dep_date, jm[0].first.segment_id))
    return out


def _same_ref(a: dict, b: dict):
    ra, rb = (a.get("booking_reference") or "").strip().upper(), (b.get("booking_reference") or "").strip().upper()
    if ra and rb:
        return ra == rb
    return None


def _gap_ok(a: dict, b: dict) -> bool:
    t1 = timeutil.parse_utc(a.get("arr_utc")) or timeutil.parse_utc(timeutil.to_utc(a.get("arr_date") or a["dep_date"], "23:59", a.get("arr_tz")))
    t2 = timeutil.parse_utc(b.get("dep_utc"))
    if t1 and t2:
        return timedelta(0) <= t2 - t1 <= MAX_CONNECTION
    return a.get("arr_date") in (b["dep_date"], None) or a["dep_date"] == b["dep_date"]


def _journey(chain: list[dict], links: list[str], disruptions: dict[int, dict]) -> tuple[Journey, list[Missing]]:
    final_tz = chain[-1].get("arr_tz")
    missing: list[Missing] = []
    legs = []
    for s in chain:
        sched_arr_day = s.get("arr_date") or s["dep_date"]
        sched_arr = timeutil.to_utc(sched_arr_day, s.get("arr_time"), s.get("arr_tz"))
        actual = None
        if s.get("actual_arr_time"):
            actual = timeutil.to_utc(s.get("actual_arr_date") or sched_arr_day, s["actual_arr_time"], s.get("arr_tz"))
            late = timeutil.minutes_between(sched_arr, actual)
            if not s.get("actual_arr_date") and late is not None and late < -60:
                # 00:40 against a 23:30 schedule is probably the next day, but Fly doesn't guess: ask.
                actual = None
                missing.append(Missing("actual_arrival_date", f"Actual arrival date at {s['dest_airport']} "
                                       f"(the time {s['actual_arr_time']} is before the schedule)", s["id"]))
        operating = s.get("operating_airline_iata")
        marketing = s.get("airline_iata")
        dz = disruptions.get(s["id"])
        legs.append(Leg(
            segment_id=s["id"], origin=s.get("origin_airport"), dest=s.get("dest_airport"),
            origin_country=s.get("origin_country"), dest_country=s.get("dest_country"),
            dep_date=date.fromisoformat(s["dep_date"]), status=s["status"],
            sched_dep_utc=timeutil.to_utc(s["dep_date"], s.get("dep_time"), s.get("dep_tz")),
            sched_arr_utc=sched_arr, actual_arr_utc=actual, arr_tz=s.get("arr_tz"),
            origin_lat=s.get("origin_lat"), origin_lon=s.get("origin_lon"),
            dest_lat=s.get("dest_lat"), dest_lon=s.get("dest_lon"),
            flight_number=s.get("operating_flight_number") or s.get("flight_number"),
            carrier=operating or marketing, carrier_assumed=bool(marketing and not operating),
            booking_reference=s.get("booking_reference"),
            disruption=_disruption(dz, s, final_tz) if dz else None))
    return Journey(legs, links), missing


def _disruption(r: dict, seg: dict, final_tz: str | None) -> Disruption:
    return Disruption(
        disrupted=r.get("disrupted") or UNKNOWN, denied_boarding=r.get("denied_boarding") or UNKNOWN,
        volunteered=r.get("volunteered") or UNKNOWN,
        notified_on=date.fromisoformat(r["notified_on"]) if r.get("notified_on") else None,
        rerouted=r.get("rerouted") or UNKNOWN,
        reroute_dep_utc=timeutil.to_utc(r.get("reroute_dep_date"), r.get("reroute_dep_time"), seg.get("dep_tz")),
        reroute_arr_utc=timeutil.to_utc(r.get("reroute_arr_date"), r.get("reroute_arr_time"), final_tz),
        extraordinary_claimed=r.get("extraordinary_claimed") or UNKNOWN, airline_reason=r.get("airline_reason"),
        carrier_licence_country=r.get("carrier_licence_country"))
