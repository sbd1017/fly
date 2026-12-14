"""The 90/180 engine, independent of the database and UI.

Expected values are worked out by hand in the comments, from Art. 6 SBC: window for day D = [D-179, D];
entry and exit dates both count.
"""
from datetime import date, timedelta

import pytest

from fly.schengen import LIMIT, RULE_FROM, WINDOW, Ledger, Stay
from fly.schengen.engine import Period

D = date.fromisoformat


def L(*stays, today="2026-10-19", exemptions=()):
    return Ledger([s if isinstance(s, Stay) else Stay(D(s[0]), D(s[1]) if s[1] else None) for s in stays],
                  exemptions, today=D(today))


def test_window_is_180_calendar_days_including_the_day():
    for d in (D("2026-10-19"), D("2028-03-01"), D("2025-01-01")):
        a, b = Ledger.window(d)
        assert b == d and (b - a).days + 1 == WINDOW


def test_single_trip_counts_entry_and_exit_days():
    led = L(("2026-01-01", "2026-01-10"))
    assert led.used(D("2026-01-10")) == 10
    assert led.used(D("2025-12-31")) == 0


def test_same_day_entry_and_exit_is_one_day():
    assert L(("2026-05-05", "2026-05-05")).used(D("2026-05-05")) == 1


def test_exit_and_reentry_on_the_same_day_counts_that_day_once():
    led = L(("2026-05-01", "2026-05-05"), ("2026-05-05", "2026-05-07"))
    assert led.used(D("2026-05-07")) == 7


def test_multiple_trips_add_up_within_the_window():
    led = L(("2026-01-01", "2026-01-10"), ("2026-03-01", "2026-03-20"), ("2026-05-01", "2026-05-05"))
    assert led.used(D("2026-05-05")) == 35


def test_old_days_fall_out_of_the_window():
    # Jan 1 counts in windows ending Jan 1 .. Jun 29 (Jan 1 + 179); it stops counting on Jun 30 (Jan 1 + 180).
    led = L(("2026-01-01", "2026-01-10"))
    assert led.used(D("2026-06-29")) == 10
    assert led.used(D("2026-06-30")) == 9
    assert led.used(D("2026-07-09")) == 0
    ret = led.returning(D("2026-06-01"))
    assert ret[0] == (D("2026-06-30"), 1) and ret[-1] == (D("2026-07-09"), 1) and sum(n for _, n in ret) == 10


def test_exactly_90_days_is_compliant_and_day_91_is_not():
    ok = L(("2026-01-01", "2026-03-31"))                 # 31 + 28 + 31 = 90
    assert ok.used(D("2026-03-31")) == 90 and ok.violations() == []
    over = L(("2026-01-01", "2026-04-01"))
    assert over.violations() == [(D("2026-04-01"), 91)]


def test_max_stay_with_no_history_is_90():
    led = L()
    assert led.max_stay(D("2026-11-01")) == LIMIT
    assert led.latest_exit(D("2026-01-01")) == D("2026-03-31")


def test_no_reset_after_six_months_but_rolling_return():
    # 90 days used Jan 1 - Mar 31. The window ending Jun 29 still holds all 90, so entry on Jun 29 is refused.
    # On Jun 30 Jan 1 drops out: 89 + 1 = 90. Every later day one old day leaves as one new day is added, so a
    # stay from Jun 30 can last 90 days, until its own days fill the window.
    led = L(("2026-01-01", "2026-03-31"), today="2026-04-15")
    assert led.max_stay(D("2026-06-29")) == 0
    assert led.max_stay(D("2026-06-30")) == 90
    assert led.earliest_start(1, D("2026-04-01")) == D("2026-06-30")
    assert led.earliest_start(30, D("2026-04-01")) == D("2026-06-30")


def test_max_stay_after_partial_use():
    # 40 days used Jan 1 - Feb 9; entering May 1 (window from Nov 3 2025): 40 used, so 50 days, unless days
    # return first. Jan 1 returns Jun 30, after May 1 + 49 = Jun 19, so exactly 50.
    led = L(("2026-01-01", "2026-02-09"), today="2026-04-15")
    assert led.max_stay(D("2026-05-01")) == 50
    assert led.latest_exit(D("2026-05-01")) == D("2026-06-19")


def test_max_stay_gains_returning_days_during_the_stay():
    # 60 days used Jan 1 - Mar 1. Enter Jun 1 (window from Dec 4 2025: all 60 count) -> naive answer 30 (Jun 30).
    # But Jan 1 stops counting on Jun 30, Jan 2 on Jul 1, ... so from Jun 30 each new day is offset by one leaving.
    # The stay can continue until 90 own days or until the old block is exhausted: old days leave Jun 30 .. Aug 28
    # (Mar 1 + 180). Day k of the stay (Jun 1 = 1): window total = 60 - max(0, k - 29) + k. That is <= 90 for all
    # k when k <= 30, and stays 90 while old days remain, so the limit is reached only by the stay itself: 90 days.
    led = L(("2026-01-01", "2026-03-01"), today="2026-04-15")
    assert led.max_stay(D("2026-06-01")) == 90


def test_latest_departure_for_a_stay_in_progress():
    # 40 days Jan 1 - Feb 9, current stay from Apr 1, today Apr 10 (10 days): 50 used. 40 more days -> May 20.
    led = L(("2026-01-01", "2026-02-09"), ("2026-04-01", None), today="2026-04-10")
    assert led.open_stay() is not None
    assert led.used(D("2026-04-10")) == 50
    assert led.latest_departure_current() == D("2026-05-20")


