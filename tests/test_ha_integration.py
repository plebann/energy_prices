"""Seam 4: the Home Assistant integration with a fake Provider."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any, ClassVar

import aiohttp
import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.energy_prices import config_flow
from custom_components.energy_prices.const import DOMAIN
from custom_components.energy_prices.price_series import (
    INTERVAL_LENGTH,
    Interval,
    IntervalKind,
)
from custom_components.energy_prices.provider import (
    ProviderAuthError,
    ProviderError,
    ProviderNetworkError,
)
from custom_components.energy_prices.registry import (
    register_provider,
    unregister_provider,
)
from custom_components.energy_prices.sensor import PriceSensor

from .fake_provider import FakeProvider
from .fetcher_harness import TODAY, TOMORROW, local

NOON = local(TODAY, 12, 0)


class HAFakeProvider(FakeProvider):
    """Fake Provider whose seed series and failure are set before setup."""

    id: ClassVar[str] = "ha_fake"
    seed: ClassVar[list[Interval]] = []
    seed_error: ClassVar[ProviderError | None] = None
    instances: ClassVar[list[HAFakeProvider]] = []
    fetch_count: ClassVar[int] = 0

    def __init__(
        self, config: Mapping[str, str], session: aiohttp.ClientSession | None
    ) -> None:
        super().__init__(config, session)
        self.intervals = list(type(self).seed)
        self.error = type(self).seed_error
        type(self).instances.append(self)

    async def fetch(self, *args: Any, **kwargs: Any) -> list[Interval]:
        type(self).fetch_count += 1
        return await super().fetch(*args, **kwargs)


def _count_fetches(
    provider: HAFakeProvider, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], int]:
    count = 0
    original = provider.fetch

    async def counting(*args: Any, **kwargs: Any) -> list[Interval]:
        nonlocal count
        count += 1
        return await original(*args, **kwargs)

    monkeypatch.setattr(provider, "fetch", counting)
    return lambda: count


def _day(day: date, price_mwh: float, kind: IntervalKind) -> list[Interval]:
    start = local(day)
    count = 96
    return [
        Interval(
            start + n * INTERVAL_LENGTH,
            start + (n + 1) * INTERVAL_LENGTH,
            price_mwh + n,
            kind,
        )
        for n in range(count)
    ]


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[HAFakeProvider]]:
    HAFakeProvider.seed = _day(TODAY, 100.0, IntervalKind.PUBLISHED)
    HAFakeProvider.seed_error = None
    HAFakeProvider.instances = []
    HAFakeProvider.fetch_count = 0
    register_provider(HAFakeProvider)
    monkeypatch.setattr(config_flow, "DEFAULT_PROVIDER_ID", "ha_fake")
    yield HAFakeProvider
    unregister_provider("ha_fake")


@pytest.fixture(autouse=True)
def frozen_noon(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    freezer.move_to(NOON)
    return freezer


FLOW_INPUT = {
    "price_source": "tge_fixing_1",
    "distribution_rate": 0.3,
    "seller_margin": 0.1,
    "excise": 0.005,
    "clip_negative_sell": False,
    "output_resolution": "15",
}


def _entry(**overrides: Any) -> MockConfigEntry:
    data = {"provider": "ha_fake", "tariff": "G11", **FLOW_INPUT, **overrides}
    return MockConfigEntry(domain=DOMAIN, data=data)


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry | None = None
) -> MockConfigEntry:
    entry = entry or _entry()
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entry: MockConfigEntry, kind: str):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{kind}"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def _flow(
    hass: HomeAssistant, user_input: dict | None = None, tariff: str = "G11"
):
    """Walk the tariff step and, given input, the details step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"tariff": tariff}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "details"
    if user_input is None:
        return result
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


def _field_names(form) -> set[str]:
    return {str(key) for key in form["data_schema"].schema}


# --- config flow ---------------------------------------------------------


async def test_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await _flow(hass, FLOW_INPUT)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["distribution_rate"] == 0.3
    assert result["data"]["provider"] == "ha_fake"
    await hass.async_block_till_done()


async def test_flow_excise_defaults_to_0_005(hass: HomeAssistant) -> None:
    form = await _flow(hass)
    defaults = {
        str(key): key.default()
        for key in form["data_schema"].schema
        if key.default is not vol.UNDEFINED
    }

    assert defaults["excise"] == 0.005


