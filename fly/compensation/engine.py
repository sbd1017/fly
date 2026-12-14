"""EU261 / UK261 compensation rules: pure, deterministic, effective-dated. See docs/COMPENSATION.md.

No database, no UI, no network. Input: journeys (one booking: one or more connected flights) built from the user's
records, reference data (where each regulation applies and which state licensed each airline, both with dates) and
today. Output: for every regime that could apply, whether it applies, whether compensation is due, how much, and
what is missing. Nothing here is stored; every page recomputes it.

Unknown stays unknown: a missing time, carrier, notice date or booking link gives "unknown", never "no".
This is guidance, not legal advice: airlines and courts decide.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

RULES_VERSION = "1.0.0"
EU261_FROM = date(2005, 2, 17)               # Reg. (EC) No 261/2004 Art. 19
EU261_REVISED_FROM = date(2027, 10, 23)      # Reg. (EU) 2026/2202 Art. 3: "It shall apply from 23 October 2027"
UK261_FROM = date(2021, 1, 1)                # S.I. 2019/278, end of the transition period (31 Dec 2020 23:00 UK)
EARTH_KM = 6371.0088

YES, NO, UNKNOWN = "yes", "no", "unknown"


# ---------------------------------------------------------------- rule sets (effective-dated)

@dataclass(frozen=True)
class RuleSet:
    id: str
    regime: str                     # 'EU261' | 'UK261'
    title: str
    valid_from: date
    valid_to: date | None           # first day it no longer applies
    currency: str
    amounts: tuple                  # (band a, band b, band c)
    intra_eu_rule: bool             # intra-EU journeys over 1,500 km stay in band b, however long
    delay_threshold_inclusive: bool  # True: 3 h or more; False: more than 3 h
    cancellation_rule: str          # '2004' (2 weeks / 7 days ladder) | '2026' (14 days, one ladder)
    reduction_rule: str             # '2004' (Art. 7(2) by band) | '2026' (band c only, within 4 h)
    arrival_definition: str
    sources: tuple

    def covers_date(self, d: date) -> bool:
        return self.valid_from <= d and (self.valid_to is None or d < self.valid_to)


RULESETS = (
    RuleSet("EU261-2004", "EU261", "Regulation (EC) No 261/2004 (as interpreted by the Court of Justice)",
            EU261_FROM, EU261_REVISED_FROM, "EUR", (250, 400, 600), True, True, "2004", "2004",
            "when at least one aircraft door opens and passengers may leave (C-452/13 Germanwings)",
            ("Regulation (EC) No 261/2004 Arts 3, 4, 5, 6, 7 (CELEX 32004R0261)",
             "C-402/07 and C-432/07 Sturgeon; C-581/10 Nelson: a delay of 3 hours or more at the final destination",
             "C-11/11 Folkerts; C-559/16 Bossen: final destination and the great-circle distance of the whole journey",
             "Commission Interpretative Guidelines C/2024/5687")),
    RuleSet("EU261-2027", "EU261", "Regulation (EC) No 261/2004 as amended by Regulation (EU) 2026/2202",
            EU261_REVISED_FROM, None, "EUR", (250, 400, 600), True, False, "2026", "2026",
            "on-block time: the aircraft at the arrival stand with its parking brakes on (new Art. 2(x))",
            ("Regulation (EU) 2026/2202 (OJ L, 2.10.2026), applying from 23 October 2027",
             "New Art. 6(4) and 6b(3): delay at arrival exceeding three hours; Art. 7: EUR 250 / 400 / 600")),
    RuleSet("UK261", "UK261", "Regulation (EC) No 261/2004 as it has effect in UK law (UK261)",
            UK261_FROM, None, "GBP", (220, 350, 520), False, True, "2004", "2004",
            "when passengers are permitted to exit the aircraft at the final destination (Art. 2(n))",
            ("legislation.gov.uk/eur/2004/261: Arts 2(n), 3(1), 3(1A), 5, 6(3), 7",
             "S.I. 2023/1370 (in force 14 Dec 2023) codified the 3-hour delay right and arrival time",
             "CAA: GBP 220 / 350 / 520, or GBP 260 for 3 to 4 hours over 3,500 km")),
)


def rulesets_for(d: date) -> list[RuleSet]:
    """The rule sets in force for a journey scheduled to depart (local date) on d."""
    return [r for r in RULESETS if r.covers_date(d)]


# ---------------------------------------------------------------- reference data

@dataclass(frozen=True)
class Span:
    key: str
    country: str
    valid_from: date | None
    valid_to: date | None

    def on(self, d: date) -> bool:
        return (self.valid_from is None or self.valid_from <= d) and (self.valid_to is None or d < self.valid_to)


class Reference:
    """Where EU261 and UK261 apply, which states are EU members, and which state licensed each airline, all by date.

    eu_members: (country, valid_from, valid_to) from zone_memberships zone 'EU'.
    territories: (regime, country, valid_from, valid_to) from comp_territories.
    carriers: (iata, licence_country, valid_from, valid_to) from carriers.
    """

    def __init__(self, eu_members=(), territories=(), carriers=()):
        self.eu = [Span("EU", c, _d(a), _d(b)) for c, a, b in eu_members]
        self.terr = [Span(r, c, _d(a), _d(b)) for r, c, a, b in territories]
        self.carriers = [Span(i, c, _d(a), _d(b)) for i, c, a, b in carriers]

    def eu_member(self, country: str | None, d: date) -> bool:
        return bool(country) and any(s.country == country and s.on(d) for s in self.eu)

    def covers(self, regime: str, country: str | None, d: date) -> bool:
        """Is this country inside the regime's territory on d?"""
        if not country:
            return False
        if regime == "EU261" and d >= EU261_FROM and self.eu_member(country, d):
            return True
        return any(s.key == regime and s.country == country and s.on(d) for s in self.terr)

    def licence(self, iata: str | None, d: date) -> str | None:
        if not iata:
            return None
        for s in self.carriers:
            if s.key == iata and s.on(d):
                return s.country
        return None


