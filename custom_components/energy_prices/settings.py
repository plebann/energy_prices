"""The settings of a config entry: one view over its data and options."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .const import CONF_PROVIDER, DEFAULT_PROVIDER_ID


def entry_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the effective settings of ``entry``.

    The options flow stores the complete settings (except the Provider id) in
    the entry options, so options replace the data they were created from.
    """
    source = entry.options or options_from(entry.data)
    return {
        CONF_PROVIDER: entry.data.get(CONF_PROVIDER, DEFAULT_PROVIDER_ID),
        **source,
    }


def options_from(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``settings`` as the options store them: without the Provider id."""
    return {key: value for key, value in settings.items() if key != CONF_PROVIDER}
