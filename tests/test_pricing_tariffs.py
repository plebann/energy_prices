from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.energy_prices.price_series import (
    INTERVAL_LENGTH,
    Interval,
    IntervalKind,
)
from custom_components.energy_prices.pricing import (
    OutputResolution,
    PricingConfig,
    price_series,
)
from custom_components.energy_prices.tariff import Tariff, TariffZone, tariff_zone

WARSAW = ZoneInfo("Europe/Warsaw")
HOURLY = OutputResolution.HOURLY
QUARTER = OutputResolution.QUARTER_HOURLY
PUBLISHED = IntervalKind.PUBLISHED
FORECAST = IntervalKind.FORECAST


def quarters(
    start: datetime, prices: list[float], kinds: list[IntervalKind] | None = None
) -> list[Interval]:
    kinds = kinds or [PUBLISHED] * len(prices)
    return [
        Interval(
            start + i * INTERVAL_LENGTH,
            start + (i + 1) * INTERVAL_LENGTH,
            price,
            kind,
        )
        for i, (price, kind) in enumerate(zip(prices, kinds, strict=True))
    ]


def day_series(day: date) -> list[Interval]:
    start = datetime.combine(day, time(0), tzinfo=WARSAW).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=WARSAW)
    count = int((end.astimezone(UTC) - start) / INTERVAL_LENGTH)
    return quarters(start, [400.0] * count)


def test_two_zone_tariff_picks_rate_by_zone() -> None:
    config = PricingConfig(
        distribution_rate=0.4,
        lower_zone_distribution_rate=0.1,
        tariff=Tariff.G12,
        output_resolution=QUARTER,
    )
    start = datetime(2026, 1, 14, 5, 45, tzinfo=WARSAW).astimezone(UTC)

    result = price_series(quarters(start, [0.0, 0.0]), config)

    assert result.buy[0].price_pln_kwh == pytest.approx(0.1 * 1.23)
    assert result.buy[1].price_pln_kwh == pytest.approx(0.4 * 1.23)


def test_g11_rejects_second_rate_and_two_zone_requires_it() -> None:
    with pytest.raises(ValueError, match="lower_zone"):
        PricingConfig(distribution_rate=0.3, lower_zone_distribution_rate=0.1)
    with pytest.raises(ValueError, match="lower_zone"):
        PricingConfig(distribution_rate=0.3, tariff=Tariff.G12W)


def test_hour_is_mean_of_four_quarters_before_formulas() -> None:
    config = PricingConfig(
        distribution_rate=0.3,
        seller_margin=0.1,
        price_cap=0.5,
        output_resolution=HOURLY,
    )
    hour = datetime(2026, 1, 15, 10, tzinfo=UTC)

    # mean 600 PLN/MWh: capped at 0.5 although two quarters are below the cap
    result = price_series(quarters(hour, [200.0, 200.0, 1000.0, 1000.0]), config)

    assert len(result.buy) == 1
    assert (result.buy[0].start, result.buy[0].end) == (hour, hour + timedelta(hours=1))
    assert result.buy[0].price_pln_kwh == pytest.approx((0.5 + 0.1 + 0.3) * 1.23)
    assert result.sell[0].price_pln_kwh == pytest.approx(0.6 * 1.23)


def test_hourly_clipping_acts_on_the_hourly_mean() -> None:
    config = PricingConfig(
        distribution_rate=0.3, clip_negative_sell=True, output_resolution=HOURLY
    )
    hour = datetime(2026, 1, 15, 10, tzinfo=UTC)

    positive = price_series(quarters(hour, [-100.0, -100.0, -100.0, 700.0]), config)
    negative = price_series(quarters(hour, [-100.0, -100.0, -100.0, 200.0]), config)

    assert positive.sell[0].price_pln_kwh == pytest.approx(0.1 * 1.23)
    assert negative.sell[0].price_pln_kwh == 0.0


def test_hour_with_missing_quarter_is_not_emitted() -> None:
    config = PricingConfig(distribution_rate=0.3, output_resolution=HOURLY)
    h10 = datetime(2026, 1, 15, 10, tzinfo=UTC)
    h11 = h10 + timedelta(hours=1)
    series = quarters(h10, [400.0] * 3) + quarters(h11, [400.0] * 4)

    result = price_series(series, config)

    assert [p.start for p in result.buy] == [h11]
    assert [p.start for p in result.sell] == [h11]