def _d(v) -> date | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(v)


# ---------------------------------------------------------------- journeys

@dataclass
class Disruption:
    disrupted: str = UNKNOWN
    denied_boarding: str = UNKNOWN
    volunteered: str = UNKNOWN
    notified_on: date | None = None
    rerouted: str = UNKNOWN
    reroute_dep_utc: str | None = None
    reroute_arr_utc: str | None = None           # arrival at the final destination on the replacement
    extraordinary_claimed: str = UNKNOWN
    airline_reason: str | None = None
    carrier_licence_country: str | None = None   # user's answer, overrides the reference list


@dataclass
class Leg:
    segment_id: int
    origin: str | None
    dest: str | None
    origin_country: str | None
    dest_country: str | None
    dep_date: date                               # scheduled local departure date
    status: str = "actual"                       # actual | planned | cancelled
    sched_dep_utc: str | None = None
    sched_arr_utc: str | None = None
    actual_arr_utc: str | None = None            # doors open (entered by hand)
    arr_tz: str | None = None                    # IANA zone at the arrival airport (for showing local times)
    origin_lat: float | None = None
    origin_lon: float | None = None
    dest_lat: float | None = None
    dest_lon: float | None = None
    flight_number: str | None = None
    carrier: str | None = None                   # operating airline IATA code (or the marketing one, see below)
    carrier_assumed: bool = False                # True: only the marketing code is known
    booking_reference: str | None = None
    disruption: Disruption | None = None


@dataclass
class Journey:
    legs: list[Leg]
    links: list[str] = field(default_factory=list)   # between legs: 'yes' | 'inferred' | 'unknown'

    @property
    def first(self) -> Leg:
        return self.legs[0]

    @property
    def last(self) -> Leg:
        return self.legs[-1]


# ---------------------------------------------------------------- results

@dataclass
class Missing:
    field: str
    message: str
    segment_id: int | None = None


@dataclass
class RegimeResult:
    ruleset: str
    regime: str
    title: str
    applies: str                     # yes | no | unknown
    scope: str                       # why (article)
    eligible: str                    # yes | no | unknown (compensation due, on the facts known)
    reasons: list[str]
    outcome: str                     # possible | not_eligible | needs_info | upcoming
    currency: str
    band: str | None = None          # a | b | c
    band_name: str | None = None
    amount: int | None = None
    reduced_amount: int | None = None
    reduced_why: str | None = None
    claim_against: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class Assessment:
    kind: str                        # delay | cancellation | denied_boarding | none | unknown | upcoming
    status: str                      # possible | not_eligible | needs_info | upcoming
    origin: str | None
    destination: str | None
    sched_dep_date: date
    distance_km: float | None
    delay_minutes: int | None
    sched_arr_utc: str | None
    actual_arr_utc: str | None
    regimes: list[RegimeResult]
    missing: list[Missing]
    notes: list[str]
    deadlines: list[dict]
    rules_version: str = RULES_VERSION


