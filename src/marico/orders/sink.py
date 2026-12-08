"""JsonOrderSink: writes one JSON file per order and an outbox line, emits an event."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from marico.contracts import Clock, Event, EventSink, OrderRecord


def order_to_dict(order: OrderRecord) -> dict[str, Any]:
    return {
        "order_id": order.order_id, "call_id": order.call_id, "run_id": order.run_id,
        "retailer_id": order.retailer_id, "distributor_id": order.distributor_id,
        "lines": [{"sku_id": ln.sku_id, "product_name": ln.product_name,
                   "pack_size": ln.pack_size, "qty_units": ln.qty_units,
                   "unit_price_inr": ln.unit_price_inr, "line_value_inr": ln.line_value_inr}
                  for ln in order.lines],
        "order_value_inr": order.order_value_inr,
        "confirmation_status": order.confirmation_status,
        "confirmed_at": order.confirmed_at.isoformat(),
        "language": order.language, "schema_version": order.schema_version,
    }


class JsonOrderSink:
    """<directory>/<order_id>.json plus <directory>/outbox.jsonl (one line per order).

    Submitting the same order_id twice is a no-op (safe for retries).
    """

    def __init__(self, directory: Path, events: EventSink, clock: Clock) -> None:
        self._dir = Path(directory)
        self._events, self._clock = events, clock

    def submit(self, order: OrderRecord) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{order.order_id}.json"
        if path.exists():
            return
        data = order_to_dict(order)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        with (self._dir / "outbox.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"event_type": "order.submitted", "order": data},
                                ensure_ascii=False) + "\n")
        now = self._clock.now()
        self._events.emit(Event(
            event_id=f"order.submitted:{order.order_id}", event_type="order.submitted",
            occurred_at=now, run_id=order.run_id, call_id=order.call_id,
            retailer_id=order.retailer_id,
            payload={"order_id": order.order_id, "order_value_inr": order.order_value_inr,
                     "file": path.name}))
