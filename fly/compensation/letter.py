"""A plain-text claim letter to copy, edit and send yourself. Fly never sends anything.

Everything it doesn't know is left as a [bracketed gap] to fill in; personal and bank details are never filled in.
"""
from __future__ import annotations

from .engine import Assessment, Journey, RegimeResult, money

LEGAL = {
    "EU261-2004": ("Regulation (EC) No 261/2004 (\"EU261\")",
                   "Articles 5, 6 and 7, as interpreted by the Court of Justice in Sturgeon (C-402/07 and C-432/07) "
                   "and Nelson (C-581/10)"),
    "EU261-2027": ("Regulation (EC) No 261/2004 as amended by Regulation (EU) 2026/2202", "Articles 5, 6, 6b and 7"),
    "UK261": ("Regulation (EC) No 261/2004 as it has effect in UK law (\"UK261\")", "Articles 5, 6(3) and 7"),
}


def letter(j: Journey, a: Assessment, r: RegimeResult, *, local: dict, carrier_name: str | None) -> str:
    """local: {'sched_arr': 'HH:MM on D Mon YYYY', 'actual_arr': ..., 'dep': {segment_id: 'D Mon YYYY'}}."""
    title, articles = LEGAL[r.ruleset]
    flights = []
    for leg in j.legs:
        fn = leg.flight_number or "[flight number]"
        flights.append(f"{fn} from {leg.origin or '[airport]'} to {leg.dest or '[airport]'} on "
                       f"{local['dep'].get(leg.segment_id) or '[date]'}")
    refs = sorted({l.booking_reference for l in j.legs if l.booking_reference})
    ref = ", ".join(refs) if refs else "[booking reference]"
    amount = money(r.currency, r.amount) or "[amount]"
    to = carrier_name or (r.claim_against or "[operating airline]")

    if a.kind == "cancellation":
        leg = next((l for l in j.legs if l.status == "cancelled"), j.first)
        told = leg.disruption.notified_on.strftime("%-d %B %Y") if leg.disruption and leg.disruption.notified_on \
            else "[date you were told]"
        event = (f"Flight {leg.flight_number or '[flight number]'} was cancelled. I was told on {told}, less than "
                 f"14 days before departure. I reached my final destination, {a.destination}, at "
                 f"{local.get('actual_arr') or '[time and date you arrived]'} instead of the scheduled "
                 f"{local.get('sched_arr') or '[scheduled arrival]'}.")
    elif a.kind == "denied_boarding":
        event = ("I presented myself for boarding in time with a confirmed reservation and was denied boarding "
                 "against my will. I did not volunteer to give up my seat.")
    else:
        late = _hm(a.delay_minutes) if a.delay_minutes is not None else "[length of delay]"
        event = (f"I reached my final destination, {a.destination}, at "
                 f"{local.get('actual_arr') or '[time the doors opened]'} instead of the scheduled "
                 f"{local.get('sched_arr') or '[scheduled arrival]'}: a delay of {late}.")
    lines = [
        "[Your name]",
        "[Your address]",
        "[Your email]",
        "",
        "[Date]",
        "",
        f"To: {to}, customer relations (compensation claims)",
        "",
        f"Compensation claim: {flights[0].split(' from ')[0]}, booking reference {ref}",
        "",
        "Dear Sir or Madam,",
        "",
        "I was booked on " + (flights[0] if len(flights) == 1 else
                               "a single booking of connecting flights: " + "; ".join(flights)) + ".",
        "",
        event,
        "",
        f"Under {title}, {articles}, I am entitled to compensation of {amount}"
        + (f" for a journey of {a.distance_km:,.0f} km (great-circle distance from {a.origin} to {a.destination})"
           if a.distance_km else "") + ".",
        "",
        "If you consider that extraordinary circumstances apply, please set out what they were, how they caused this "
        "disruption, and why they could not have been avoided even if all reasonable measures had been taken.",
        "",
        f"Please pay {amount} by bank transfer to:",
        "Account holder: [name]",
        "Bank details: [sort code and account number, or IBAN and BIC]",
        "",
        "I look forward to your reply.",
        "",
        "Yours faithfully,",
        "[Your name]",
    ]
    names = "[names of the passengers on this booking, if more than you]"
    lines.insert(lines.index("Dear Sir or Madam,") - 1, f"Passengers: {names}")
    return "\n".join(lines)


def _hm(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} hours {m} minutes" if m else f"{h} hours"
