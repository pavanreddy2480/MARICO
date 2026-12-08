"""End-to-end offline: real modules + scripted fake LLM; no network."""
import json
import pytest
from marico.app import build_app
from marico.contracts import LLMEvent, ToolCall, Outcome


class ScriptedLLM:
    model_id = "scripted"
    def __init__(self, steps): self.steps, self.i = steps, 0
    async def stream(self, messages, tools, max_tokens=300, temperature=0.3):
        step = self.steps[self.i]; self.i += 1
        if callable(step): step = step(messages)
        text, calls = step
        if text: yield LLMEvent("text_delta", text=text)
        for n, (name, args) in enumerate(calls):
            yield LLMEvent("tool_call", tool_call=ToolCall(f"c{self.i}{n}", name, args))
        yield LLMEvent("done")


async def drain(it): return [c async for c in it]


@pytest.mark.asyncio
async def test_order_call_end_to_end(tmp_path):
    def confirm_step(messages):
        cart = json.loads([m for m in messages if m.role == "tool" and m.name == "set_quantity"][-1].content)
        v = cart["data"]["version"]
        return ("Theek hai, confirm kar raha hoon.", [("confirm_order", {"cart_version": v, "confirmation_text": "haan bhej do"})])
    llm = ScriptedLLM([
        ("Namaste, main Marico ka AI assistant hoon.", []),
        ("Ek second.", [("confirm_identity", {"answer": "YES"})]),
        ("Aapko kya chahiye?", []),
        ("Likh raha hoon.", [("set_quantity", {"sku_id": "P001", "qty": 12})]),
        ("Barah Parachute, theek hai?", []),
        confirm_step,
        ("Order ho gaya. Dhanyavaad.", [("end_call", {"outcome": "ORDER"})]),
        ("", []),
    ])
    app = build_app(llm, out_dir=tmp_path)
    ctx = app.start_call("R043")
    await drain(app.agent.opening(ctx))
    await drain(app.agent.handle_utterance(ctx, "haan main hi hoon"))
    await drain(app.agent.handle_utterance(ctx, "12 parachute bhej do"))
    last = await drain(app.agent.handle_utterance(ctx, "haan confirm"))
    res = app.finish_call(ctx)
    app.close()
    assert res.outcome == Outcome.ORDER and res.has_order and res.order_id
    assert any((tmp_path / "orders").glob("ORD-*.json"))
    assert last[-1].end_call
