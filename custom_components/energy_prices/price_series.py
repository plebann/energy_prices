"""Price Series: the data contract every Provider returns (no Home Assistant)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

LOCAL_TIMEZONE = ZoneInfo("Europe/Warsaw")

INTERVAL_LENGTH = timedelta(minutes=15)


class IntervalKind(StrEnum):
    """Whether an Interval carries a Published Price or a Forecast Price."""

    PUBLISHED = "published"
    FORECAST = "forecast"


@dataclass(frozen=True, slots=True)
class Interval:
    """One block of time with one net Price Source price in PLN/MWh."""

    start: datetime
    end: datetime
    price_net_pln_mwh: float
    kind: IntervalKind

    def __post_init__(self) -> None:
        for moment in (self.start, self.end):
            if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
                raise ValueError("Interval bounds must be timezone-aware UTC")
        if self.end <= self.start:
            raise ValueError("Interval end must be after start")
