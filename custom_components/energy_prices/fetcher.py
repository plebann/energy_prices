"""Fetch plan: decides when a Provider is asked for prices (no Home Assistant).

A published price never changes, so the plan asks only for what is missing and
only when it can be there: a Complete Day is never requested again, the next
day is chased only inside the Provider's publication window, and forecasts are
refreshed rarely. The Price Series is kept in a durable storage, so a restart
asks for nothing it already knows.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol

from .price_series import Interval, IntervalKind
from .provider import (
    LOCAL_TIMEZONE,
    PriceSource,
    Provider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
)

_LOGGER = logging.getLogger(__name__)

PUBLICATION_RETRY = timedelta(minutes=5)
LATE_PUBLICATION_RETRY = timedelta(minutes=30)
INCOMPLETE_DAY_RETRY = timedelta(hours=1)
FORECAST_REFRESH = timedelta(hours=6)
BACKOFF_BASE = timedelta(minutes=1)
BACKOFF_CEILING = timedelta(minutes=30)


class PriceStorage(Protocol):
    """Durable storage; matches the ``async_load``/``async_save`` of an HA Store."""

    async def async_load(self) -> dict[str, Any] | None: ...

    async def async_save(self, data: dict[str, Any]) -> None: ...


def _local_day(moment: datetime) -> date:
    return moment.astimezone(LOCAL_TIMEZONE).date()


def _at(day: date, wall_clock: time) -> datetime:
    return datetime.combine(day, wall_clock, tzinfo=LOCAL_TIMEZONE).astimezone(UTC)


def _aware(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("stored moment has no timezone")
    return moment


def _optional_datetime(value: str | None) -> datetime | None:
    return None if value is None else _aware(value)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


class PriceFetcher:
    """Keeps the Price Series of one Price Source and asks the Provider sparingly."""

    def __init__(
        self,
        provider: Provider,
        source: PriceSource,
        horizon: int,
        storage: PriceStorage,
        clock: Callable[[], datetime],
        credential: str = "",
    ) -> None:
        self._provider = provider
        self._source = source
        self._horizon = horizon
        self._storage = storage
        self._clock = clock
        # Opaque fingerprint of the credentials; "" is anonymous access.
        self._credential = credential
        self._rejected_credential: str | None = None
        self._intervals: dict[datetime, Interval] = {}
        self._attempts: dict[date, datetime] = {}
        self._last_query: datetime | None = None
        self._known_horizon: int | None = None
        self._paused_until: datetime | None = None
        self._backoff_until: datetime | None = None
        self._failures = 0

    async def async_load(self) -> None:
        """Restore the stored Price Series and the request bookkeeping."""
        data = await self._storage.async_load()
        if not data:
            return
        if data.get("source") != self._source.value:
            # Prices and attempts belong to the other (or an unknown) Price Source,
            # but a Retry-After pause is the Provider's and still holds.
            _LOGGER.info("Stored prices are not of this Price Source; starting empty")
            self._restore_pause(data)
            return
        try:
            self._restore(data)
        except (KeyError, ValueError, TypeError, AttributeError):
            _LOGGER.warning("Stored prices are unreadable; starting empty")
            self._intervals = {}
            self._attempts = {}
            self._last_query = None
            self._known_horizon = None
            self._paused_until = None
            self._backoff_until = None
            self._rejected_credential = None
            self._failures = 0

    def _restore_pause(self, data: dict[str, Any]) -> None:
        try:
            self._paused_until = _optional_datetime(data["paused_until"])
        except (KeyError, ValueError, TypeError, AttributeError):
            self._paused_until = None

    def _restore(self, data: dict[str, Any]) -> None:
        self._intervals = {
            datetime.fromisoformat(start): Interval(
                datetime.fromisoformat(start),
                datetime.fromisoformat(end),
                price,
                IntervalKind(kind),
            )
            for start, end, price, kind in data["intervals"]
        }
        self._attempts = {
            date.fromisoformat(day): _aware(moment)
            for day, moment in data["attempts"].items()
        }
        self._last_query = _optional_datetime(data["last_query"])
        self._known_horizon = data["horizon"]
        self._paused_until = _optional_datetime(data["paused_until"])
        # Absent in data stored before the backoff was kept.
        self._backoff_until = _optional_datetime(data.get("backoff_until"))
        self._failures = data.get("failures", 0)
        rejected = data.get("rejected_credential")
        if rejected is not None and rejected != self._credential:
            # The backoff of a rejected key must not hold back a different key. (A
            # backoff stored before this was kept is attributed to nobody and holds.)
            self._backoff_until = None
            self._failures = 0
        else:
            self._rejected_credential = rejected

    async def async_update(self) -> None:
        """Ask the Provider for whatever is due; do nothing when nothing is.

        Raises ``ProviderAuthError`` when the credentials are rejected; every
        other Provider failure is logged and answered with a pause or backoff.
        """
        now = self._clock()
        if self._paused_until is not None and now < self._paused_until:
            return
        if self._backoff_until is not None and now < self._backoff_until:
            return
        self._prune(now)
        due = [day for day in self._window(now) if self._is_due(day, now)]
        if not due:
            return
        first_day, last_day = min(due), max(due)
        try:
            fetched = await self._provider.fetch(self._source, first_day, last_day)
        except ProviderRateLimitError as error:
            self._paused_until = self._clock() + max(error.retry_after, BACKOFF_BASE)
            await self._save()
            return
        except ProviderAuthError:
            # A rejected key stays rejected: do not ask (and complain) every check.
            self._backoff_until = now + BACKOFF_CEILING
            self._rejected_credential = self._credential
            await self._save()
            raise
        except ProviderError as error:
            self._failures += 1
            wait = min(BACKOFF_BASE * 2 ** min(self._failures - 1, 5), BACKOFF_CEILING)
            self._backoff_until = now + wait
            self._rejected_credential = None
            _LOGGER.warning(
                "Provider %s failed (%s); retrying in %s",
                self._provider.name,
                error,
                wait,
            )
            await self._save()
            return
        self._failures = 0
        self._backoff_until = None
        self._rejected_credential = None
        self._paused_until = None
        self._merge(fetched)
        for offset in range((last_day - first_day).days + 1):
            self._attempts[first_day + timedelta(days=offset)] = now
        self._last_query = now
        self._known_horizon = self._horizon
        await self._save()

    @property
    def series(self) -> list[Interval]:
        """The stored Price Series from today on, sorted by start."""
        today = _local_day(self._clock())
        return sorted(
            (i for i in self._intervals.values() if _local_day(i.start) >= today),
            key=lambda i: i.start,
        )

    def _window(self, now: datetime) -> list[date]:
        today = _local_day(now)
        return [today + timedelta(days=n) for n in range(self._horizon + 1)]

    def _prune(self, now: datetime) -> None:
        today = _local_day(now)
        self._intervals = {
            start: i
            for start, i in self._intervals.items()
            if _local_day(start) >= today
        }
        self._attempts = {d: t for d, t in self._attempts.items() if d >= today}

    def _published(self, day: date) -> int:
        return sum(
            1
            for i in self._intervals.values()
            if i.kind is IntervalKind.PUBLISHED and _local_day(i.start) == day
        )

    def _is_due(self, day: date, now: datetime) -> bool:
        if self._published(day) >= self._provider.expected_intervals(day):
            return False  # a Complete Day is never requested again
        return self._due_at(day, now) <= now

    def _due_at(self, day: date, now: datetime) -> datetime:
        today = _local_day(now)
        attempt = self._attempts.get(day)
        if day <= today:
            return now if attempt is None else attempt + INCOMPLETE_DAY_RETRY
        forecast_due = self._forecast_due(attempt, now)
        if day > today + timedelta(days=1):
            return forecast_due
        schedule = self._provider.publication_schedule(self._source)
        start = _at(today, schedule.first_attempt)
        if now < start:
            return forecast_due
        if self._published(day) > 0:
            return now if attempt is None else attempt + INCOMPLETE_DAY_RETRY
        if attempt is None or attempt < start:
            return start
        in_window = attempt + PUBLICATION_RETRY <= _at(today, schedule.window_end)
        return attempt + (PUBLICATION_RETRY if in_window else LATE_PUBLICATION_RETRY)

    def _forecast_due(self, attempt: datetime | None, now: datetime) -> datetime:
        if attempt is not None:
            return attempt + FORECAST_REFRESH
        if self._last_query is not None and self._known_horizon == self._horizon:
            # A day that just rolled in at midnight counts as asked at midnight.
            midnight = _at(_local_day(now), time())
            return midnight + FORECAST_REFRESH
        return now  # first start or a wider horizon: fetch what is missing

    def _merge(self, fetched: list[Interval]) -> None:
        by_day: dict[date, list[Interval]] = defaultdict(list)
        for interval in fetched:
            by_day[_local_day(interval.start)].append(interval)
        for day, intervals in by_day.items():
            self._intervals = {
                start: i
                for start, i in self._intervals.items()
                if not (_local_day(start) == day and i.kind is IntervalKind.FORECAST)
            }
            for interval in intervals:
                known = self._intervals.get(interval.start)
                if known is None or known.kind is not IntervalKind.PUBLISHED:
                    self._intervals[interval.start] = interval

    async def _save(self) -> None:
        await self._storage.async_save(
            {
                "source": self._source.value,
                "intervals": [
                    [
                        i.start.isoformat(),
                        i.end.isoformat(),
                        i.price_net_pln_mwh,
                        i.kind.value,
                    ]
                    for i in self._intervals.values()
                ],
                "attempts": {
                    d.isoformat(): t.isoformat() for d, t in self._attempts.items()
                },
                "last_query": _iso(self._last_query),
                "horizon": self._known_horizon,
                "paused_until": _iso(self._paused_until),
                "backoff_until": _iso(self._backoff_until),
                "rejected_credential": self._rejected_credential,
                "failures": self._failures,
            }
        )
