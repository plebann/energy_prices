"""Provider registry."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from custom_components.energy_prices.providers.pradcast import PradcastProvider
from custom_components.energy_prices.registry import (
    create_provider,
    get_provider_class,
    provider_ids,
    register_provider,
    unregister_provider,
)

from .fake_provider import FakeProvider


@pytest.fixture
def fake_registered() -> Iterator[None]:
    register_provider(FakeProvider)
    yield
    unregister_provider(FakeProvider.id)


def test_pradcast_is_registered_by_default() -> None:
    assert get_provider_class("pradcast") is PradcastProvider
    assert "pradcast" in provider_ids()


@pytest.mark.usefixtures("fake_registered")
def test_a_provider_is_one_class_and_one_registration() -> None:
    provider = create_provider("fake", {}, None)  # type: ignore[arg-type]

    assert isinstance(provider, FakeProvider)


def test_unknown_provider_is_a_key_error() -> None:
    with pytest.raises(KeyError):
        get_provider_class("nope")


@pytest.mark.usefixtures("fake_registered")
def test_registering_an_id_twice_is_rejected() -> None:
    with pytest.raises(ValueError, match="already registered"):
        register_provider(FakeProvider)
