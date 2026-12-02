"""pradcast Provider on recorded responses and request shape."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import aiohttp
import pytest

from custom_components.energy_prices.price_series import IntervalKind
from custom_components.energy_prices.provider import (
    PriceSource,
    ProviderAuthError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from custom_components.energy_prices.providers.pradcast import USER_AGENT

from .provider_harness import (
    TODAY,
    FakeResponse,
    PradcastHarness,
    make_intervals,
    utc,
)

FIXTURES = Path(__file__).parent / "fixtures" / "pradcast"
TOMORROW = TODAY + timedelta(days=1)
LAST_DAY = TODAY + timedelta(days=3)
F1 = PriceSource.TGE_FIXING_1


# error_429.json is synthetic: the Retry-After header is set in the tests.
def serve_fixture(
    harness: PradcastHarness, name: str, status: int = 200, **headers: str
) -> None:
    harness.response = FakeResponse(
        status, (FIXTURES / name).read_text(encoding="utf-8"), headers
    )


async def test_actual_series_becomes_published_intervals() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "actual_today.json")

    result = await harness.provider.fetch(F1, TODAY, TODAY)

    assert len(result) == 96
    assert {i.kind for i in result} == {IntervalKind.PUBLISHED}
    assert result[0].start == utc(2026, 12, 1, 23)
    assert result[0].price_net_pln_mwh == 855.3


async def test_forecast_series_becomes_forecast_intervals() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "forecast_d1.json")

    result = await harness.provider.fetch(F1, TOMORROW, TOMORROW)

    assert len(result) == 96
    assert {i.kind for i in result} == {IntervalKind.FORECAST}
    assert result[0].price_net_pln_mwh == 766.39


async def test_published_wins_over_forecast_and_empty_actual_is_no_data() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "mixed_days3.json")

    result = await harness.provider.fetch(F1, TOMORROW, LAST_DAY)

    assert len(result) == 288
    assert {i.kind for i in result[:96]} == {IntervalKind.PUBLISHED}
    assert result[0].price_net_pln_mwh == 921.0
    assert {i.kind for i in result[96:]} == {IntervalKind.FORECAST}


async def test_locked_series_is_no_data_not_an_error() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "rce_forecast_d1_locked.json")

    result = await harness.provider.fetch(PriceSource.RCE, TOMORROW, LAST_DAY)

    assert len(result) == 96
    assert result[0].start == utc(2026, 12, 2, 23)


@pytest.mark.parametrize(
    ("status", "fixture", "error"),
    [
        (403, "error_403.json", ProviderAuthError),
        (401, "error_401.json", ProviderAuthError),
        (200, "corrupt.json", ProviderResponseError),
        (422, "error_detail.json", ProviderResponseError),
        (503, "error_detail.json", ProviderNetworkError),
    ],
)
async def test_failures_map_to_the_narrow_exception_set(
    status: int, fixture: str, error: type[Exception]
) -> None:
    harness = PradcastHarness()
    serve_fixture(harness, fixture, status)

    with pytest.raises(error):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_rate_limit_honours_retry_after() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "error_429.json", 429, **{"Retry-After": "90"})

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(seconds=90)


@pytest.mark.parametrize("header", [{}, {"Retry-After": "soon"}])
async def test_rate_limit_without_usable_header_waits_a_minute(
    header: dict[str, str],
) -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "error_429.json", 429, **header)

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(minutes=1)


async def test_anonymous_rejection_tells_the_user_to_set_a_key() -> None:
    harness = PradcastHarness()
    serve_fixture(harness, "error_403.json", 403)

    with pytest.raises(ProviderAuthError, match="set a key"):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_timeout_is_a_network_error() -> None:
    harness = PradcastHarness()
    harness.network_error = TimeoutError()

    with pytest.raises(ProviderNetworkError):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


@pytest.mark.parametrize(
    "body",
    [
        {"resolution": 60, "series": []},
        {"resolution": 15},
        {
            "resolution": 15,
            "series": [
                {
                    "kind": "actual",
                    "access": "granted",
                    "periods": [{"start": "2026-12-02 00:00", "price": "high"}],
                }
            ],
        },
        {
            "resolution": 15,
            "series": [
                {
                    "kind": "actual",
                    "access": "granted",
                    "periods": [{"start": "yesterday", "price": 1}],
                }
            ],
        },
        {"resolution": 15, "series": [{"kind": "mystery", "access": "granted"}]},
        {"resolution": 15, "series": [{"kind": "actual", "access": "pending"}]},
        [],
    ],
)
async def test_unexpected_shapes_are_response_errors(body: object) -> None:
    harness = PradcastHarness()
    harness.response = FakeResponse(200, json.dumps(body))

    with pytest.raises(ProviderResponseError):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_request_without_key_is_anonymous_with_own_user_agent() -> None:
    harness = PradcastHarness()

    await harness.provider.fetch(F1, TODAY, TODAY)

    (request,) = harness.session.requests
    assert request["url"] == "https://api.pradcast.pl/v2/prices"
    assert request["headers"]["User-Agent"] == USER_AGENT
    assert "energy_prices" in USER_AGENT
    assert "X-API-Key" not in request["headers"]


async def test_request_with_key_sends_it() -> None:
    harness = PradcastHarness({"api_key": "pcast_secret"})

    await harness.provider.fetch(F1, TODAY, TODAY)

    (request,) = harness.session.requests
    assert request["headers"]["X-API-Key"] == "pcast_secret"
    assert request["headers"]["User-Agent"] == USER_AGENT


@pytest.mark.parametrize(("source", "product"), [(PriceSource.RCE, "rce"), (F1, "f1")])
async def test_today_is_asked_with_date_and_later_days_with_days(
    source: PriceSource, product: str
) -> None:
    harness = PradcastHarness()

    await harness.provider.fetch(source, TODAY, LAST_DAY)

    base = {"product": product, "resolution": "15", "include": "actual"}
    assert [r["params"] for r in harness.session.requests] == [
        {**base, "date": TODAY.isoformat()},
        {**base, "days": "3"},
    ]


async def test_days_only_are_asked_when_today_is_not_missing() -> None:
    harness = PradcastHarness()

    await harness.provider.fetch(F1, TOMORROW, TOMORROW)

    (request,) = harness.session.requests
    assert request["params"]["days"] == "1"
    assert "date" not in request["params"]


async def test_validate_config_asks_the_service() -> None:
    harness = PradcastHarness({"api_key": "pcast_secret"})

    await harness.provider.validate_config()

    (request,) = harness.session.requests
    assert request["headers"]["X-API-Key"] == "pcast_secret"


async def test_repeated_hour_on_dst_day_maps_to_two_instants() -> None:
    harness = PradcastHarness()
    periods = [
        {"start": f"2026-10-25 02:{m:02d}", "price": 100.0 + m} for m in (0, 15)
    ] * 2
    harness.response = FakeResponse(
        200,
        json.dumps(
            {
                "resolution": 15,
                "series": [
                    {
                        "kind": "actual",
                        "access": "granted",
                        "periods": periods,
                    }
                ],
            }
        ),
    )
    harness.set_today(date(2026, 10, 25))

    result = await harness.provider.fetch(F1, date(2026, 10, 25), date(2026, 10, 25))

    assert [i.start for i in result] == [
        utc(2026, 10, 25, 0, 0),
        utc(2026, 10, 25, 0, 15),
        utc(2026, 10, 25, 1, 0),
        utc(2026, 10, 25, 1, 15),
    ]


def test_publication_schedule_per_source() -> None:
    provider = PradcastHarness().provider

    f1 = provider.publication_schedule(F1)
    rce = provider.publication_schedule(PriceSource.RCE)

    assert (f1.first_attempt.hour, f1.first_attempt.minute) == (10, 35)
    assert (f1.window_end.hour, f1.window_end.minute) == (11, 30)
    assert (rce.first_attempt.hour, rce.first_attempt.minute) == (13, 30)
    assert (rce.window_end.hour, rce.window_end.minute) == (15, 0)


async def test_client_errors_do_not_leak_as_raw_exceptions() -> None:
    harness = PradcastHarness()
    harness.network_error = aiohttp.ServerDisconnectedError()

    with pytest.raises(ProviderNetworkError):
        await harness.provider.validate_config()


async def test_huge_retry_after_is_clamped_not_an_overflow() -> None:
    harness = PradcastHarness()
    harness.response = FakeResponse(429, "{}", {"Retry-After": "9" * 30})

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(days=1)


def _one_period(start: str, price: str) -> str:
    return (
        '{"resolution": 15, "series": [{"kind": "actual", "access": "granted",'
        f' "periods": [{{"start": "{start}", "price": {price}}}]}}]}}'
    )


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("[" * 100000, id="deep-nesting"),
        pytest.param(_one_period("2026-12-02 00:00", "1" + "0" * 400), id="huge-int"),
        pytest.param(_one_period("0001-01-01 00:00", "1"), id="year-one"),
        pytest.param(_one_period("2026-12-02 00:00", "NaN"), id="nan"),
        pytest.param(_one_period("2026-12-02 00:00", "Infinity"), id="infinity"),
    ],
)
async def test_hostile_bodies_are_response_errors(body: str) -> None:
    harness = PradcastHarness()
    harness.response = FakeResponse(200, body)

    with pytest.raises(ProviderResponseError):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_undecodable_body_is_a_response_error() -> None:
    class Undecodable(FakeResponse):
        async def text(self) -> str:
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    harness = PradcastHarness()
    harness.response = Undecodable(200)

    with pytest.raises(ProviderResponseError):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_days_before_today_are_not_asked_for_and_left_out() -> None:
    harness = PradcastHarness()
    harness.serve(
        make_intervals(utc(2026, 12, 1, 23), 4, IntervalKind.PUBLISHED)
        + make_intervals(utc(2026, 12, 2, 23), 4, IntervalKind.FORECAST)
    )
    yesterday = TODAY - timedelta(days=1)

    assert await harness.provider.fetch(F1, yesterday, yesterday) == []
    assert harness.session.requests == []

    result = await harness.provider.fetch(F1, yesterday, TOMORROW)

    assert len(result) == 8
    assert [r["params"].get("date") for r in harness.session.requests] == [
        TODAY.isoformat(),
        None,
    ]


@pytest.mark.parametrize("key", ["a\nb", "key\r\nX-Evil: 1", "zażółć"])
async def test_key_that_cannot_be_a_header_is_an_auth_error(key: str) -> None:
    harness = PradcastHarness({"api_key": key})

    with pytest.raises(ProviderAuthError, match="invalid characters"):
        await harness.provider.validate_config()

    assert harness.session.requests == []


@pytest.mark.parametrize("body", ["null", '{"resolution": 60, "series": []}'])
async def test_validate_config_rejects_unusable_answers(body: str) -> None:
    harness = PradcastHarness()
    harness.response = FakeResponse(200, body)

    with pytest.raises(ProviderResponseError):
        await harness.provider.validate_config()


class _Undecodable(FakeResponse):
    async def text(self) -> str:
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")


async def test_status_is_handled_before_decoding_the_body() -> None:
    harness = PradcastHarness()
    harness.response = _Undecodable(429, headers={"Retry-After": "30"})

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(seconds=30)

    harness.response = _Undecodable(403)
    with pytest.raises(ProviderAuthError):
        await harness.provider.fetch(F1, TODAY, TOMORROW)


async def test_retry_after_may_be_an_http_date() -> None:
    harness = PradcastHarness()
    in_an_hour = format_datetime(datetime.now(UTC) + timedelta(hours=1), usegmt=True)
    harness.response = FakeResponse(429, "{}", {"Retry-After": in_an_hour})

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert timedelta(minutes=58) < raised.value.retry_after <= timedelta(hours=1)


async def test_retry_after_date_in_the_past_falls_back() -> None:
    harness = PradcastHarness()
    harness.response = FakeResponse(
        429, "{}", {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}
    )

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(F1, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(minutes=1)
