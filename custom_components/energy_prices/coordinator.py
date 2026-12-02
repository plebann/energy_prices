"""Coordinator: runs the fetch plan and prices the stored Price Series."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .fetcher import PriceFetcher
from .pricing import PricedSeries, PricingConfig, price_series
from .provider import Provider, ProviderAuthError

_LOGGER = logging.getLogger(__name__)

# How often the fetch plan is consulted. It asks the Provider only when a request
# is due, so this interval costs no requests of its own.
CHECK_INTERVAL = timedelta(minutes=1)


class PricesCoordinator(DataUpdateCoordinator[PricedSeries]):
    """Holds the Buy Price and Sell Price series of the configured Price Source."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        provider: Provider,
        fetcher: PriceFetcher,
        pricing: PricingConfig,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Energy Prices",
            update_interval=CHECK_INTERVAL,
        )
        self._provider = provider
        self._fetcher = fetcher
        self._pricing = pricing

    async def _async_update_data(self) -> PricedSeries:
        try:
            await self._fetcher.async_update()
        except ProviderAuthError as error:
            # Keep serving the stored series until it runs out.
            _LOGGER.error(
                "Provider %s rejected the credentials: %s", self._provider.name, error
            )
        return price_series(self._fetcher.series, self._pricing)

    async def async_load(self) -> None:
        """Restore the stored Price Series before the first refresh."""
        await self._fetcher.async_load()
