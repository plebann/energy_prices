"""Buy Price and Sell Price sensors."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_utc_time_change,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import EnergyPricesConfigEntry
from .const import CONF_HORIZON, CONF_TARIFF, DEFAULT_HORIZON, DOMAIN
from .coordinator import PricesCoordinator
from .device import device_info
from .price_series import IntervalKind
from .pricing import PricedInterval, PricedSeries
from .provider import LOCAL_TIMEZONE
from .settings import entry_settings
from .tariff import (
    Tariff,
    TariffZone,
    has_two_zones,
    next_low_zone_end,
    next_low_zone_start,
    next_zone_change,
    tariff_zone,
)


class PriceKind(StrEnum):
    """Which customer price a sensor shows."""

    BUY = "buy"
    SELL = "sell"


class LowZoneBound(StrEnum):
    """Which edge of the low Tariff Zone a sensor shows."""

    START = "start"
    END = "end"


PRICE_DECIMALS = 5
_INTERVAL_MINUTES = (0, 15, 30, 45)
_DAY_ATTRIBUTES = ("prices_today", "prices_tomorrow", "prices_d2", "prices_d3")


# Home Assistant fixes this platform signature: async, with no await needed here.
async def async_setup_entry(  # NOSONAR(S7503)
    hass: HomeAssistant,
    entry: EnergyPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the price sensors, the Price Cap sensor and the zone sensors if any."""
    coordinator = entry.runtime_data
    settings = entry_settings(entry)
    horizon = settings.get(CONF_HORIZON, DEFAULT_HORIZON)
    entities: list[SensorEntity] = [
        PriceSensor(coordinator, entry, PriceKind.BUY, lambda s: s.buy, horizon),
        PriceSensor(coordinator, entry, PriceKind.SELL, lambda s: s.sell, horizon),
        PriceCapSensor(coordinator, entry),
    ]
    tariff = Tariff(settings.get(CONF_TARIFF, Tariff.G11))
    if has_two_zones(tariff):
        entities += [
            TariffZoneSensor(entry, tariff),
            LowZoneSensor(entry, tariff, LowZoneBound.START, next_low_zone_start),
            LowZoneSensor(entry, tariff, LowZoneBound.END, next_low_zone_end),
        ]
    else:
        _remove_tariff_entities(hass, entry)
    async_add_entities(entities)


def _remove_tariff_entities(
    hass: HomeAssistant, entry: EnergyPricesConfigEntry
) -> None:
    """Drop the zone entities left over from an earlier two-zone Tariff."""
    registry = er.async_get(hass)
    unique_ids = [
        _tariff_zone_unique_id(entry),
        *(f"{entry.entry_id}_low_zone_{kind}" for kind in LowZoneBound),
    ]
    for unique_id in unique_ids:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
        if entity_id is not None:
            registry.async_remove(entity_id)


def _round(price: float) -> float:
    return round(price, PRICE_DECIMALS)


def _item(interval: PricedInterval) -> dict[str, Any]:
    """The `{time, price}` shape EnergyOptimizer reads from its price sensors."""
    return {
        "time": interval.start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "price": _round(interval.price_pln_kwh),
    }


class PriceSensor(CoordinatorEntity[PricesCoordinator], SensorEntity):
    """The price of the current Interval, with the series of today and tomorrow."""

    # Long lists per state would exceed the recorder's attribute size limit.
    _unrecorded_attributes = frozenset({*_DAY_ATTRIBUTES, "prices"})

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
        self._attr_device_info = device_info(entry)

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
        self._unsub_timer = None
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
        # One list per day D..D+horizon; D+2 and D+3 exist only for a longer horizon.
        days = {
            today + timedelta(days=offset): name
            for offset, name in enumerate(_DAY_ATTRIBUTES[: self._horizon + 1])
        }
        by_name: dict[str, list[dict[str, Any]]] = {name: [] for name in days.values()}
        for interval in self._intervals():
            name = days.get(interval.start.astimezone(LOCAL_TIMEZONE).date())
            if name is not None:
                by_name[name].append(_item(interval))
        current = self._current()
        return {
            **by_name,
            "prices": [item for items in by_name.values() for item in items],
            "is_forecast": None
            if current is None
            else current.kind is IntervalKind.FORECAST,
        }


class PriceCapSensor(SensorEntity):
    """The configured Price Cap value, shown whether or not the cap is in force."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_cap"
    _attr_native_unit_of_measurement = "PLN/kWh"
    _attr_should_poll = False

    def __init__(
        self, coordinator: PricesCoordinator, entry: EnergyPricesConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_price_cap"
        self._attr_device_info = device_info(entry)

    @property
    def available(self) -> bool:
        return self._coordinator.price_cap is not None

    @property
    def native_value(self) -> float | None:
        return self._coordinator.price_cap


def _tariff_zone_unique_id(entry: EnergyPricesConfigEntry) -> str:
    return f"{entry.entry_id}_tariff_zone"


class _TariffTimedSensor(SensorEntity):
    """A sensor of the Tariff and local time alone, rewritten when it goes stale."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, entry: EnergyPricesConfigEntry, tariff: Tariff, unique_id: str
    ) -> None:
        self._tariff = tariff
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._attr_unique_id = unique_id
        self._attr_device_info = device_info(entry)

    def _next_refresh(self, now: datetime) -> datetime | None:
        """The moment after `now` when the state changes, if any."""
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        """Write the state when it changes, without asking the Provider."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_timer)
        self._schedule_next_change()

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    def _schedule_next_change(self) -> None:
        at = self._next_refresh(dt_util.utcnow())
        if at is None:
            return
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._at_boundary, at
        )

    @callback
    def _at_boundary(self, _now: datetime) -> None:
        self._unsub_timer = None
        self.async_write_ha_state()
        self._schedule_next_change()


class TariffZoneSensor(_TariffTimedSensor):
    """The Tariff Zone of the current moment, from the Tariff and local time alone."""

    _attr_translation_key = "tariff_zone"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [zone.value for zone in TariffZone]

    def __init__(self, entry: EnergyPricesConfigEntry, tariff: Tariff) -> None:
        super().__init__(entry, tariff, _tariff_zone_unique_id(entry))

    def _next_refresh(self, now: datetime) -> datetime | None:
        change = next_zone_change(self._tariff, now)
        return None if change is None else change.at

    @property
    def native_value(self) -> str:
        return tariff_zone(self._tariff, dt_util.utcnow()).value


class LowZoneSensor(_TariffTimedSensor):
    """When the next run of the low Tariff Zone begins or ends (always ahead).

    The value is the moment the state next changes, so each sensor refreshes
    itself exactly when its value passes: the start when the low zone begins,
    the end when it ends.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        entry: EnergyPricesConfigEntry,
        tariff: Tariff,
        kind: LowZoneBound,
        next_moment: Callable[[Tariff, datetime], datetime | None],
    ) -> None:
        super().__init__(entry, tariff, f"{entry.entry_id}_low_zone_{kind}")
        self._next_moment = next_moment
        self._attr_translation_key = f"low_zone_{kind}"

    def _next_refresh(self, now: datetime) -> datetime | None:
        return self._next_moment(self._tariff, now)

    @property
    def native_value(self) -> datetime | None:
        return self._next_moment(self._tariff, dt_util.utcnow())
