"""Test doubles that let one contract suite drive every Provider."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp

from custom_components.energy_prices.price_series import Interval, IntervalKind
from custom_components.energy_prices.provider import (
    LOCAL_TIMEZONE,
    Provider,
    ProviderAuthError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from custom_components.energy_prices.providers.pradcast import PradcastProvider

from .fake_provider import FakeProvider

TODAY = date(2026, 12, 2)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def make_intervals(
    start: datetime, count: int, kind: IntervalKind, price: float = 500.0
) -> list[Interval]:
    return [
        Interval(
            start + i * timedelta(minutes=15),
            start + (i + 1) * timedelta(minutes=15),
            price + i,
            kind,
        )
        for i in range(count)
    ]


@dataclass
class FakeResponse:
    status: int = 200
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self.body


class FakeSession:
    """Stands in for ``aiohttp.ClientSession``; records every request."""

    def __init__(self, handler: Callable[[dict[str, str]], FakeResponse]) -> None:
        self.handler = handler
        self.requests: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"url": url, **kwargs})
        return self.handler(kwargs["params"])


def pradcast_payload(intervals: list[Interval]) -> dict[str, Any]:
    """Build a ``/v2/prices`` response carrying exactly these Intervals."""
    series: list[dict[str, Any]] = []
    for kind, label in (
        (IntervalKind.PUBLISHED, "actual"),
        (IntervalKind.FORECAST, "forecast"),
    ):
        by_day: dict[date, list[dict[str, Any]]] = {}
        for interval in sorted(intervals, key=lambda i: i.start):
            if interval.kind is kind:
                local = interval.start.astimezone(LOCAL_TIMEZONE)
                by_day.setdefault(local.date(), []).append(
                    {
                        "start": local.strftime("%Y-%m-%d %H:%M"),
                        "price": interval.price_net_pln_mwh,
                    }
                )
        series.extend(
            {"kind": label, "date": day.isoformat(), "access": "granted", "periods": p}
            for day, p in by_day.items()
        )
    return {"product": "f1", "resolution": 15, "series": series}


class ProviderHarness:
    """Scripts the service behind a Provider; one subclass per Provider."""

    provider: Provider

    def set_today(self, day: date) -> None:
        raise NotImplementedError

    def serve(self, intervals: list[Interval]) -> None:
        raise NotImplementedError

    def fail_auth(self) -> None:
        raise NotImplementedError

    def fail_rate_limit(self, retry_after: timedelta) -> None:
        raise NotImplementedError

    def fail_network(self) -> None:
        raise NotImplementedError

    def fail_malformed(self) -> None:
        raise NotImplementedError


class FakeHarness(ProviderHarness):
    def __init__(self) -> None:
        self.provider = FakeProvider({}, None)

    def set_today(self, day: date) -> None:
        return None

    def serve(self, intervals: list[Interval]) -> None:
        self.provider.intervals = intervals

    def fail_auth(self) -> None:
        self.provider.error = ProviderAuthError("rejected")

    def fail_rate_limit(self, retry_after: timedelta) -> None:
        self.provider.error = ProviderRateLimitError(retry_after)

    def fail_network(self) -> None:
        self.provider.error = ProviderNetworkError("down")

    def fail_malformed(self) -> None:
        self.provider.error = ProviderResponseError("garbage")


class PradcastHarness(ProviderHarness):
    def __init__(self, config: dict[str, str] | None = None) -> None:
        self.response = FakeResponse(200, json.dumps(pradcast_payload([])))
        self.network_error: Exception | None = None
        self.session = FakeSession(self._respond)
        self.today = TODAY
        self.provider = PradcastProvider(
            config or {},
            self.session,  # type: ignore[arg-type]
            today=lambda: self.today,
        )

    def set_today(self, day: date) -> None:
        self.today = day

    def _respond(self, params: dict[str, str]) -> FakeResponse:
        if self.network_error is not None:
            raise self.network_error
        return self.response

    def serve(self, intervals: list[Interval]) -> None:
        self.response = FakeResponse(200, json.dumps(pradcast_payload(intervals)))

    def fail_auth(self) -> None:
        self.response = FakeResponse(403, '{"detail":"forbidden"}')

    def fail_rate_limit(self, retry_after: timedelta) -> None:
        self.response = FakeResponse(
            429, "{}", {"Retry-After": str(int(retry_after.total_seconds()))}
        )

    def fail_network(self) -> None:
        self.network_error = aiohttp.ClientConnectionError("boom")

    def fail_malformed(self) -> None:
        self.response = FakeResponse(200, '{"series": [')
