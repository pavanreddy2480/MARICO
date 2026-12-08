"""Inventory with soft holds, firm reservations and human overrides over SQLite."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional

from marico.contracts import (CallId, Clock, DistributorId, InsufficientStock, InvalidQuantity,
                              OrderId, RunId, SkuId, StockLevel, UnknownSku)


class SqliteInventory:
    def __init__(self, conn: sqlite3.Connection, clock: Clock) -> None:
        self._c = conn
        self._clock = clock

    # ---- helpers ----
    def _snapshot(self, d: DistributorId, sku: SkuId) -> sqlite3.Row:
        r = self._c.execute("SELECT * FROM inventory_snapshot WHERE distributor_id=? AND sku_id=?",
                            (d, sku)).fetchone()
        if r is None:
            raise UnknownSku(f"{sku}@{d}")
        return r

    def _now(self) -> str:
        return self._clock.now().isoformat(timespec="microseconds")

    def _purge(self) -> None:
        """Drop expired overrides. Expired holds are only ignored, never deleted, so commit()
        can still see (and re-check) its own expired holds."""
        self._c.execute("DELETE FROM stock_overrides WHERE expires_at<=?", (self._now(),))

    def _held(self, d: DistributorId, sku: SkuId, exclude_call: Optional[CallId] = None) -> int:
        r = self._c.execute(
            "SELECT COALESCE(SUM(qty),0) FROM stock_reservations "
            "WHERE distributor_id=? AND sku_id=? AND call_id IS NOT ? "
            "AND (status='RESERVED' OR expires_at>?)", (d, sku, exclude_call, self._now())).fetchone()
        return int(r[0])

    def _ceiling(self, d: DistributorId, sku: SkuId, units: int) -> int:
        r = self._c.execute("SELECT MIN(max_units) FROM stock_overrides WHERE distributor_id=? AND sku_id=?",
                            (d, sku)).fetchone()
        return units if r[0] is None else min(units, int(r[0]))

    def _available(self, d: DistributorId, sku: SkuId, exclude_call: Optional[CallId] = None) -> int:
        snap = self._snapshot(d, sku)
        cap = self._ceiling(d, sku, int(snap["units"]))
        return max(0, cap - self._held(d, sku, exclude_call))

    # ---- Inventory protocol ----
    def level(self, distributor_id: DistributorId, sku_id: SkuId) -> StockLevel:
        self._purge()
        snap = self._snapshot(distributor_id, sku_id)
        units = int(snap["units"])
        avail = self._available(distributor_id, sku_id)
        if avail == 0 or snap["status"] == "Out of stock":
            status = "Out of stock"
        elif snap["status"] == "Low stock":
            status = "Low stock"
        else:
            status = "Available"
        return StockLevel(distributor_id, sku_id, units, units - avail, avail, status,
                          date.fromisoformat(snap["updated"]))

    def place_hold(self, call_id: CallId, distributor_id: DistributorId, sku_id: SkuId,
                   qty: int, ttl_seconds: int = 600) -> None:
        if qty < 0:
            raise InvalidQuantity(str(qty))
        self._purge()
        if qty == 0:
            self.release_hold(call_id, sku_id)
            return
        avail = self._available(distributor_id, sku_id, exclude_call=call_id)
        if qty > avail:
            raise InsufficientStock(sku_id, qty, avail)
        expires = (self._clock.now() + timedelta(seconds=ttl_seconds)).isoformat(timespec="microseconds")
        self._c.execute("INSERT OR REPLACE INTO stock_reservations VALUES (?,?,?,?,'HELD',?,NULL)",
                        (call_id, distributor_id, sku_id, qty, expires))
        self._c.commit()

    def release_hold(self, call_id: CallId, sku_id: Optional[SkuId] = None) -> None:
        """Releases HELD rows only; firm reservations stay."""
        if sku_id is None:
            self._c.execute("DELETE FROM stock_reservations WHERE call_id=? AND status='HELD'", (call_id,))
        else:
            self._c.execute("DELETE FROM stock_reservations WHERE call_id=? AND sku_id=? AND status='HELD'",
                            (call_id, sku_id))
        self._c.commit()

    def commit(self, call_id: CallId, order_id: OrderId) -> None:
        self._purge()
        rows = self._c.execute("SELECT * FROM stock_reservations WHERE call_id=? AND status='HELD'",
                               (call_id,)).fetchall()
        # check everything first so a failure leaves all holds untouched
        for r in rows:
            avail = self._available(r["distributor_id"], r["sku_id"], exclude_call=call_id)
            if r["qty"] > avail:
                raise InsufficientStock(r["sku_id"], int(r["qty"]), avail)
        self._c.execute("UPDATE stock_reservations SET status='RESERVED', expires_at='', order_id=? "
                        "WHERE call_id=? AND status='HELD'", (order_id, call_id))
        self._c.commit()

    def set_override(self, distributor_id: DistributorId, sku_id: SkuId, max_units: int,
                     reason: str, expires_at: datetime, by: str) -> None:
        if max_units < 0:
            raise InvalidQuantity(str(max_units))
        self._snapshot(distributor_id, sku_id)
        self._c.execute("DELETE FROM stock_overrides WHERE distributor_id=? AND sku_id=?",
                        (distributor_id, sku_id))
        self._c.execute("INSERT INTO stock_overrides VALUES (?,?,?,?,?,?)",
                        (distributor_id, sku_id, max_units, reason, expires_at.isoformat(timespec="microseconds"), by))
        self._c.commit()

    def reset(self, run_id: RunId) -> None:
        self._c.execute("DELETE FROM stock_reservations")
        self._c.execute("DELETE FROM stock_overrides")
        self._c.commit()
