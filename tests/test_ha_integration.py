"""Seam 4: the Home Assistant integration with a fake Provider."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import aiohttp
import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigFlowResult
from homeassistant.core import HomeAssistant, State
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
    LOCAL_TIMEZONE,
    PriceSource,
    ProviderAuthError,
    ProviderError,
    ProviderNetworkError,
)
from custom_components.energy_prices.registry import (
    register_provider,
    unregister_provider,
)
from custom_components.energy_prices.sensor import PriceSensor
from custom_components.energy_prices.settings import entry_settings

from .fake_provider import FakeProvider
from .fetcher_harness import TODAY, TOMORROW, local

NOON = local(TODAY, 12, 0)


class HAFakeProvider(FakeProvider):
    """Fake Provider whose seed series and failure are set before setup."""

    id: ClassVar[str] = "ha_fake"
    seed: ClassVar[list[Interval]] = []
    seed_error: ClassVar[ProviderError | None] = None
    instances: ClassVar[list[HAFakeProvider]] = []
    fetch_calls: ClassVar[list[tuple[date, date]]] = []
    validations: ClassVar[list[str]] = []

    def __init__(
        self, config: Mapping[str, str], session: aiohttp.ClientSession | None
    ) -> None:
        super().__init__(config, session)
        self.intervals = list(type(self).seed)
        self.error = type(self).seed_error
        type(self).instances.append(self)

    async def fetch(
        self, source: PriceSource, first_day: date, last_day: date
    ) -> list[Interval]:
        type(self).fetch_calls.append((first_day, last_day))
        return await super().fetch(source, first_day, last_day)

    async def validate_config(self) -> None:
        type(self).validations.append(self._config.get("api_key", ""))
        await super().validate_config()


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
    HAFakeProvider.fetch_calls = []
    HAFakeProvider.validations = []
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
}


def _entry(**overrides: Any) -> MockConfigEntry:
    data = {"provider": "ha_fake", **FLOW_INPUT, **overrides}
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
    assert len(attributes["prices_today"]) == 96
    assert attributes["prices_tomorrow"] == []
    first = attributes["prices_today"][0]
    assert first["time"] == "2026-12-02T00:00:00+01:00"
    assert set(first) == {"time", "price"}
    assert attributes["is_forecast"] is False
    for old in ("today", "tomorrow", "later"):
        assert old not in attributes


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
    assert caplog.text.count("Fake provider rejected anonymous access") == 1

    # A rejected key is not asked again (and not logged again) at the next check.
    async_fire_time_changed(hass, later + timedelta(minutes=2))
    await hass.async_block_till_done()
    assert calls() == 1
    assert caplog.text.count("Fake provider rejected anonymous access") == 1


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
    assert {
        "prices_today",
        "prices_tomorrow",
        "prices_d2",
        "prices_d3",
        "prices",
    } <= PriceSensor._unrecorded_attributes


async def test_prices_attributes_use_time_and_price_points(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _day(TODAY, 100.0, IntervalKind.PUBLISHED) + _day(
        TOMORROW, 200.0, IntervalKind.FORECAST
    )
    entry = await _setup(hass)

    attributes = _state(hass, entry, "buy").attributes
    assert len(attributes["prices_today"]) == 96
    assert len(attributes["prices_tomorrow"]) == 96
    assert attributes["prices_today"][0]["time"] == "2026-12-02T00:00:00+01:00"
    assert attributes["prices_tomorrow"][0]["time"] == "2026-12-03T00:00:00+01:00"
    assert attributes["prices"] == (
        attributes["prices_today"] + attributes["prices_tomorrow"]
    )
    assert "prices_d2" not in attributes
    assert "prices_d3" not in attributes


async def test_prices_aggregate_includes_the_longer_horizon_days(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _seed_days(1, 2)
    entry = await _setup(hass, _entry(horizon=2))

    attributes = _state(hass, entry, "buy").attributes
    assert len(attributes["prices_d2"]) == 96
    assert "prices_d3" not in attributes
    assert len(attributes["prices"]) == 3 * 96
    assert attributes["prices"][-96:] == attributes["prices_d2"]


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


# --- planning horizon ----------------------------------------------------

D2 = TODAY + timedelta(days=2)
D3 = TODAY + timedelta(days=3)


def _seed_days(*offsets: int) -> list[Interval]:
    """Today published, each other offset a forecast day."""
    series = _day(TODAY, 100.0, IntervalKind.PUBLISHED)
    for offset in offsets:
        series += _day(TODAY + timedelta(days=offset), 200.0, IntervalKind.FORECAST)
    return series


def _days_of(items: list[dict[str, Any]]) -> list[str]:
    return sorted({item["time"][:10] for item in items})


def _later_of(attributes: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The points of the days after tomorrow, as D+2 and D+3 lists."""
    return [
        *attributes.get("prices_d2", []),
        *attributes.get("prices_d3", []),
    ]


