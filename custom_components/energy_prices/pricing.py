"""Pricing: turns a Price Series into Buy Price and Sell Price series.

Pure module: no Home Assistant, no network.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .price_series import INTERVAL_LENGTH, Interval, IntervalKind
from .tariff import Tariff, TariffZone, has_two_zones, tariff_zone

VAT_RATE = 0.23
PROSUMER_UPLIFT = 0.23
_KWH_PER_MWH = 1000.0
_HOUR = timedelta(hours=1)
_QUARTERS_PER_HOUR = _HOUR // INTERVAL_LENGTH


class OutputResolution(StrEnum):
    """Length of the Output Intervals: one hour or one 15-minute Interval."""

    HOURLY = "60"
    QUARTER_HOURLY = "15"


@dataclass(frozen=True, slots=True)
class PricingConfig:
    """Pricing settings; all amounts net PLN/kWh.

    `distribution_rate` is the Distribution Rate of the only Tariff Zone (G11) or of
    the `high` Tariff Zone; `lower_zone_distribution_rate` is that of the `low`
    Tariff Zone and is required for exactly the two-zone Tariffs. (The name predates
    the glossary; the stored option key keeps it, so existing entries still load.)
    """

    distribution_rate: float
    seller_margin: float = 0.0
    excise: float = 0.0
    price_cap: float | None = None
    clip_negative_sell: bool = False
    tariff: Tariff = Tariff.G11
    lower_zone_distribution_rate: float | None = None
    output_resolution: OutputResolution = OutputResolution.HOURLY

    def __post_init__(self) -> None:
        two_zones = has_two_zones(self.tariff)
        if two_zones != (self.lower_zone_distribution_rate is not None):
            raise ValueError(
                "lower_zone_distribution_rate is required for two-zone Tariffs "
                "and not allowed for G11"
            )

    def distribution_rate_for(self, zone: TariffZone) -> float:
        """Distribution Rate of the given Tariff Zone."""
        if zone is TariffZone.LOW and self.lower_zone_distribution_rate is not None:
            return self.lower_zone_distribution_rate
        return self.distribution_rate


@dataclass(frozen=True, slots=True)
class PricedInterval:
    """One Output Interval with its customer price in PLN/kWh."""

    start: datetime
    end: datetime
    price_pln_kwh: float
    kind: IntervalKind


@dataclass(frozen=True, slots=True)
class PricedSeries:
    """Buy Price and Sell Price for the same Output Intervals."""

    buy: tuple[PricedInterval, ...]
    sell: tuple[PricedInterval, ...]


def buy_price(energy_pln_kwh: float, config: PricingConfig, zone: TariffZone) -> float:
    """Buy Price: the Price Cap limits only the energy component."""
    energy = energy_pln_kwh
    if config.price_cap is not None:
        energy = min(energy, config.price_cap)
    net = (
        energy
        + config.seller_margin
        + config.excise
        + config.distribution_rate_for(zone)
    )
    return net * (1 + VAT_RATE)


def sell_price(energy_pln_kwh: float, config: PricingConfig) -> float:
    """Sell Price: Price Source price plus Prosumer Uplift, no VAT, margin or excise."""
    energy = energy_pln_kwh
    if config.clip_negative_sell:
        energy = max(energy, 0.0)
    return energy * (1 + PROSUMER_UPLIFT)


def price_series(series: Iterable[Interval], config: PricingConfig) -> PricedSeries:
    """Price every Output Interval, keeping order and kind.

    The Price Source price of an Output Interval is formed first (the mean of its four
    Intervals when hourly); Price Cap, margin, excise, distribution and clipping then
    apply to that price. The Tariff Zone is taken at the start of the Output Interval.
    """
    buy: list[PricedInterval] = []
    sell: list[PricedInterval] = []
    for start, end, price_mwh, kind in _output_intervals(series, config):
        energy = price_mwh / _KWH_PER_MWH
        zone = tariff_zone(config.tariff, start)
        buy.append(PricedInterval(start, end, buy_price(energy, config, zone), kind))
        sell.append(PricedInterval(start, end, sell_price(energy, config), kind))
    return PricedSeries(buy=tuple(buy), sell=tuple(sell))


def _output_intervals(
    series: Iterable[Interval], config: PricingConfig
) -> Iterator[tuple[datetime, datetime, float, IntervalKind]]:
    """(start, end, net PLN/MWh, kind) per Output Interval."""
    if config.output_resolution is OutputResolution.QUARTER_HOURLY:
        for interval in series:
            yield (
                interval.start,
                interval.end,
                interval.price_net_pln_mwh,
                interval.kind,
            )
        return
    hours: dict[datetime, dict[datetime, Interval]] = defaultdict(dict)
    for interval in series:
        hour_start = interval.start.replace(minute=0, second=0, microsecond=0)
        if interval.start in hours[hour_start]:
            raise ValueError(f"duplicate Interval at {interval.start.isoformat()}")
        hours[hour_start][interval.start] = interval
    for hour_start in sorted(hours):
        quarters = [
            hours[hour_start].get(hour_start + n * INTERVAL_LENGTH)
            for n in range(_QUARTERS_PER_HOUR)
        ]
        complete = [q for q in quarters if q is not None]
        if len(complete) < _QUARTERS_PER_HOUR:
            continue
        mean = sum(q.price_net_pln_mwh for q in complete) / _QUARTERS_PER_HOUR
        kind = (
            IntervalKind.FORECAST
            if any(q.kind is IntervalKind.FORECAST for q in complete)
            else IntervalKind.PUBLISHED
        )
        yield hour_start, hour_start + _HOUR, mean, kind
