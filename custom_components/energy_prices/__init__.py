"""Energy Prices: buy and sell prices of Polish electricity for Home Assistant."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_API_KEY,
    CONF_CLIP_NEGATIVE_SELL,
    CONF_DISTRIBUTION_RATE,
    CONF_EXCISE,
    CONF_HORIZON,
    CONF_LOW_ZONE_DISTRIBUTION_RATE,
    CONF_OUTPUT_RESOLUTION,
    CONF_PRICE_CAP,
    CONF_PRICE_SOURCE,
    CONF_PROVIDER,
    CONF_SELLER_MARGIN,
    CONF_TARIFF,
    DEFAULT_HORIZON,
    DOMAIN,
    LEGACY_OUTPUT_RESOLUTION,
)
from .coordinator import PricesCoordinator
from .fetcher import PriceFetcher
from .pricing import OutputResolution, PricingConfig
from .provider import PriceSource
from .registry import create_provider
from .settings import entry_settings
from .tariff import Tariff, has_two_zones

PLATFORMS = [Platform.SENSOR, Platform.SWITCH]

type EnergyPricesConfigEntry = ConfigEntry[PricesCoordinator]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


def _credential(settings: Mapping[str, Any]) -> str:
    """Fingerprint of the API key, so a stored backoff knows which key it is for."""
    key = settings.get(CONF_API_KEY, "")
    return hashlib.sha256(key.encode()).hexdigest() if key else ""


def _pricing_config(settings: Mapping[str, Any]) -> PricingConfig:
    """Build the pricing settings; a bad stored value is a readable setup error."""
    try:
        tariff = Tariff(settings.get(CONF_TARIFF, Tariff.G11))
        return PricingConfig(
            distribution_rate=settings[CONF_DISTRIBUTION_RATE],
            seller_margin=settings[CONF_SELLER_MARGIN],
            excise=settings[CONF_EXCISE],
            price_cap=settings.get(CONF_PRICE_CAP),
            clip_negative_sell=settings[CONF_CLIP_NEGATIVE_SELL],
            tariff=tariff,
            low_zone_distribution_rate=(
                settings.get(CONF_LOW_ZONE_DISTRIBUTION_RATE)
                if has_two_zones(tariff)
                else None
            ),
            output_resolution=OutputResolution(
                settings.get(CONF_OUTPUT_RESOLUTION, LEGACY_OUTPUT_RESOLUTION)
            ),
        )
    except (ValueError, KeyError) as error:
        raise ConfigEntryError(f"Invalid stored settings: {error}") from error


async def async_setup_entry(
    hass: HomeAssistant, entry: EnergyPricesConfigEntry
) -> bool:
    """Build the Provider, the fetch plan and the coordinator, then the sensors."""
    data = entry_settings(entry)
    pricing = _pricing_config(data)
    provider_config = {CONF_API_KEY: data[CONF_API_KEY]} if CONF_API_KEY in data else {}
    provider = create_provider(
        data[CONF_PROVIDER],
        provider_config,
        async_get_clientsession(hass),
    )
    fetcher = PriceFetcher(
        provider,
        PriceSource(data[CONF_PRICE_SOURCE]),
        data.get(CONF_HORIZON, DEFAULT_HORIZON),
        _store(hass, entry),
        dt_util.utcnow,
        credential=_credential(data),
    )
    coordinator = PricesCoordinator(
        hass, entry, provider, fetcher, pricing, key_typed=CONF_API_KEY in data
    )
    await fetcher.async_load()
    # Not async_config_entry_first_refresh: a failed first refresh (a rejected key)
    # must not stop the Tariff Zone sensor, which needs no Provider.
    await coordinator.async_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: EnergyPricesConfigEntry
) -> bool:
    """Unload the sensors."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop the stored Price Series together with the entry."""
    await _store(hass, entry).async_remove()
