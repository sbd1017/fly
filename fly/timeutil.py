"""Time, zones and distances.

Local times are stored as the traveller saw them (date + 'HH:MM' + IANA zone). UTC instants are derived from them
for ordering and durations, never the other way round, so the local calendar date at a border is never lost to a
UTC or UK-time conversion.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

EARTH_KM = 6371.0088          # mean Earth radius (IUGG)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def zone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def valid_zone(name: str | None) -> bool:
    return zone(name) is not None


def today_in(tz: str | None) -> date:
    z = zone(tz) or ZoneInfo("Europe/London")
    return datetime.now(z).date()


def to_utc(day: str | None, hhmm: str | None, tz: str | None) -> str | None:
    """'2026-09-04', '22:30', 'Europe/London' -> '2026-09-04T21:30:00Z'. None if anything is missing.

    A wall time that does not exist (spring-forward gap) or is ambiguous (autumn fold) resolves with fold=0,
    the first occurrence, which is what timetables mean.
    """
    z = zone(tz)
    if not (day and hhmm and z):
        return None
    try:
        h, m = (int(x) for x in hhmm.split(":"))
        local = datetime.combine(date.fromisoformat(day), time(h, m), tzinfo=z)
    except ValueError:
        return None
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def minutes_between(a_utc: str | None, b_utc: str | None) -> int | None:
    a, b = parse_utc(a_utc), parse_utc(b_utc)
    if not (a and b):
        return None
    return int((b - a).total_seconds() // 60)


def offset_label(day: str, tz: str) -> str:
    """'UTC+3' style label for a zone on a date (noon, to stay clear of transitions)."""
    z = zone(tz)
    if not z:
        return ""
    off = datetime.combine(date.fromisoformat(day), time(12), tzinfo=z).utcoffset() or timedelta(0)
    mins = int(off.total_seconds() // 60)
    sign = "+" if mins >= 0 else "-"
    h, m = divmod(abs(mins), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance on a sphere of mean Earth radius. Good to about 0.5% for flight distances."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def days(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)
