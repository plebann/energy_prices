"""pradcast.pl Provider: RCE and TGE Fixing 1 via ``GET /v2/prices``."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar

import aiohttp

from ..price_series import INTERVAL_LENGTH, Interval, IntervalKind
from ..provider import (
    LOCAL_TIMEZONE,
    ConfigField,
    PriceSource,
    Provider,
    ProviderAuthError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderResponseError,
    PublicationSchedule,
)

BASE_URL = "https://api.pradcast.pl"
USER_AGENT = (
    "energy-prices-ha-integration/0.1 (+https://github.com/plebann/energy_prices)"
)
CONF_API_KEY = "api_key"
_PRODUCTS = {PriceSource.RCE: "rce", PriceSource.TGE_FIXING_1: "f1"}
_SCHEDULES = {
    PriceSource.TGE_FIXING_1: PublicationSchedule(time(10, 35), time(11, 30)),
    PriceSource.RCE: PublicationSchedule(time(13, 30), time(15, 0)),
}
_DEFAULT_RETRY_AFTER = timedelta(minutes=1)
_MAX_RETRY_AFTER_SECONDS = 86400
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
_KINDS = {"actual": IntervalKind.PUBLISHED, "forecast": IntervalKind.FORECAST}


class PradcastProvider(Provider):
    """Prices from pradcast.pl, with an optional per-user API key."""

    id: ClassVar[str] = "pradcast"
    name: ClassVar[str] = "pradcast.pl"
    sources: ClassVar[frozenset[PriceSource]] = frozenset(_PRODUCTS)
    config_fields: ClassVar[tuple[ConfigField, ...]] = (
        ConfigField(CONF_API_KEY, required=False, secret=True),
    )

    def __init__(
        self,
        config: Mapping[str, str],
        session: aiohttp.ClientSession,
        *,
        today: Callable[[], date] | None = None,
    ) -> None:
        super().__init__(config, session)
        self._today = today or (lambda: datetime.now(LOCAL_TIMEZONE).date())

    async def validate_config(self) -> None:
        _parse(await self._request({"product": "f1", "resolution": "15", "days": "1"}))

    async def fetch(
        self, source: PriceSource, first_day: date, last_day: date
    ) -> list[Interval]:
        product = _PRODUCTS[source]
        today = self._today()
        base = {"product": product, "resolution": "15", "include": "actual"}
        queries: list[dict[str, str]] = []
        if first_day <= today <= last_day:
            queries.append({**base, "date": today.isoformat()})
        if last_day > today:
            queries.append({**base, "days": str((last_day - today).days)})
        merged: dict[datetime, Interval] = {}
        for query in queries:
            for interval in _parse(await self._request(query)):
                _add(merged, interval)
        return [
            merged[start]
            for start in sorted(merged)
            if first_day <= start.astimezone(LOCAL_TIMEZONE).date() <= last_day
        ]

    def publication_schedule(self, source: PriceSource) -> PublicationSchedule:
        return _SCHEDULES[source]

    async def _request(self, params: dict[str, str]) -> Any:
        key = self._config.get(CONF_API_KEY)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if key:
            if not (key.isascii() and key.isprintable()):
                raise ProviderAuthError("pradcast API key contains invalid characters")
            headers["X-API-Key"] = key
        try:
            async with self._session.get(
                f"{BASE_URL}/v2/prices",
                params=params,
                headers=headers,
                timeout=_REQUEST_TIMEOUT,
            ) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After")
                body = await response.text() if status == 200 else ""
        except UnicodeDecodeError as err:
            raise ProviderResponseError("pradcast body is not valid text") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ProviderNetworkError(f"pradcast request failed: {err}") from err
        if status == 429:
            raise ProviderRateLimitError(_parse_retry_after(retry_after))
        if status in (401, 403):
            hint = "API key rejected" if key else "anonymous access rejected, set a key"
            raise ProviderAuthError(f"pradcast returned {status}: {hint}")
        if status >= 500:
            raise ProviderNetworkError(f"pradcast unavailable (HTTP {status})")
        if status != 200:
            raise ProviderResponseError(f"pradcast returned unexpected HTTP {status}")
        try:
            return json.loads(body)
        except (ValueError, RecursionError) as err:
            raise ProviderResponseError("pradcast returned invalid JSON") from err


def _parse_retry_after(value: str | None) -> timedelta:
    seconds = -1
    if value is not None:
        try:
            seconds = int(value)
        except ValueError:
            try:
                moment = parsedate_to_datetime(value)
            except (TypeError, ValueError):
                moment = None
            if moment is not None and moment.tzinfo is not None:
                seconds = int((moment - datetime.now(UTC)).total_seconds())
    if seconds < 0:
        return _DEFAULT_RETRY_AFTER
    return timedelta(seconds=min(seconds, _MAX_RETRY_AFTER_SECONDS))


def _parse(payload: Any) -> list[Interval]:
    """Map a ``/v2/prices`` response to Intervals; published beats forecast."""
    try:
        if payload["resolution"] != 15:
            raise ProviderResponseError("pradcast returned a non-15-minute series")
        found: dict[datetime, Interval] = {}
        for series in payload["series"]:
            access = series["access"]
            if access == "locked":
                continue
            if access != "granted":
                raise ProviderResponseError(f"unknown access {access!r}")
            kind = _KINDS[series["kind"]]
            previous: datetime | None = None
            for period in series.get("periods") or ():
                price = period["price"]
                if (
                    isinstance(price, bool)
                    or not isinstance(price, int | float)
                    or not math.isfinite(price)
                ):
                    raise ProviderResponseError("pradcast price is not a number")
                start = _local_to_utc(period["start"], previous)
                previous = start
                _add(
                    found, Interval(start, start + INTERVAL_LENGTH, float(price), kind)
                )
    except ProviderResponseError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as err:
        raise ProviderResponseError(
            f"pradcast response has a bad shape: {err}"
        ) from err
    return [found[start] for start in sorted(found)]


def _add(found: dict[datetime, Interval], interval: Interval) -> None:
    """Keep one Interval per start; a Published Price replaces a Forecast Price."""
    known = found.get(interval.start)
    if known is None or (
        interval.kind is IntervalKind.PUBLISHED and known.kind is not interval.kind
    ):
        found[interval.start] = interval


def _local_to_utc(text: str, previous: datetime | None) -> datetime:
    """Convert local ``YYYY-MM-DD HH:MM`` to UTC, resolving the repeated hour.

    Periods arrive in order, so a local time that maps to an instant not after
    the previous one is the second occurrence (fold=1) of the repeated hour.
    """
    naive = datetime.strptime(text, "%Y-%m-%d %H:%M")
    first = naive.replace(tzinfo=LOCAL_TIMEZONE, fold=0).astimezone(UTC)
    if previous is not None and first <= previous:
        return naive.replace(tzinfo=LOCAL_TIMEZONE, fold=1).astimezone(UTC)
    return first