# ---------------------------------------------------------------- the assessment

def assess(j: Journey, ref: Reference, today: date, extra_missing=()) -> Assessment:
    """extra_missing: gaps the journey builder found (an actual arrival time that needs its date, for example)."""
    first, last = j.first, j.last
    d0 = first.dep_date
    missing: list[Missing] = list(extra_missing)
    notes: list[str] = []

    dist = _distance(first, last)
    if dist is None:
        missing.append(Missing("airports", "Add both airports so the distance band can be worked out", first.segment_id))
    for k, link in enumerate(j.links):
        if link == UNKNOWN:
            missing.append(Missing("single_booking", f"Were {j.legs[k].origin}→{j.legs[k].dest} and "
                                   f"{j.legs[k + 1].origin}→{j.legs[k + 1].dest} one booking? Connections count "
                                   "as one journey only when bought together", j.legs[k].segment_id))
        elif link == "inferred":
            notes.append(f"{j.legs[k].dest}: treated as one booking because both flights carry the same booking "
                         "reference")
    for leg in j.legs:
        if not leg.flight_number:
            missing.append(Missing("flight_number", f"Flight number for {leg.origin}→{leg.dest} "
                                   f"({leg.dep_date.isoformat()})", leg.segment_id))
        if not leg.carrier and not (leg.disruption and leg.disruption.carrier_licence_country):
            missing.append(Missing("carrier", f"Operating airline for {leg.origin}→{leg.dest}", leg.segment_id))
        elif leg.carrier_assumed:
            notes.append(f"{leg.flight_number or leg.origin + '→' + leg.dest}: the operating airline is assumed to "
                         "be the one in the flight number. Check the booking for 'operated by'")

    upcoming = all(l.status == "planned" for l in j.legs) or d0 > today
    kind = "upcoming" if upcoming else _what_happened(j, missing)
    sched_arr = last.sched_arr_utc
    actual_arr = _final_arrival(j)
    delay = _minutes(sched_arr, actual_arr)
    if not upcoming and last.sched_arr_utc is None and kind in ("delay", "unknown"):
        missing.append(Missing("scheduled_arrival", f"Scheduled arrival time at {last.dest} (from the booking)",
                               last.segment_id))

    regimes = []
    for rs in rulesets_for(d0):
        r = _regime(rs, j, ref, kind, dist, delay, upcoming, today, missing)
        if r.applies == NO and UNKNOWN in j.links:
            # "Not covered" as one journey is only an answer if the flights really were one booking.
            alone = [l for l in j.legs if _scope(rs, Journey([l]), ref, [])[0] != NO]
            if alone:
                r.applies, r.eligible, r.outcome = UNKNOWN, UNKNOWN, "needs_info"
                r.scope += (". If these flights were booked separately, " +
                            ", ".join(f"{l.origin}→{l.dest}" for l in alone) + " would be covered on its own")
        regimes.append(r)
    if not regimes:
        notes.append("No compensation rule set covers this date (EU261 applies from 17 Feb 2005, UK261 from "
                     "1 Jan 2021)")
    in_scope = [r for r in regimes if r.applies != NO]
    if not in_scope and regimes:
        notes.append("Neither EU261 nor UK261 covers this journey: other countries' rules (or the Montreal "
                     "Convention for proven losses) may still apply")
    if sum(r.outcome == "possible" for r in regimes) > 1:
        notes.append("More than one regulation covers this journey. Claim under one only: compensation already "
                     "received under one removes the right under the other (Art. 3(1)(b))")

    status = _combine([r.outcome for r in regimes]) if regimes else "not_eligible"
    if upcoming:
        status = "upcoming"
    return Assessment(kind=kind, status=status, origin=first.origin, destination=last.dest, sched_dep_date=d0,
                      distance_km=round(dist, 1) if dist is not None else None, delay_minutes=delay,
                      sched_arr_utc=sched_arr, actual_arr_utc=actual_arr, regimes=regimes,
                      missing=_dedupe(missing), notes=notes, deadlines=deadlines(j, ref, regimes))


