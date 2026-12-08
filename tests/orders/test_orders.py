from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from marico.contracts import (
    Event, IdentityNotVerified, InsufficientStock, InvalidQuantity, NotConfirmed,
    OrderService, OrderSink, Product, Retailer, StockLevel, UnknownSku,
)
from marico.orders import CartOrderService, JsonOrderSink

IST = timezone(timedelta(hours=5, minutes=30))


class FakeClock:
    def now(self) -> datetime:
        return datetime(2026, 11, 20, 10, 7, 41, tzinfo=IST)

    def today(self) -> date:
        return date(2026, 11, 20)


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)


class FakeRef:
    def __init__(self) -> None:
        self.p = {
            "P001": Product("P001", "Parachute", "Parachute Coconut Oil", "500 ml", "Oil", 200, 176, "piece", 5),
            "P002": Product("P002", "Saffola", "Saffola Gold", "1 L", "Oil", 300, 250, "piece", 1),
        }
        self.r = Retailer("R003", "Shop", "Pune", "MH", "Hindi", "Kirana", "A", "D001", "c3", 1000)

    def get_retailer(self, retailer_id: str) -> Retailer:
        return self.r

    def get_product(self, sku_id: str) -> Product:
        return self.p[sku_id]


class FakeInv:
    def __init__(self, stock: dict[str, int]) -> None:
        self.stock = stock
        self.holds: dict[tuple[str, str], int] = {}
        self.committed: list[tuple[str, str]] = []
        self.fail_commit = False

    def place_hold(self, call_id, distributor_id, sku_id, qty, ttl_seconds=600) -> None:  # type: ignore[no-untyped-def]
        if qty > self.stock.get(sku_id, 0):
            raise InsufficientStock(sku_id, qty, self.stock.get(sku_id, 0))
        self.holds[(call_id, sku_id)] = qty

    def release_hold(self, call_id, sku_id=None) -> None:  # type: ignore[no-untyped-def]
        for k in [k for k in self.holds if k[0] == call_id and sku_id in (None, k[1])]:
            del self.holds[k]

    def commit(self, call_id, order_id) -> None:  # type: ignore[no-untyped-def]
        if self.fail_commit:
            raise InsufficientStock("P001", 1, 0)
        self.committed.append((call_id, order_id))

    def level(self, distributor_id: str, sku_id: str) -> StockLevel:
        raise NotImplementedError


def make(require_identity: bool = False):  # type: ignore[no-untyped-def]
    inv, ev = FakeInv({"P001": 20, "P002": 3}), FakeEvents()
    svc = CartOrderService(inv, FakeRef(), FakeClock(), ev, require_identity=require_identity)  # type: ignore[arg-type]
    svc.open_cart("C1", "R003")
    return svc, inv, ev


def test_protocols() -> None:
    svc, _, _ = make()
    assert isinstance(svc, OrderService)
    assert isinstance(JsonOrderSink(Path("."), FakeEvents(), FakeClock()), OrderSink)  # type: ignore[arg-type]


def test_set_replaces_and_totals() -> None:
    svc, inv, _ = make()
    svc.set_quantity("C1", "P001", 10)
    v = svc.set_quantity("C1", "P001", 15)
    assert v.lines[0].qty_units == 15 and v.order_value_inr == 2640 and v.version == 2
    assert inv.holds[("C1", "P001")] == 15
    v = svc.set_quantity("C1", "P002", 2)
    assert v.order_value_inr == 2640 + 500


def test_remove_and_zero() -> None:
    svc, inv, _ = make()
    svc.set_quantity("C1", "P001", 10)
    v = svc.set_quantity("C1", "P001", 0)
    assert v.lines == () and not inv.holds and v.version == 2


def test_validation() -> None:
    svc, inv, _ = make()
    with pytest.raises(UnknownSku):
        svc.set_quantity("C1", "PX", 1)
    with pytest.raises(InvalidQuantity):
        svc.set_quantity("C1", "P001", 3)       # below MOQ 5
    with pytest.raises(InvalidQuantity):
        svc.set_quantity("C1", "P001", -1)
    with pytest.raises(InsufficientStock) as e:
        svc.set_quantity("C1", "P002", 4)
    assert e.value.available == 3
    assert svc.view("C1").version == 0 and not inv.holds


def test_confirm_flow_and_ids() -> None:
    svc, inv, ev = make()
    v = svc.set_quantity("C1", "P001", 15)
    with pytest.raises(NotConfirmed):
        svc.confirm("C1", v.version, "  ")
    svc.set_quantity("C1", "P001", 10)
    with pytest.raises(NotConfirmed):
        svc.confirm("C1", v.version, "haan")     # stale version
    v = svc.view("C1")
    rec = svc.confirm("C1", v.version, "haan theek hai")
    assert rec.order_id == "ORD-20261120-00001" and rec.language == "Hindi"
    assert rec.distributor_id == "D001" and rec.order_value_inr == 1760
    assert inv.committed == [("C1", rec.order_id)]
    assert svc.confirm("C1", v.version, "haan") is rec
    svc.open_cart("C2", "R003")
    svc.set_quantity("C2", "P002", 1)
    assert svc.confirm("C2", 1, "yes").order_id == "ORD-20261120-00002"
    assert any(e.event_type == "order.confirmed" for e in ev.events)


def test_empty_cart_and_commit_failure() -> None:
    svc, inv, _ = make()
    with pytest.raises(NotConfirmed):
        svc.confirm("C1", 0, "yes")
    svc.set_quantity("C1", "P001", 5)
    inv.fail_commit = True
    with pytest.raises(InsufficientStock):
        svc.confirm("C1", 1, "yes")
    inv.fail_commit = False
    assert svc.confirm("C1", 1, "yes").order_id.endswith("00001")  # id reuse not required, cart open


def test_cancel_releases() -> None:
    svc, inv, _ = make()
    svc.set_quantity("C1", "P001", 5)
    svc.cancel("C1")
    assert not inv.holds and svc.view("C1").lines == ()


def test_identity_gate() -> None:
    svc, _, _ = make(require_identity=True)
    with pytest.raises(IdentityNotVerified):
        svc.view("C1")
    with pytest.raises(IdentityNotVerified):
        svc.set_quantity("C1", "P001", 5)
    svc.mark_identity_verified("C1")
    assert svc.set_quantity("C1", "P001", 5).version == 1


def test_sink(tmp_path: Path) -> None:
    svc, _, _ = make()
    svc.set_quantity("C1", "P001", 15)
    rec = svc.confirm("C1", 1, "yes")
    ev = FakeEvents()
    sink = JsonOrderSink(tmp_path / "out", ev, FakeClock())  # type: ignore[arg-type]
    sink.submit(rec)
    sink.submit(rec)                                          # idempotent
    data = json.loads((tmp_path / "out" / "ORD-20261120-00001.json").read_text())
    assert data["confirmed_at"] == "2026-11-20T10:07:41+05:30"
    assert data["lines"][0]["line_value_inr"] == 2640 and data["schema_version"] == "1.3.0"
    assert len((tmp_path / "out" / "outbox.jsonl").read_text().splitlines()) == 1
    assert [e.event_type for e in ev.events] == ["order.submitted"]
