"""Energy Prices: buy and sell prices of Polish electricity for Home Assistant."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_API_KEY,
    CONF_CLIP_NEGATIVE_SELL,
    CONF_DISTRIBUTION_RATE,
    CONF_EXCISE,
    CONF_HORIZON,
    CONF_PRICE_CAP,
    CONF_PRICE_SOURCE,
    CONF_PROVIDER,
    CONF_SELLER_MARGIN,
    DEFAULT_HORIZON,
    DOMAIN,
)
from .coordinator import PricesCoordinator
from .fetcher import PriceFetcher
from .pricing import OutputResolution, PricingConfig
from .provider import PriceSource
from .registry import create_provider
from .settings import entry_settings
from .tariff import Tariff

PLATFORMS = [Platform.SENSOR]

type EnergyPricesConfigEntry = ConfigEntry[PricesCoordinator]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


async def async_setup_entry(
    hass: HomeAssistant, entry: EnergyPricesConfigEntry
) -> bool:
    """Build the Provider, the fetch plan and the coordinator, then the sensors."""
    data = entry_settings(entry)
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
    )
    pricing = PricingConfig(
        distribution_rate=data[CONF_DISTRIBUTION_RATE],
        seller_margin=data[CONF_SELLER_MARGIN],
        excise=data[CONF_EXCISE],
        price_cap=data.get(CONF_PRICE_CAP),
        clip_negative_sell=data[CONF_CLIP_NEGATIVE_SELL],
        tariff=Tariff.G11,
        output_resolution=OutputResolution.QUARTER_HOURLY,
    )
    coordinator = PricesCoordinator(
        hass, entry, provider, fetcher, pricing, key_typed=CONF_API_KEY in data
    )
    await fetcher.async_load()
    await coordinator.async_config_entry_first_refresh()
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