def _combine(outcomes: list[str]) -> str:
    if "possible" in outcomes:
        return "possible"
    if "needs_info" in outcomes:
        return "needs_info"
    return "not_eligible"


def _what_happened(j: Journey, missing: list[Missing]):
    """delay | cancellation | denied_boarding | none | unknown (the first three can be claimed)."""
    if any(leg.status == "cancelled" for leg in j.legs):
        return "cancellation"
    if any(leg.disruption and leg.disruption.denied_boarding == YES for leg in j.legs):
        return "denied_boarding"
    if _final_arrival(j):
        return "delay"
    if all(leg.disruption and leg.disruption.disrupted == NO for leg in j.legs):
        return "none"
    missing.append(Missing("actual_arrival", f"Actual arrival at {j.last.dest} (when the doors opened), or say the "
                           "journey was on time", j.last.segment_id))
    return "unknown"


def _final_arrival(j: Journey) -> str | None:
    """When the passenger actually reached the final destination: a rerouting's arrival wins (missed connections
    and rerouting count at the final destination, C-11/11 Folkerts; new Art. 6b(3)), else the last leg's actual."""
    for leg in j.legs:
        dz = leg.disruption
        if dz and dz.rerouted == YES and dz.reroute_arr_utc:
            return dz.reroute_arr_utc
    return j.last.actual_arr_utc


# ---------------------------------------------------------------- per regime

def _regime(rs: RuleSet, j: Journey, ref: Reference, kind: str, dist: float | None, delay: int | None,
            upcoming: bool, today: date, missing: list[Missing]) -> RegimeResult:
    applies, scope, against = _scope(rs, j, ref, missing)
    band, amount, band_name = _band(rs, j, ref, dist)
    reasons: list[str] = []
    res = RegimeResult(rs.id, rs.regime, rs.title, applies, scope, UNKNOWN, reasons, "needs_info", rs.currency,
                       band=band, band_name=band_name, amount=amount, claim_against=against)
    if dist is not None and _near_boundary(dist):
        res.notes.append(f"{dist:,.0f} km is within 0.5% of a band boundary: the airline's distance may put it in "
                         "the other band")
    if applies == NO:
        res.eligible, res.outcome = NO, "not_eligible"
        return res
    if upcoming:
        res.outcome = "upcoming"
        if amount is not None:
            op = "3 hours or more" if rs.delay_threshold_inclusive else "more than 3 hours"
            reasons.append(f"Covered if it is cancelled at short notice, you are denied boarding, or you reach "
                           f"{j.last.dest} {op} late: {_money(rs.currency, amount)}")
        return res

    dz_cancel = next((l for l in j.legs if l.status == "cancelled"), None)
    if kind == "cancellation" and dz_cancel is not None:
        _cancellation(rs, j, dz_cancel, band, amount, res, missing)
    elif kind == "denied_boarding":
        leg = next(l for l in j.legs if l.disruption and l.disruption.denied_boarding == YES)
        if leg.disruption.volunteered == YES:
            res.eligible = NO
            reasons.append("You volunteered to give up your seat: the benefits you agreed replace compensation "
                           "(Art. 4(1))")
        elif leg.disruption.volunteered == NO:
            res.eligible = YES
            reasons.append("Denied boarding against your will (Art. 4(3)): compensation is due unless the airline "
                           "had reasonable grounds such as health, safety, security or travel documents")
            _reroute_reduction(rs, j, band, amount, res)
        else:
            missing.append(Missing("volunteered", "Did you volunteer to give up your seat?", leg.segment_id))
    elif kind == "delay":
        _delay(rs, j, band, amount, delay, res, missing)
    elif kind == "none":
        res.eligible = NO
        reasons.append("Recorded as not disrupted")
    if res.eligible == YES:
        if any(l.disruption and l.disruption.extraordinary_claimed == YES for l in j.legs):
            res.notes.append("The airline cites extraordinary circumstances. It must prove the event was outside its "
                             "control and unavoidable with all reasonable measures; most technical faults "
                             "(C-549/07 Wallentin-Hermann) and strikes by its own staff (C-28/20 Airhelp) do not count")
        if amount is None:
            res.outcome = "needs_info"
        else:
            res.outcome = "possible" if applies == YES else "needs_info"
    elif res.eligible == NO:
        res.outcome = "not_eligible"
    else:
        res.outcome = "needs_info"
    return res


