"""ReferenceData over SQLite."""
from __future__ import annotations

import sqlite3
from datetime import date
from difflib import SequenceMatcher
from typing import Optional, Sequence

from marico.contracts import (DistributorId, HistoryLine, Product, Retailer, RetailerId,
                              RetailerPreferences, SkuId, ContractError, UnknownSku)


class UnknownRetailer(ContractError):
    code = "UNKNOWN_RETAILER"


def _retailer(r: sqlite3.Row) -> Retailer:
    return Retailer(r["retailer_id"], r["name"], r["city"], r["state"], r["language"],
                    r["outlet_type"], r["segment"], r["distributor_id"], r["contact_id"],
                    int(r["monthly_sales_inr"]))


def _product(r: sqlite3.Row) -> Product:
    return Product(r["sku_id"], r["brand"], r["name"], r["pack_size"], r["category"],
                   int(r["mrp_inr"]), int(r["billing_price_inr"]), r["selling_unit"],
                   int(r["moq_units"]))


class SqliteReferenceData:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._c = conn

    def get_retailer(self, retailer_id: RetailerId) -> Retailer:
        r = self._c.execute("SELECT * FROM retailers WHERE retailer_id=?", (retailer_id,)).fetchone()
        if r is None:
            raise UnknownRetailer(retailer_id)
        return _retailer(r)

    def list_retailers(self) -> Sequence[Retailer]:
        return [_retailer(r) for r in self._c.execute("SELECT * FROM retailers ORDER BY retailer_id")]

    def get_preferences(self, retailer_id: RetailerId) -> RetailerPreferences:
        r = self._c.execute("SELECT * FROM preferences WHERE retailer_id=?", (retailer_id,)).fetchone()
        if r is None:
            raise UnknownRetailer(retailer_id)
        brands = tuple(b.strip() for b in (r["preferred_brands"] or "").split(",") if b.strip())
        return RetailerPreferences(
            retailer_id, (r["window_start"], r["window_end"]), brands,
            int(r["purchase_frequency_days"]), int(r["typical_order_value_inr"]),
            r["cross_sell_tag"] or "", bool(r["do_not_call"]))

    def get_product(self, sku_id: SkuId) -> Product:
        r = self._c.execute("SELECT * FROM products WHERE sku_id=?", (sku_id,)).fetchone()
        if r is None:
            raise UnknownSku(sku_id)
        return _product(r)

    def list_products(self) -> Sequence[Product]:
        return [_product(r) for r in self._c.execute("SELECT * FROM products ORDER BY sku_id")]

    def search_products(self, text: str, limit: int = 5) -> Sequence[Product]:
        q = " ".join(text.lower().split())
        if not q:
            return []
        hit = self._alias_search(q)
        if hit is not None:
            return hit[:limit]
        tokens = q.split()
        scored: list[tuple[float, SkuId, Product]] = []
        for p in self.list_products():
            hay = f"{p.brand} {p.name} {p.pack_size}".lower()
            words = hay.split()
            score = 0.0
            for t in tokens:
                if t in hay:
                    score += 1.0
                else:
                    score += max(SequenceMatcher(None, t, w).ratio() for w in words)
            score = score / len(tokens)
            if score >= 0.6:
                scored.append((score, p.sku_id, p))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [p for _, _, p in scored[:limit]]

    def _alias_search(self, q: str) -> Optional[list[Product]]:
        """Resolve retailer phrases ('nariyal tel', 'chhota', 'saffola') via product_aliases.
        Brand/category/SKU aliases pick a set, pack aliases narrow it. None if no alias applies."""
        padded = f" {q} "
        base: Optional[set[str]] = None
        packs: Optional[set[str]] = None
        prods = {p.sku_id: p for p in self.list_products()}
        for r in self._c.execute("SELECT alias, applies_to, match_value FROM product_aliases"):
            if f" {str(r['alias']).lower()} " not in padded:
                continue
            kind, target = r["applies_to"], str(r["match_value"])
            if kind == "SKU":
                got = {target} & prods.keys()
            elif kind == "BRAND":
                got = {k for k, p in prods.items() if p.brand.lower() == target.lower()}
            elif kind in ("CATEGORY", "CATEGORY_NAME"):
                got = {k for k, p in prods.items() if target.lower() in p.name.lower()}
            elif kind == "PACK":
                packs = (packs or set()) | {k for k, p in prods.items()
                                            if p.pack_size.lower() in [x.strip().lower() for x in target.split("|")]}
                continue
            else:
                continue
            base = got if base is None else base & got
        chosen = base if base is not None else packs
        if chosen is not None and base is not None and packs is not None:
            chosen = (base & packs) or base
        if not chosen:
            return None
        return [prods[k] for k in sorted(chosen)]

    def get_history(self, retailer_id: RetailerId) -> Sequence[HistoryLine]:
        rows = self._c.execute("SELECT * FROM history WHERE retailer_id=? ORDER BY sku_id",
                               (retailer_id,))
        return [HistoryLine(r["retailer_id"], r["sku_id"], date.fromisoformat(r["last_order_date"]),
                            int(r["last_qty"]), int(r["previous_qty"]), int(r["avg_monthly_qty"]),
                            int(r["days_since_last_order"])) for r in rows]

    def distributor_ids(self) -> Sequence[DistributorId]:
        return [r[0] for r in self._c.execute(
            "SELECT DISTINCT distributor_id FROM inventory_snapshot ORDER BY 1")]
