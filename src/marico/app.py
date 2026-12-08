"""Wires every module into one runnable system (no network needed).

    app = build_app(llm)          # llm: any LLMClient (Sarvam, fake, ...)
    ctx = app.start_call("R043")  # a SERVICE call task for the retailer, dated on the sim clock
    async for chunk in app.agent.opening(ctx): ...
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from marico.agent.factory import AgentDeps, build_agent
from marico.compliance.gate import SqliteComplianceGate
from marico.contracts import (CallClass, CallResult, OrderRecord, CallContext, CallTask, LLMClient, RecoContext,
                              RecoRequest, SkuId, StockLevel, TaskType)
from marico.data.build import DataBundle, build_data
from marico.data.build import DEFAULT_SYNTHETIC
from marico.ops.commands import OpsCommands
from marico.orders.service import CartOrderService
from marico.orders.sink import JsonOrderSink
from marico.records.call_log import FileCallLog
from marico.records.event_sink import JsonlEventSink
from marico.records.stores import SqliteFollowUpStore, SqliteProfileStore
from marico.reco.rules import RulesEngine
from marico.reco.service import GuardedRecommendationService
from marico.scheduler.scheduler import SqliteScheduler
from marico.voice.agent_loop import AgentLoop


class SqliteRecoContextBuilder:
    """Implements RecoContextBuilder from ReferenceData + Inventory (pure reads)."""
    def __init__(self, data: DataBundle) -> None:
        self._d = data

    def build(self, request: RecoRequest) -> RecoContext:
        d = self._d
        r = d.reference.get_retailer(request.retailer_id)
        products = {p.sku_id: p for p in d.reference.list_products()}
        stock: dict[SkuId, StockLevel] = {s: d.inventory.level(r.distributor_id, s) for s in products}
        return RecoContext(r, d.reference.get_preferences(r.retailer_id),
                           d.reference.get_history(r.retailer_id), products, stock,
                           d.clock.now(), request.call_class, request.cart, request.already_offered)


class SubmittingOrders(CartOrderService):
    """Order service that hands each confirmed order to the OrderSink straight away."""
    sink: Optional[JsonOrderSink] = None

    def confirm(self, call_id: str, cart_version: int, confirmation_text: str) -> OrderRecord:
        rec = super().confirm(call_id, cart_version, confirmation_text)
        if self.sink is not None:
            self.sink.submit(rec)
        return rec


@dataclass
class App:
    data: DataBundle
    agent: AgentLoop
    gate: SqliteComplianceGate
    scheduler: SqliteScheduler
    orders: SubmittingOrders
    sink: JsonOrderSink
    events: JsonlEventSink
    call_log: FileCallLog
    follow_ups: SqliteFollowUpStore
    profiles: SqliteProfileStore
    reco: GuardedRecommendationService
    ops: OpsCommands
    out: Path
    _n: int = 0

    def start_call(self, retailer_id: str, call_class: CallClass = CallClass.SERVICE) -> CallContext:
        self._n += 1
        task = CallTask(f"T{self._n:04d}", "RUN-0001", retailer_id, TaskType.SCHEDULED, call_class,
                        self.data.clock.now(), 1, 1.0, "manual")
        return self.agent.start_call(task)

    def finish_call(self, ctx: CallContext, reason: str = "") -> CallResult:
        """End the call and write the call record."""
        res = self.agent.end_call(ctx, reason)
        if res.has_escalation:   # no automated calls while a human follow-up is open
            self.gate.set_open_escalation(ctx.retailer.retailer_id, True)
        self.call_log.save_call(res, ctx)
        return res

    def close(self) -> None:
        self.events.close()


def build_app(llm: LLMClient, out_dir: str | Path = "out", db_path: Optional[str] = None) -> App:
    out = Path(out_dir)
    data = build_data(db_path)
    events = JsonlEventSink(out / "events")
    gate = SqliteComplianceGate(data.conn, DEFAULT_SYNTHETIC, data.clock, data.reference)
    scheduler = SqliteScheduler(data.conn, data.clock, data.reference, gate)
    orders = SubmittingOrders(data.inventory, data.reference, data.clock, events)
    sink = JsonOrderSink(out / "orders", events, data.clock)
    orders.sink = sink
    builder = SqliteRecoContextBuilder(data)
    reco = GuardedRecommendationService(builder.build,
                                        lambda rid, cid: builder.build(RecoRequest(rid, "RUN-0001", cid)),
                                        engines={"rules": RulesEngine()})
    follow_ups, profiles = SqliteFollowUpStore(), SqliteProfileStore()
    deps = AgentDeps(data.clock, data.reference, data.inventory, orders, reco, scheduler,
                     follow_ups, profiles, gate)
    return App(data, build_agent(deps, llm), gate, scheduler, orders, sink, events,
               FileCallLog(out / "calls"), follow_ups, profiles, reco,
               OpsCommands(data.conn, data.clock, scheduler, gate, data.inventory), out)