async def test_flow_second_instance_aborts(hass: HomeAssistant) -> None:
    await _setup(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


@pytest.mark.parametrize(
    "field", ["distribution_rate", "seller_margin", "excise", "price_cap"]
)
async def test_flow_rejects_negative_values(hass: HomeAssistant, field: str) -> None:
    with pytest.raises(InvalidData):
        await _flow(hass, {**FLOW_INPUT, field: -0.01})


async def test_flow_accepts_optional_price_cap(hass: HomeAssistant) -> None:
    result = await _flow(hass, {**FLOW_INPUT, "price_cap": 0.5})

    assert result["data"]["price_cap"] == 0.5
    await hass.async_block_till_done()


async def test_flow_checks_typed_api_key(hass: HomeAssistant, fake_provider) -> None:
    result = await _flow(hass, {**FLOW_INPUT, "api_key": "secret"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["api_key"] == "secret"
    # the typed key reached the Provider that checked it
    assert fake_provider.instances[0]._config == {"api_key": "secret"}
    await hass.async_block_till_done()


async def test_flow_skips_check_without_api_key(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("must not be asked")

    result = await _flow(hass, FLOW_INPUT)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (ProviderAuthError("bad"), "invalid_auth"),
        (ProviderNetworkError("down"), "cannot_connect"),
    ],
)
async def test_flow_reports_key_check_failure(
    hass: HomeAssistant, fake_provider, error: ProviderError, key: str
) -> None:
    fake_provider.seed_error = error

    result = await _flow(hass, {**FLOW_INPUT, "api_key": "secret"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}


# --- sensors -------------------------------------------------------------


async def test_sensors_show_current_interval_price(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED

    # 12:00 local is interval 48: 148 PLN/MWh -> 0.148 PLN/kWh net
    buy = _state(hass, entry, "buy")
    sell = _state(hass, entry, "sell")
    assert float(buy.state) == round((0.148 + 0.1 + 0.005 + 0.3) * 1.23, 5)
    assert float(sell.state) == round(0.148 * 1.23, 5)
    assert buy.attributes["unit_of_measurement"] == "PLN/kWh"
    assert "state_class" not in buy.attributes
    assert "device_class" not in buy.attributes


async def test_attributes_list_today_and_empty_tomorrow(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    attributes = _state(hass, entry, "buy").attributes
    assert len(attributes["today"]) == 96
    assert attributes["tomorrow"] == []
    first = attributes["today"][0]
    assert first["start"] == "2026-12-02T00:00:00+01:00"
    assert first["forecast"] is False
    assert attributes["is_forecast"] is False


async def test_forecast_is_marked(hass: HomeAssistant, fake_provider) -> None:
    fake_provider.seed = _day(TODAY, 100.0, IntervalKind.PUBLISHED) + _day(
        TOMORROW, 200.0, IntervalKind.FORECAST
    )
    entry = await _setup(hass)

    attributes = _state(hass, entry, "sell").attributes
    assert len(attributes["tomorrow"]) == 96
    assert all(item["forecast"] for item in attributes["tomorrow"])
    assert attributes["is_forecast"] is False


async def test_is_forecast_for_forecast_current_interval(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _day(TODAY, 100.0, IntervalKind.FORECAST)
    entry = await _setup(hass)

    assert _state(hass, entry, "buy").attributes["is_forecast"] is True


async def test_state_changes_at_interval_boundary_without_requests(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass)
    calls = _count_fetches(HAFakeProvider.instances[0], monkeypatch)
    before = _state(hass, entry, "sell").state

    freezer.move_to(NOON + INTERVAL_LENGTH)
    async_fire_time_changed(hass, NOON + INTERVAL_LENGTH)
    await hass.async_block_till_done()

    after = _state(hass, entry, "sell").state
    assert float(after) == round(0.149 * 1.23, 5)
    assert after != before
    assert calls() == 0


async def test_provider_failure_is_logged_with_provider_name(
    hass: HomeAssistant,
    fake_provider,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_provider.seed_error = ProviderNetworkError("boom")
    caplog.set_level(logging.WARNING)

    await _setup(hass)

    assert any(
        "Fake provider" in record.getMessage() and "boom" in record.getMessage()
        for record in caplog.records
    )


async def test_failure_serves_stored_series_until_it_ends(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass)
    monkeypatch.setattr(
        HAFakeProvider.instances[0], "error", ProviderNetworkError("down")
    )

    freezer.move_to(NOON + timedelta(hours=1))
    async_fire_time_changed(hass, NOON + timedelta(hours=1, seconds=1))
    await hass.async_block_till_done()
    assert _state(hass, entry, "buy").state != "unavailable"

    end_of_series = local(TOMORROW)
    freezer.move_to(end_of_series)
    async_fire_time_changed(hass, end_of_series + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert _state(hass, entry, "buy").state == "unavailable"
    assert _state(hass, entry, "sell").state == "unavailable"


async def test_unavailable_without_any_data(hass: HomeAssistant, fake_provider) -> None:
    fake_provider.seed = []

    entry = await _setup(hass)

    assert _state(hass, entry, "buy").state == "unavailable"


async def test_auth_failure_is_logged_and_stored_series_kept(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass)
    provider = HAFakeProvider.instances[0]
    monkeypatch.setattr(provider, "error", ProviderAuthError("denied"))
    calls = _count_fetches(provider, monkeypatch)
    # A forecast refresh of tomorrow is due six hours after the first request.
    later = NOON + timedelta(hours=7)
    freezer.move_to(later)
    async_fire_time_changed(hass, later)
    await hass.async_block_till_done()
    assert calls() == 1  # the rejected request really happened

    assert _state(hass, entry, "buy").state != "unavailable"
    assert caplog.text.count("Fake provider rejected the credentials") == 1

    # A rejected key is not asked again (and not logged again) at the next check.
    async_fire_time_changed(hass, later + timedelta(minutes=2))
    await hass.async_block_till_done()
    assert calls() == 1
    assert caplog.text.count("Fake provider rejected the credentials") == 1


async def test_unload_and_remove_entry(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED

    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
    assert await store.async_load() is not None  # the series was stored

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_load() is None


async def test_is_forecast_follows_the_current_interval_across_a_boundary(
    hass: HomeAssistant,
    fake_provider: type[HAFakeProvider],
    freezer: FrozenDateTimeFactory,
) -> None:
    published = _day(TODAY, 100.0, IntervalKind.PUBLISHED)[:49]  # up to 12:00
    forecast = _day(TODAY, 100.0, IntervalKind.FORECAST)[49:]
    fake_provider.seed = published + forecast
    entry = await _setup(hass)
    assert _state(hass, entry, "buy").attributes["is_forecast"] is False

    freezer.move_to(NOON + INTERVAL_LENGTH)
    async_fire_time_changed(hass, NOON + INTERVAL_LENGTH)
    await hass.async_block_till_done()

    assert _state(hass, entry, "buy").attributes["is_forecast"] is True


def test_long_series_attributes_stay_out_of_the_recorder() -> None:
    assert {"today", "tomorrow"} <= PriceSensor._unrecorded_attributes


def test_strings_and_english_translation_are_identical() -> None:
    base = Path(__file__).parents[1] / "custom_components" / "energy_prices"
    assert (base / "strings.json").read_text(encoding="utf-8") == (
        base / "translations" / "en.json"
    ).read_text(encoding="utf-8")


async def test_flow_parallel_second_flow_is_refused(hass: HomeAssistant) -> None:
    first = await _flow(hass)

    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )

    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "already_in_progress"
    created = await hass.config_entries.flow.async_configure(
        first["flow_id"], FLOW_INPUT
    )
    assert created["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


# --- tariffs and output resolution ----------------------------------------

TWO_ZONE = {"lower_zone_distribution_rate": 0.1}


async def test_flow_g11_asks_for_one_distribution_rate(hass: HomeAssistant) -> None:
    form = await _flow(hass, tariff="G11")

    names = _field_names(form)
    assert "distribution_rate" in names
    assert "lower_zone_distribution_rate" not in names


@pytest.mark.parametrize("tariff", ["G12", "G12w", "G12e"])
async def test_flow_two_zone_tariffs_ask_for_two_rates(
    hass: HomeAssistant, tariff: str
) -> None:
    form = await _flow(hass, tariff=tariff)

    names = _field_names(form)
    assert {"distribution_rate", "lower_zone_distribution_rate"} <= names


async def test_flow_two_zone_entry_stores_tariff_and_both_rates(
    hass: HomeAssistant,
) -> None:
    result = await _flow(hass, {**FLOW_INPUT, **TWO_ZONE}, tariff="G12")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["tariff"] == "G12"
    assert result["data"]["lower_zone_distribution_rate"] == 0.1
    await hass.async_block_till_done()


async def test_flow_requires_lower_rate_for_two_zone_tariff(
    hass: HomeAssistant,
) -> None:
    with pytest.raises(InvalidData):
        await _flow(hass, FLOW_INPUT, tariff="G12")


async def test_flow_resolution_defaults_to_hourly(hass: HomeAssistant) -> None:
    form = await _flow(hass)
    defaults = {
        str(key): key.default()
        for key in form["data_schema"].schema
        if key.default is not vol.UNDEFINED
    }

    assert defaults["output_resolution"] == "60"


async def test_hourly_resolution_gives_hourly_state_and_attributes(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(output_resolution="60"))

    # hour 12 is the mean of quarters 48..51: 149.5 PLN/MWh
    sell = _state(hass, entry, "sell")
    assert float(sell.state) == round(0.1495 * 1.23, 5)
    assert len(sell.attributes["today"]) == 24
    first = sell.attributes["today"][0]
    assert first["start"] == "2026-12-02T00:00:00+01:00"
    assert first["end"] == "2026-12-02T01:00:00+01:00"


async def test_quarter_hourly_resolution_gives_quarter_attributes(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(output_resolution="15"))

    assert len(_state(hass, entry, "sell").attributes["today"]) == 96


async def test_entry_without_resolution_keeps_quarter_hourly(
    hass: HomeAssistant,
) -> None:
    data = {"provider": "ha_fake", "tariff": "G11", **FLOW_INPUT}
    del data["output_resolution"]
    entry = await _setup(hass, MockConfigEntry(domain=DOMAIN, data=data))

    assert (
        len(_state(hass, entry, "sell").attributes["today"]) == 96
    )  # entries from before #8 had no setting


async def test_hourly_state_holds_within_the_hour_and_changes_on_its_boundary(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(output_resolution="60"))
    before = _state(hass, entry, "sell").state

    freezer.move_to(NOON + INTERVAL_LENGTH)
    async_fire_time_changed(hass, NOON + INTERVAL_LENGTH)
    await hass.async_block_till_done()
    assert _state(hass, entry, "sell").state == before

    hour = NOON + timedelta(hours=1)
    freezer.move_to(hour)
    async_fire_time_changed(hass, hour)
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "sell").state) == round(0.1535 * 1.23, 5)


async def test_two_zone_sensor_picks_distribution_of_the_current_zone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", output_resolution="60", **TWO_ZONE))

    # 12:00 on a December day is G12's higher zone
    assert float(_state(hass, entry, "buy").state) == round(
        (0.1495 + 0.1 + 0.005 + 0.3) * 1.23, 5
    )

    # 13:00 starts the cheaper midday zone in winter
    freezer.move_to(NOON + timedelta(hours=1))
    async_fire_time_changed(hass, NOON + timedelta(hours=1))
    await hass.async_block_till_done()
    assert float(_state(hass, entry, "buy").state) == round(
        (0.1535 + 0.1 + 0.005 + 0.1) * 1.23, 5
    )


async def test_options_flow_changes_resolution_without_requests(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(output_resolution="15"))
    assert len(_state(hass, entry, "buy").attributes["today"]) == 96
    fetches_before = HAFakeProvider.fetch_count

    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"output_resolution": "60"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert len(_state(hass, entry, "buy").attributes["today"]) == 24
    assert HAFakeProvider.fetch_count == fetches_before


@pytest.mark.parametrize(
    "overrides",
    [
        {"tariff": "G13"},
        {"tariff": "G12"},  # two-zone tariff without a lower rate
        {"output_resolution": "30"},
    ],
)
async def test_invalid_stored_values_fail_setup_cleanly(
    hass: HomeAssistant,
    overrides: dict[str, str],
) -> None:
    entry = await _setup(hass, _entry(**overrides))

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.reason is not None
    assert "Invalid stored settings" in entry.reason


@pytest.mark.parametrize(
    "error", [ProviderNetworkError("down"), ProviderAuthError("denied")]
)
async def test_options_change_during_backoff_sends_no_request(
    hass: HomeAssistant, fake_provider, error: ProviderError
) -> None:
    fake_provider.seed_error = error
    entry = await _setup(hass, _entry(output_resolution="15"))
    fetches_before = HAFakeProvider.fetch_count
    assert fetches_before >= 1  # the failing request really happened

    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"output_resolution": "60"}
    )
    await hass.async_block_till_done()

    assert HAFakeProvider.fetch_count == fetches_before
