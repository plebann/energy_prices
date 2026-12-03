"""Fetch plan: how often and what a coordinator asks a Provider (fake clock)."""

from __future__ import annotations

import contextlib
from datetime import date, time, timedelta
from itertools import pairwise

import pytest

from custom_components.energy_prices.fetcher import PriceFetcher
from custom_components.energy_prices.price_series import IntervalKind
from custom_components.energy_prices.provider import (
    LOCAL_TIMEZONE,
    PriceSource,
    ProviderAuthError,
    ProviderError,
    ProviderNetworkError,
    ProviderRateLimitError,
)

from .fetcher_harness import SOURCE, TODAY, TOMORROW, Rig, local


def rig_at(hour: int, minute: int = 0, horizon: int = 1) -> Rig:
    return Rig(local(TODAY, hour, minute), horizon)


async def test_empty_store_asks_once_for_the_whole_missing_range() -> None:
    rig = rig_at(8)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST)
    await rig.fetcher.async_load()

    await rig.fetcher.async_update()

    assert [(first, last) for _, first, last in rig.provider.calls] == [
        (TODAY, TOMORROW)
    ]
    assert len(rig.fetcher.series) == 192


async def test_complete_days_are_never_asked_again() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=10))

    assert rig.provider.calls == []


async def test_restart_with_a_full_store_sends_nothing() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.restart()
    await rig.fetcher.async_update()

    assert rig.provider.calls == []
    assert len(rig.fetcher.series) == 192


async def test_no_published_requests_before_publication_then_silence_after() -> None:
    rig = rig_at(8)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()  # initial fill: one request at 08:00

    await rig.run(timedelta(hours=1, minutes=59))  # until 09:59, publication at 10:00
    assert len(rig.provider.calls) == 1

    await rig.run(timedelta(minutes=20))  # 09:59 -> 10:19, still only a forecast
    rig.provider.serve_day(TOMORROW)  # published from 10:19
    await rig.run(timedelta(minutes=2))
    asked = len(rig.provider.calls)
    assert asked == 6  # 08:00, then the chase at 10:00, 10:05, 10:10, 10:15, 10:20

    await rig.run(timedelta(hours=13))  # until 23:21
    assert len(rig.provider.calls) == asked
    assert all(i.kind is IntervalKind.PUBLISHED for i in rig.fetcher.series)


async def test_publication_is_chased_every_five_minutes_then_every_half_hour() -> None:
    rig = rig_at(10)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=3))  # 10:00 -> 13:00, window ends at 11:00

    gaps = [
        (b - a).total_seconds() / 60
        for (a, _, _), (b, _, _) in zip(
            rig.provider.calls, rig.provider.calls[1:], strict=False
        )
    ]
    assert gaps[:11] == [5.0] * 11  # five-minute retries inside the window
    assert set(gaps[11:]) == {30.0}  # then every half hour


async def test_incomplete_day_is_retried_hourly_until_complete() -> None:
    rig = rig_at(10)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, count=95)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    await rig.run(timedelta(hours=3, minutes=30))
    assert [when.minute for when, _, _ in rig.provider.calls] == [0, 0, 0, 0]

    rig.provider.serve_day(TOMORROW)
    await rig.run(timedelta(hours=2))
    asked = len(rig.provider.calls)
    await rig.run(timedelta(hours=5))
    assert len(rig.provider.calls) == asked
    assert len(rig.fetcher.series) == 192


async def test_dst_day_is_complete_only_with_its_own_interval_count() -> None:
    today, dst = date(2026, 10, 24), date(2026, 10, 25)  # 25 hours: 100 Intervals
    rig = Rig(local(today, 12))
    rig.provider.serve_day(today)
    rig.provider.serve_day(dst, count=100)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=10))
    assert rig.provider.calls == []  # 100 Intervals is a Complete Day

    short = Rig(local(today, 12))
    short.provider.serve_day(today)
    short.provider.serve_day(dst, count=96)  # the missing repeated hour
    await short.fetcher.async_load()
    await short.fetcher.async_update()
    await short.run(timedelta(hours=3))
    assert len(short.provider.calls) == 4  # 12:00, then 13:00, 14:00, 15:00


async def test_forecasts_refresh_rarely_and_give_way_to_published_prices() -> None:
    rig = rig_at(0, horizon=3)
    day2, day3 = TODAY + timedelta(days=2), TODAY + timedelta(days=3)
    for day in (TODAY, TOMORROW):
        rig.provider.serve_day(day)
    for day in (day2, day3):
        rig.provider.serve_day(day, IntervalKind.FORECAST, price=900.0)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=24))

    times = [when for when, _, _ in rig.provider.calls]
    assert len(times) == 4  # 06:00, 12:00, 18:00 and the day rolled in at 00:00
    assert all(b - a >= timedelta(hours=5, minutes=59) for a, b in pairwise(times))

    rig.provider.serve_day(day2)  # published at last
    await rig.run(timedelta(hours=7))
    kinds = [i.kind for i in rig.fetcher.series if i.start >= local(day2)]
    assert kinds.count(IntervalKind.PUBLISHED) == 96
    assert kinds.count(IntervalKind.FORECAST) == 96  # day 3 only


