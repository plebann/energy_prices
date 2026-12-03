"""Fake Provider, storage and clock for the fetch plan tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from custom_components.energy_prices.fetcher import PriceFetcher
from custom_components.energy_prices.price_series import (
    INTERVAL_LENGTH,
    Interval,
    IntervalKind,
)
from custom_components.energy_prices.provider import (
    LOCAL_TIMEZONE,
    PriceSource,
    PublicationSchedule,
)

from .fake_provider import FakeProvider

TODAY = date(2026, 12, 2)
TOMORROW = TODAY + timedelta(days=1)
SOURCE = PriceSource.TGE_FIXING_1


def local(day: date, hour: int = 0, minute: int = 0) -> datetime:
    """Return a local Warsaw wall-clock moment as aware UTC."""
    moment = datetime.combine(day, time(hour, minute), tzinfo=LOCAL_TIMEZONE)
    return moment.astimezone(UTC)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


class FakeStorage:
    def __init__(self) -> None:
        self.data: dict[str, Any] | None = None

    async def async_load(self) -> dict[str, Any] | None:
        return self.data

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = data


class RecordingProvider(FakeProvider):
    """Serves ``self.intervals`` and records every request with its time."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__({}, None)
        self.clock = clock
        self.calls: list[tuple[datetime, date, date]] = []
        self.window_end = time(11, 0)
        self.fetch_duration = timedelta(0)

    def publication_schedule(self, source: PriceSource) -> PublicationSchedule:
        return PublicationSchedule(time(10, 0), self.window_end)

    async def fetch(
        self, source: PriceSource, first_day: date, last_day: date
    ) -> list[Interval]:
        self.calls.append((self.clock.now, first_day, last_day))
        self.clock.advance(self.fetch_duration)
        return await super().fetch(source, first_day, last_day)

    def serve_day(
        self,
        day: date,
        kind: IntervalKind = IntervalKind.PUBLISHED,
        count: int | None = None,
        price: float = 400.0,
    ) -> None:
        """Serve ``day`` (replacing what was served for it), ``count`` Intervals."""
        self.intervals = [
            i
            for i in self.intervals
            if i.start.astimezone(LOCAL_TIMEZONE).date() != day
        ]
        total = self.expected_intervals(day) if count is None else count
        first = local(day)
        self.intervals += [
            Interval(
                first + n * INTERVAL_LENGTH,
                first + (n + 1) * INTERVAL_LENGTH,
                price,
                kind,
            )
            for n in range(total)
        ]


class Rig:
    """A PriceFetcher wired to the fakes, with helpers to move time."""

    def __init__(self, now: datetime, horizon: int = 1) -> None:
        self.clock = FakeClock(now)
        self.storage = FakeStorage()
        self.provider = RecordingProvider(self.clock)
        self.horizon = horizon
        self.credential = ""
        self.fetcher = self.build()

    def build(self) -> PriceFetcher:
        return PriceFetcher(
            self.provider,
            SOURCE,
            self.horizon,
            self.storage,
            self.clock,
            credential=self.credential,
        )

    async def restart(self, horizon: int | None = None) -> None:
        """Rebuild the fetcher from the storage, as an HA restart does."""
        if horizon is not None:
            self.horizon = horizon
        self.fetcher = self.build()
        await self.fetcher.async_load()

    async def run(self, duration: timedelta, step: timedelta = timedelta(minutes=1)):
        """Move time forward in ``step``s, updating at each one."""
        end = self.clock.now + duration
        while self.clock.now < end:
            self.clock.advance(step)
            await self.fetcher.async_update()

    def calls_between(self, start: datetime, end: datetime) -> int:
        return sum(1 for when, _, _ in self.provider.calls if start <= when < end)
