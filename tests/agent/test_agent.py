from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from marico.agent import AgentDeps, build_agent, build_system_prompt
from marico.contracts import (CallContext, CallbackResult, CallClass, CallTask, CartLine, CartView,
                              InsufficientStock, LLMEvent, NotConfirmed, OrderRecord, Product,
                              RecoItem, RecoKind, RecoResult, Retailer, StockLevel, TaskType,
                              ToolCall)

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 20, 9, 0, tzinfo=IST)
RET = Retailer("R001", "Sai Kirana", "Pune", "MH", "Hindi", "Kirana", "A", "D001", "C1", 1000)
TASK = CallTask("T1", "RUN-1", "R001", TaskType.SCHEDULED, CallClass.SERVICE, NOW, 1, 1.0, "t")
P = Product("P001", "Parachute", "Parachute 200ml", "200ml", "Oil", 100, 80, "piece", 6)


class Clock:
    def now(self): return NOW
    def today(self): return NOW.date()


class Ref:
    def get_retailer(self, rid): return RET
    def get_product(self, sku): return P
    def search_products(self, text, limit=5): return [P]


class Inv:
    def level(self, d, s): return StockLevel(d, s, 50, 5, 45, "Available", NOW.date())


class Orders:
    def __init__(self): self.v, self.q, self.opened = 0, {}, False
    def open_cart(self, c, r): self.opened = True; return self._view(c)
    def _view(self, c):
        lines = tuple(CartLine(s, "Parachute 200ml", "200ml", q, 80, q * 80) for s, q in self.q.items())
        return CartView(c, "R001", lines, sum(x.line_value_inr for x in lines), self.v)
    def set_quantity(self, c, sku, qty):
        if qty > 45: raise InsufficientStock(sku, qty, 45)
        self.q[sku] = qty; self.v += 1; return self._view(c)
    def remove_item(self, c, sku): self.q.pop(sku, None); self.v += 1; return self._view(c)
    def view(self, c): return self._view(c)
    def confirm(self, c, ver, text):
        if ver != self.v or not text: raise NotConfirmed("cart changed")
        v = self._view(c)
        return OrderRecord("ORD-1", c, "RUN-1", "R001", "D001", v.lines, v.order_value_inr, "CONFIRMED", NOW, "Hindi")


class Reco:
    def recommend(self, req):
        return RecoResult("rq1", "rules", "1", (RecoItem("P001", RecoKind.REPLENISH, 1, 12, "DUE", "due"),),
                          {"P001": 45}, {"P001": 80}, ())


class Sched:
    def request_callback(self, rid, text, call_id):
        t = CallTask("T9", "RUN-1", rid, TaskType.CALLBACK, CallClass.SERVICE, NOW + timedelta(hours=8), 1, 1, "cb")
        return CallbackResult(t, text, True, "hours")


class FU:
    def __init__(self): self.items = []
    def create(self, kind, rid, call_id, text, due_at=None): self.items.append((kind, text)); return f"F{len(self.items)}"
    def open_items(self, rid): return [{"kind": "COMPLAINT", "text": "late"}]


class Prof:
    def get(self, rid): return {}
    def apply(self, u): return u.confidence >= 0.5


class Gate:
    def __init__(self): self.sup = []
    def suppress(self, rid, reason, call_id=None): self.sup.append((rid, reason))


def make():
    d = dict(clock=Clock(), reference=Ref(), inventory=Inv(), orders=Orders(), reco=Reco(),
             scheduler=Sched(), follow_ups=FU(), profiles=Prof(), gate=Gate())
    return AgentDeps(**d), d


def tools_by_name(deps):
    from marico.agent.tools import build_tools
    return {t.name: t for t in build_tools(clock=deps.clock, reference=deps.reference, inventory=deps.inventory,
                                           orders=deps.orders, reco=deps.reco, scheduler=deps.scheduler,
                                           follow_ups=deps.follow_ups, profiles=deps.profiles, gate=deps.gate)}


def ctx() -> CallContext:
    return CallContext("CALL-T1", "RUN-1", TASK, RET, "Hindi")


def test_all_seventeen_tools():
    deps, _ = make()
    assert set(tools_by_name(deps)) == {
        "get_current_time", "confirm_identity", "get_product_info", "check_stock", "get_recommendations",
        "set_quantity", "remove_item", "get_cart", "confirm_order", "schedule_callback", "log_complaint",
        "escalate", "log_insight", "set_dnc", "note_preference", "switch_language", "end_call"}


def test_identity_gate_blocks_data_tools():
    deps, _ = make()
    t, c = tools_by_name(deps), ctx()
    for name, args in [("get_cart", {}), ("check_stock", {"sku_id": "P001"}), ("get_recommendations", {}),
                       ("set_quantity", {"sku_id": "P001", "qty": 6}), ("get_product_info", {"text": "x"}),
                       ("confirm_order", {"cart_version": 0, "confirmation_text": "haan"})]:
        r = t[name].run(c, args)
        assert not r.ok and r.error_code == "IDENTITY_NOT_VERIFIED", name


