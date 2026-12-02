"""PGE Tariffs: which Tariff Zone an Interval falls in (no Home Assistant).

Zone hours follow PGE Dystrybucja's tariff extract valid from 2026-02-01, items
2.2.6 (G12) and 2.2.8 (G12w, G12e); see docs/research/pge-tariff-zones.md.
Every zone boundary is on a full hour, so one zone covers a whole Output Interval.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/Warsaw")


class Tariff(StrEnum):
    """PGE distribution tariff."""

    G11 = "G11"
    G12 = "G12"
    G12W = "G12w"
    G12E = "G12e"


class TariffZone(StrEnum):
    """Tariff Zone: the pricier one (the only one for G11) or the cheaper one."""

    HIGHER = "higher"
    LOWER = "lower"


def has_two_zones(tariff: Tariff) -> bool:
    """Whether the Tariff has a cheaper Tariff Zone besides the pricier one."""
    return tariff is not Tariff.G11


def tariff_zone(tariff: Tariff, start: datetime) -> TariffZone:
    """Tariff Zone of the Interval starting at `start` (aware), by Polish local time."""
    if tariff is Tariff.G11:
        return TariffZone.HIGHER
    if start.tzinfo is None:
        raise ValueError("start must be timezone-aware")
    local = start.astimezone(LOCAL_TZ)
    if tariff is not Tariff.G12 and (
        local.weekday() >= 5 or is_public_holiday(local.date())
    ):
        return TariffZone.LOWER
    hour = local.hour
    summer = 4 <= local.month <= 9
    midday_cheap = 15 <= hour < 17 if summer else 13 <= hour < 15
    if hour < 6 or hour >= 22 or midday_cheap:
        return TariffZone.LOWER
    return TariffZone.HIGHER


def is_public_holiday(day: date) -> bool:
    """Polish statutory day off from work (Sundays aside)."""
    easter = _easter(day.year)
    fixed = {
        (1, 1),
        (1, 6),
        (5, 1),
        (5, 3),
        (8, 15),
        (11, 1),
        (11, 11),
        (12, 25),
        (12, 26),
    }
    if day.year >= 2025:
        fixed.add((12, 24))
    movable = {easter, easter + timedelta(days=1)}
    movable |= {easter + timedelta(days=49), easter + timedelta(days=60)}
    return (day.month, day.day) in fixed or day in movable


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month, day = divmod(h + el - 7 * m + 114, 31)
    return date(year, month, day + 1)