def _scope(rs: RuleSet, j: Journey, ref: Reference, missing: list[Missing]) -> tuple[str, str, str | None]:
    """Does the regulation cover this journey? Judged on the first departure and final destination of the whole
    journey (EU: C-537/17 Wegener, Commission guidelines 2.1.2; UK: Art. 3(1A))."""
    d0, o, f = j.first.dep_date, j.first.origin_country, j.last.dest_country
    if not o or not f:
        return UNKNOWN, "Airports missing", None
    carrier = _carrier_names(j)
    if rs.regime == "EU261":
        if ref.covers("EU261", o, d0):
            return YES, f"Departs from {o}, inside EU261's territory: covered whatever the airline (Art. 3(1)(a))", carrier
        if not ref.covers("EU261", f, d0):
            return NO, f"Neither the first departure ({o}) nor the final destination ({f}) is inside EU261's territory", None
        test = _carrier_test(j, ref, lambda c, d: ref.covers("EU261", c, d), missing)
        if test == YES:
            return YES, (f"From outside the EU into {f} on an EU (Community/Union) airline (Art. 3(1)(b)); not if you "
                         "already received compensation under the departure country's law"), carrier
        if test == NO:
            return NO, f"From outside the EU into {f}, but not on an EU airline (Art. 3(1)(b))", None
        return UNKNOWN, (f"From outside the EU into {f}: covered only for flights operated by an EU airline "
                         "(Art. 3(1)(b)); the operating airline isn't known for every leg"), carrier
    # UK261
    if ref.covers("UK261", o, d0):
        return YES, f"Departs from the UK: covered whatever the airline (UK261 Art. 3(1)(a))", carrier
    if ref.covers("UK261", f, d0):
        test = _carrier_test(j, ref, lambda c, d: c == "GB" or ref.eu_member(c, d), missing, uk=True)
        if test == YES:
            return YES, "Into the UK on a UK or EU airline (UK261 Art. 3(1)(b)(i)); a multi-leg booking counts as " \
                        "departing from its first airport (Art. 3(1A))", carrier
        if test == NO:
            return NO, "Into the UK, but not on a UK or EU airline (UK261 Art. 3(1)(b)(i))", None
        return UNKNOWN, "Into the UK: covered only on a UK or EU airline (UK261 Art. 3(1)(b)(i)); the operating " \
                        "airline isn't known for every leg", carrier
    if ref.covers("EU261", f, d0):
        test = _carrier_test(j, ref, lambda c, d: c == "GB", missing, uk=True)
        if test == YES:
            return YES, "Into the EU on a UK airline (UK261 Art. 3(1)(b)(ii))", carrier
        if test == NO:
            return NO, "Into the EU, not on a UK airline: UK261 doesn't cover it (Art. 3(1)(b)(ii))", None
        return UNKNOWN, "Into the EU: UK261 covers it only on a UK airline; the operating airline isn't known", carrier
    return NO, f"Neither departs from nor arrives in the UK or the EU", None


def _carrier_test(j: Journey, ref: Reference, qualifies, missing, uk=False) -> str:
    """yes: every leg is flown by a qualifying airline; no: none is (all known); unknown otherwise."""
    results = []
    for leg in j.legs:
        lic = (leg.disruption.carrier_licence_country if leg.disruption else None) or ref.licence(leg.carrier, leg.dep_date)
        if lic is None:
            results.append(UNKNOWN)
            if leg.carrier:
                missing.append(Missing("carrier_licence", f"Which state licensed {leg.carrier}? It isn't in Fly's "
                                       "airline list yet", leg.segment_id))
        elif uk and lic in ("IS", "NO", "LI", "CH"):
            results.append(UNKNOWN)           # EEA and Swiss airlines: UK261's "Community carrier" means an EU licence
        else:
            results.append(YES if qualifies(lic, leg.dep_date) else NO)
    if all(r == YES for r in results):
        return YES
    if all(r == NO for r in results):
        return NO
    return UNKNOWN


def _carrier_names(j: Journey) -> str | None:
    codes = []
    for l in j.legs:
        if l.carrier and l.carrier not in codes:
            codes.append(l.carrier)
    return ", ".join(codes) or None


