"""Simulation clock (always IST, tz-aware)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")
DEFAULT_START = datetime(2026, 11, 20, 9, 0, tzinfo=IST)


class SimClock:
    """Implements contracts.Clock. Time moves only when set() or advance() is called."""

    def __init__(self, start: datetime = DEFAULT_START) -> None:
        self._now = self._norm(start)

    @staticmethod
    def _norm(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=IST)
        return value.astimezone(IST)

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def set(self, value: datetime) -> None:
        self._now = self._norm(value)

    def advance(self, seconds: float = 0, **kwargs: float) -> datetime:
        """advance(600) or advance(minutes=10, hours=1, days=1)."""
        self._now += timedelta(seconds=seconds, **kwargs)
        return self._now
