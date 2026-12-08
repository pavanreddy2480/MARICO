"""The `rules` v1 engine (docs/07 section 2). A pure function of RecoContext and RecoRequest."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from marico.contracts import (
    HistoryLine, RecoAnswer, RecoContext, RecoItem, RecoKind, RecoRequest, SkuId,
)


@dataclass(frozen=True)
class TagRule:
    sku_ids: tuple[SkuId, ...]
    kind: RecoKind = RecoKind.CROSS_SELL
    reason_code: str = "TAG_CROSS_SELL"


DEFAULT_TAG_MAP: Mapping[str, TagRule] = {
    "Saffola Gold replenishment": TagRule(("P006", "P007")),
    "Parachute 200 ml to 500 ml trade-up": TagRule(("P001",), RecoKind.UPSELL, "TRADE_UP"),
    "Livon / Set Wet personal care cross-sell": TagRule(("P012", "P013", "P014", "P015")),
    "Saffola Oats cross-sell": TagRule(("P009", "P010", "P011")),
    "No clear opportunity": TagRule(()),
}


@dataclass(frozen=True)
class RulesConfig:
    due_ratio: float = 0.8
    qty_cap_factor: float = 1.5
    basket_budget_factor: float = 1.2
    trial_qty: int = 2
    tag_map: Mapping[str, TagRule] = field(default_factory=lambda: dict(DEFAULT_TAG_MAP))


class RulesEngine:
    name = "rules"
    version = "1.0.0"

    def __init__(self, config: RulesConfig | None = None) -> None:
        self.config = config or RulesConfig()

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def _available(ctx: RecoContext, sku: SkuId) -> int:
        lvl = ctx.stock.get(sku)
        return lvl.available_units if lvl is not None else 0

    @staticmethod
    def _blocked(ctx: RecoContext, request: RecoRequest, sku: SkuId) -> bool:
        if sku in ctx.cart or sku in request.cart:
            return True
        answers = {**ctx.already_offered, **request.already_offered}
        return answers.get(sku) == RecoAnswer.DECLINED

    def _runway_days(self, h: HistoryLine) -> float:
        return 30.0 * h.last_qty / h.avg_monthly_qty

    # ---- API -----------------------------------------------------------
    def recommend(self, ctx: RecoContext, request: RecoRequest) -> Sequence[RecoItem]:
        cfg = self.config
        want_replen = RecoKind.REPLENISH in request.kinds
        extra = self._cross_sell(ctx, request) if (
            RecoKind.CROSS_SELL in request.kinds or RecoKind.UPSELL in request.kinds) else None
        if extra is not None and extra.kind not in request.kinds:
            extra = None
        limit = max(0, request.max_items - (1 if extra else 0))

        picked: list[RecoItem] = []
        if want_replen and limit > 0:
            picked = self._replenish(ctx, request, limit)
        if extra:
            picked.append(extra)
        return tuple(
            RecoItem(i.sku_id, i.kind, n, i.suggested_qty, i.reason_code, i.reason_text, i.score)
            for n, i in enumerate(picked, start=1)
        )

    def _replenish(self, ctx: RecoContext, request: RecoRequest, limit: int) -> list[RecoItem]:
        cfg = self.config
        preferred = {b.lower() for b in ctx.preferences.preferred_brands}
        cands: list[tuple[tuple[int, float, float, str], SkuId, int, float, bool]] = []
        for h in ctx.history:
            prod = ctx.products.get(h.sku_id)
            if prod is None or h.avg_monthly_qty <= 0 or h.last_qty <= 0:
                continue
            if self._blocked(ctx, request, h.sku_id):
                continue
            runway = self._runway_days(h)
            if h.days_since_last_order < cfg.due_ratio * runway:
                continue
            qty = round(h.avg_monthly_qty * h.days_since_last_order / 30)
            qty = min(qty, int(cfg.qty_cap_factor * h.last_qty + 0.5), self._available(ctx, h.sku_id))
            if qty < max(1, prod.moq_units):
                continue
            overdue = h.days_since_last_order / runway
            value = qty * prod.billing_price_inr
            pref = prod.brand.lower() in preferred
            cands.append(((0 if pref else 1, -overdue, -value, h.sku_id), h.sku_id, qty, overdue, pref))
        cands.sort(key=lambda c: c[0])

        budget = cfg.basket_budget_factor * ctx.preferences.typical_order_value_inr
        total = 0
        out: list[RecoItem] = []
        for _, sku, qty, overdue, pref in cands:
            if len(out) >= limit or total >= budget:
                break
            prod = ctx.products[sku]
            price = prod.billing_price_inr
            if total + qty * price > budget:
                qty = int((budget - total) // price)
                if qty < max(1, prod.moq_units):
                    continue
            total += qty * price
            h = next(x for x in ctx.history if x.sku_id == sku)
            out.append(RecoItem(
                sku, RecoKind.REPLENISH, 0, qty,
                "PREFERRED_BRAND" if pref else "DUE_BY_HISTORY",
                f"Last ordered {h.last_qty} units {h.days_since_last_order} days ago",
                round(overdue, 4),
            ))
        return out

    def _cross_sell(self, ctx: RecoContext, request: RecoRequest) -> RecoItem | None:
        rule = self.config.tag_map.get(ctx.preferences.cross_sell_tag)
        if rule is None:
            return None
        hist = {h.sku_id: h for h in ctx.history}
        for sku in rule.sku_ids:
            prod = ctx.products.get(sku)
            if prod is None or self._blocked(ctx, request, sku):
                continue
            avail = self._available(ctx, sku)
            h = hist.get(sku)
            qty = h.avg_monthly_qty if h and h.avg_monthly_qty > 0 else self.config.trial_qty
            qty = min(max(qty, prod.moq_units), avail)
            if qty < max(1, prod.moq_units):
                continue
            return RecoItem(sku, rule.kind, 0, qty, rule.reason_code,
                            f"Suggested from retailer tag: {ctx.preferences.cross_sell_tag}", 0.0)
        return None

    def alternatives(self, ctx: RecoContext, sku_id: SkuId, limit: int = 3) -> Sequence[RecoItem]:
        orig = ctx.products.get(sku_id)
        if orig is None:
            return ()
        hist = {h.sku_id: h for h in ctx.history}
        scored: list[tuple[tuple[int, int, str], SkuId, int]] = []
        for sku, p in ctx.products.items():
            if sku == sku_id or p.category != orig.category:
                continue
            avail = self._available(ctx, sku)
            h = hist.get(sku)
            qty = min(max(h.avg_monthly_qty if h else 0, p.moq_units, 1), avail)
            if qty < max(1, p.moq_units):
                continue
            same_brand = 0 if p.brand == orig.brand else 1
            scored.append(((same_brand, abs(p.billing_price_inr - orig.billing_price_inr), sku), sku, qty))
        scored.sort(key=lambda s: s[0])
        return tuple(
            RecoItem(sku, RecoKind.ALTERNATIVE, n, qty, "STOCK_ALTERNATIVE",
                     f"In stock alternative to {sku_id}", 0.0)
            for n, (_, sku, qty) in enumerate(scored[:limit], start=1)
        )
