"""PGE Tariffs: which Tariff Zone an Interval falls in (no Home Assistant).

Zone hours follow PGE Dystrybucja's tariff extract valid from 2026-02-01, items
2.2.6 (G12) and 2.2.8 (G12w); G12e follows a monthly table. See
docs/research/pge-tariff-zones.md.
Every zone boundary is on a full hour, so one zone covers a whole Output Interval.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from .price_series import LOCAL_TIMEZONE


class Tariff(StrEnum):
    """PGE distribution tariff."""

    G11 = "G11"
    G12 = "G12"
    G12W = "G12w"
    G12E = "G12e"


class TariffZone(StrEnum):
    """Tariff Zone: the pricier one, `high` (the only one for G11), or `low`."""

    HIGH = "high"
    LOW = "low"


# G12e working days: hours (from, to) of the pricier zone per month (user-supplied
# PGE flexible tariff table, see docs/research/pge-tariff-zones.md).
_WINTER = ((6, 13), (15, 22))
_G12E_HIGH: dict[int, tuple[tuple[int, int], ...]] = {
    1: _WINTER,
    2: _WINTER,
    3: ((6, 11), (15, 22)),
    4: ((6, 10), (17, 22)),
    5: ((6, 9), (17, 22)),
    6: ((6, 9), (17, 22)),
    7: ((6, 9), (17, 22)),
    8: ((6, 9), (17, 22)),
    9: ((6, 10), (17, 22)),
    10: ((6, 11), (15, 22)),
    11: _WINTER,
    12: _WINTER,
}


def has_two_zones(tariff: Tariff) -> bool:
    """Whether the Tariff has a cheaper Tariff Zone besides the pricier one."""
    return tariff is not Tariff.G11


def tariff_zone(tariff: Tariff, start: datetime) -> TariffZone:
    """Tariff Zone of the Interval starting at `start` (aware), by Polish local time."""
    if tariff is Tariff.G11:
        return TariffZone.HIGH
    if start.tzinfo is None:
        raise ValueError("start must be timezone-aware")
    local = start.astimezone(LOCAL_TIMEZONE)
    if tariff is not Tariff.G12 and (
        local.weekday() >= 5 or is_public_holiday(local.date())
    ):
        return TariffZone.LOW
    hour = local.hour
    if tariff is Tariff.G12E:
        high = any(a <= hour < b for a, b in _G12E_HIGH[local.month])
        return TariffZone.HIGH if high else TariffZone.LOW
    summer = 4 <= local.month <= 9
    midday_cheap = 15 <= hour < 17 if summer else 13 <= hour < 15
    if hour < 6 or hour >= 22 or midday_cheap:
        return TariffZone.LOW
    return TariffZone.HIGH


@dataclass(frozen=True)
class ZoneChange:
    """The next Tariff Zone boundary: when it is and the Tariff Zone it starts."""

    at: datetime
    zone: TariffZone


# A two-zone Tariff changes zone every few hours; this only bounds the search.
_MAX_SEARCH = timedelta(days=14)


def next_zone_change(tariff: Tariff, now: datetime) -> ZoneChange | None:
    """The first boundary after `now` (aware) where the Tariff Zone differs.

    None for a Tariff with a single zone. Zone boundaries are on full hours of
    Polish time, and its UTC offsets are whole hours, so stepping by hours in UTC
    visits every boundary, also across the daylight saving switches.
    """
    if not has_two_zones(tariff):
        return None
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = tariff_zone(tariff, now)
    moment = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    limit = moment + _MAX_SEARCH
    while moment < limit:
        moment += timedelta(hours=1)
        zone = tariff_zone(tariff, moment)
        if zone is not current:
            return ZoneChange(moment.astimezone(LOCAL_TIMEZONE), zone)
    raise RuntimeError(f"{tariff} has no zone change within {_MAX_SEARCH}")


def next_low_zone_start(tariff: Tariff, now: datetime) -> datetime | None:
    """When the next run of the low Tariff Zone begins, strictly after `now`.

    A run is contiguous (Friday night through the weekend is one run). While the
    low zone is on, this is the start of the run after the current one. None for
    a Tariff with a single zone.
    """
    change = next_zone_change(tariff, now)
    if change is None:
        return None
    if change.zone is TariffZone.LOW:
        return change.at
    after = next_zone_change(tariff, change.at)
    return None if after is None else after.at


def next_low_zone_end(tariff: Tariff, now: datetime) -> datetime | None:
    """When the next run of the low Tariff Zone ends, strictly after `now`.

    While the low zone is on, this is the end of the current run; otherwise the
    end of the coming one. None for a Tariff with a single zone.
    """
    change = next_zone_change(tariff, now)
    if change is None:
        return None
    if change.zone is TariffZone.HIGH:
        return change.at
    after = next_zone_change(tariff, change.at)
    return None if after is None else after.at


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
