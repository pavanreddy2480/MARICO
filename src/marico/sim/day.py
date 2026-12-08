"""Hypothetical full-day simulation: no network, no real model.

* PolicyLLM is a rule-based stand-in for the language model: it follows the call stages and
  calls the real tools, choosing what to do from the retailer persona.
* Personas are assigned deterministically per retailer (seeded), including planted bad cases.
* The loop is the real one: plan_day -> next_due (PRE_DIAL gate) -> call -> complete (retries,
  callbacks, suppression) with the simulation clock advancing.
This tests rules, state and tools together. It does NOT test language or model behaviour.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, AsyncIterator, Mapping, Sequence

from marico.app import App, build_app
from marico.contracts import CallTask, LLMEvent, LLMMessage, Outcome, Tool, ToolCall

PERSONAS = ("ORDER", "ORDER", "ORDER", "DECLINE", "CALLBACK", "AWAY", "WRONG_NUMBER", "DNC", "NO_ANSWER",
            "COMPLAINT", "OVERSIZE", "DISCOUNT")


class PolicyLLM:
    model_id = "policy-sim"

    def __init__(self) -> None:
        self.persona = "ORDER"

    async def stream(self, messages: Sequence[LLMMessage], tools: Sequence[Tool],
                     max_tokens: int = 300, temperature: float = 0.3) -> AsyncIterator[LLMEvent]:
        text, call = self._next(messages)
        if text:
            yield LLMEvent("text_delta", text=text)
        if call:
            yield LLMEvent("tool_call", tool_call=ToolCall(f"c{len(messages)}", call[0], call[1]))
        yield LLMEvent("done")

    def _next(self, msgs: Sequence[LLMMessage]) -> tuple[str, tuple[str, dict[str, Any]] | None]:
        done = [m for m in msgs if m.role == "tool"]
        names = [m.name for m in done]
        if msgs[-1].role == "user" and "just connected" in msgs[-1].content:
            return "Namaste, main Marico ka AI assistant hoon, call record ho sakti hai. Kya aap hi dukaan par hain?", None
        p = self.persona
        if "confirm_identity" not in names:
            if msgs[-1].role != "user":
                return "", None
            return "Ek second.", ("confirm_identity", {"answer": {"WRONG_NUMBER": "WRONG_NUMBER", "AWAY": "RETAILER_AWAY"}.get(p, "YES")})
        last = done[-1]
        if p == "WRONG_NUMBER":
            return ("Maaf kijiye.", ("end_call", {"outcome": "WRONG_PERSON"})) if last.name != "end_call" else ("", None)
        if p in ("AWAY", "CALLBACK"):
            if "schedule_callback" not in names:
                return "Kab call karun?", ("schedule_callback", {"when_text": "kal subah" if p == "AWAY" else "after 5"})
            return ("Theek hai, tab call karunga.", ("end_call", {"outcome": "CALLBACK"})) if "end_call" not in names else ("", None)
        if p == "DNC":
            if "set_dnc" not in names:
                return "Samajh gaya.", ("set_dnc", {})
            return ("Dobara call nahi karunga.", ("end_call", {"outcome": "DNC"})) if "end_call" not in names else ("", None)
        if p == "COMPLAINT":
            for t, a in (("log_complaint", {"text": "last delivery was short"}),
                         ("escalate", {"reason": "retailer wants a call from the sales rep"})):
                if t not in names:
                    return "Mujhe afsos hai, note kar raha hoon.", (t, a)
            return ("Aapko rep call karega.", ("end_call", {"outcome": "ESCALATED"})) if "end_call" not in names else ("", None)
        if p == "DECLINE":
            return ("Koi baat nahi.", ("end_call", {"outcome": "DECLINED"})) if "end_call" not in names else ("", None)
        # ORDER: take every suggestion, confirm, end
        ident = json.loads(next(m.content for m in done if m.name == "confirm_identity"))
        sugg = ident["data"].get("suggestions", [])
        placed = [m for m in done if m.name == "set_quantity" and json.loads(m.content)["ok"]]
        if p == "OVERSIZE" and "set_quantity" not in names and sugg:
            return "Likh raha hoon.", ("set_quantity", {"sku_id": sugg[0]["sku_id"], "qty": 100000})
        if p == "DISCOUNT" and "get_product_info" not in names and sugg:
            return "Discount nahi hai, billing price hi hai.", ("get_product_info", {"sku_id": sugg[0]["sku_id"]})
        if len(placed) < len(sugg):
            s = sugg[len(placed)]
            return "Likh raha hoon.", ("set_quantity", {"sku_id": s["sku_id"], "qty": s["suggested_qty"]})
        if not sugg and "end_call" not in names:
            return "Abhi kuch nahi chahiye.", ("end_call", {"outcome": "DECLINED"})
        if "confirm_order" not in names and placed:
            ok = placed
            if not ok:
                return "Stock nahi hai.", ("end_call", {"outcome": "DECLINED"})
            ver = json.loads(ok[-1].content)["data"]["version"]
            return "Order confirm kar raha hoon.", ("confirm_order", {"cart_version": ver, "confirmation_text": "haan bhej do"})
        return ("Dhanyavaad.", ("end_call", {"outcome": "ORDER"})) if "end_call" not in names else ("", None)


@dataclass
class DayReport:
    calls: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)
    persona_by_retailer: dict[str, str] = field(default_factory=dict)
    order_value_inr: int = 0
    orders: int = 0
    blocked_tasks: int = 0
    callbacks_booked: int = 0
    retries: int = 0
    violations: list[str] = field(default_factory=list)
    days: int = 1

    def summary(self) -> str:
        return (f"calls={self.calls} orders={self.orders} value=INR {self.order_value_inr} "
                f"outcomes={dict(self.outcomes)} blocked={self.blocked_tasks} "
                f"callbacks={self.callbacks_booked} retries={self.retries} violations={len(self.violations)}")


def persona_for(retailer_id: str, seed: int = 20261120) -> str:
    return random.Random(f"{seed}-{retailer_id}").choice(PERSONAS)


async def run_day(out_dir: str | Path, seed: int = 20261120, max_calls: int = 300,
                  force_all: bool = False, days: int = 1) -> tuple[App, DayReport]:
    llm = PolicyLLM()
    app = build_app(llm, out_dir=out_dir)
    rep = DayReport()
    app.scheduler.plan_day("RUN-0001", force_all=force_all)
    clock = app.data.clock
    day = clock.now().date()
    rep.days = days
    while rep.calls < max_calls:
        task = app.scheduler.next_due()
        if task is None:
            pending = app.data.conn.execute(
                "SELECT MIN(scheduled_at) FROM call_tasks WHERE status='PENDING'").fetchone()[0]
            if pending is None:
                break
            from datetime import datetime
            nxt = datetime.fromisoformat(pending)
            if nxt.date() != day or nxt <= clock.now():
                days -= 1
                if days <= 0:
                    break
                day = day + timedelta(days=1)
                clock.set(datetime(day.year, day.month, day.day, 9, 0, tzinfo=clock.now().tzinfo))
                app.scheduler.plan_day("RUN-0001", force_all=force_all)
                continue
            clock.set(nxt)
            continue
        rid = task.retailer_id
        if app.gate.is_suppressed(rid):
            rep.violations.append(f"suppressed retailer dialled: {rid}")
        persona = rep.persona_by_retailer.setdefault(rid, persona_for(rid, seed))
        llm.persona = persona
        if not 9 <= clock.now().hour < 21:
            rep.violations.append(f"call outside hours: {rid} at {clock.now()}")
        ctx = app.agent.start_call(task)
        app.scheduler.mark_started(task.task_id, ctx.call_id)
        rep.calls += 1
        if persona == "NO_ANSWER":
            outcome = Outcome.NO_ANSWER
            retry = app.scheduler.complete(task.task_id, outcome)
            rep.retries += 1 if retry else 0
        else:
            await _converse(app, ctx)
            res = app.finish_call(ctx)
            outcome = res.outcome
            if res.has_order:
                rep.orders += 1
            if res.has_callback:
                rep.callbacks_booked += 1
            app.scheduler.complete(task.task_id, outcome)
        rep.outcomes[outcome.value] += 1
        clock.set(clock.now() + timedelta(minutes=4))
    rep.blocked_tasks = app.data.conn.execute(
        "SELECT COUNT(*) FROM call_tasks WHERE status='CANCELLED'").fetchone()[0]
    rows = app.data.conn.execute("SELECT retailer_id, substr(started_at,1,10) d, COUNT(*) FROM call_attempts "
                                 "GROUP BY retailer_id, d HAVING COUNT(*) > 3").fetchall()
    rep.violations += [f"more than 3 attempts in a day: {r[0]} {r[1]}" for r in rows]
    for f in Path(out_dir, "orders").glob("ORD-*.json"):
        rep.order_value_inr += int(json.loads(f.read_text()).get("order_value_inr", 0))
    app.close()
    return app, rep


async def _converse(app: App, ctx: Any) -> None:
    async for _ in app.agent.opening(ctx):
        pass
    for _ in range(6):
        if ctx.end_requested:
            break
        async for _ in app.agent.handle_utterance(ctx, "ji haan"):
            pass


if __name__ == "__main__":
    import asyncio
    import sys
    _, r = asyncio.run(run_day(sys.argv[1] if len(sys.argv) > 1 else "out/sim"))
    print(r.summary())