def _band(rs: RuleSet, j: Journey, ref: Reference, dist: float | None):
    """Distance band from the first departure to the final destination, great circle (Art. 7(1), 7(4); Bossen)."""
    if dist is None:
        return None, None, None
    a, b, c = rs.amounts
    if dist <= 1500:
        return "a", a, "1,500 km or less"
    if rs.intra_eu_rule and ref.covers("EU261", j.first.origin_country, j.first.dep_date) and \
            ref.covers("EU261", j.last.dest_country, j.first.dep_date):
        return "b", b, "within the EU, over 1,500 km"
    if dist <= 3500:
        return "b", b, "1,500 to 3,500 km"
    return "c", c, "over 3,500 km"


def _delay(rs: RuleSet, j: Journey, band, amount, delay, res: RegimeResult, missing) -> None:
    if delay is None:                          # the missing time is already listed by assess()
        res.eligible = UNKNOWN
        return
    if delay < 0:
        res.eligible = NO
        res.reasons.append(f"Arrived {_hm(-delay)} early")
        return
    over = delay >= 180 if rs.delay_threshold_inclusive else delay > 180
    words = "3 hours or more" if rs.delay_threshold_inclusive else "more than 3 hours"
    if not over:
        res.eligible = NO
        res.reasons.append(f"Reached {j.last.dest} {_hm(delay)} late: compensation needs {words} at the final "
                           "destination")
        return
    res.eligible = YES
    res.reasons.append(f"Reached {j.last.dest} {_hm(delay)} late ({words} needed; arrival = {rs.arrival_definition})")
    if band == "c" and amount is not None and delay < 240:
        res.reduced_amount = amount // 2
        res.reduced_why = ("Over 3,500 km and under 4 hours late: the airline may halve it "
                           + ("(Sturgeon, para. 63; Art. 7(2)(c))" if rs.reduction_rule == "2004" else "(new Art. 7(2)(b))"))


def _cancellation(rs: RuleSet, j: Journey, leg: Leg, band, amount, res: RegimeResult, missing) -> None:
    dz = leg.disruption or Disruption()
    if dz.notified_on is None:
        res.eligible = UNKNOWN
        missing.append(Missing("notified_on", f"When were you told {leg.origin}→{leg.dest} was cancelled?",
                               leg.segment_id))
        return
    days = (leg.dep_date - dz.notified_on).days
    if days >= 14:
        res.eligible = NO
        res.reasons.append(f"Told {days} days before departure: no compensation when told at least 14 days ahead "
                           "(Art. 5(1)(c)(i))")
        if days == 14:
            res.notes.append("Exactly 14 days: the rule counts to the scheduled time of departure, so the time you "
                             "were told matters")
        return
    # Inside 14 days: compensation unless an acceptable rerouting was offered.
    windows = ((2 * 60, 4 * 60) if (rs.cancellation_rule == "2004" and days >= 7) else (60, 2 * 60))
    if dz.rerouted == NO:
        res.eligible = YES
        res.reasons.append(f"Cancelled, told {days} days before, and no rerouting was offered (Art. 5(1)(c))")
        return
    if dz.rerouted == UNKNOWN or not (dz.reroute_dep_utc and dz.reroute_arr_utc and leg.sched_dep_utc
                                      and j.last.sched_arr_utc):
        res.eligible = UNKNOWN
        missing.append(Missing("reroute", "Were you offered another flight? If so, its departure and its arrival at "
                               f"{j.last.dest}", leg.segment_id))
        return
    early = _minutes(dz.reroute_dep_utc, leg.sched_dep_utc) or 0       # minutes the replacement left early
    late = _minutes(j.last.sched_arr_utc, dz.reroute_arr_utc) or 0      # minutes it arrived late
    if early <= windows[0] and late < windows[1]:
        res.eligible = NO
        res.reasons.append(f"Told {days} days before and rerouted within the allowed window (left at most "
                           f"{windows[0] // 60} h early and arrived under {windows[1] // 60} h late)")
        return
    res.eligible = YES
    res.reasons.append(f"Cancelled, told {days} days before; the replacement left {_hm(max(early, 0))} early and "
                       f"arrived {_hm(max(late, 0))} late, outside the window (Art. 5(1)(c))")
    _reroute_reduction(rs, j, band, amount, res)


