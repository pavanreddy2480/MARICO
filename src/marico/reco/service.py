"""Guard layer and service around any RecommendationEngine (docs/07 section 1)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import replace
from datetime import datetime, timezone
from time import perf_counter
from typing import Callable, Mapping, MutableMapping, Optional, Sequence

from marico.contracts import (
    CONTRACT_VERSION, CallId, Event, EventSink, RecoAnswer, RecoContext, RecoItem, RecoKind,
    RecoRequest, RecoResult, RecommendationEngine, RetailerId, SkuId,
)
from marico.reco.rules import RulesEngine

EXTRA_KINDS = (RecoKind.CROSS_SELL, RecoKind.UPSELL)

ContextProvider = Callable[[RecoRequest], RecoContext]
AltContextProvider = Callable[[RetailerId, Optional[CallId]], RecoContext]


def apply_guard(
    items: Sequence[RecoItem], ctx: RecoContext, request: RecoRequest
) -> tuple[tuple[RecoItem, ...], list[str]]:
    """Hard rules that hold for every engine. Returns safe items and the constraints that fired."""
    applied: list[str] = []

    def hit(name: str) -> None:
        if name not in applied:
            applied.append(name)

    answers = {**ctx.already_offered, **request.already_offered}
    cart = {**ctx.cart, **request.cart}
    seen: set[SkuId] = set()
    kept: list[RecoItem] = []
    extras = 0
    for it in sorted(items, key=lambda i: i.rank):
        prod = ctx.products.get(it.sku_id)
        if prod is None:
            hit("UNKNOWN_SKU")
            continue
        if it.sku_id in seen:
            hit("NO_DUPLICATES")
            continue
        if it.sku_id in cart:
            hit("NOT_IN_CART")
            continue
        if answers.get(it.sku_id) == RecoAnswer.DECLINED:
            hit("NO_REPEAT_DECLINED")
            continue
        lvl = ctx.stock.get(it.sku_id)
        avail = lvl.available_units if lvl else 0
        qty = int(it.suggested_qty)
        if qty > avail:
            qty = avail
            hit("STOCK_CAP")
        if qty < max(1, prod.moq_units):
            hit("MOQ_OR_OUT_OF_STOCK")
            continue
        is_extra = it.kind in EXTRA_KINDS or (it.kind == RecoKind.REPLENISH and bool(cart))
        if is_extra:
            if extras >= 1:
                hit("MAX_ONE_UNPROMPTED_EXTRA")
                continue
            extras += 1
        seen.add(it.sku_id)
        kept.append(replace(it, suggested_qty=qty))
    if len(kept) > request.max_items:
        hit("MAX_ITEMS")
    kept.sort(key=lambda i: (0 if i.kind == RecoKind.REPLENISH else 1, i.rank))
    final = tuple(replace(it, rank=n) for n, it in enumerate(kept[: request.max_items], start=1))
    return final, applied


class GuardedRecommendationService:
    def __init__(
        self,
        context_provider: ContextProvider,
        alt_context_provider: AltContextProvider,
        engines: Optional[Mapping[str, RecommendationEngine]] = None,
        active: str = "rules",
        fallback_engine: Optional[RecommendationEngine] = None,
        shadow: Sequence[str] = (),
        event_sink: Optional[EventSink] = None,
        timeout_s: float = 0.05,
        run_id: str = "RUN-0000",
    ) -> None:
        self._ctx = context_provider
        self._alt_ctx = alt_context_provider
        self._fallback = fallback_engine or RulesEngine()
        self._engines: dict[str, RecommendationEngine] = {self._fallback.name: self._fallback}
        self._engines.update(engines or {})
        if active not in self._engines:
            raise KeyError(active)
        self._active = active
        self._shadow = tuple(shadow)
        self._sink = event_sink
        self._timeout = timeout_s
        self._run_id = run_id
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="reco")
        self._precall: dict[RetailerId, tuple[RecoItem, ...]] = {}
        self._seq = 0
        self.shadow_futures: list = []
        self.feedback_log: list[tuple[str, SkuId, RecoAnswer, int]] = []

    # ---- configuration ----------------------------------------------------
    def register_engine(self, engine: RecommendationEngine) -> None:
        self._engines[engine.name] = engine

    def set_active_engine(self, name: str) -> None:
        if name not in self._engines:
            raise KeyError(name)
        self._active = name

    def set_shadow_engines(self, names: Sequence[str]) -> None:
        self._shadow = tuple(names)

    # ---- helpers ----------------------------------------------------------
    def _emit(self, etype: str, run_id: str, payload: Mapping[str, object],
              call_id: Optional[CallId] = None, retailer_id: Optional[RetailerId] = None,
              now: Optional[datetime] = None) -> None:
        if self._sink is None:
            return
        self._seq += 1
        try:
            self._sink.emit(Event(
                event_id=f"reco-{self._seq}", event_type=etype,
                occurred_at=now or datetime.now(timezone.utc), run_id=run_id,
                payload=dict(payload, contract_version=CONTRACT_VERSION),
                call_id=call_id, retailer_id=retailer_id))
        except Exception:
            pass  # logging must never break a call

    def _run_engine(self, engine: RecommendationEngine, ctx: RecoContext,
                    request: RecoRequest) -> tuple[Optional[Sequence[RecoItem]], bool]:
        fut = self._pool.submit(engine.recommend, ctx, request)
        try:
            return fut.result(timeout=self._timeout), False
        except FutureTimeout:
            return None, True
        except Exception:
            return None, True

    def _result(self, request_id: str, engine: RecommendationEngine, ctx: RecoContext,
                request: RecoRequest, items: Sequence[RecoItem], fallback: bool, t0: float,
                extra_constraints: Sequence[str] = ()) -> RecoResult:
        safe, applied = apply_guard(items, ctx, request)
        return RecoResult(
            request_id=request_id, engine_name=engine.name, engine_version=engine.version,
            items=safe,
            stock_available={i.sku_id: ctx.stock[i.sku_id].available_units for i in safe},
            unit_price_inr={i.sku_id: ctx.products[i.sku_id].billing_price_inr for i in safe},
            constraints_applied=tuple(applied) + tuple(extra_constraints),
            fallback_used=fallback, latency_ms=int((perf_counter() - t0) * 1000))

    # ---- API --------------------------------------------------------------
    def recommend(self, request: RecoRequest) -> RecoResult:
        t0 = perf_counter()
        rid = request.request_id or f"RECO-{self._seq + 1}"
        ctx = self._ctx(request)
        engine = self._engines[self._active]
        items, failed = self._run_engine(engine, ctx, request)
        extra: list[str] = []
        if failed or items is None:
            cached = self._precall.get(request.retailer_id)
            if cached is not None and engine is not self._fallback:
                items, extra = cached, ["FALLBACK_PRECALL"]
            else:
                engine = self._fallback
                items, extra = tuple(engine.recommend(ctx, request)), ["FALLBACK_RULES"]
            fallback = True
        else:
            fallback = False
        res = self._result(rid, engine, ctx, request, items, fallback, t0, extra)
        if request.mode == "PRECALL" and not fallback:
            self._precall[request.retailer_id] = res.items
        self._emit("reco.offered", request.run_id, {
            "request_id": rid, "engine": res.engine_name, "engine_version": res.engine_version,
            "fallback": fallback, "latency_ms": res.latency_ms,
            "items": [[i.sku_id, i.kind.value, i.suggested_qty, i.reason_code] for i in res.items],
            "constraints": list(res.constraints_applied)},
            request.call_id, request.retailer_id, ctx.now)
        self._run_shadows(rid, ctx, request)
        return res

    def _run_shadows(self, rid: str, ctx: RecoContext, request: RecoRequest) -> None:
        for name in self._shadow:
            eng = self._engines.get(name)
            if eng is None or name == self._active:
                continue

            def job(e: RecommendationEngine = eng) -> None:
                try:
                    out = e.recommend(ctx, request)
                    safe, _ = apply_guard(out, ctx, request)
                    payload: dict[str, object] = {
                        "request_id": rid, "engine": e.name, "engine_version": e.version,
                        "items": [[i.sku_id, i.suggested_qty] for i in safe]}
                except Exception as exc:  # shadow errors are logged, never raised
                    payload = {"request_id": rid, "engine": e.name, "error": repr(exc)}
                self._emit("reco.shadow", request.run_id, payload,
                           request.call_id, request.retailer_id, ctx.now)

            self.shadow_futures.append(self._pool.submit(job))

    def alternatives(self, retailer_id: RetailerId, sku_id: SkuId,
                     call_id: Optional[CallId] = None) -> RecoResult:
        t0 = perf_counter()
        ctx = self._alt_ctx(retailer_id, call_id)
        engine = self._engines[self._active]
        request = RecoRequest(retailer_id=retailer_id, run_id=self._run_id, call_id=call_id,
                              kinds=(RecoKind.ALTERNATIVE,), max_items=3)
        fut = self._pool.submit(engine.alternatives, ctx, sku_id, 3)
        fallback = False
        try:
            items: Sequence[RecoItem] = fut.result(timeout=self._timeout)
        except Exception:
            engine, fallback = self._fallback, True
            items = engine.alternatives(ctx, sku_id, 3)
        safe, applied = apply_guard(items, ctx, request)
        safe = tuple(i for i in safe if i.sku_id != sku_id)
        return RecoResult(
            request_id=f"ALT-{retailer_id}-{sku_id}", engine_name=engine.name,
            engine_version=engine.version, items=safe,
            stock_available={i.sku_id: ctx.stock[i.sku_id].available_units for i in safe},
            unit_price_inr={i.sku_id: ctx.products[i.sku_id].billing_price_inr for i in safe},
            constraints_applied=tuple(applied), fallback_used=fallback,
            latency_ms=int((perf_counter() - t0) * 1000))

    def feedback(self, request_id: str, sku_id: SkuId, answer: RecoAnswer, final_qty: int = 0) -> None:
        try:
            self.feedback_log.append((request_id, sku_id, answer, final_qty))
            self._emit("reco.responded", self._run_id, {
                "request_id": request_id, "sku_id": sku_id,
                "answer": answer.value, "final_qty": final_qty})
        except Exception:
            pass
