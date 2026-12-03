"""The one Energy Prices device that all entities belong to."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN


def device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the device of ``entry``."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Energy Prices",
        entry_type=DeviceEntryType.SERVICE,
    )
