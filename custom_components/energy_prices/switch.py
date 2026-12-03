"""Price Cap switch: turns the Price Cap on or off from outside the integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import (
    ExtraStoredData,
    RestoredExtraData,
    RestoreEntity,
)

from . import EnergyPricesConfigEntry
from .coordinator import PricesCoordinator
from .device import device_info

_ENABLED = "enabled"


# Home Assistant fixes this platform signature: async, with an unused hass.
async def async_setup_entry(  # NOSONAR(S7503)
    hass: HomeAssistant,  # NOSONAR(S1172)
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
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Restore the last state; a switch never seen before starts on."""
        await super().async_added_to_hass()
        extra = await self.async_get_last_extra_data()
        if extra is not None and extra.as_dict().get(_ENABLED) is False:
            self._coordinator.async_set_price_cap_enabled(False)

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        """Keep the on/off choice apart from availability: an unavailable switch
        (no cap configured) must not forget that it was turned off."""
        return RestoredExtraData({_ENABLED: self._coordinator.price_cap_enabled})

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
