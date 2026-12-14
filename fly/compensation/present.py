"""Assessments as JSON for the Compensation pages. Pure: the caller passes rows it read."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone

from .. import timeutil
from .engine import Assessment, Journey, money
from .letter import letter

LABELS = {"possible": "Possible claim", "not_eligible": "Not eligible", "needs_info": "Needs information",
          "upcoming": "Upcoming", "claimed": "Claimed", "paid": "Paid", "rejected": "Rejected",
          "withdrawn": "Not pursuing"}
DISCLAIMER = ("Guidance from the regulations and court rulings as Fly reads them, not legal advice. The airline, "
              "an ADR body or a court decides.")


def journey_dict(j: Journey, a: Assessment, claims: list[dict], carrier_names: dict, *, with_letter=False) -> dict:
    latest = claims[0] if claims else None
    out = {
        "id": j.first.segment_id,
        "segment_ids": [l.segment_id for l in j.legs],
        "legs": [{"segment_id": l.segment_id, "origin": l.origin, "dest": l.dest, "dep_date": l.dep_date.isoformat(),
                  "flight_number": l.flight_number, "carrier": l.carrier, "carrier_name": carrier_names.get(l.carrier),
                  "carrier_assumed": l.carrier_assumed, "status": l.status, "booking_reference": l.booking_reference,
                  "disruption": _disruption(l)} for l in j.legs],
        "links": j.links,
        "kind": a.kind, "derived_status": a.status,
        "status": latest["status"] if latest else a.status,
        "status_label": LABELS[latest["status"] if latest else a.status],
        "origin": a.origin, "destination": a.destination, "date": a.sched_dep_date.isoformat(),
        "distance_km": a.distance_km, "delay_minutes": a.delay_minutes,
        "sched_arr_local": _local(a.sched_arr_utc, j.last), "actual_arr_local": _local(a.actual_arr_utc, j.last),
        "regimes": [_regime(r, carrier_names) for r in a.regimes],
        "missing": [asdict(m) for m in a.missing],
        "notes": a.notes, "deadlines": a.deadlines, "claims": claims, "rules_version": a.rules_version,
        "best": _best(a),
    }
    if with_letter:
        local = {"sched_arr": _words(a.sched_arr_utc, j.last), "actual_arr": _words(a.actual_arr_utc, j.last),
                 "dep": {l.segment_id: l.dep_date.strftime("%-d %B %Y") for l in j.legs}}
        out["letters"] = []
        for r in a.regimes:
            if r.outcome in ("possible", "needs_info") and r.applies != "no" and a.kind in (
                    "delay", "cancellation", "denied_boarding", "unknown"):
                carrier = _claim_carrier(j, a, carrier_names)
                out["letters"].append({"ruleset": r.ruleset, "regime": r.regime,
                                       "text": letter(j, a, r, local=local, carrier_name=carrier)})
    return out


def _best(a: Assessment) -> list[dict]:
    """The amounts of every regime that looks claimable (or would, for an upcoming flight). Claim under one only."""
    return [{"regime": r.regime, "amount": r.amount, "currency": r.currency, "text": money(r.currency, r.amount)}
            for r in a.regimes if r.outcome in ("possible", "upcoming") and r.amount is not None]


def _regime(r, names: dict) -> dict:
    d = asdict(r)
    if r.claim_against:
        d["claim_against"] = ", ".join(names.get(c) or c for c in r.claim_against.split(", "))
    d["amount_text"] = money(r.currency, r.amount)
    d["reduced_text"] = money(r.currency, r.reduced_amount)
    return d


def _disruption(l) -> dict | None:
    dz = l.disruption
    if not dz:
        return None
    d = asdict(dz)
    d["notified_on"] = dz.notified_on.isoformat() if dz.notified_on else None
    return d


def _claim_carrier(j: Journey, a: Assessment, names: dict) -> str | None:
    """Operating airline of the disrupted leg (cancelled or denied), else of the last leg."""
    leg = next((l for l in j.legs if l.status == "cancelled"), None) or \
        next((l for l in j.legs if l.disruption and l.disruption.denied_boarding == "yes"), None) or j.last
    return names.get(leg.carrier) or leg.carrier


def _local(utc: str | None, leg) -> str | None:
    if not utc:
        return None
    tz = _tz(leg)
    t = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return t.astimezone(tz).strftime("%Y-%m-%d %H:%M") if tz else utc


def _words(utc: str | None, leg) -> str | None:
    s = _local(utc, leg)
    if not s or "T" in s:
        return None
    d, t = s.split(" ")
    return f"{t} on {date.fromisoformat(d).strftime('%-d %B %Y')} local time"


def _tz(leg):
    return timeutil.zone(leg.arr_tz)
