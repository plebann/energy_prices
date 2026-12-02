"""Provider registry: Provider id -> Provider class.

Adding a Provider takes one class and one ``register_provider`` call.
"""

from __future__ import annotations

from collections.abc import Mapping

import aiohttp

from .provider import Provider
from .providers.pradcast import PradcastProvider

_REGISTRY: dict[str, type[Provider]] = {}


def register_provider(provider_class: type[Provider]) -> None:
    """Register a Provider class under its id."""
    if provider_class.id in _REGISTRY:
        raise ValueError(f"Provider {provider_class.id!r} is already registered")
    _REGISTRY[provider_class.id] = provider_class


def unregister_provider(provider_id: str) -> None:
    """Remove a Provider from the registry (used by tests)."""
    del _REGISTRY[provider_id]


def provider_ids() -> list[str]:
    """Return the ids of all registered Providers."""
    return list(_REGISTRY)


def get_provider_class(provider_id: str) -> type[Provider]:
    """Return the Provider class registered under ``provider_id``."""
    try:
        return _REGISTRY[provider_id]
    except KeyError:
        raise KeyError(f"Unknown Provider {provider_id!r}") from None


def create_provider(
    provider_id: str, config: Mapping[str, str], session: aiohttp.ClientSession
) -> Provider:
    """Build the Provider registered under ``provider_id``."""
    return get_provider_class(provider_id)(config, session)


register_provider(PradcastProvider)
