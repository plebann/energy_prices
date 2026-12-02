"""Constants of the Energy Prices integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .pricing import OutputResolution

DOMAIN = "energy_prices"

DEFAULT_PROVIDER_ID = "pradcast"
DEFAULT_EXCISE = 0.005
DEFAULT_HORIZON = 1

CONF_PROVIDER = "provider"
CONF_API_KEY = "api_key"
CONF_PRICE_SOURCE = "price_source"
CONF_DISTRIBUTION_RATE = "distribution_rate"
CONF_SELLER_MARGIN = "seller_margin"
CONF_EXCISE = "excise"
CONF_PRICE_CAP = "price_cap"
CONF_CLIP_NEGATIVE_SELL = "clip_negative_sell"
CONF_TARIFF = "tariff"
CONF_LOWER_ZONE_DISTRIBUTION_RATE = "lower_zone_distribution_rate"
CONF_OUTPUT_RESOLUTION = "output_resolution"
DEFAULT_OUTPUT_RESOLUTION = OutputResolution.HOURLY.value
# Entries made before the setting existed were served at 15 minutes.
LEGACY_OUTPUT_RESOLUTION = OutputResolution.QUARTER_HOURLY.value


def output_resolution(data: Mapping[str, Any], options: Mapping[str, Any]) -> str:
    """Chosen Output Resolution: the options win over the entry data."""
    stored = data.get(CONF_OUTPUT_RESOLUTION, LEGACY_OUTPUT_RESOLUTION)
    return str(options.get(CONF_OUTPUT_RESOLUTION, stored))
