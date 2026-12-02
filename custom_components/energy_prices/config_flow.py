"""Config flow: one instance, G11 pricing, optional pradcast API key."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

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
    DEFAULT_EXCISE,
    DEFAULT_HORIZON,
    DEFAULT_PROVIDER_ID,
    DOMAIN,
    MAX_HORIZON,
    MIN_HORIZON,
)
from .provider import PriceSource, ProviderAuthError, ProviderError
from .registry import create_provider
from .settings import entry_settings, options_from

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


def _horizon() -> selector.SelectSelector:
    # A fixed list keeps the value an integer from MIN_HORIZON to MAX_HORIZON.
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[str(day) for day in range(MIN_HORIZON, MAX_HORIZON + 1)],
            translation_key=CONF_HORIZON,
            mode=selector.SelectSelectorMode.DROPDOWN,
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
            vol.Required(CONF_HORIZON, default=str(DEFAULT_HORIZON)): _horizon(),
        }
    )


def _settings(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Drop the fields left empty and turn the horizon into an integer."""
    settings = {
        k: v.strip() if isinstance(v, str) else v for k, v in user_input.items()
    }
    settings = {k: v for k, v in settings.items() if v not in (None, "")}
    settings[CONF_HORIZON] = int(settings[CONF_HORIZON])
    return settings


def _form_values(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Return stored settings in the shape the form shows them."""
    return {**settings, CONF_HORIZON: str(settings.get(CONF_HORIZON, DEFAULT_HORIZON))}


async def check_api_key(
    hass: HomeAssistant, provider_id: str, api_key: str | None
) -> str | None:
    """Let the Provider check a typed key; return an error key or None."""
    if not api_key:
        return None
    provider = create_provider(
        provider_id, {CONF_API_KEY: api_key}, async_get_clientsession(hass)
    )
    try:
        await provider.validate_config()
    except ProviderAuthError:
        return "invalid_auth"
    except ProviderError as error:
        _LOGGER.warning("Provider %s could not be checked: %s", provider.name, error)
        return "cannot_connect"
    return None


class EnergyPricesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create the single Energy Prices entry."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> EnergyPricesOptionsFlow:
        return EnergyPricesOptionsFlow()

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
            data = _settings(user_input)
            error = await check_api_key(
                self.hass, DEFAULT_PROVIDER_ID, data.get(CONF_API_KEY)
            )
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

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new API key after the Provider rejected the typed one."""
        entry = self._get_reauth_entry()
        settings = entry_settings(entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error = (
                await check_api_key(self.hass, settings[CONF_PROVIDER], api_key)
                if api_key
                else "invalid_auth"
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, options={**options_from(settings), CONF_API_KEY: api_key}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    )
                }
            ),
            errors=errors,
        )


class EnergyPricesOptionsFlow(OptionsFlowWithReload):
    """Change every setting without removing the integration."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        current = entry_settings(self.config_entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            settings = _settings(user_input)
            new_key = settings.get(CONF_API_KEY)
            error = None
            if new_key != current.get(CONF_API_KEY):
                error = await check_api_key(self.hass, current[CONF_PROVIDER], new_key)
            if error is None:
                return self.async_create_entry(data=settings)
            errors["base"] = error
        suggested = user_input if user_input is not None else _form_values(current)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(_schema(), suggested),
            errors=errors,
        )
