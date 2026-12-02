"""Pricing: turns a Price Series into Buy Price and Sell Price series.

Pure module: no Home Assistant, no network.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .price_series import Interval, IntervalKind

VAT_RATE = 0.23
PROSUMER_UPLIFT = 0.23
_KWH_PER_MWH = 1000.0


@dataclass(frozen=True, slots=True)
class PricingConfig:
    """Pricing settings for a single-zone Tariff (G11); all amounts net PLN/kWh."""

    distribution_rate: float
    seller_margin: float = 0.0
    excise: float = 0.0
    price_cap: float | None = None
    clip_negative_sell: bool = False


@dataclass(frozen=True, slots=True)
class PricedInterval:
    """One Interval with its customer price in PLN/kWh."""

    start: datetime
    end: datetime
    price_pln_kwh: float
    kind: IntervalKind


@dataclass(frozen=True, slots=True)
class PricedSeries:
    """Buy Price and Sell Price for the same Intervals."""

    buy: tuple[PricedInterval, ...]
    sell: tuple[PricedInterval, ...]


def buy_price(energy_pln_kwh: float, config: PricingConfig) -> float:
    """Buy Price: the Price Cap limits only the energy component."""
    energy = energy_pln_kwh
    if config.price_cap is not None:
        energy = min(energy, config.price_cap)
    net = energy + config.seller_margin + config.excise + config.distribution_rate
    return net * (1 + VAT_RATE)


def sell_price(energy_pln_kwh: float, config: PricingConfig) -> float:
    """Sell Price: Price Source price plus Prosumer Uplift, no VAT, margin or excise."""
    energy = energy_pln_kwh
    if config.clip_negative_sell:
        energy = max(energy, 0.0)
    return energy * (1 + PROSUMER_UPLIFT)


def price_series(series: Iterable[Interval], config: PricingConfig) -> PricedSeries:
    """Price every Interval, keeping order, bounds and kind."""
    buy: list[PricedInterval] = []
    sell: list[PricedInterval] = []
    for interval in series:
        energy = interval.price_net_pln_mwh / _KWH_PER_MWH
        buy.append(
            PricedInterval(
                interval.start, interval.end, buy_price(energy, config), interval.kind
            )
        )
        sell.append(
            PricedInterval(
                interval.start, interval.end, sell_price(energy, config), interval.kind
            )
        )
    return PricedSeries(buy=tuple(buy), sell=tuple(sell))
