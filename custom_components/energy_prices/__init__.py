"""Energy Prices: buy and sell prices of Polish electricity for Home Assistant."""

from __future__ import annotations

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
    CONF_LOWER_ZONE_DISTRIBUTION_RATE,
    CONF_PRICE_CAP,
    CONF_PRICE_SOURCE,
    CONF_PROVIDER,
    CONF_SELLER_MARGIN,
    CONF_TARIFF,
    DEFAULT_HORIZON,
    DEFAULT_PROVIDER_ID,
    DOMAIN,
    output_resolution,
)
from .coordinator import PricesCoordinator
from .fetcher import PriceFetcher
from .pricing import OutputResolution, PricingConfig
from .provider import PriceSource
from .registry import create_provider
from .tariff import Tariff, has_two_zones

PLATFORMS = [Platform.SENSOR]

type EnergyPricesConfigEntry = ConfigEntry[PricesCoordinator]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


def _pricing_config(entry: ConfigEntry) -> PricingConfig:
    """Build the pricing settings; a bad stored value is a readable setup error."""
    data = entry.data
    try:
        tariff = Tariff(data.get(CONF_TARIFF, Tariff.G11))
        return PricingConfig(
            distribution_rate=data[CONF_DISTRIBUTION_RATE],
            seller_margin=data[CONF_SELLER_MARGIN],
            excise=data[CONF_EXCISE],
            price_cap=data.get(CONF_PRICE_CAP),
            clip_negative_sell=data[CONF_CLIP_NEGATIVE_SELL],
            tariff=tariff,
            lower_zone_distribution_rate=(
                data.get(CONF_LOWER_ZONE_DISTRIBUTION_RATE)
                if has_two_zones(tariff)
                else None
            ),
            output_resolution=OutputResolution(output_resolution(data, entry.options)),
        )
    except (ValueError, KeyError) as error:
        raise ConfigEntryError(f"Invalid stored settings: {error}") from error


async def async_setup_entry(
    hass: HomeAssistant, entry: EnergyPricesConfigEntry
) -> bool:
    """Build the Provider, the fetch plan and the coordinator, then the sensors."""
    data = entry.data
    pricing = _pricing_config(entry)
    provider_config = {CONF_API_KEY: data[CONF_API_KEY]} if CONF_API_KEY in data else {}
    provider = create_provider(
        data.get(CONF_PROVIDER, DEFAULT_PROVIDER_ID),
        provider_config,
        async_get_clientsession(hass),
    )
    fetcher = PriceFetcher(
        provider,
        PriceSource(data[CONF_PRICE_SOURCE]),
        DEFAULT_HORIZON,
        _store(hass, entry),
        dt_util.utcnow,
    )
    coordinator = PricesCoordinator(hass, entry, provider, fetcher, pricing)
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