async def test_rate_limit_pauses_every_request_until_retry_after_ends() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderRateLimitError(timedelta(minutes=30))

    await rig.fetcher.async_update()
    await rig.run(timedelta(minutes=29))
    assert len(rig.provider.calls) == 1

    rig.provider.error = None
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.run(timedelta(minutes=2))
    assert len(rig.provider.calls) == 2
    assert len(rig.fetcher.series) == 192


async def test_network_errors_back_off_and_the_store_keeps_serving() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, count=95)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    stored = list(rig.fetcher.series)
    rig.provider.calls.clear()
    rig.provider.error = ProviderNetworkError("down")

    await rig.run(timedelta(hours=1))  # hourly retry of the incomplete day fails
    failing = len(rig.provider.calls)
    await rig.run(timedelta(minutes=30))

    assert rig.fetcher.series == stored
    assert failing >= 1
    gaps = [
        b - a
        for (a, _, _), (b, _, _) in zip(
            rig.provider.calls, rig.provider.calls[1:], strict=False
        )
    ]
    assert gaps == [timedelta(minutes=m) for m in (1, 2, 4, 8)]


async def test_auth_errors_reach_the_caller() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderAuthError("bad key")

    with pytest.raises(ProviderAuthError):
        await rig.fetcher.async_update()


async def test_wider_horizon_fetches_only_the_missing_days() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    for offset in (2, 3):
        rig.provider.serve_day(TODAY + timedelta(days=offset), IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.restart(horizon=3)
    await rig.fetcher.async_update()

    assert [(first, last) for _, first, last in rig.provider.calls] == [
        (TODAY + timedelta(days=2), TODAY + timedelta(days=3))
    ]


async def test_midnight_causes_no_requests() -> None:
    rig = rig_at(22)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=4))  # 22:00 -> 02:00

    assert rig.provider.calls == []
    assert len(rig.fetcher.series) == 96  # yesterday's "tomorrow" is today now


async def test_a_simulated_day_stays_inside_the_request_budget() -> None:
    rig = rig_at(0, horizon=3)
    rig.provider.serve_day(TODAY)
    for offset in (1, 2, 3):
        rig.provider.serve_day(
            TODAY + timedelta(days=offset), IntervalKind.FORECAST, price=900.0
        )
    await rig.fetcher.async_load()

    await rig.run(timedelta(hours=10, minutes=20))
    rig.provider.serve_day(TOMORROW)  # Fixing 1 gets published
    await rig.run(timedelta(hours=13, minutes=40))

    assert len(rig.provider.calls) <= 100
    assert TOMORROW in {
        i.start.astimezone(LOCAL_TIMEZONE).date()
        for i in rig.fetcher.series
        if i.kind is IntervalKind.PUBLISHED
    }


async def test_chasing_starts_exactly_at_publication_after_a_recent_forecast() -> None:
    rig = rig_at(9, 58)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    await rig.run(timedelta(minutes=3))

    assert [when for when, _, _ in rig.provider.calls] == [
        local(TODAY, 9, 58),
        local(TODAY, 10),
    ]


async def test_a_response_replaces_the_forecasts_of_the_days_it_covers() -> None:
    rig = rig_at(0, horizon=2)
    day2 = TODAY + timedelta(days=2)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    rig.provider.serve_day(day2, IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    rig.provider.serve_day(day2, IntervalKind.FORECAST, count=48)
    await rig.run(timedelta(hours=6))

    assert len([i for i in rig.fetcher.series if i.start >= local(day2)]) == 48


async def test_a_published_price_is_never_overwritten_by_a_later_answer() -> None:
    rig = rig_at(10)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, count=95, price=400.0)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST, price=900.0)
    await rig.run(timedelta(hours=1))

    tomorrow = [i for i in rig.fetcher.series if i.start >= local(TOMORROW)]
    assert [i.price_net_pln_mwh for i in tomorrow].count(400.0) == 95
    assert tomorrow[-1].kind is IntervalKind.FORECAST


async def test_midnight_causes_no_requests_after_a_quiet_day() -> None:
    rig = rig_at(9)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()  # the last request of the day, at 09:00
    rig.provider.calls.clear()

    await rig.run(timedelta(hours=20, minutes=59))  # until 05:59 the next day

    assert rig.provider.calls == []


