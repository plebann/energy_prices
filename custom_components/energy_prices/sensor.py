"""Buy Price and Sell Price sensors."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import EnergyPricesConfigEntry
from .const import CONF_HORIZON, DEFAULT_HORIZON, DOMAIN
from .coordinator import PricesCoordinator
from .price_series import IntervalKind
from .pricing import PricedInterval, PricedSeries
from .provider import LOCAL_TIMEZONE
from .settings import entry_settings


class PriceKind(StrEnum):
    """Which customer price a sensor shows."""

    BUY = "buy"
    SELL = "sell"


PRICE_DECIMALS = 5
_INTERVAL_MINUTES = (0, 15, 30, 45)


# Home Assistant fixes this platform signature: async, with an unused ``hass``.
async def async_setup_entry(  # NOSONAR(S7503)
    hass: HomeAssistant,  # NOSONAR(S1172)
    entry: EnergyPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Buy Price and Sell Price sensors."""
    coordinator = entry.runtime_data
    horizon = entry_settings(entry).get(CONF_HORIZON, DEFAULT_HORIZON)
    async_add_entities(
        [
            PriceSensor(coordinator, entry, PriceKind.BUY, lambda s: s.buy, horizon),
            PriceSensor(coordinator, entry, PriceKind.SELL, lambda s: s.sell, horizon),
        ]
    )


def _round(price: float) -> float:
    return round(price, PRICE_DECIMALS)


def _item(interval: PricedInterval) -> dict[str, Any]:
    return {
        "start": interval.start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "end": interval.end.astimezone(LOCAL_TIMEZONE).isoformat(),
        "price": _round(interval.price_pln_kwh),
        "forecast": interval.kind is IntervalKind.FORECAST,
    }


class PriceSensor(CoordinatorEntity[PricesCoordinator], SensorEntity):
    """The price of the current Interval, with the series of today and tomorrow."""

    # Two long lists per state would exceed the recorder's attribute size limit.
    _unrecorded_attributes = frozenset({"today", "tomorrow", "later"})

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "PLN/kWh"
    _attr_suggested_display_precision = 4

    def __init__(
        self,
        coordinator: PricesCoordinator,
        entry: EnergyPricesConfigEntry,
        kind: PriceKind,
        select: Callable[[PricedSeries], Sequence[PricedInterval]],
        horizon: int,
    ) -> None:
        super().__init__(coordinator)
        self._select = select
        self._horizon = horizon
        self._attr_translation_key = f"{kind}_price"
        self._attr_unique_id = f"{entry.entry_id}_{kind}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Energy Prices",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Re-evaluate at every Interval boundary, without asking the Provider."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_utc_time_change(
                self.hass, self._at_boundary, minute=_INTERVAL_MINUTES, second=0
            )
        )

    @callback
    def _at_boundary(self, _now: datetime) -> None:
        self.async_write_ha_state()

    def _intervals(self) -> Sequence[PricedInterval]:
        data = self.coordinator.data
        return () if data is None else self._select(data)

    def _current(self) -> PricedInterval | None:
        now = dt_util.utcnow()
        for interval in self._intervals():
            if interval.start <= now < interval.end:
                return interval
        return None

    @property
    def available(self) -> bool:
        return self._current() is not None

    @property
    def native_value(self) -> float | None:
        current = self._current()
        return None if current is None else _round(current.price_pln_kwh)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        today = dt_util.utcnow().astimezone(LOCAL_TIMEZONE).date()
        tomorrow = today + timedelta(days=1)
        last_day = today + timedelta(days=self._horizon)
        by_day: dict[date, list[dict[str, Any]]] = {today: [], tomorrow: []}
        later: list[dict[str, Any]] = []
        for interval in self._intervals():
            day = interval.start.astimezone(LOCAL_TIMEZONE).date()
            if day in by_day:
                by_day[day].append(_item(interval))
            elif tomorrow < day <= last_day:
                later.append(_item(interval))
        current = self._current()
        attributes: dict[str, Any] = {
            "today": by_day[today],
            "tomorrow": by_day[tomorrow],
            "is_forecast": None
            if current is None
            else current.kind is IntervalKind.FORECAST,
        }
        if self._horizon > 1:
            attributes["later"] = later
        return attributes
