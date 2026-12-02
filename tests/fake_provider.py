"""A fake Provider registered in tests: proves a Provider is one class."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, time
from typing import ClassVar

import aiohttp

from custom_components.energy_prices.price_series import Interval
from custom_components.energy_prices.provider import (
    LOCAL_TIMEZONE,
    ConfigField,
    PriceSource,
    Provider,
    ProviderError,
    PublicationSchedule,
)


class FakeProvider(Provider):
    id: ClassVar[str] = "fake"
    name: ClassVar[str] = "Fake provider"
    sources: ClassVar[frozenset[PriceSource]] = frozenset(PriceSource)
    config_fields: ClassVar[tuple[ConfigField, ...]] = (ConfigField("token"),)

    def __init__(
        self, config: Mapping[str, str], session: aiohttp.ClientSession | None
    ) -> None:
        super().__init__(config, session)  # type: ignore[arg-type]
        self.intervals: list[Interval] = []
        self.error: ProviderError | None = None

    async def validate_config(self) -> None:
        if self.error is not None:
            raise self.error

    async def fetch(
        self, source: PriceSource, first_day: date, last_day: date
    ) -> list[Interval]:
        if self.error is not None:
            raise self.error
        return [
            interval
            for interval in sorted(self.intervals, key=lambda i: i.start)
            if first_day <= interval.start.astimezone(LOCAL_TIMEZONE).date() <= last_day
        ]

    def publication_schedule(self, source: PriceSource) -> PublicationSchedule:
        return PublicationSchedule(time(10, 0), time(11, 0))