async def test_unreadable_storage_is_treated_as_an_empty_store() -> None:
    rig = rig_at(8)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    rig.storage.data = {"intervals": "garbage"}

    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == 1
    assert len(rig.fetcher.series) == 192


async def test_backoff_stops_growing_at_a_ceiling_and_starts_over_after_success() -> (
    None
):
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, count=95)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.error = ProviderNetworkError("down")
    await rig.run(timedelta(hours=5))
    gaps = [b - a for (a, _, _), (b, _, _) in pairwise(rig.provider.calls)]
    assert gaps[-3:] == [timedelta(minutes=30)] * 3  # the ceiling

    rig.provider.error = None
    await rig.run(timedelta(minutes=30))  # one success, then hourly again
    rig.provider.calls.clear()
    rig.provider.error = ProviderNetworkError("down again")
    await rig.run(timedelta(hours=2))

    gaps = [b - a for (a, _, _), (b, _, _) in pairwise(rig.provider.calls)]
    assert gaps[:2] == [timedelta(minutes=1), timedelta(minutes=2)]


async def test_a_rate_limit_pause_survives_a_restart() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderRateLimitError(timedelta(minutes=30))
    await rig.fetcher.async_update()
    rig.provider.error = None
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    rig.provider.calls.clear()

    await rig.run(timedelta(minutes=10))
    await rig.restart()
    await rig.run(timedelta(minutes=10))
    assert rig.provider.calls == []

    await rig.run(timedelta(minutes=11))
    assert len(rig.provider.calls) == 1


async def test_a_zero_retry_after_still_pauses_requests() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderRateLimitError(timedelta(0))

    await rig.fetcher.async_update()
    await rig.run(timedelta(seconds=50), step=timedelta(seconds=10))
    assert len(rig.provider.calls) == 1

    await rig.run(timedelta(seconds=20), step=timedelta(seconds=10))
    assert len(rig.provider.calls) == 2  # the pause ended after a minute


async def test_a_retry_that_would_end_after_the_window_waits_half_an_hour() -> None:
    rig = rig_at(10)
    rig.provider.window_end = time(11, 3)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    await rig.run(timedelta(hours=1, minutes=35))  # 10:00 -> 11:35

    times = [when for when, _, _ in rig.provider.calls]
    assert local(TODAY, 11) in times
    assert local(TODAY, 11, 5) not in times
    assert local(TODAY, 11, 30) in times


@pytest.mark.parametrize("field", ["attempts", "last_query", "paused_until"])
async def test_stored_moments_without_a_timezone_start_an_empty_store(
    field: str,
) -> None:
    rig = rig_at(8)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    naive = "2026-12-02T07:00:00"
    rig.storage.data = {
        "source": SOURCE.value,
        "intervals": [],
        "attempts": {"2026-12-02": naive} if field == "attempts" else {},
        "last_query": naive if field == "last_query" else None,
        "horizon": 1,
        "paused_until": naive if field == "paused_until" else None,
    }

    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == 1
    assert len(rig.fetcher.series) == 192


async def test_retry_after_counts_from_the_moment_the_answer_arrived() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.fetch_duration = timedelta(seconds=20)
    rig.provider.error = ProviderRateLimitError(timedelta(seconds=60))

    await rig.fetcher.async_update()  # answered with 429 at 08:00:20
    await rig.run(timedelta(seconds=40), step=timedelta(seconds=10))  # to 08:01:00
    assert len(rig.provider.calls) == 1

    await rig.run(timedelta(seconds=30), step=timedelta(seconds=10))  # to 08:01:30
    assert len(rig.provider.calls) == 2


async def test_backoff_survives_a_day_of_failures() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW, count=95)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.error = ProviderNetworkError("down")

    await rig.run(timedelta(hours=40))  # about 80 failures in a row

    gaps = [b - a for (a, _, _), (b, _, _) in pairwise(rig.provider.calls)]
    assert gaps[-1] == timedelta(minutes=30)


async def test_a_new_day_is_fetched_even_while_another_day_is_retried_hourly() -> None:
    rig = Rig(local(TODAY, 23, 30), horizon=3)
    for offset in range(4):
        rig.provider.serve_day(TODAY + timedelta(days=offset))
    rig.provider.serve_day(TOMORROW, count=95)  # keeps being retried every hour
    rig.provider.serve_day(TODAY + timedelta(days=4), IntervalKind.FORECAST)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()

    await rig.run(timedelta(hours=24))

    new_day = TODAY + timedelta(days=4)
    asked = [when for when, _, last in rig.provider.calls if last == new_day]
    assert asked[:1] == [local(TOMORROW, 6)]