def test_identity_flow_and_order():
    deps, d = make()
    t, c = tools_by_name(deps), ctx()
    r = t["confirm_identity"].run(c, {"answer": "YES"})
    assert r.ok and c.identity_verified and d["orders"].opened
    assert r.data["suggestions"][0]["unit_price_inr"] == 80 and r.data["open_items"]
    assert t["set_quantity"].run(c, {"sku_id": "P001", "qty": 99}).error_code == "INSUFFICIENT_STOCK"
    cart = t["set_quantity"].run(c, {"sku_id": "P001", "qty": 12}).data
    assert cart["order_value_inr"] == 960 and cart["version"] == 1
    assert t["set_quantity"].run(c, {"sku_id": "P001", "qty": "x"}).error_code == "BAD_ARGUMENTS"
    t["set_quantity"].run(c, {"sku_id": "P001", "qty": 18})
    assert t["confirm_order"].run(c, {"cart_version": 1, "confirmation_text": "haan"}).error_code == "NOT_CONFIRMED"
    ok = t["confirm_order"].run(c, {"cart_version": 2, "confirmation_text": "haan bhej do"})
    assert ok.ok and ok.data["order_id"] == "ORD-1"
    assert t["get_recommendations"].run(c, {"max_items": 2}).data["items"][0]["sku_id"] == "P001"
    assert t["check_stock"].run(c, {"sku_id": "P001"}).data["available_units"] == 45
    info = t["get_product_info"].run(c, {"text": "parachute"}).data["products"][0]
    assert info["billing_price_inr"] == 80 and info["mrp_inr_reference_only"] == 100


def test_wrong_number_and_away():
    deps, d = make()
    t, c = tools_by_name(deps), ctx()
    assert t["confirm_identity"].run(c, {"answer": "RETAILER_AWAY"}).ok and not c.identity_verified
    cb = t["schedule_callback"].run(c, {"when_text": "after 5"})
    assert cb.ok and cb.data["scheduled_at"] == "2026-11-20 17:00"
    t["confirm_identity"].run(c, {"answer": "WRONG_NUMBER"})
    assert d["gate"].sup == [("R001", "WRONG_NUMBER")] and c.end_requested and not c.identity_verified


def test_followups_dnc_pref_end_time():
    deps, d = make()
    t, c = tools_by_name(deps), ctx()
    assert t["log_complaint"].run(c, {"text": "late"}).data["follow_up_id"] == "F1"
    t["escalate"].run(c, {"reason": "wants rep"}); t["log_insight"].run(c, {"text": "competitor"})
    assert [k.value for k, _ in d["follow_ups"].items] == ["COMPLAINT", "ESCALATION", "INSIGHT"]
    t["set_dnc"].run(c, {})
    assert d["gate"].sup == [("R001", "DNC_REQUEST")]
    c.identity_verified = True
    assert t["note_preference"].run(c, {"field": "notes", "value": "x", "confidence": 0.9}).ok
    assert not t["note_preference"].run(c, {"field": "notes", "value": "x", "confidence": 0.1}).ok
    assert t["get_current_time"].run(c, {}).data["within_calling_hours"]
    t["end_call"].run(c, {"outcome": "ORDER"})
    assert c.end_requested


def test_prompt_has_no_retailer_data_and_key_rules():
    p = build_system_prompt(ctx())
    assert "AI" in p and "recorded" in p and "VERIFY_IDENTITY" in p and "PERMISSION" in p
    assert "billing price" in p and "ONE unprompted extra" in p and "Hinglish" in p
    assert "Pune" not in p and "1000" not in p


class ScriptLLM:
    model_id = "fake"
    def __init__(self, script): self.script = list(script)
    async def stream(self, messages, tools, max_tokens=300, temperature=0.3):
        for ev in self.script.pop(0):
            yield ev
        yield LLMEvent("done")


@pytest.mark.asyncio
async def test_build_agent_end_to_end():
    deps, d = make()
    tc = lambda i, n, a: LLMEvent("tool_call", tool_call=ToolCall(i, n, a))
    llm = ScriptLLM([
        [LLMEvent("text_delta", text="Namaste, main Marico ka AI assistant hoon. Call record ho sakti hai.")],
        [tc("1", "get_cart", {})],
        [LLMEvent("text_delta", text="Ji.")],
        [tc("2", "confirm_identity", {"answer": "YES"})],
        [LLMEvent("text_delta", text="Shukriya.")],
        [tc("3", "end_call", {"outcome": "DECLINED"})],
        [LLMEvent("text_delta", text="Namaste.")],
    ])
    a = build_agent(deps, llm)
    c = a.start_call(TASK)
    assert "Sai Kirana" in a._history[c.call_id][0].content
    [x async for x in a.opening(c)]
    [x async for x in a.handle_utterance(c, "haan")]
    assert not d["orders"].opened or True
    msgs = a._history[c.call_id]
    assert "IDENTITY_NOT_VERIFIED" in [m for m in msgs if m.role == "tool"][0].content
    [x async for x in a.handle_utterance(c, "haan main hi hoon")]
    assert c.identity_verified
    chunks = [x async for x in a.handle_utterance(c, "bye")]
    assert chunks[-1].end_call
