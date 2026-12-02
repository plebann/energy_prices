"""Coordinator: runs the fetch plan and prices the stored Price Series."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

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
        *,
        key_typed: bool,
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
        self._key_typed = key_typed

    async def _async_update_data(self) -> PricedSeries:
        try:
            await self._fetcher.async_update()
        except ProviderAuthError as error:
            if self._key_typed:
                # Home Assistant asks for a new key; the sensors keep the stored
                # series until it runs out.
                raise ConfigEntryAuthFailed(
                    f"Provider {self._provider.name} rejected the API key"
                ) from error
            message = (
                f"Provider {self._provider.name} rejected anonymous access; "
                f"enter an API key in the integration options ({error})"
            )
            _LOGGER.error(message)
            if not self._fetcher.series:
                raise UpdateFailed(message) from error
        return price_series(self._fetcher.series, self._pricing)
