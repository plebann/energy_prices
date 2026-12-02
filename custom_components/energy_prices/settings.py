"""The settings of a config entry: one view over its data and options."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry

from .const import CONF_PROVIDER, DEFAULT_PROVIDER_ID


def entry_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the effective settings of ``entry``.

    The options flow stores the complete settings (except the Provider id) in
    the entry options, so options replace the data they were created from.
    """
    source = entry.options or {
        key: value for key, value in entry.data.items() if key != CONF_PROVIDER
    }
    return {
        CONF_PROVIDER: entry.data.get(CONF_PROVIDER, DEFAULT_PROVIDER_ID),
        **source,
    }