def test_open_stay_runs_to_today_only():
    led = L(("2026-10-10", None), today="2026-10-19")
    assert led.used(D("2026-10-19")) == 10
    assert led.used(D("2026-10-25")) == 10       # future days are not assumed


def test_new_year_crossing():
    assert L(("2025-12-30", "2026-01-02")).used(D("2026-01-02")) == 4


def test_leap_day_counts_as_a_day():
    led = L(("2028-02-28", "2028-03-01"), today="2028-03-02")
    assert led.used(D("2028-03-01")) == 3
    # Feb 28 2028 + 180 days = Aug 26 2028 (leap year), the day it stops counting.
    assert led.returning(D("2028-03-01"))[0][0] == D("2028-02-28") + timedelta(days=180) == D("2028-08-26")


def test_uncertain_days_give_a_range_never_a_guess():
    led = L(("2026-07-01", "2026-08-09"),
            Stay(D("2026-09-01"), D("2026-09-02"), certain=False, reason="FRA transit: immigration unknown"))
    assert led.used(D("2026-09-30")) == 40
    assert led.used(D("2026-09-30"), uncertain=True) == 42
    f = led.forensic(D("2026-09-30"))
    assert (f["used_low"], f["used_high"]) == (40, 42)
    assert [r["counted"] for r in f["days"] if r["date"].startswith("2026-09")] == ["uncertain", "uncertain"]


def test_planned_stays_are_separate_from_actual():
    led = L(("2026-07-01", "2026-07-10"), Stay(D("2026-12-01"), D("2026-12-22"), planned=True))
    # The window ending Dec 22 starts Jun 26, so the July days count either way.
    assert led.used(D("2026-12-22")) == 10
    assert led.used(D("2026-12-22"), planned=True) == 32


def test_planned_trips_can_break_each_other():
    # Two planned trips of 50 + 45 days in one window: the second is non-compliant from its 41st day.
    led = L(Stay(D("2027-01-01"), D("2027-02-19"), planned=True), Stay(D("2027-03-01"), D("2027-04-14"), planned=True),
            today="2026-10-19")
    v = led.violations(planned=True)
    assert v[0] == (D("2027-04-10"), 91) and len(v) == 5
    assert led.violations() == []


def test_adding_days_cannot_push_a_later_planned_trip_over():
    # A planned trip of 80 days later in the same window limits how long an earlier stay can be.
    led = L(Stay(D("2027-03-01"), D("2027-05-19"), planned=True), today="2026-10-19")
    assert led.max_stay(D("2027-01-01"), planned=True) == 10
    assert led.max_stay(D("2027-01-01")) == 90


def test_residence_permit_days_are_not_counted():
    led = L(("2026-01-01", "2026-03-31"),
            exemptions=[Period(D("2026-01-01"), D("2026-02-28"), "residence_permit")])
    assert led.used(D("2026-03-31")) == 31
    f = led.forensic(D("2026-03-31"))
    assert f["days"][0]["excluded_by"] == "residence_permit" and f["days"][0]["counted"] == "no"


def test_forensic_window_and_leaving_days():
    led = L(("2026-05-01", "2026-05-03"))
    f = led.forensic(D("2026-06-01"))
    assert (f["window_start"], f["window_end"]) == ("2025-12-04", "2026-06-01")
    assert f["used_low"] == 3 and f["remaining_low"] == 87
    assert f["leaving_next"][0] == ("2026-10-28", 1)


def test_pre_2013_days_are_flagged():
    f = L(("2013-10-01", "2013-10-05"), today="2013-10-20").forensic(D("2013-10-20"))
    assert f["pre_rule_in_window"] and all(r["pre_rule"] for r in f["days"])
    assert RULE_FROM == D("2013-10-18")


def test_exit_before_entry_is_rejected():
    with pytest.raises(ValueError):
        Stay(D("2026-05-05"), D("2026-05-04"))


def test_changing_an_old_record_changes_the_answer():
    before = L(("2026-08-01", "2026-08-14"))
    after = L(("2026-08-01", "2026-08-15"))
    assert after.used(D("2026-10-19")) - before.used(D("2026-10-19")) == 1


def test_longest_stay_never_exceeds_90_even_with_old_history_leaving():
    led = L(("2025-01-01", "2025-03-31"), today="2026-10-19")
    assert led.max_stay(D("2026-11-01")) == 90
    assert led.max_stay(D("2025-04-01")) == 0


def _naive_counted(stays):
    days = set()
    for a, b in stays:
        d = a
        while d <= b:
            days.add(d)
            d += timedelta(days=1)
    return days


def _naive_used(days, d):
    return sum(1 for x in days if d - timedelta(days=179) <= x <= d)


def _naive_max_stay(days, entry):
    n = 0
    cur = set(days)
    while n <= 91:
        d = entry + timedelta(days=n)
        trial = cur | {d}
        if any(_naive_used(trial, y) > 90 for y in trial if y >= entry):
            break
        cur = trial
        n += 1
    return n


def test_matches_a_naive_reference_on_random_histories():
    import random
    rnd = random.Random(20261019)
    for _ in range(60):
        stays, d = [], D("2025-01-01")
        for _ in range(rnd.randint(1, 6)):
            d += timedelta(days=rnd.randint(0, 60))
            e = d + timedelta(days=rnd.randint(0, 40))
            stays.append((d, e))
            d = e
        led = Ledger([Stay(a, b) for a, b in stays], today=D("2027-01-01"))
        days = _naive_counted(stays)
        for _ in range(10):
            q = D("2025-01-01") + timedelta(days=rnd.randint(0, 800))
            assert led.used(q) == _naive_used(days, q)
        entry = d + timedelta(days=rnd.randint(1, 120))
        assert led.max_stay(entry) == _naive_max_stay(days, entry)
