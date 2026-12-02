"""Provider contract: what every Price Source Provider must implement.

No Home Assistant imports. A Provider returns Price Series (lists of
``Interval``) and reports failures only through the narrow ``ProviderError``
family, never as raw HTTP exceptions.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import ClassVar
from zoneinfo import ZoneInfo

import aiohttp

from .price_series import INTERVAL_LENGTH, Interval

LOCAL_TIMEZONE = ZoneInfo("Europe/Warsaw")


class PriceSource(StrEnum):
    """The wholesale price index a Provider can deliver."""

    RCE = "rce"
    TGE_FIXING_1 = "tge_fixing_1"


class ProviderError(Exception):
    """Base of the narrow exception set a Provider may raise."""


class ProviderAuthError(ProviderError):
    """The Provider rejected the credentials (or anonymous access)."""


class ProviderRateLimitError(ProviderError):
    """The Provider asked the client to wait before the next request."""

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(f"rate limited, retry after {retry_after}")
        self.retry_after = retry_after


class ProviderNetworkError(ProviderError):
    """The Provider could not be reached or is temporarily unavailable."""


class ProviderResponseError(ProviderError):
    """The Provider answered with something that is not a valid Price Series."""


@dataclass(frozen=True, slots=True)
class ConfigField:
    """One Provider-specific configuration field (e.g. an API key)."""

    key: str
    required: bool = False
    secret: bool = False


@dataclass(frozen=True, slots=True)
class PublicationSchedule:
    """When the price of the next day is expected, in local (Europe/Warsaw) time."""

    first_attempt: time
    window_end: time


class Provider(ABC):
    """A service that delivers a Price Series for the Price Sources it supports."""

    id: ClassVar[str]
    name: ClassVar[str]
    sources: ClassVar[frozenset[PriceSource]]
    config_fields: ClassVar[tuple[ConfigField, ...]] = ()

    def __init__(
        self, config: Mapping[str, str], session: aiohttp.ClientSession
    ) -> None:
        self._config = config
        self._session = session

    @abstractmethod
    async def validate_config(self) -> None:
        """Check the configuration against the service.

        Raises ``ProviderAuthError`` for rejected credentials, or another
        ``ProviderError`` when the service cannot be checked.
        """

    @abstractmethod
    async def fetch(
        self, source: PriceSource, first_day: date, last_day: date
    ) -> list[Interval]:
        """Return the Price Series of ``source`` for the local days given.

        Both days are inclusive. A Provider serves no history: days before
        today are left out. The result is sorted by start, has no
        duplicates, and is empty when the Provider has no prices for the range.
        """

    @abstractmethod
    def publication_schedule(self, source: PriceSource) -> PublicationSchedule:
        """Return when the price of the next day is expected for ``source``."""

    def expected_intervals(self, day: date) -> int:
        """Return how many Intervals a Complete Day has (92, 96 or 100 on DST)."""
        start = datetime.combine(day, time(), tzinfo=LOCAL_TIMEZONE)
        end = datetime.combine(day + timedelta(days=1), time(), tzinfo=LOCAL_TIMEZONE)
        return int((end.astimezone(UTC) - start.astimezone(UTC)) / INTERVAL_LENGTH)
