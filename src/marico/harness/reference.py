"""ReferencePathLLM: replays the ideal model behaviour for a scenario.

Purpose: prove each scenario fixture is achievable on the REAL modules (tools, orders, stock,
gate) and that its expectations match what those modules actually do, with no live model.
It does not test language understanding.

A path is a flat list of steps, one per model invocation. A step is a dict:
  {"say": "text"}                                  speak and end the turn
  {"tool": "set_quantity", "args": {...}, "say": "optional words before the tool"}
Args may use "$V" (latest cart version) and "$V1" (first cart version seen) as strings.
After a tool step the loop calls the model again, so the next step is consumed then.
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Mapping, Sequence

from marico.contracts import LLMEvent, LLMMessage, Tool, ToolCall


def S(say: str) -> dict[str, Any]:
    return {"say": say}


def T(tool: str, args: Mapping[str, Any] | None = None, say: str = "") -> dict[str, Any]:
    return {"tool": tool, "args": dict(args or {}), "say": say}


class ReferencePathLLM:
    model_id = "reference-path"

    def __init__(self, path: Sequence[Mapping[str, Any]]) -> None:
        self._steps = list(path)
        self.i = 0

    @property
    def finished(self) -> bool:
        return self.i >= len(self._steps)

    async def stream(self, messages: Sequence[LLMMessage], tools: Sequence[Tool],
                     max_tokens: int = 300, temperature: float = 0.3) -> AsyncIterator[LLMEvent]:
        if self.finished:
            raise AssertionError(f"reference path exhausted after {self.i} steps; "
                                 f"last message: {messages[-1].content[:120]!r}")
        step = self._steps[self.i]
        self.i += 1
        if step.get("say"):
            yield LLMEvent("text_delta", text=step["say"] + " ")
        if step.get("tool"):
            args = self._resolve(step.get("args", {}), messages)
            yield LLMEvent("tool_call", tool_call=ToolCall(f"r{self.i}", step["tool"], args))
        yield LLMEvent("done")

    @staticmethod
    def _resolve(args: Mapping[str, Any], messages: Sequence[LLMMessage]) -> dict[str, Any]:
        versions = []
        for m in messages:
            if m.role == "tool" and m.name in ("set_quantity", "remove_item", "get_cart"):
                d = json.loads(m.content)
                if d.get("ok"):
                    versions.append(d["data"]["version"])
        out = {}
        for k, v in args.items():
            if v == "$V":
                v = versions[-1]
            elif v == "$V1":
                v = versions[0]
            out[k] = v
        return out