def _reroute_reduction(rs: RuleSet, j: Journey, band, amount, res: RegimeResult) -> None:
    """Art. 7(2): rerouted arrival close to the original schedule lets the airline halve the amount."""
    if amount is None or band is None:
        return
    arr = _final_arrival(j)
    late = _minutes(j.last.sched_arr_utc, arr)
    if late is None:
        return
    if rs.reduction_rule == "2004":
        limit = {"a": 120, "b": 180, "c": 240}[band]
    else:
        if band != "c":
            return
        limit = 240
    if late <= limit:
        res.reduced_amount = amount // 2
        res.reduced_why = f"Rerouted arrival within {limit // 60} h of the original: the airline may halve it (Art. 7(2))"


# ---------------------------------------------------------------- claim deadlines (guidance)

LIMITS = {
    "GB": {"years": 6, "from": "flight", "label": "England and Wales: 6 years",
           "basis": "UK261 Art. 3(9) and Limitation Act 1980 s. 9; CAA guidance gives 5 years in Scotland"},
    "FI": {"years": 3, "from": "flight", "label": "Finland: 3 years",
           "basis": "Act on the Limitation of Debts 728/2003 s. 4 (counted here from the flight date, the cautious "
                    "reading)"},
    "DE": {"years": 3, "from": "year_end", "label": "Germany: 3 years from the end of the year",
           "basis": "BGB ss. 195 and 199(1)"},
}


def deadlines(j: Journey, ref: Reference, regimes: list[RegimeResult]) -> list[dict]:
    """Court time limits are national (C-139/11 Cuadrench Moré). Shown for the departure and destination countries
    and the airline's licensing state, where Fly knows the rule; otherwise 'check national law'."""
    d0 = j.first.dep_date
    out, seen = [], set()
    countries = [j.first.origin_country, j.last.dest_country]
    for leg in j.legs:
        lic = (leg.disruption.carrier_licence_country if leg.disruption else None) or ref.licence(leg.carrier, leg.dep_date)
        countries.append(lic)
    for c in countries:
        if not c or c in seen:
            continue
        seen.add(c)
        rule = LIMITS.get(c)
        if rule:
            until = date(d0.year + rule["years"], 12, 31) if rule["from"] == "year_end" else _add_years(d0, rule["years"])
            out.append({"country": c, "label": rule["label"], "until": until.isoformat(), "basis": rule["basis"]})
            if c == "GB":
                out.append({"country": c, "label": "Scotland: 5 years", "until": _add_years(d0, 5).isoformat(),
                            "basis": "CAA guidance"})
        else:
            out.append({"country": c, "label": "Set by that country's law", "until": None,
                        "basis": "No EU-wide time limit: national rules apply (C-139/11 Cuadrench Moré)"})
    if any(r.ruleset == "EU261-2027" and r.applies != NO for r in regimes):
        out.append({"country": None, "label": "Complaint to the airline: within 12 months of the flight (or 3 months "
                    "after asking for compensation, if later)", "until": _add_years(d0, 1).isoformat(),
                    "basis": "Art. 15a(2) as inserted by Regulation (EU) 2026/2202"})
    return out


def _add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:                    # 29 Feb
        return d.replace(year=d.year + n, day=28)


# ---------------------------------------------------------------- helpers

def _distance(a: Leg, b: Leg) -> float | None:
    if None in (a.origin_lat, a.origin_lon, b.dest_lat, b.dest_lon):
        return None
    p1, p2 = math.radians(a.origin_lat), math.radians(b.dest_lat)
    dp, dl = p2 - p1, math.radians(b.dest_lon - a.origin_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def _near_boundary(km: float) -> bool:
    return any(abs(km - b) <= b * 0.005 for b in (1500, 3500))


def _minutes(a_utc: str | None, b_utc: str | None) -> int | None:
    if not (a_utc and b_utc):
        return None
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    a = datetime.strptime(a_utc, fmt).replace(tzinfo=timezone.utc)
    b = datetime.strptime(b_utc, fmt).replace(tzinfo=timezone.utc)
    return int((b - a).total_seconds() // 60)


def _hm(minutes: int) -> str:
    h, m = divmod(abs(int(minutes)), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def _money(cur: str, n: int) -> str:
    return ("€" if cur == "EUR" else "£") + f"{n:,}"


def money(cur: str, n: int | None) -> str | None:
    return None if n is None else _money(cur, n)


def _dedupe(items: list[Missing]) -> list[Missing]:
    seen, out = set(), []
    for m in items:
        k = (m.field, m.segment_id, m.message)
        if k not in seen:
            seen.add(k)
            out.append(m)
    return out
