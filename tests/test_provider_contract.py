"""Contract suite: every Provider must pass these. Add new Providers to PARAMS."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from custom_components.energy_prices.price_series import Interval, IntervalKind
from custom_components.energy_prices.provider import (
    PriceSource,
    ProviderAuthError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
)

from .provider_harness import (
    TODAY,
    FakeHarness,
    PradcastHarness,
    ProviderHarness,
    make_intervals,
    utc,
)

PARAMS = {"fake": FakeHarness, "pradcast": PradcastHarness}
SOURCE = PriceSource.TGE_FIXING_1
TOMORROW = TODAY + timedelta(days=1)


@pytest.fixture(params=PARAMS)
def harness(request: pytest.FixtureRequest) -> ProviderHarness:
    return PARAMS[request.param]()


def _two_days() -> list[Interval]:
    # Local midnight in December is 23:00 UTC the day before.
    return make_intervals(
        utc(2026, 12, 1, 23), 4, IntervalKind.PUBLISHED
    ) + make_intervals(utc(2026, 12, 2, 23), 4, IntervalKind.FORECAST, price=900.0)


async def test_returns_sorted_utc_intervals_with_their_kind(
    harness: ProviderHarness,
) -> None:
    served = _two_days()
    harness.serve(served)

    result = await harness.provider.fetch(SOURCE, TODAY, TOMORROW)

    assert result == served
    starts = [i.start for i in result]
    assert starts == sorted(set(starts))


async def test_empty_answer_is_an_empty_series(harness: ProviderHarness) -> None:
    harness.serve([])

    assert await harness.provider.fetch(SOURCE, TODAY, TOMORROW) == []


async def test_days_outside_the_range_are_left_out(harness: ProviderHarness) -> None:
    harness.serve(_two_days())

    result = await harness.provider.fetch(SOURCE, TODAY, TODAY)

    assert [i.kind for i in result] == [IntervalKind.PUBLISHED] * 4


async def test_dst_day_has_every_interval_once(harness: ProviderHarness) -> None:
    # 2026-10-25 is 25 local hours long: 100 Intervals, hour 02:00 repeated.
    day = date(2026, 10, 25)
    served = make_intervals(utc(2026, 10, 24, 22), 100, IntervalKind.PUBLISHED)
    harness.set_today(day)
    harness.serve(served)

    result = await harness.provider.fetch(SOURCE, day, day)

    assert result == served


@pytest.mark.parametrize(
    ("day", "count"),
    [(date(2026, 12, 2), 96), (date(2026, 3, 29), 92), (date(2026, 10, 25), 100)],
)
def test_expected_intervals_follow_daylight_saving(
    harness: ProviderHarness, day: date, count: int
) -> None:
    assert harness.provider.expected_intervals(day) == count


async def test_rejected_credentials_raise_auth_error(harness: ProviderHarness) -> None:
    harness.fail_auth()

    with pytest.raises(ProviderAuthError):
        await harness.provider.fetch(SOURCE, TODAY, TOMORROW)
    with pytest.raises(ProviderAuthError):
        await harness.provider.validate_config()


async def test_rate_limit_carries_the_wait_time(harness: ProviderHarness) -> None:
    harness.fail_rate_limit(timedelta(seconds=120))

    with pytest.raises(ProviderRateLimitError) as raised:
        await harness.provider.fetch(SOURCE, TODAY, TOMORROW)

    assert raised.value.retry_after == timedelta(seconds=120)


async def test_unreachable_service_raises_network_error(
    harness: ProviderHarness,
) -> None:
    harness.fail_network()

    with pytest.raises(ProviderNetworkError):
        await harness.provider.fetch(SOURCE, TODAY, TOMORROW)


async def test_garbage_answer_raises_response_error(harness: ProviderHarness) -> None:
    harness.fail_malformed()

    with pytest.raises(ProviderResponseError):
        await harness.provider.fetch(SOURCE, TODAY, TOMORROW)


def test_provider_describes_itself(harness: ProviderHarness) -> None:
    provider = harness.provider

    assert provider.id
    assert provider.name
    assert provider.sources
    assert provider.sources <= set(PriceSource)
    for source in provider.sources:
        schedule = provider.publication_schedule(source)
        assert schedule.first_attempt < schedule.window_end
