from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

import pytest

from marico.compliance import SqliteComplianceGate
from marico.contracts import HistoryLine, Retailer, RetailerPreferences

IST = timezone(timedelta(hours=5, minutes=30))
DATA = Path(__file__).resolve().parents[2] / "data" / "synthetic"
DNC = {"R001", "R025", "R082"}


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def set(self, now: datetime) -> None:
        self._now = now


class FakeRef:
    """100 retailers R001..R100; all due (last order 10 days ago, frequency 7 days)."""

    def __init__(self, today: date) -> None:
        self._today = today
        self._ids = [f"R{n:03d}" for n in range(1, 101)]

    def get_retailer(self, retailer_id: str) -> Retailer:
        return Retailer(retailer_id, f"Shop {retailer_id}", "Pune", "Maharashtra", "Hindi",
                        "Kirana", "A", "D001", f"C-{retailer_id}", 50000)

    def list_retailers(self) -> Sequence[Retailer]:
        return [self.get_retailer(i) for i in self._ids]

    def get_preferences(self, retailer_id: str) -> RetailerPreferences:
        return RetailerPreferences(retailer_id, ("15:00", "17:00"), (), 7, 5000, "", retailer_id in DNC)

    def get_history(self, retailer_id: str) -> Sequence[HistoryLine]:
        return [HistoryLine(retailer_id, "P001", self._today - timedelta(days=10), 5, 5, 10, 10)]

    def get_product(self, sku_id: str):  # pragma: no cover
        raise NotImplementedError

    def list_products(self):  # pragma: no cover
        return []

    def search_products(self, text: str, limit: int = 5):  # pragma: no cover
        return []


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 11, 20, 9, 0, tzinfo=IST))


@pytest.fixture
def ref(clock: FakeClock) -> FakeRef:
    return FakeRef(clock.today())


@pytest.fixture
def db() -> sqlite3.Connection:
    return sqlite3.connect(":memory:")


@pytest.fixture
def gate(db: sqlite3.Connection, clock: FakeClock, ref: FakeRef) -> SqliteComplianceGate:
    return SqliteComplianceGate(db, DATA, clock, ref)