def test_hour_is_forecast_when_any_quarter_is_forecast() -> None:
    config = PricingConfig(distribution_rate=0.3, output_resolution=HOURLY)
    h10 = datetime(2026, 1, 15, 10, tzinfo=UTC)
    series = quarters(h10, [1.0] * 4, [PUBLISHED, PUBLISHED, PUBLISHED, FORECAST])
    series += quarters(h10 + timedelta(hours=1), [1.0] * 4)

    result = price_series(series, config)

    assert [p.kind for p in result.buy] == [FORECAST, PUBLISHED]
    assert [p.kind for p in result.sell] == [FORECAST, PUBLISHED]


@pytest.mark.parametrize(
    ("day", "count"),
    [(date(2026, 3, 29), 23), (date(2026, 6, 10), 24), (date(2026, 10, 25), 25)],
)
def test_hourly_output_has_23_24_or_25_hours(day: date, count: int) -> None:
    config = PricingConfig(distribution_rate=0.3, output_resolution=HOURLY)

    result = price_series(day_series(day), config)

    assert len(result.buy) == len(result.sell) == count
    assert len({p.start for p in result.buy}) == count


def test_repeated_0200_hour_is_two_different_hours() -> None:
    config = PricingConfig(distribution_rate=0.3, output_resolution=HOURLY)
    first = datetime(2026, 10, 25, 0, tzinfo=UTC)  # 02:00 CEST
    second = first + timedelta(hours=1)  # 02:00 CET
    series = quarters(first, [100.0] * 4) + quarters(second, [500.0] * 4)

    result = price_series(series, config)

    assert [p.start for p in result.buy] == [first, second]
    assert result.sell[0].price_pln_kwh == pytest.approx(0.1 * 1.23)
    assert result.sell[1].price_pln_kwh == pytest.approx(0.5 * 1.23)


def test_hourly_zone_taken_at_start_of_hour() -> None:
    config = PricingConfig(
        distribution_rate=0.4,
        lower_zone_distribution_rate=0.1,
        tariff=Tariff.G12,
        output_resolution=HOURLY,
    )
    start = datetime(2026, 1, 14, 12, tzinfo=WARSAW).astimezone(UTC)

    result = price_series(quarters(start, [0.0] * 8), config)

    assert [p.price_pln_kwh for p in result.buy] == pytest.approx(
        [0.4 * 1.23, 0.1 * 1.23]
    )


def test_duplicate_quarter_is_rejected() -> None:
    config = PricingConfig(distribution_rate=0.3, output_resolution=HOURLY)
    hour = datetime(2026, 1, 15, 10, tzinfo=UTC)
    series = quarters(hour, [1.0] * 4) + quarters(hour, [2.0])

    with pytest.raises(ValueError, match="duplicate"):
        price_series(series, config)


def test_two_zone_rates_per_hour_on_25_hour_day() -> None:
    config = PricingConfig(
        distribution_rate=0.4,
        lower_zone_distribution_rate=0.1,
        tariff=Tariff.G12,
        output_resolution=HOURLY,
    )

    result = price_series(day_series(date(2026, 10, 25)), config)

    assert len(result.buy) == 25
    for priced in result.buy:
        local = priced.start.astimezone(WARSAW)
        cheap = local.hour < 6 or local.hour >= 22 or 13 <= local.hour < 15
        rate = 0.1 if cheap else 0.4
        assert priced.price_pln_kwh == pytest.approx((0.4 + rate) * 1.23)


def test_default_output_resolution_is_hourly() -> None:
    assert PricingConfig(distribution_rate=0.3).output_resolution is HOURLY


@pytest.mark.parametrize("resolution", [HOURLY, QUARTER])
@pytest.mark.parametrize(
    ("day", "tariff"),
    [
        (date(2026, 1, 14), Tariff.G12),
        (date(2026, 6, 10), Tariff.G12),
        (date(2026, 5, 6), Tariff.G12E),
        (date(2026, 4, 8), Tariff.G12E),
        (date(2026, 3, 11), Tariff.G12E),
        (date(2026, 10, 7), Tariff.G12E),
        (date(2026, 1, 17), Tariff.G12W),
    ],
)
def test_rate_follows_zone_in_both_resolutions(
    day: date, tariff: Tariff, resolution: OutputResolution
) -> None:
    config = PricingConfig(
        distribution_rate=0.4,
        lower_zone_distribution_rate=0.1,
        tariff=tariff,
        output_resolution=resolution,
    )

    result = price_series(day_series(day), config)

    assert len(result.buy) == (24 if resolution is HOURLY else 96)
    for priced in result.buy:
        expected = tariff_zone(tariff, priced.start)
        rate = 0.4 if expected is TariffZone.HIGHER else 0.1
        assert priced.price_pln_kwh == pytest.approx((0.4 + rate) * 1.23)