async def test_flow_horizon_defaults_to_one_and_is_stored_as_integer(
    hass: HomeAssistant,
) -> None:
    form = await _flow(hass)
    defaults = {
        str(key): key.default()
        for key in form["data_schema"].schema
        if key.default is not vol.UNDEFINED
    }
    assert defaults["horizon"] == "1"

    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {**FLOW_INPUT, "horizon": "3"}
    )

    assert result["data"]["horizon"] == 3
    await hass.async_block_till_done()


@pytest.mark.parametrize("horizon", ["0", "4", "1.5", "tomorrow"])
async def test_flow_rejects_horizon_outside_one_to_three(
    hass: HomeAssistant, horizon: str
) -> None:
    with pytest.raises(InvalidData):
        await _flow(hass, {**FLOW_INPUT, "horizon": horizon})


async def test_horizon_one_has_no_d2_or_d3_attribute(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _seed_days(1, 2, 3)
    entry = await _setup(hass)

    attributes = _state(hass, entry, "buy").attributes
    assert "prices_d2" not in attributes
    assert "prices_d3" not in attributes
    assert len(attributes["prices_tomorrow"]) == 96
    assert HAFakeProvider.fetch_calls == [(TODAY, TOMORROW)]


@pytest.mark.parametrize(
    ("horizon", "days"),
    [(2, ["2026-12-04"]), (3, ["2026-12-04", "2026-12-05"])],
)
async def test_later_lists_the_days_after_tomorrow(
    hass: HomeAssistant,
    fake_provider: type[HAFakeProvider],
    horizon: int,
    days: list[str],
) -> None:
    fake_provider.seed = _seed_days(1, 2, 3)
    entry = await _setup(hass, _entry(horizon=horizon))

    for kind in ("buy", "sell"):
        attributes = _state(hass, entry, kind).attributes
        later = _later_of(attributes)
        assert _days_of(later) == days
        assert len(later) == 96 * len(days)
        assert ("prices_d3" in attributes) == (horizon == 3)
        assert later == sorted(later, key=lambda item: item["time"])
    assert HAFakeProvider.fetch_calls == [(TODAY, TODAY + timedelta(days=horizon))]


@pytest.mark.parametrize(
    ("offsets", "days"),
    [
        ((1, 2), ["2026-12-04"]),  # day 3 has no data
        ((1,), []),  # locked or missing: no later days at all
        ((), []),  # not even tomorrow
    ],
)
async def test_later_skips_days_without_data_without_error(
    hass: HomeAssistant,
    fake_provider: type[HAFakeProvider],
    offsets: tuple[int, ...],
    days: list[str],
) -> None:
    fake_provider.seed = _seed_days(*offsets)
    entry = await _setup(hass, _entry(horizon=3))

    assert entry.state is ConfigEntryState.LOADED
    later = _later_of(_state(hass, entry, "buy").attributes)
    assert _days_of(later) == days
    assert _state(hass, entry, "buy").state != "unavailable"


async def test_later_skips_a_missing_middle_day(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _seed_days(1, 3)  # D+2 missing

    entry = await _setup(hass, _entry(horizon=3))

    later = _later_of(_state(hass, entry, "buy").attributes)
    assert _days_of(later) == ["2026-12-05"]


# --- options flow --------------------------------------------------------


async def _options(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    user_input: Mapping[str, Any] | None = None,
    tariff: str | None = None,
) -> ConfigFlowResult:
    """Walk the tariff step (keeping the current tariff unless `tariff` is given)
    and return the details form, or the result of submitting `user_input` there."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"tariff": tariff or entry_settings(entry).get("tariff", "G11")},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "details"
    if user_input is None:
        return result
    return await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )


async def test_options_form_shows_the_current_settings(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(horizon=2, price_cap=0.6))

    form = await _options(hass, entry)

    suggested = {
        str(key): key.description["suggested_value"]
        for key in form["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }
    assert suggested["distribution_rate"] == 0.3
    assert suggested["price_cap"] == 0.6
    assert suggested["price_source"] == "tge_fixing_1"
    assert suggested["horizon"] == "2"
    hass.config_entries.options.async_abort(form["flow_id"])


async def test_options_form_shows_a_legacy_entry_as_quarter_hourly(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)  # no resolution stored

    form = await _options(hass, entry)

    suggested = {
        str(key): key.description["suggested_value"]
        for key in form["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }
    assert suggested["output_resolution"] == "15"
    hass.config_entries.options.async_abort(form["flow_id"])


async def test_options_keep_the_tariff_and_both_zone_rates(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    form = await _options(hass, entry)
    assert "low_zone_distribution_rate" in _field_names(form)
    await hass.config_entries.options.async_configure(
        form["flow_id"],
        {**FLOW_INPUT, **TWO_ZONE, "low_zone_distribution_rate": 0.2},
    )
    await hass.async_block_till_done()

    assert entry.options["tariff"] == "G12"
    assert entry.options["low_zone_distribution_rate"] == 0.2
    assert entry.state is ConfigEntryState.LOADED


async def test_options_change_settings_and_reload(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    before = float(_state(hass, entry, "buy").state)

    result = await _options(
        hass,
        entry,
        {
            **FLOW_INPUT,
            "distribution_rate": 0.5,
            "horizon": "2",
            "output_resolution": "15",
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert entry.options["distribution_rate"] == 0.5
    assert entry.options["horizon"] == 2
    assert entry.data["distribution_rate"] == 0.3  # the original data stays
    after = _state(hass, entry, "buy")
    assert float(after.state) == round(before + 0.2 * 1.23, 5)
    assert "prices_d2" in after.attributes


async def test_options_can_remove_the_price_cap(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))
    capped = float(_state(hass, entry, "buy").state)

    await _options(hass, entry, FLOW_INPUT)
    await hass.async_block_till_done()

    assert "price_cap" not in entry.options
    assert float(_state(hass, entry, "buy").state) > capped


async def test_options_horizon_change_fetches_only_the_missing_days(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _seed_days(1, 2, 3)
    entry = await _setup(hass)
    HAFakeProvider.fetch_calls.clear()

    await _options(hass, entry, {**FLOW_INPUT, "horizon": "3"})
    await hass.async_block_till_done()

    assert HAFakeProvider.fetch_calls == [(D2, D3)]
    later = _later_of(_state(hass, entry, "buy").attributes)
    assert _days_of(later) == ["2026-12-04", "2026-12-05"]


async def test_options_narrower_horizon_hides_stored_later_days(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = _seed_days(1, 2, 3)
    entry = await _setup(hass, _entry(horizon=3))
    HAFakeProvider.fetch_calls.clear()

    await _options(hass, entry, {**FLOW_INPUT, "horizon": "2"})
    await hass.async_block_till_done()

    assert HAFakeProvider.fetch_calls == []
    attributes = _state(hass, entry, "buy").attributes
    assert "prices_d3" not in attributes
    assert _days_of(_later_of(attributes)) == ["2026-12-04"]


async def test_options_reject_horizon_outside_one_to_three(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)

    with pytest.raises(InvalidData):
        await _options(hass, entry, {**FLOW_INPUT, "horizon": "4"})


async def test_options_check_a_changed_api_key(
    hass: HomeAssistant, fake_provider
) -> None:
    entry = await _setup(hass)
    fake_provider.validations = []

    await _options(hass, entry, {**FLOW_INPUT, "api_key": "new-key"})
    await hass.async_block_till_done()

    assert fake_provider.validations == ["new-key"]
    assert entry.options["api_key"] == "new-key"
    assert fake_provider.instances[-1]._config == {"api_key": "new-key"}


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (ProviderAuthError("bad"), "invalid_auth"),
        (ProviderNetworkError("down"), "cannot_connect"),
    ],
)
async def test_options_report_key_check_failure_and_keep_the_entry(
    hass: HomeAssistant,
    fake_provider: type[HAFakeProvider],
    error: ProviderError,
    key: str,
) -> None:
    entry = await _setup(hass)
    fake_provider.seed_error = error  # the checking Provider inherits the failure

    result = await _options(hass, entry, {**FLOW_INPUT, "api_key": "bad-key"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}
    assert entry.options == {}
    hass.config_entries.options.async_abort(result["flow_id"])


async def test_options_do_not_recheck_an_unchanged_api_key(
    hass: HomeAssistant, fake_provider
) -> None:
    entry = await _setup(hass, _entry(api_key="secret"))
    fake_provider.validations = []

    await _options(hass, entry, {**FLOW_INPUT, "api_key": "secret", "excise": 0.01})
    await hass.async_block_till_done()

    assert fake_provider.validations == []
    assert entry.options["api_key"] == "secret"


async def test_options_can_clear_the_api_key(
    hass: HomeAssistant, fake_provider
) -> None:
    entry = await _setup(hass, _entry(api_key="secret"))
    fake_provider.validations = []

    await _options(hass, entry, FLOW_INPUT)
    await hass.async_block_till_done()

    assert fake_provider.validations == []
    assert "api_key" not in entry.options
    assert fake_provider.instances[-1]._config == {}


# --- reauth and anonymous access ------------------------------------------


def _reauth_flows(hass: HomeAssistant) -> list[dict[str, Any]]:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == "reauth"
    ]


async def test_rejected_typed_key_at_setup_starts_reauth_and_loads_the_entry(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = _entry(api_key="old-key", tariff="G12", **TWO_ZONE)

    await _setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert _state(hass, entry, "buy").state == "unavailable"
    assert _zone_state(hass, entry).state == "high"
    assert len(_reauth_flows(hass)) == 1


async def test_rejected_typed_key_while_running_starts_reauth_and_keeps_serving(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass, _entry(api_key="old-key"))
    monkeypatch.setattr(
        HAFakeProvider.instances[0], "error", ProviderAuthError("denied")
    )
    later = NOON + timedelta(hours=7)  # a forecast refresh of tomorrow is due
    freezer.move_to(later)
    async_fire_time_changed(hass, later)
    await hass.async_block_till_done()

    assert len(_reauth_flows(hass)) == 1
    assert _state(hass, entry, "buy").state != "unavailable"


async def test_reauth_with_a_good_key_updates_and_reloads(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = await _setup(hass, _entry(api_key="old-key"))
    flow = _reauth_flows(hass)[0]
    assert flow["step_id"] == "reauth_confirm"
    fake_provider.seed_error = None  # the new key is accepted

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": "new-key"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.options["api_key"] == "new-key"
    assert entry.options["distribution_rate"] == 0.3  # nothing else changed
    assert entry.state is ConfigEntryState.LOADED
    assert fake_provider.instances[-1]._config == {"api_key": "new-key"}
    assert _reauth_flows(hass) == []


async def test_reauth_with_a_bad_key_shows_an_error(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = await _setup(hass, _entry(api_key="old-key"))
    flow = _reauth_flows(hass)[0]

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": "still-bad"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["api_key"] == "old-key"


async def test_rejected_anonymous_access_is_an_error_with_a_hint(
    hass: HomeAssistant,
    fake_provider: type[HAFakeProvider],
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = _entry(tariff="G12", **TWO_ZONE)  # no key typed

    await _setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert _state(hass, entry, "buy").state == "unavailable"
    assert _zone_state(hass, entry).state == "high"
    assert _reauth_flows(hass) == []  # reauth is only for a typed key
    assert "enter an API key in the integration options" in caplog.text


@pytest.mark.parametrize("blank", ["", "   "])
async def test_reauth_rejects_a_blank_key(
    hass: HomeAssistant, fake_provider: type[HAFakeProvider], blank: str
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = await _setup(hass, _entry(api_key="old-key"))
    flow = _reauth_flows(hass)[0]

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": blank}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.options == {}


async def test_options_strip_the_api_key(
    hass: HomeAssistant, fake_provider: type[HAFakeProvider]
) -> None:
    entry = await _setup(hass)

    await _options(hass, entry, {**FLOW_INPUT, "api_key": " abc "})
    await hass.async_block_till_done()

    assert entry.options["api_key"] == "abc"
    assert fake_provider.instances[-1]._config == {"api_key": "abc"}


async def test_options_treat_a_blank_key_as_no_key(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(api_key="secret"))

    await _options(hass, entry, {**FLOW_INPUT, "api_key": "   "})
    await hass.async_block_till_done()

    assert "api_key" not in entry.options


# --- tariffs and output resolution ----------------------------------------

TWO_ZONE = {"low_zone_distribution_rate": 0.1}


async def test_flow_g11_asks_for_one_distribution_rate(hass: HomeAssistant) -> None:
    form = await _flow(hass, tariff="G11")

    names = _field_names(form)
    assert "distribution_rate" in names
    assert "low_zone_distribution_rate" not in names


@pytest.mark.parametrize("tariff", ["G12", "G12w", "G12e"])
async def test_flow_two_zone_tariffs_ask_for_two_rates(
    hass: HomeAssistant, tariff: str
) -> None:
    form = await _flow(hass, tariff=tariff)

    names = _field_names(form)
    assert {"distribution_rate", "low_zone_distribution_rate"} <= names


async def test_flow_two_zone_entry_stores_tariff_and_both_rates(
    hass: HomeAssistant,
) -> None:
    result = await _flow(hass, {**FLOW_INPUT, **TWO_ZONE}, tariff="G12")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["tariff"] == "G12"
    assert result["data"]["low_zone_distribution_rate"] == 0.1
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
    assert len(sell.attributes["prices_today"]) == 24
    first, second = sell.attributes["prices_today"][:2]
    assert first["time"] == "2026-12-02T00:00:00+01:00"
    assert second["time"] == "2026-12-02T01:00:00+01:00"


async def test_quarter_hourly_resolution_gives_quarter_attributes(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(output_resolution="15"))

    assert len(_state(hass, entry, "sell").attributes["prices_today"]) == 96


async def test_entry_without_resolution_keeps_quarter_hourly(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry())  # no resolution stored

    assert (
        len(_state(hass, entry, "sell").attributes["prices_today"]) == 96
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

    # 12:00 on a December day is G12's high zone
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
    assert len(_state(hass, entry, "buy").attributes["prices_today"]) == 96
    fetches_before = len(HAFakeProvider.fetch_calls)

    result = await _options(hass, entry, {**FLOW_INPUT, "output_resolution": "60"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert len(_state(hass, entry, "buy").attributes["prices_today"]) == 24
    assert len(HAFakeProvider.fetch_calls) == fetches_before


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
    fetches_before = len(HAFakeProvider.fetch_calls)
    assert fetches_before >= 1  # the failing request really happened

    await _options(hass, entry, {**FLOW_INPUT, "output_resolution": "60"})
    await hass.async_block_till_done()

    assert len(HAFakeProvider.fetch_calls) == fetches_before


# --- Tariff Zone sensor --------------------------------------------------


def _zone_entity_id(hass: HomeAssistant, entry: MockConfigEntry) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_tariff_zone"
    )


def _low_zone_entity_ids(
    hass: HomeAssistant, entry: MockConfigEntry
) -> list[str | None]:
    registry = er.async_get(hass)
    return [
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_low_zone_{bound}"
        )
        for bound in ("start", "end")
    ]


def _zone_state(hass: HomeAssistant, entry: MockConfigEntry) -> State:
    return _state(hass, entry, "tariff_zone")


async def _advance_to(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime
) -> None:
    freezer.move_to(moment)
    async_fire_time_changed(hass, moment)
    await hass.async_block_till_done()


async def test_zone_sensor_shows_the_current_zone(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    state = _zone_state(hass, entry)

    # 12:00 on a winter weekday
    assert state.state == "high"
    assert "next_zone" not in state.attributes
    assert "next_change" not in state.attributes


@pytest.mark.parametrize(
    ("tariff", "day", "expected"),
    [
        ("G12", TODAY, "high"),  # Wednesday 12:00
        ("G12w", TODAY, "high"),
        ("G12e", TODAY, "high"),
        ("G12", date(2026, 12, 5), "high"),  # Saturday 12:00: G12 ignores weekends
        ("G12w", date(2026, 12, 5), "low"),
        ("G12e", date(2026, 12, 5), "low"),
    ],
)
async def test_zone_sensor_shows_the_zone_of_two_zone_tariffs(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    tariff: str,
    day: date,
    expected: str,
) -> None:
    freezer.move_to(local(day, 12))

    entry = await _setup(hass, _entry(tariff=tariff, **TWO_ZONE))

    assert _zone_state(hass, entry).state == expected


async def test_zone_sensors_are_not_created_for_g11(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    assert _zone_entity_id(hass, entry) is None
    assert _low_zone_entity_ids(hass, entry) == [None, None]


async def test_zone_sensor_changes_state_on_the_zone_boundary_without_requests(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", output_resolution="60", **TWO_ZONE))

    await _advance_to(hass, freezer, local(TODAY, 21, 59))
    assert _zone_state(hass, entry).state == "high"
    monkeypatch.setattr(HAFakeProvider, "fetch_calls", [])

    await _advance_to(hass, freezer, local(TODAY, 22))
    assert _zone_state(hass, entry).state == "low"
    assert HAFakeProvider.fetch_calls == []


async def test_zone_sensor_ignores_the_output_resolution(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", output_resolution="60", **TWO_ZONE))

    await _advance_to(hass, freezer, local(TODAY, 13))

    assert _zone_state(hass, entry).state == "low"


async def test_zone_sensor_is_available_when_the_provider_fails(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = []
    fake_provider.seed_error = ProviderNetworkError("down")

    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    assert _zone_state(hass, entry).state == "high"


async def test_zone_sensor_is_available_without_stored_prices(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = []

    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    assert _state(hass, entry, "buy").state == "unavailable"
    assert _zone_state(hass, entry).state == "high"


def _low_zone(hass: HomeAssistant, entry: MockConfigEntry, bound: str) -> datetime:
    value = _state(hass, entry, f"low_zone_{bound}").state
    return datetime.fromisoformat(value).astimezone(LOCAL_TIMEZONE)


def _at(day: date, hour: int) -> datetime:
    return local(day, hour).astimezone(LOCAL_TIMEZONE)


async def test_low_zone_sensors_show_the_next_start_and_end(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    # 12:00 winter weekday: high now, low 13-15 comes next
    assert _low_zone(hass, entry, "start") == _at(TODAY, 13)
    assert _low_zone(hass, entry, "end") == _at(TODAY, 15)


async def test_low_zone_start_moves_on_when_the_low_zone_begins(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    await _advance_to(hass, freezer, local(TODAY, 13))

    # in the 13-15 low zone: start jumps to the next run (22:00), end stays 15:00
    assert _low_zone(hass, entry, "start") == _at(TODAY, 22)
    assert _low_zone(hass, entry, "end") == _at(TODAY, 15)


async def test_low_zone_end_moves_on_when_the_low_zone_ends(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))
    await _advance_to(hass, freezer, local(TODAY, 13))

    await _advance_to(hass, freezer, local(TODAY, 15))

    # back in high: end jumps to the end of the 22-6 run, start stays 22:00
    assert _low_zone(hass, entry, "start") == _at(TODAY, 22)
    assert _low_zone(hass, entry, "end") == _at(TOMORROW, 6)


async def test_low_zone_end_skips_to_the_end_of_the_weekend(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12w", **TWO_ZONE))

    # Friday 2026-12-04 22:00 starts the low run that lasts until Monday 06:00
    await _advance_to(hass, freezer, local(date(2026, 12, 4), 22))

    assert _low_zone(hass, entry, "end") == _at(date(2026, 12, 7), 6)
    assert _low_zone(hass, entry, "start") == _at(date(2026, 12, 7), 13)


async def test_low_zone_sensors_are_available_when_the_provider_fails(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed = []
    fake_provider.seed_error = ProviderNetworkError("down")

    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    assert _low_zone(hass, entry, "start") == _at(TODAY, 13)


async def test_zone_sensor_appears_and_disappears_with_the_tariff(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)
    assert _zone_entity_id(hass, entry) is None

    await _options(hass, entry, {**FLOW_INPUT, **TWO_ZONE}, tariff="G12")
    await hass.async_block_till_done()
    assert _zone_state(hass, entry).state == "high"
    assert None not in _low_zone_entity_ids(hass, entry)

    await _options(hass, entry, FLOW_INPUT, tariff="G11")
    await hass.async_block_till_done()
    assert _zone_entity_id(hass, entry) is None
    assert _low_zone_entity_ids(hass, entry) == [None, None]


async def test_options_start_with_the_current_tariff(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(tariff="G12w", **TWO_ZONE))

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["step_id"] == "init"
    assert _field_names(result) == {"tariff"}
    key = next(iter(result["data_schema"].schema))
    assert key.description is not None
    assert key.description["suggested_value"] == "G12w"
    hass.config_entries.options.async_abort(result["flow_id"])


async def test_options_switch_to_a_two_zone_tariff_asks_for_both_rates(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)

    form = await _options(hass, entry, tariff="G12e")
    assert "low_zone_distribution_rate" in _field_names(form)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(form["flow_id"], FLOW_INPUT)
    hass.config_entries.options.async_abort(form["flow_id"])


async def test_options_switch_to_g11_drops_the_low_zone_rate(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", **TWO_ZONE))

    form = await _options(hass, entry, tariff="G11")
    assert "low_zone_distribution_rate" not in _field_names(form)
    await hass.config_entries.options.async_configure(form["flow_id"], FLOW_INPUT)
    await hass.async_block_till_done()

    assert entry.options["tariff"] == "G11"
    assert "low_zone_distribution_rate" not in entry.options
    assert entry.state is ConfigEntryState.LOADED


async def test_options_tariff_change_reprices_with_the_new_tariff(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(output_resolution="60"))

    await _options(
        hass,
        entry,
        {**FLOW_INPUT, **TWO_ZONE, "output_resolution": "60"},
        tariff="G12",
    )
    await hass.async_block_till_done()

    # 13:00 starts G12's low zone in winter: the low rate (0.1) applies, where G11
    # would still price with its single rate (0.3)
    await _advance_to(hass, freezer, NOON + timedelta(hours=1))
    assert float(_state(hass, entry, "buy").state) == round(
        (0.1535 + 0.1 + 0.005 + 0.1) * 1.23, 5
    )


async def test_zone_sensor_stops_its_timer_when_the_entry_unloads(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, _entry(tariff="G12", output_resolution="60", **TWO_ZONE))
    entity_id = _zone_entity_id(hass, entry)
    assert entity_id is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unavailable"

    await _advance_to(hass, freezer, local(TODAY, 13))

    assert hass.states.get(entity_id).state == "unavailable"


async def test_reauth_with_a_good_key_fetches_prices_without_waiting_for_backoff(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = await _setup(hass, _entry(api_key="old-key"))
    assert _state(hass, entry, "buy").state == "unavailable"
    flow = _reauth_flows(hass)[0]
    fake_provider.seed_error = None  # the new key is accepted

    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": "new-key"}
    )
    await hass.async_block_till_done()

    assert _state(hass, entry, "buy").state != "unavailable"


async def test_adding_a_key_after_anonymous_rejection_fetches_prices_at_once(
    hass: HomeAssistant, fake_provider
) -> None:
    fake_provider.seed_error = ProviderAuthError("denied")
    entry = await _setup(hass)
    assert _state(hass, entry, "buy").state == "unavailable"
    fake_provider.seed_error = None  # the key is accepted

    await _options(hass, entry, {**FLOW_INPUT, "api_key": "new-key"})
    await hass.async_block_till_done()

    assert _state(hass, entry, "buy").state != "unavailable"


# --- Price Cap switch and sensor -----------------------------------------


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, domain: str, key: str):
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id is not None
    return entity_id


def _cap_switch(hass: HomeAssistant, entry: MockConfigEntry) -> State:
    state = hass.states.get(_entity_id(hass, entry, "switch", "price_cap_enabled"))
    assert state is not None
    return state


async def _turn(hass: HomeAssistant, entry: MockConfigEntry, service: str) -> None:
    await hass.services.async_call(
        "switch",
        service,
        {"entity_id": _entity_id(hass, entry, "switch", "price_cap_enabled")},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_price_cap_switch_starts_on_and_caps_the_buy_price(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))

    assert _cap_switch(hass, entry).state == "on"
    capped = float(_state(hass, entry, "buy").state)
    assert capped == round((0.01 + 0.1 + 0.005 + 0.3) * 1.23, 5)


async def test_turning_the_price_cap_off_and_on_reprices_without_requests(
    hass: HomeAssistant, fake_provider
) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))
    capped = float(_state(hass, entry, "buy").state)
    fetches = len(fake_provider.fetch_calls)

    await _turn(hass, entry, "turn_off")
    uncapped = float(_state(hass, entry, "buy").state)
    assert _cap_switch(hass, entry).state == "off"
    assert uncapped > capped

    await _turn(hass, entry, "turn_on")
    assert float(_state(hass, entry, "buy").state) == capped
    assert len(fake_provider.fetch_calls) == fetches


async def test_price_cap_switch_is_unavailable_without_a_cap(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)

    assert _cap_switch(hass, entry).state == "unavailable"


async def test_price_cap_sensor_shows_the_value_even_when_off(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))
    entity_id = _entity_id(hass, entry, "sensor", "price_cap")

    assert float(hass.states.get(entity_id).state) == 0.01
    await _turn(hass, entry, "turn_off")
    assert float(hass.states.get(entity_id).state) == 0.01


async def test_price_cap_sensor_is_unavailable_without_a_cap(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass)

    state = hass.states.get(_entity_id(hass, entry, "sensor", "price_cap"))
    assert state is not None
    assert state.state == "unavailable"


async def test_price_cap_off_survives_a_reload(hass: HomeAssistant) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))
    await _turn(hass, entry, "turn_off")
    uncapped = float(_state(hass, entry, "buy").state)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert _cap_switch(hass, entry).state == "off"
    assert float(_state(hass, entry, "buy").state) == uncapped


async def test_price_cap_off_is_remembered_while_the_cap_is_removed(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(hass, _entry(price_cap=0.01))
    await _turn(hass, entry, "turn_off")

    await _options(hass, entry, FLOW_INPUT)
    await hass.async_block_till_done()
    assert _cap_switch(hass, entry).state == "unavailable"

    await _options(hass, entry, {**FLOW_INPUT, "price_cap": 0.01})
    await hass.async_block_till_done()

    assert _cap_switch(hass, entry).state == "off"
