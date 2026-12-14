"""From travel records to stays in the Schengen zone (and to where you were on each day).

Pure functions over plain dicts, so they can be tested without a database. The service layer loads rows and
calls ``derive``.

Rules, in order:
1. A recorded border event linked to a segment side replaces what would be derived there ('none' means no
   crossing happened there). Standalone recorded events (land crossings, a stay recorded only as entry/exit
   dates) are used as they are.
2. Each end of a segment is classified by the membership dates on that local date: the country of the airport
   or place is either in the zone or not *on that day*.
3. outside -> inside is an entry on the arrival's local date, at the arrival point;
   inside -> outside is an exit on the departure's local date, at the departure point;
   inside -> inside is internal (no border); outside -> outside is not a Schengen movement.
4. A connection inside the zone between two non-zone segments (LHR -> FRA -> TGD) is a transit. It creates
   an entry and an exit only if immigration was passed. If that is unknown, the days are an *uncertain* stay
   and a review item, never a guess.
5. Planned records produce planned stays. A planned trip with dates and a destination but no segments is a
   stay for those dates when the destination is in the zone on them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .schengen import Stay

ZONE = "SCHENGEN"


@dataclass
class Crossing:
    kind: str                    # 'entry' | 'exit'
    day: date
    where: str                   # 'HEL', or a place name
    country: str | None
    certain: bool
    planned: bool
    trip_id: int | None
    segment_id: int | None
    reason: str
    recorded: bool = False       # from border_events rather than derived
    event_id: int | None = None
    transit: bool = False        # the entry/exit pair of a zone hub between two outside legs


@dataclass
class Review:
    kind: str                    # 'unknown_transit' | 'unpaired_entry' | 'unpaired_exit' | 'missing_place' | ...
    message: str
    trip_id: int | None = None
    segment_id: int | None = None
    connection_id: int | None = None
    day: str | None = None
    related_trip_id: int | None = None   # a second trip the item is about (stay_conflict: the journeys' trip)


@dataclass
class Derived:
    stays: list[Stay] = field(default_factory=list)
    crossings: list[Crossing] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)


class Membership:
    """Zone membership with effective dates. rows: (zone, country, valid_from, valid_to-exclusive or None)."""

    def __init__(self, rows):
        self.by: dict[tuple[str, str], list[tuple[date, date | None]]] = {}
        for zone, country, a, b in rows:
            self.by.setdefault((zone, country), []).append(
                (_d(a), _d(b) if b else None))

    def member(self, country: str | None, day: date, zone: str = ZONE) -> bool:
        if not country:
            return False
        for a, b in self.by.get((zone, country), ()):
            if a <= day and (b is None or day < b):
                return True
        return False


def _fmt(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _d(s) -> date:
    return s if isinstance(s, date) else date.fromisoformat(s)


def _end(seg: dict, side: str) -> tuple[str | None, str | None]:
    """(label, country) of one end of a segment."""
    if side == "departure":
        return seg.get("origin_label"), seg.get("origin_country")
    return seg.get("dest_label"), seg.get("dest_country")


def _dep_day(seg) -> date:
    return _d(seg.get("actual_dep_date") or seg["dep_date"])


def _arr_day(seg) -> date | None:
    v = seg.get("actual_arr_date") or seg.get("arr_date")
    return _d(v) if v else None


def derive(segments: list[dict], connections: list[dict], events: list[dict], trips: list[dict],
           membership: Membership, today: date) -> Derived:
    """segments: dicts with id, trip_id, kind, status, dep_date, arr_date (+actual_*), origin_label, dest_label,
    origin_country, dest_country, sort key 'order' (UTC departure or date+time).
    connections: in_segment_id, out_segment_id, passed_immigration ('yes'|'no'|'unknown'), id.
    events: border_events rows (zone SCHENGEN). trips: id, status, start_date, end_date, destination_country, name.
    """
    out = Derived()
    trip_names = {t["id"]: t.get("name") or f"Trip {t['id']}" for t in trips}
    by_side = {(e["segment_id"], e["segment_side"]): e for e in events if e.get("segment_id")}
    standalone = [e for e in events if not e.get("segment_id")]
    conn_by_in = {c["in_segment_id"]: c for c in connections}
    seg_by_id = {s["id"]: s for s in segments}
    live = [s for s in segments if s.get("status") != "cancelled"]
    live.sort(key=lambda s: (s.get("order") or s["dep_date"], s["id"]))

    # Transit handling: a zone hub between two non-zone legs.
    transit_out: set[int] = set()       # out-segment ids whose departure is part of a transit decision
    transit_in: set[int] = set()
    for c in connections:
        a, b = seg_by_id.get(c["in_segment_id"]), seg_by_id.get(c["out_segment_id"])
        if not a or not b or a.get("status") == "cancelled" or b.get("status") == "cancelled":
            continue
        arr = _arr_day(a) or _dep_day(a)
        dep = _dep_day(b)
        hub_in = membership.member(a.get("dest_country"), arr)
        from_in = membership.member(a.get("origin_country"), _dep_day(a))
        to_in = membership.member(b.get("dest_country"), _arr_day(b) or dep)
        if not hub_in or from_in or to_in:
            continue                    # not a zone hub between two outside legs
        if (a["id"], "arrival") in by_side or (b["id"], "departure") in by_side:
            continue                    # recorded events decide
        transit_in.add(a["id"])
        transit_out.add(b["id"])
        planned = a.get("status") == "planned" or b.get("status") == "planned"
        hub = a.get("dest_label") or "?"
        answer = c.get("passed_immigration", "unknown")
        if answer == "no":
            continue                    # airside transit: no entry
        certain = answer == "yes"
        why = (f"Passed immigration at {hub} while connecting" if certain
               else f"Connection at {hub}: whether immigration was passed is unknown")
        out.crossings.append(Crossing("entry", arr, hub, a.get("dest_country"), certain, planned, a.get("trip_id"),
                                      a["id"], why, transit=True))
        out.crossings.append(Crossing("exit", dep, hub, b.get("origin_country"), certain, planned, b.get("trip_id"),
                                      b["id"], why, transit=True))
        if not certain:
            out.reviews.append(Review("unknown_transit",
                                      f"Did you pass immigration at {hub} on {_fmt(arr)}? It may add "
                                      f"{(dep - arr).days + 1} Schengen day{'s' if dep != arr else ''}.",
                                      a.get("trip_id"), a["id"], c.get("id"), arr.isoformat()))

    # Hub between two outside legs with no connection row at all: flag it, count nothing certain.
    for prev, nxt in zip(live, live[1:]):
        if prev["id"] in transit_in or prev["id"] in conn_by_in:
            continue
        if prev.get("dest_label") != nxt.get("origin_label") or prev.get("trip_id") != nxt.get("trip_id"):
            continue
        arr = _arr_day(prev) or _dep_day(prev)
        # Only a same-day or next-day onward flight looks like a connection. A longer gap is a stay: entry and exit.
        if prev.get("kind") != "flight" or nxt.get("kind") != "flight" or (_dep_day(nxt) - arr).days > 1:
            continue
        if (membership.member(prev.get("dest_country"), arr) and
                not membership.member(prev.get("origin_country"), _dep_day(prev)) and
                not membership.member(nxt.get("dest_country"), _arr_day(nxt) or _dep_day(nxt)) and
                (prev["id"], "arrival") not in by_side and (nxt["id"], "departure") not in by_side):
            transit_in.add(prev["id"])
            transit_out.add(nxt["id"])
            planned = prev.get("status") == "planned" or nxt.get("status") == "planned"
            hub = prev.get("dest_label")
            why = f"Connection at {hub}: whether immigration was passed is unknown (no layover recorded)"
            out.crossings.append(Crossing("entry", arr, hub, prev.get("dest_country"), False, planned,
                                          prev.get("trip_id"), prev["id"], why, transit=True))
            out.crossings.append(Crossing("exit", _dep_day(nxt), hub, nxt.get("origin_country"), False, planned,
                                          nxt.get("trip_id"), nxt["id"], why, transit=True))
            out.reviews.append(Review("unknown_transit", f"Connection at {hub} on {_fmt(arr)}: did you pass "
                                      "immigration?", prev.get("trip_id"), prev["id"], None, arr.isoformat()))

    for s in live:
        planned = s.get("status") == "planned"
        dep_day, arr_day = _dep_day(s), _arr_day(s)
        o_in = membership.member(s.get("origin_country"), dep_day)
        d_in = membership.member(s.get("dest_country"), arr_day or dep_day)
        for side, rec in (("departure", by_side.get((s["id"], "departure"))), ("arrival", by_side.get((s["id"], "arrival")))):
            if rec:
                if rec["kind"] != "none":
                    out.crossings.append(_recorded(rec, trip_names))
                continue
            if side == "departure" and s["id"] in transit_out:
                continue
            if side == "arrival" and s["id"] in transit_in:
                continue
            if side == "departure" and o_in and not d_in and s.get("origin_country") is not None:
                if s.get("dest_country") is None:
                    out.reviews.append(Review("missing_place", "Destination unknown: is this an exit?",
                                              s.get("trip_id"), s["id"], day=dep_day.isoformat()))
                out.crossings.append(Crossing("exit", dep_day, s.get("origin_label") or "?", s.get("origin_country"),
                                              True, planned, s.get("trip_id"), s["id"],
                                              f"Left at {s.get('origin_label')} for {s.get('dest_label') or '?'} "
                                              "(outside Schengen)"))
            if side == "arrival" and d_in and not o_in and s.get("dest_country") is not None:
                if arr_day is None:
                    out.reviews.append(Review("missing_date", "Arrival date missing; the departure date is used",
                                              s.get("trip_id"), s["id"], day=dep_day.isoformat()))
                certain = s.get("origin_country") is not None
                out.crossings.append(Crossing("entry", arr_day or dep_day, s.get("dest_label") or "?",
                                              s.get("dest_country"), certain, planned, s.get("trip_id"), s["id"],
                                              f"Entered at {s.get('dest_label')}, arriving from "
                                              f"{s.get('origin_label') or '?'} (outside Schengen)"))

    for e in standalone:
        if e["kind"] != "none":
            out.crossings.append(_recorded(e, trip_names))

    # Planned trips with only dates and a destination.
    with_segments = {s.get("trip_id") for s in segments}
    with_events = {e.get("trip_id") for e in events}
    for t in trips:
        if t["id"] in with_segments or t["id"] in with_events:
            continue
        if not (t.get("start_date") and t.get("end_date") and t.get("destination_country")):
            continue
        a, b = _d(t["start_date"]), _d(t["end_date"])
        if membership.member(t["destination_country"], a):
            out.stays.append(Stay(a, b, True, t.get("status") == "planned", f"trip:{t['id']}", trip_names[t["id"]],
                                  f"{'Planned' if t.get('status') == 'planned' else 'Recorded'} stay in "
                                  f"{t['destination_country']} {a.isoformat()} to {b.isoformat()}"))

    out.reviews.extend(_conflicts(live, out.crossings, membership, trip_names))
    out.stays.extend(_pair(out.crossings, trip_names, today, out.reviews))
    out.stays.sort(key=lambda s: (s.entry, s.planned))
    return out


def _conflicts(segments: list[dict], crossings: list[Crossing], membership: Membership, trip_names) -> list[Review]:
    """Stays that the journeys contradict, as review items. Nothing counted changes.

    A stay here is an entry and the next exit, transits left out (a stay recorded only as entry/exit dates,
    say from a spreadsheet, never meets the journeys otherwise). It is contradicted when a journey end outside
    the zone on its own date, or a transit through a zone hub between two outside legs, falls strictly between
    the entry and the exit, or after an entry with no exit. One item per stay and contradicting trip.
    """
    spans: list[tuple[Crossing, Crossing | None]] = []
    open_c: Crossing | None = None
    for c in _ordered(sorted((c for c in crossings if not c.transit), key=lambda c: c.day)):
        if c.kind == "entry":
            open_c = c                  # a second entry restarts: 'unpaired_entry' already reports the first
        elif c.kind == "exit" and open_c is not None:
            spans.append((open_c, c))
            open_c = None
    if open_c is not None:
        spans.append((open_c, None))
    if not spans:
        return []

    hits: list[tuple[date, int | None, int | None, str]] = []     # day, trip, segment, what it says
    for s in segments:
        label = f"{s.get('origin_label') or '?'} → {s.get('dest_label') or '?'}"
        dep = _dep_day(s)
        for day, place, country in ((dep, s.get("origin_label"), s.get("origin_country")),
                                    (_arr_day(s) or dep, s.get("dest_label"), s.get("dest_country"))):
            if country and not membership.member(country, day):
                hits.append((day, s.get("trip_id"), s["id"], f"the journey {label} on {_fmt(dep)} puts you at "
                             f"{place or '?'} ({country}, outside Schengen) on {_fmt(day)}"))
    seen_transit = set()
    for c in crossings:
        if c.transit and (c.where, c.day, c.trip_id) not in seen_transit:
            seen_transit.add((c.where, c.day, c.trip_id))
            hits.append((c.day, c.trip_id, c.segment_id, f"the connection at {c.where} on {_fmt(c.day)} is between two "
                         "journeys outside Schengen"))

    out: list[Review] = []
    for a, b in spans:
        inside = sorted((h for h in hits if a.day < h[0] and (b is None or h[0] < b.day)),
                        key=lambda h: (h[0], h[2] or 0))
        by_trip: dict = {}
        for h in inside:
            by_trip.setdefault(h[1], []).append(h)
        for tid, hs in by_trip.items():
            day, _, sid, what = hs[0]
            more = len({h[2] for h in hs}) - 1
            where = f" in {a.country}" if a.country else ""
            stay = (f"from {_fmt(a.day)} to {_fmt(b.day)}" if b else f"since {_fmt(a.day)} (no exit recorded)")
            ends = "; ".join(_end_desc(c) for c in (a, b) if c)
            rec_trip = a.trip_id or (b.trip_id if b else None)
            out.append(Review(
                "stay_conflict",
                f"Your stay{where} {stay} ({ends}) contradicts {trip_names.get(tid, 'another trip') if tid else 'a journey'}"
                f": {what}" + (f", and {more} more journey{'s' if more > 1 else ''}" if more > 0 else "") +
                ". One of the two records is wrong; nothing has been changed.",
                rec_trip, sid, None, day.isoformat(), tid if tid != rec_trip else None))
    return out


def _end_desc(c: Crossing) -> str:
    at = f" at {c.where}" if c.where not in (c.country, "?") else ""
    return f"{c.kind}{at}: {_source(c)}"


def _source(c: Crossing) -> str:
    if c.recorded:
        return "recorded border event" if c.segment_id is None else "recorded on a journey"
    return "from a journey"


def _recorded(e: dict, trip_names) -> Crossing:
    where = e.get("airport") or e.get("place_name") or e.get("country") or "?"
    certain = e.get("confidence") in ("verified", "probable", None)
    return Crossing(e["kind"], _d(e["local_date"]), where, e.get("country"), certain, e.get("status") == "planned",
                    e.get("trip_id"), e.get("segment_id"),
                    f"Recorded {e['kind']} at {where}" + (" (needs review)" if not certain else ""), True, e.get("id"))


def _pair(crossings: list[Crossing], trip_names, today: date, reviews: list[Review]) -> list[Stay]:
    """Turn the ordered entries and exits into stays.

    Actual and planned crossings form one sequence, so a planned flight home closes the stay you are in now.
    Such a stay is split: the actual part runs to today, and the planned part runs from tomorrow to the
    planned exit.
    """
    stays: list[Stay] = []
    open_c: Crossing | None = None
    for c in _ordered(sorted(crossings, key=lambda c: c.day)):
        if not c.planned and c.day > today:
            reviews.append(Review("future_actual", f"{c.kind.title()} at {c.where} on {_fmt(c.day)} is in the future but "
                                  "not marked as planned", c.trip_id, c.segment_id, day=c.day.isoformat()))
        if c.kind == "entry":
            if open_c is not None:
                reviews.append(Review("unpaired_entry", f"Entry at {c.where} on {_fmt(c.day)} while already inside since "
                                      f"{_fmt(open_c.day)} (entry at {open_c.where}): an exit may be missing",
                                      c.trip_id, c.segment_id, day=c.day.isoformat()))
                continue
            open_c = c
            continue
        if open_c is None:
            reviews.append(Review("unpaired_exit", f"Exit at {c.where} on {_fmt(c.day)} with no entry before it",
                                  c.trip_id, c.segment_id, day=c.day.isoformat()))
            continue
        stays.extend(_stays(open_c, c, trip_names, today))
        open_c = None
    if open_c is not None:
        if open_c.planned:
            reviews.append(Review("unpaired_entry", f"Planned entry at {open_c.where} on {_fmt(open_c.day)} has no "
                                  "planned exit", open_c.trip_id, open_c.segment_id, day=open_c.day.isoformat()))
        stays.extend(_stays(open_c, None, trip_names, today))
    return stays


def _stays(a: Crossing, b: Crossing | None, trip_names, today: date) -> list[Stay]:
    certain = a.certain and (b is None or b.certain)
    tid = a.trip_id or (b.trip_id if b else None)
    label = trip_names.get(tid, "") if tid else ""
    ref = f"trip:{tid}" if tid else ""
    reason = a.reason if b is None else f"{a.reason}; {b.reason}"
    if a.planned or (b is None and a.day > today):
        return [Stay(a.day, b.day if b else None, certain, True, ref, label, reason)]
    if b is None or not b.planned:
        return [Stay(a.day, b.day if b else None, certain, False, ref, label, reason)]
    # Actual entry, planned exit: inside until today for real, then planned until the exit.
    out = [Stay(a.day, min(today, b.day), certain, False, ref, label, reason)]
    if b.day > today:
        out.append(Stay(today + timedelta(days=1), b.day, certain, True, ref, label, f"Planned: {b.reason}"))
    return out


def _ordered(seq: list[Crossing]) -> list[Crossing]:
    """On one day, keep the order that pairs: if we're outside, an entry comes first; if inside, the exit."""
    out: list[Crossing] = []
    inside = False
    i = 0
    while i < len(seq):
        j = i
        while j < len(seq) and seq[j].day == seq[i].day:
            j += 1
        day = seq[i:j]
        entries = [c for c in day if c.kind == "entry"]
        exits = [c for c in day if c.kind == "exit"]
        merged: list[Crossing] = []
        while entries or exits:
            if inside and exits:
                merged.append(exits.pop(0)); inside = False
            elif not inside and entries:
                merged.append(entries.pop(0)); inside = True
            elif exits:
                merged.append(exits.pop(0)); inside = False
            else:
                merged.append(entries.pop(0)); inside = True
        out.extend(merged)
        i = j
    return out


