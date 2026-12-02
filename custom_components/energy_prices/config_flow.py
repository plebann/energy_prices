"""Config flow: one instance, G11 pricing, optional pradcast API key."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_API_KEY,
    CONF_CLIP_NEGATIVE_SELL,
    CONF_DISTRIBUTION_RATE,
    CONF_EXCISE,
    CONF_PRICE_CAP,
    CONF_PRICE_SOURCE,
    CONF_PROVIDER,
    CONF_SELLER_MARGIN,
    DEFAULT_EXCISE,
    DEFAULT_PROVIDER_ID,
    DOMAIN,
)
from .provider import PriceSource, ProviderAuthError, ProviderError
from .registry import create_provider

_LOGGER = logging.getLogger(__name__)


def _amount() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0,
            step="any",
            mode=selector.NumberSelectorMode.BOX,
            unit_of_measurement="PLN/kWh",
        )
    )


def _schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_API_KEY): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Required(
                CONF_PRICE_SOURCE, default=PriceSource.RCE.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[source.value for source in PriceSource],
                    translation_key=CONF_PRICE_SOURCE,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(CONF_DISTRIBUTION_RATE): _amount(),
            vol.Required(CONF_SELLER_MARGIN, default=0.0): _amount(),
            vol.Required(CONF_EXCISE, default=DEFAULT_EXCISE): _amount(),
            vol.Optional(CONF_PRICE_CAP): _amount(),
            vol.Required(
                CONF_CLIP_NEGATIVE_SELL, default=False
            ): selector.BooleanSelector(),
        }
    )


class EnergyPricesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create the single Energy Prices entry."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        # A fixed unique id makes Home Assistant refuse a parallel flow while this
        # one (including its API key check) is still open.
        await self.async_set_unique_id(DOMAIN)
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {k: v for k, v in user_input.items() if v not in (None, "")}
            error = await self._check_api_key(data.get(CONF_API_KEY))
            if error is None:
                return self.async_create_entry(
                    title="Energy Prices",
                    data={CONF_PROVIDER: DEFAULT_PROVIDER_ID, **data},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_schema(), user_input),
            errors=errors,
        )

    async def _check_api_key(self, api_key: str | None) -> str | None:
        """Let the Provider check a typed key; return an error key or None."""
        if not api_key:
            return None
        provider = create_provider(
            DEFAULT_PROVIDER_ID,
            {CONF_API_KEY: api_key},
            async_get_clientsession(self.hass),
        )
        try:
            await provider.validate_config()
        except ProviderAuthError:
            return "invalid_auth"
        except ProviderError as error:
            _LOGGER.warning(
                "Provider %s could not be checked: %s", provider.name, error
            )
            return "cannot_connect"
        return None
