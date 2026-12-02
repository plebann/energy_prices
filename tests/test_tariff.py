from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.energy_prices.tariff import (
    Tariff,
    TariffZone,
    is_public_holiday,
    tariff_zone,
)

WARSAW = ZoneInfo("Europe/Warsaw")
HIGH = TariffZone.HIGHER
LOW = TariffZone.LOWER


def zone(tariff: Tariff, y: int, mo: int, d: int, h: int, mi: int = 0) -> TariffZone:
    return tariff_zone(tariff, datetime(y, mo, d, h, mi, tzinfo=WARSAW))


def test_g11_has_one_zone() -> None:
    zones = {zone(Tariff.G11, 2026, 1, 17, h) for h in range(24)}

    assert zones == {HIGH}


@pytest.mark.parametrize(
    ("date_", "hour", "minute", "expected"),
    [
        # winter, Wednesday 2026-01-14
        ((2026, 1, 14), 5, 45, LOW),
        ((2026, 1, 14), 6, 0, HIGH),
        ((2026, 1, 14), 12, 45, HIGH),
        ((2026, 1, 14), 13, 0, LOW),
        ((2026, 1, 14), 14, 45, LOW),
        ((2026, 1, 14), 15, 0, HIGH),
        ((2026, 1, 14), 21, 45, HIGH),
        ((2026, 1, 14), 22, 0, LOW),
        ((2026, 1, 14), 23, 45, LOW),
        # summer, Wednesday 2026-06-10
        ((2026, 6, 10), 6, 0, HIGH),
        ((2026, 6, 10), 13, 0, HIGH),
        ((2026, 6, 10), 14, 45, HIGH),
        ((2026, 6, 10), 15, 0, LOW),
        ((2026, 6, 10), 16, 45, LOW),
        ((2026, 6, 10), 17, 0, HIGH),
        ((2026, 6, 10), 22, 0, LOW),
        # season switches on 1 April and 1 October
        ((2026, 3, 31), 13, 0, LOW),
        ((2026, 4, 1), 13, 0, HIGH),
        ((2026, 4, 1), 15, 0, LOW),
        ((2026, 9, 30), 15, 0, LOW),
        ((2026, 10, 1), 13, 0, LOW),
        ((2026, 10, 1), 15, 0, HIGH),
    ],
)
@pytest.mark.parametrize("tariff", [Tariff.G12, Tariff.G12W])
def test_weekday_zone_boundaries(
    tariff: Tariff,
    date_: tuple[int, int, int],
    hour: int,
    minute: int,
    expected: TariffZone,
) -> None:
    assert zone(tariff, *date_, hour, minute) is expected


def test_g12_ignores_weekends_and_holidays() -> None:
    assert zone(Tariff.G12, 2026, 1, 17, 10) is HIGH  # Saturday
    assert zone(Tariff.G12, 2026, 1, 18, 10) is HIGH  # Sunday
    assert zone(Tariff.G12, 2026, 4, 6, 10) is HIGH  # Easter Monday


@pytest.mark.parametrize("tariff", [Tariff.G12W, Tariff.G12E])
@pytest.mark.parametrize(
    "date_",
    [
        (2026, 1, 17),  # Saturday
        (2026, 1, 18),  # Sunday
        (2026, 4, 6),  # Easter Monday
        (2026, 11, 11),  # Independence Day
        (2026, 1, 6),  # Epiphany
    ],
)
def test_weekend_tariffs_are_cheap_all_day_off_work(
    tariff: Tariff, date_: tuple[int, int, int]
) -> None:
    assert {zone(tariff, *date_, h) for h in range(24)} == {LOW}


def test_working_day_after_weekend_is_normal_for_g12w() -> None:
    assert zone(Tariff.G12W, 2026, 1, 19, 10) is HIGH  # Monday


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 1, 1),
        date(2026, 1, 6),
        date(2026, 4, 5),
        date(2026, 4, 6),
        date(2026, 5, 1),
        date(2026, 5, 3),
        date(2026, 5, 24),
        date(2026, 6, 4),
        date(2026, 8, 15),
        date(2026, 11, 1),
        date(2026, 11, 11),
        date(2026, 12, 24),
        date(2026, 12, 25),
        date(2026, 12, 26),
        date(2025, 12, 24),
        date(2027, 3, 29),
        date(2027, 5, 27),
    ],
)
def test_public_holidays(day: date) -> None:
    assert is_public_holiday(day)


@pytest.mark.parametrize(
    "day", [date(2024, 12, 24), date(2026, 1, 7), date(2026, 4, 7), date(2026, 6, 5)]
)
def test_not_public_holidays(day: date) -> None:
    assert not is_public_holiday(day)


def test_zone_follows_polish_local_time_across_dst() -> None:
    # 2026-03-29 is still winter season; DST starts at 01:00 UTC.
    assert tariff_zone(Tariff.G12, datetime(2026, 3, 29, 10, tzinfo=UTC)) is HIGH
    assert tariff_zone(Tariff.G12, datetime(2026, 3, 29, 11, tzinfo=UTC)) is LOW
    # 2026-10-25 has 25 hours: 02:00 local happens at 00:00Z and again at 01:00Z.
    assert tariff_zone(Tariff.G12, datetime(2026, 10, 25, 0, tzinfo=UTC)) is LOW
    assert tariff_zone(Tariff.G12, datetime(2026, 10, 25, 1, tzinfo=UTC)) is LOW
    assert tariff_zone(Tariff.G12, datetime(2026, 10, 25, 4, tzinfo=UTC)) is LOW
    assert tariff_zone(Tariff.G12, datetime(2026, 10, 25, 5, tzinfo=UTC)) is HIGH


def test_naive_start_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        tariff_zone(Tariff.G12, datetime(2026, 1, 14, 10))


# G12e working days: pricier-zone hours per month (PGE flexible tariff table).
_WINTER = [*range(6, 13), *range(15, 22)]
G12E_HIGHER_HOURS = {
    1: _WINTER,
    2: _WINTER,
    3: [*range(6, 11), *range(15, 22)],
    4: [*range(6, 10), *range(17, 22)],
    5: [*range(6, 9), *range(17, 22)],
    6: [*range(6, 9), *range(17, 22)],
    7: [*range(6, 9), *range(17, 22)],
    8: [*range(6, 9), *range(17, 22)],
    9: [*range(6, 10), *range(17, 22)],
    10: [*range(6, 11), *range(15, 22)],
    11: _WINTER,
    12: _WINTER,
}


@pytest.mark.parametrize("month", range(1, 13))
def test_g12e_working_day_zones_per_month(month: int) -> None:
    day = next(
        date(2026, month, d)
        for d in range(1, 29)
        if date(2026, month, d).weekday() < 5
        and not is_public_holiday(date(2026, month, d))
    )

    higher = [
        h
        for h in range(24)
        if zone(Tariff.G12E, day.year, day.month, day.day, h) is HIGH
    ]

    assert higher == G12E_HIGHER_HOURS[month]


def test_g12e_month_boundaries_by_quarter() -> None:
    assert zone(Tariff.G12E, 2026, 5, 6, 8, 45) is HIGH
    assert zone(Tariff.G12E, 2026, 5, 6, 9, 0) is LOW
    assert zone(Tariff.G12E, 2026, 4, 30, 9, 45) is HIGH
    assert zone(Tariff.G12E, 2026, 5, 1, 9, 45) is LOW  # 1 May holiday
