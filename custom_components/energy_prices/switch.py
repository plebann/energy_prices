"""Price Cap switch: turns the Price Cap on or off from outside the integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import EnergyPricesConfigEntry
from .const import DOMAIN
from .coordinator import PricesCoordinator


# Home Assistant fixes this platform signature: async, with no await needed here.
async def async_setup_entry(  # NOSONAR(S7503)
    hass: HomeAssistant,
    entry: EnergyPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Price Cap switch."""
    async_add_entities([PriceCapSwitch(entry.runtime_data, entry)])


class PriceCapSwitch(RestoreEntity, SwitchEntity):
    """Whether the Price Cap is in force; on until turned off, and remembered."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_cap_enabled"
    _attr_should_poll = False

    def __init__(
        self, coordinator: PricesCoordinator, entry: EnergyPricesConfigEntry
    ) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_price_cap_enabled"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Energy Prices",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last state; a switch never seen before starts on."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_OFF:
            self._coordinator.async_set_price_cap_enabled(False)

    @property
    def available(self) -> bool:
        return self._coordinator.price_cap is not None

    @property
    def is_on(self) -> bool:
        return self._coordinator.price_cap_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._coordinator.async_set_price_cap_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._coordinator.async_set_price_cap_enabled(False)
        self.async_write_ha_state()