# ---------------------------------------------------------------- where were you each day

def locations(segments: list[dict], home_country: str | None, until: date) -> dict[date, list[str]]:
    """Countries for each date from the first recorded segment to ``until``: arrival day belongs to both ends.

    Only actual segments. Between segments you are where the last one arrived. Before the first: unknown.
    """
    segs = sorted((s for s in segments if s.get("status") == "actual"),
                  key=lambda s: (s.get("order") or s["dep_date"], s["id"]))
    out: dict[date, list[str]] = {}
    cur: str | None = None
    prev_day: date | None = None
    for s in segs:
        dep, arr = _dep_day(s), _arr_day(s) or _dep_day(s)
        if cur and prev_day:
            d = prev_day
            while d < dep:
                out.setdefault(d, [])
                if cur not in out[d]:
                    out[d].append(cur)
                d += timedelta(days=1)
        for c, d in ((s.get("origin_country"), dep), (s.get("dest_country"), arr)):
            if c:
                out.setdefault(d, [])
                if c not in out[d]:
                    out[d].append(c)
        cur, prev_day = s.get("dest_country"), arr
    if cur and prev_day:
        d = prev_day
        while d <= until:
            out.setdefault(d, [])
            if cur not in out[d]:
                out[d].append(cur)
            d += timedelta(days=1)
    return out