async def test_a_rejected_key_is_retried_only_after_the_backoff_ceiling() -> None:
    rig = rig_at(8)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderAuthError("bad key")
    with pytest.raises(ProviderAuthError):
        await rig.fetcher.async_update()

    await rig.run(timedelta(minutes=29))  # no further request, no further error

    assert len(rig.provider.calls) == 1


async def test_stored_series_of_another_price_source_is_not_reused() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    rig.provider.calls.clear()

    rig.fetcher = PriceFetcher(rig.provider, PriceSource.RCE, 1, rig.storage, rig.clock)
    await rig.fetcher.async_load()
    assert rig.fetcher.series == []
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == 1


async def test_a_store_without_a_price_source_tag_is_not_reused() -> None:
    # Its Price Source cannot be established, so switching source before the
    # next fetch must not treat the old prices as the new source's.
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    assert rig.storage.data is not None
    del rig.storage.data["source"]
    rig.provider.calls.clear()

    await rig.restart()
    assert rig.fetcher.series == []
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == 1


async def test_changing_the_price_source_keeps_the_request_pause() -> None:
    rig = rig_at(12)
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    await rig.fetcher.async_load()
    rig.provider.error = ProviderRateLimitError(timedelta(minutes=30))
    await rig.fetcher.async_update()  # stores a pause of 30 minutes
    rig.provider.error = None
    rig.provider.calls.clear()

    rig.fetcher = PriceFetcher(rig.provider, PriceSource.RCE, 1, rig.storage, rig.clock)
    await rig.fetcher.async_load()
    await rig.fetcher.async_update()
    assert rig.provider.calls == []  # still paused

    await rig.run(timedelta(minutes=31))
    assert len(rig.provider.calls) == 1


async def _rejected_rig(error: ProviderError) -> Rig:
    rig = rig_at(8)
    rig.credential = "old-key"
    rig.fetcher = rig.build()
    await rig.fetcher.async_load()
    rig.provider.error = error
    with contextlib.suppress(ProviderAuthError):
        await rig.fetcher.async_update()
    return rig


async def test_a_changed_key_ends_the_backoff_of_the_rejected_one() -> None:
    rig = await _rejected_rig(ProviderAuthError("bad key"))
    rig.provider.error = None
    rig.provider.serve_day(TODAY)
    rig.provider.serve_day(TOMORROW)
    calls = len(rig.provider.calls)

    rig.credential = "new-key"
    await rig.restart()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls + 1


async def test_the_same_key_stays_backed_off_after_a_restart() -> None:
    rig = await _rejected_rig(ProviderAuthError("bad key"))
    calls = len(rig.provider.calls)

    await rig.restart()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls


async def test_a_changed_key_does_not_end_a_backoff_of_another_failure() -> None:
    rig = await _rejected_rig(ProviderNetworkError("down"))
    calls = len(rig.provider.calls)

    rig.credential = "new-key"
    await rig.restart()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls


async def test_a_changed_key_does_not_end_a_retry_after_pause() -> None:
    rig = rig_at(8)
    rig.credential = "old-key"
    rig.fetcher = rig.build()
    await rig.fetcher.async_load()
    rig.provider.error = ProviderRateLimitError(timedelta(hours=1))
    await rig.fetcher.async_update()
    calls = len(rig.provider.calls)

    rig.credential = "new-key"
    await rig.restart()
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls


async def test_a_dropped_auth_backoff_also_forgets_earlier_failures() -> None:
    rig = rig_at(8)
    rig.credential = "old-key"
    rig.fetcher = rig.build()
    await rig.fetcher.async_load()
    for _ in range(3):  # network failures grow the failure counter
        rig.provider.error = ProviderNetworkError("down")
        await rig.fetcher.async_update()
        rig.clock.advance(timedelta(minutes=30))
    rig.provider.error = ProviderAuthError("bad key")
    with contextlib.suppress(ProviderAuthError):
        await rig.fetcher.async_update()

    rig.credential = "new-key"
    await rig.restart()
    rig.provider.error = ProviderNetworkError("down")
    await rig.fetcher.async_update()
    calls = len(rig.provider.calls)
    rig.clock.advance(timedelta(minutes=1, seconds=1))  # the first wait is one base
    await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls + 1


async def test_dropping_to_anonymous_access_ends_the_backoff_of_a_key() -> None:
    rig = await _rejected_rig(ProviderAuthError("bad key"))
    calls = len(rig.provider.calls)

    rig.credential = ""
    await rig.restart()
    with contextlib.suppress(ProviderAuthError):
        await rig.fetcher.async_update()

    assert len(rig.provider.calls) == calls + 1
