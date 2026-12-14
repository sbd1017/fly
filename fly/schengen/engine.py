"""The 90/180 calculation.

Legal basis (Regulation (EU) 2016/399, Schengen Borders Code, consolidated 10.07.2024):
  * Art. 6(1): stays of no more than 90 days in any 180-day period, "which entails considering the 180-day period
    preceding each day of stay". For a day D the window is D and the 179 days before it: [D - 179, D].
  * Art. 6(1a): one single period for all states operating the EES (the SCHENGEN zone here); a state that does not
    operate the EES counts separately (not modelled as part of this zone).
  * Art. 6(2): the date of entry is the first day of stay and the date of exit the last day of stay (both count, in
    the local calendar at the border). Periods under a residence permit or a long-stay visa are not counted.

Everything here is a pure function of the stays given to it. Nothing is stored; every number is recomputed.
Uncertain stays (an UNKNOWN transit, say) are never guessed: every query can be asked with them left out
("low") or put in ("high"), and the caller shows a range when the two differ.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
from dataclasses import dataclass, field
from datetime import date, timedelta

ENGINE_VERSION = "1.0.0"
LIMIT = 90
WINDOW = 180
# Regulation (EU) No 610/2013 introduced "any 180-day period" from 18 Oct 2013. Before that the rule read
# "3 months in a 6-month period from the date of first entry". Earlier days are calculated with today's rule and
# flagged, never silently treated as authoritative.
RULE_FROM = date(2013, 10, 18)
ONE = timedelta(days=1)


@dataclass(frozen=True)
class Stay:
    """A presence in the zone from ``entry`` to ``exit`` (local border dates, both inclusive).

    ``exit`` None means still inside: the stay runs up to the ledger's ``today``.
    """
    entry: date
    exit: date | None = None
    certain: bool = True
    planned: bool = False
    ref: str = ""                      # what produced it, e.g. "trip:12"
    label: str = ""                    # human text, e.g. "Rovaniemi — September 2026"
    reason: str = ""                   # why it counts, e.g. "Entered at HEL from LHR (external border)"

    def __post_init__(self):
        if self.exit is not None and self.exit < self.entry:
            raise ValueError(f"stay exit {self.exit} is before entry {self.entry}")


@dataclass(frozen=True)
class Period:
    """Inclusive date range that is excluded from the count (residence permit, long-stay visa, free movement)."""
    start: date
    end: date | None
    kind: str = "residence_permit"
    note: str = ""

    def covers(self, d: date) -> bool:
        return self.start <= d and (self.end is None or d <= self.end)


@dataclass
class DayInfo:
    day: date
    certain: bool = False              # at least one certain stay covers it
    uncertain: bool = False            # at least one uncertain stay covers it
    actual: bool = False               # at least one actual (not planned) stay covers it
    planned: bool = False
    refs: list = field(default_factory=list)       # [(ref, label, reason, certain, planned)]
    excluded_by: str = ""              # non-empty: present but not counted (e.g. 'residence_permit')

    def counts(self, uncertain: bool, planned: bool) -> bool:
        """Counted when not excluded and covered by a stay the query includes."""
        if self.excluded_by:
            return False
        return any((c or uncertain) and (not p or planned) for _, _, _, c, p in self.refs)


def _days(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += ONE


class Ledger:
    """All stays for one zone, indexed by calendar day.

    ``today`` closes open stays (still inside) and is the default reference date for queries.
    """

    def __init__(self, stays=(), exemptions=(), today: date | None = None):
        self.today = today or date.today()
        self.stays = list(stays)
        self.exemptions = list(exemptions)
        self.info: dict[date, DayInfo] = {}
        for s in self.stays:
            end = s.exit if s.exit is not None else max(self.today, s.entry)
            for d in _days(s.entry, end):
                di = self.info.get(d)
                if di is None:
                    di = self.info[d] = DayInfo(d)
                di.certain |= s.certain
                di.uncertain |= not s.certain
                di.actual |= not s.planned
                di.planned |= s.planned
                di.refs.append((s.ref, s.label, s.reason, s.certain, s.planned))
        for d, di in self.info.items():
            for p in self.exemptions:
                if p.covers(d):
                    di.excluded_by = p.kind
                    break
        self._cache: dict[tuple, list[date]] = {}

    # ------------------------------------------------------------ basics

    def counted(self, uncertain: bool = False, planned: bool = False) -> list[date]:
        """Sorted counted days."""
        key = (uncertain, planned)
        if key not in self._cache:
            self._cache[key] = sorted(d for d, i in self.info.items() if i.counts(uncertain, planned))
        return self._cache[key]

    @staticmethod
    def window(d: date) -> tuple[date, date]:
        return d - timedelta(days=WINDOW - 1), d

    def used(self, d: date | None = None, uncertain: bool = False, planned: bool = False) -> int:
        """Counted days in the 180-day window ending on ``d`` (inclusive)."""
        d = d or self.today
        days = self.counted(uncertain, planned)
        a, b = self.window(d)
        return bisect_right(days, b) - bisect_left(days, a)

    def present(self, d: date, uncertain: bool = False, planned: bool = False) -> bool:
        di = self.info.get(d)
        return bool(di) and any((c or uncertain) and (not p or planned) for _, _, _, c, p in di.refs)

    def open_stay(self, planned: bool = False) -> Stay | None:
        """The actual stay that covers today and has no exit, or whose exit is today or later."""
        for s in sorted(self.stays, key=lambda s: s.entry, reverse=True):
            if s.planned and not planned:
                continue
            if s.entry <= self.today and (s.exit is None or s.exit >= self.today):
                return s
        return None

    # ------------------------------------------------------------ simulation

    def _run(self, start: date, base: list[date], limit_days: int = LIMIT + 1) -> int:
        """How many consecutive days from ``start`` can be added to ``base`` with every day still compliant.

        Compliance covers the added days and every day already in ``base`` (a later planned trip can be pushed
        over the limit too). Days already in ``base`` are not counted twice. Adding days only ever raises counts,
        so the answer is the first n at which a check fails. Returns 0 when ``start`` itself breaks the rule.
        """
        days = list(base)
        n = 0
        d = start
        while n < limit_days:
            if not _contains(days, d):
                insort(days, d)
                # Only windows ending on d .. d+179 contain d.
                lo, hi = bisect_left(days, d), bisect_right(days, d + timedelta(days=WINDOW - 1))
                if any(_count(days, y) > LIMIT for y in days[lo:hi]):
                    break
            n += 1
            d += ONE
        return n

    def max_stay(self, entry: date, uncertain: bool = False, planned: bool = False) -> int:
        """Longest continuous stay (days, entry and exit both counted) that could begin on ``entry``."""
        return self._run(entry, self.counted(uncertain, planned))

    def latest_exit(self, entry: date, uncertain: bool = False, planned: bool = False) -> date | None:
        """Last compliant day of a stay beginning on ``entry``; None when ``entry`` itself is not allowed."""
        n = self.max_stay(entry, uncertain, planned)
        return entry + timedelta(days=n - 1) if n else None

    def latest_departure_current(self, uncertain: bool = False) -> date | None:
        """For a stay in progress today: the last day you can still be inside without breaking the rule.

        The days of the current stay up to today are already in the ledger; later days are simulated.
        """
        s = self.open_stay()
        if s is None:
            return None
        base = [x for x in self.counted(uncertain, False) if x <= self.today]
        if any(self.used(x, uncertain) > LIMIT for x in base if x >= s.entry):
            return None                                   # already over the limit
        n = self._run(self.today + ONE, base)
        return self.today + timedelta(days=n)

    def earliest_start(self, length: int, from_date: date | None = None, uncertain: bool = False,
                       planned: bool = False, horizon_days: int = 3 * 365) -> date | None:
        """First date on or after ``from_date`` on which a continuous ``length``-day stay fits."""
        if length < 1 or length > LIMIT:
            return None
        d = from_date or self.today
        end = d + timedelta(days=horizon_days)
        while d <= end:
            if self.max_stay(d, uncertain, planned) >= length:
                return d
            d += ONE
        return None

    # ------------------------------------------------------------ explanation

    def returning(self, d: date | None = None, uncertain: bool = False, planned: bool = False):
        """Days that stop counting after ``d`` if nothing new is added: [(date they stop counting, n)].

        A day x counts in every window that ends on x .. x+179, so it stops counting on x + 180.
        """
        d = d or self.today
        days = self.counted(uncertain, planned)
        a, b = self.window(d)
        out: dict[date, int] = {}
        for x in days[bisect_left(days, a):bisect_right(days, b)]:
            back = x + timedelta(days=WINDOW)
            out[back] = out.get(back, 0) + 1
        return sorted(out.items())

    def violations(self, uncertain: bool = False, planned: bool = False) -> list[tuple[date, int]]:
        """Every counted day on which the window total exceeds 90."""
        days = self.counted(uncertain, planned)
        out = []
        for x in days:
            u = self.used(x, uncertain, planned)
            if u > LIMIT:
                out.append((x, u))
        return out

    def forensic(self, d: date, uncertain: bool = True, planned: bool = False) -> dict:
        """Everything about the window ending on ``d``."""
        a, b = self.window(d)
        rows = []
        for x in _days(a, b):
            di = self.info.get(x)
            if not di:
                continue
            certain_count = di.counts(False, planned)
            any_count = di.counts(True, planned)
            if not (any_count or di.excluded_by or (di.planned and not planned)):
                continue
            rows.append({
                "date": x.isoformat(),
                "counted": "yes" if certain_count else ("uncertain" if any_count else "no"),
                "excluded_by": di.excluded_by or None,
                "planned": di.planned and not di.actual,
                "refs": [{"ref": r, "label": l, "reason": why, "certain": c, "planned": p}
                         for r, l, why, c, p in di.refs],
                "pre_rule": x < RULE_FROM,
                "leaves_window_on": (x + timedelta(days=WINDOW)).isoformat(),
            })
        low = self.used(d, False, planned)
        high = self.used(d, True, planned)
        return {
            "date": d.isoformat(), "window_start": a.isoformat(), "window_end": b.isoformat(),
            "used_low": low, "used_high": high, "remaining_low": LIMIT - high, "remaining_high": LIMIT - low,
            "limit": LIMIT, "window_days": WINDOW, "days": rows,
            "leaving_next": [(k.isoformat(), v) for k, v in self.returning(d, uncertain, planned)[:5]],
            "pre_rule_in_window": a < RULE_FROM, "engine_version": ENGINE_VERSION,
        }


def _contains(sorted_days: list[date], d: date) -> bool:
    i = bisect_left(sorted_days, d)
    return i < len(sorted_days) and sorted_days[i] == d


def _count(sorted_days: list[date], d: date) -> int:
    """Days in the window ending on d."""
    return bisect_right(sorted_days, d) - bisect_left(sorted_days, d - timedelta(days=WINDOW - 1))
