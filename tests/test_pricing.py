from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.energy_prices.price_series import (
    INTERVAL_LENGTH,
    Interval,
    IntervalKind,
)
from custom_components.energy_prices.pricing import (
    PROSUMER_UPLIFT,
    VAT_RATE,
    OutputResolution,
    PricingConfig,
    price_series,
)

WARSAW = ZoneInfo("Europe/Warsaw")


def quarter_config(**kwargs: Any) -> PricingConfig:
    return PricingConfig(output_resolution=OutputResolution.QUARTER_HOURLY, **kwargs)


T0 = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)


def one(price_mwh: float, kind: IntervalKind = IntervalKind.PUBLISHED) -> Interval:
    return Interval(T0, T0 + INTERVAL_LENGTH, price_mwh, kind)


def day_series(day: date) -> tuple[Interval, ...]:
    start = datetime.combine(day, time(0), tzinfo=WARSAW).astimezone(UTC)
    next_day = day + timedelta(days=1)
    end = datetime.combine(next_day, time(0), tzinfo=WARSAW).astimezone(UTC)
    out = []
    while start < end:
        out.append(
            Interval(start, start + INTERVAL_LENGTH, 400.0, IntervalKind.PUBLISHED)
        )
        start += INTERVAL_LENGTH
    return tuple(out)


def test_vat_and_prosumer_uplift_are_separate_constants() -> None:
    assert VAT_RATE == 0.23
    assert PROSUMER_UPLIFT == 0.23


@pytest.mark.parametrize(
    ("price_mwh", "cap", "expected"),
    [
        (400.0, None, (0.4 + 0.1 + 0.005 + 0.3) * 1.23),
        (400.0, 0.6, (0.4 + 0.1 + 0.005 + 0.3) * 1.23),
        (900.0, 0.6, (0.6 + 0.1 + 0.005 + 0.3) * 1.23),
        (900.0, None, (0.9 + 0.1 + 0.005 + 0.3) * 1.23),
        (-100.0, None, (-0.1 + 0.1 + 0.005 + 0.3) * 1.23),
        (-100.0, 0.6, (-0.1 + 0.1 + 0.005 + 0.3) * 1.23),
    ],
)
def test_buy_price(price_mwh: float, cap: float | None, expected: float) -> None:
    config = quarter_config(
        distribution_rate=0.3, seller_margin=0.1, excise=0.005, price_cap=cap
    )

    result = price_series([one(price_mwh)], config)

    assert result.buy[0].price_pln_kwh == pytest.approx(expected)


@pytest.mark.parametrize(
    ("price_mwh", "clip", "expected"),
    [
        (400.0, False, 0.4 * 1.23),
        (400.0, True, 0.4 * 1.23),
        (-100.0, False, -0.1 * 1.23),
        (-100.0, True, 0.0),
    ],
)
def test_sell_price(price_mwh: float, clip: bool, expected: float) -> None:
    config = quarter_config(
        distribution_rate=0.3,
        seller_margin=0.1,
        excise=0.005,
        price_cap=0.2,
        clip_negative_sell=clip,
    )

    result = price_series([one(price_mwh)], config)

    assert result.sell[0].price_pln_kwh == pytest.approx(expected)


def test_clip_flag_does_not_touch_buy_price() -> None:
    config = quarter_config(distribution_rate=0.3, clip_negative_sell=True)

    result = price_series([one(-100.0)], config)

    assert result.buy[0].price_pln_kwh == pytest.approx((-0.1 + 0.3) * 1.23)


def test_kind_is_carried_to_both_results() -> None:
    config = quarter_config(distribution_rate=0.3)
    series = [one(400.0, IntervalKind.FORECAST), one(400.0)]
    expected = [IntervalKind.FORECAST, IntervalKind.PUBLISHED]

    result = price_series(series, config)

    assert [p.kind for p in result.buy] == expected
    assert [p.kind for p in result.sell] == expected


@pytest.mark.parametrize(
    ("day", "count"),
    [
        (date(2026, 3, 29), 92),
        (date(2026, 6, 10), 96),
        (date(2026, 10, 25), 100),
    ],
)
def test_dst_days_keep_every_interval_once(day: date, count: int) -> None:
    series = day_series(day)
    config = quarter_config(distribution_rate=0.3)

    result = price_series(series, config)

    assert len(series) == count
    assert len(result.buy) == len(result.sell) == count
    assert [p.start for p in result.buy] == [i.start for i in series]
    assert len({p.start for p in result.buy}) == count


def test_interval_rejects_naive_bounds() -> None:
    with pytest.raises(ValueError, match="UTC"):
        Interval(
            datetime(2026, 1, 1),
            datetime(2026, 1, 1, 0, 15),
            1.0,
            IntervalKind.PUBLISHED,
        )


def test_interval_rejects_non_utc_bounds() -> None:
    local = datetime(2026, 6, 1, 12, tzinfo=WARSAW)

    with pytest.raises(ValueError, match="UTC"):
        Interval(local, local + INTERVAL_LENGTH, 1.0, IntervalKind.PUBLISHED)
