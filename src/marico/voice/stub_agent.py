"""Smoke-test agent: real Sarvam LLM + two tools, no business logic. For checking the voice path only."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from marico.contracts import CallContext, CallTask, CallClass, Retailer, TaskType, ToolResult
from marico.voice.agent_loop import AgentLoop


class GetCurrentTime:
    name, description = "get_current_time", "Current date and time in IST."
    parameters_schema: Mapping[str, Any] = {"type": "object", "properties": {}}
    def run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        return ToolResult(True, {"now_ist": "2026-11-20 09:00"})


class EndCall:
    name, description = "end_call", "Hang up after saying goodbye."
    parameters_schema: Mapping[str, Any] = {"type": "object", "properties": {}}
    def run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        ctx.end_requested = True
        return ToolResult(True)


DEMO_RETAILER = Retailer("R043", "Sai Kirana Store", "Pune", "Maharashtra", "Hindi",
                         "Kirana", "A", "D001", "C043", 120000)


def demo_task() -> CallTask:
    return CallTask("T0001", "RUN-0001", "R043", TaskType.SCHEDULED, CallClass.SERVICE,
                    datetime(2026, 11, 20, 9, 0), 1, 1.0, "demo")


def make_stub_agent(llm: Any) -> AgentLoop:
    prompt = lambda c: (f"You are a polite Marico sales assistant (an AI) calling {c.retailer.name}. "
                        f"Speak {c.retailer.language}, short sentences. Say you are an AI. "
                        "Use end_call when done.")
    return AgentLoop(llm, [GetCurrentTime(), EndCall()], prompt, lambda t: DEMO_RETAILER)
