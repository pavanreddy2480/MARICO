"""Channel-agnostic conversation loop: LLM streaming + tool rounds + sentence chunking.

Implements ConversationAgent. Business rules live in tools and the system prompt builder
(docs/01); this file only runs the loop. Write turns speak an acknowledgement in the same
model pass as the tool call (doc 06), which falls out of streaming: text before a tool call
is chunked and spoken before the tool runs.
"""
from __future__ import annotations

import re
from typing import AsyncIterator, Callable, Mapping, Optional, Sequence

from marico.contracts import (AgentChunk, CallContext, CallResult, CallTask, LLMClient,
                              LLMMessage, Outcome, Retailer, Tool, ToolCall, ToolResult)

_SENT_END = re.compile(r"(?<=[.!?।॥])\s+")
MAX_TOOL_ROUNDS = 4
LOW_CONFIDENCE = 0.6


def split_sentences(buf: str) -> tuple[list[str], str]:
    """Return (complete sentences, remainder)."""
    parts = _SENT_END.split(buf)
    return [p for p in parts[:-1] if p.strip()], parts[-1]


class AgentLoop:
    def __init__(self, llm: LLMClient, tools: Sequence[Tool],
                 system_prompt: Callable[[CallContext], str],
                 load_retailer: Callable[[CallTask], Retailer],
                 now_text: Callable[[], str] = lambda: "") -> None:
        self._llm, self._tools = llm, {t.name: t for t in tools}
        self._prompt, self._load, self._now = system_prompt, load_retailer, now_text
        self._history: dict[str, list[LLMMessage]] = {}
        self.tool_log: dict[str, list[dict[str, object]]] = {}   # per call: what each tool did

    # --- contract ---------------------------------------------------------
    def start_call(self, task: CallTask) -> CallContext:
        r = self._load(task)
        ctx = CallContext(call_id=f"CALL-{task.scheduled_at:%Y%m%d}-{task.task_id}", run_id=task.run_id, task=task,
                          retailer=r, language=r.language)
        self._history[ctx.call_id] = [LLMMessage("system", self._prompt(ctx))]
        return ctx

    def opening(self, ctx: CallContext) -> AsyncIterator[AgentChunk]:
        return self._turn(ctx, "[The call has just connected. Say your opening line.]")

    def handle_utterance(self, ctx: CallContext, text: str, stt_confidence: float = 1.0
                         ) -> AsyncIterator[AgentChunk]:
        prefix = f"[time {self._now()}] " if self._now() else ""
        if stt_confidence < LOW_CONFIDENCE:   # CS18: tell the model the speech was unclear
            prefix += f"[unclear speech, confidence {stt_confidence:.2f}: ask them to repeat, do not guess] "
        return self._turn(ctx, prefix + text)

    def end_call(self, ctx: CallContext, reason: str = "") -> CallResult:
        self._history.pop(ctx.call_id, None)
        return CallResult(call_id=ctx.call_id, outcome=_outcome(ctx), has_order=ctx.has_order,
                          has_callback=ctx.has_callback, has_complaint=ctx.has_complaint,
                          has_escalation=ctx.has_escalation, has_insight=ctx.has_insight,
                          order_id=ctx.order_id, summary=reason,
                          language_switches=ctx.language_switches)

    # --- loop -------------------------------------------------------------
    async def _turn(self, ctx: CallContext, user_text: str) -> AsyncIterator[AgentChunk]:
        msgs = self._history[ctx.call_id]
        msgs.append(LLMMessage("user", user_text))
        tools = list(self._tools.values())
        for _ in range(MAX_TOOL_ROUNDS):
            buf, said, calls = "", "", []
            async for ev in self._llm.stream(msgs, tools):
                if ev.kind == "text_delta":
                    buf += ev.text
                    done, buf = split_sentences(buf)
                    for s in done:
                        said += s + " "
                        yield AgentChunk(s, ctx.language, stage="")
                elif ev.kind == "tool_call" and ev.tool_call:
                    calls.append(ev.tool_call)
            if buf.strip():
                said += buf
                yield AgentChunk(buf.strip(), ctx.language)
            msgs.append(LLMMessage("assistant", said.strip(), tool_calls=tuple(calls)))
            if not calls:
                break
            for c in calls:
                res = self._run_tool(ctx, c)
                self.tool_log.setdefault(ctx.call_id, []).append(
                    {"name": c.name, "args": dict(c.args), "ok": res.ok,
                     "error": res.error_code, "data": dict(res.data)})
                msgs.append(LLMMessage("tool", _render(res), tool_call_id=c.call_id, name=c.name))
        yield AgentChunk("", ctx.language, final=True, end_call=ctx.end_requested)

    def _run_tool(self, ctx: CallContext, c: ToolCall) -> ToolResult:
        tool = self._tools.get(c.name)
        if tool is None:
            return ToolResult(False, error_code="UNKNOWN_TOOL", message=f"no tool {c.name}")
        try:
            return tool.run(ctx, c.args)
        except Exception as e:  # typed contract errors become safe messages for the model
            return ToolResult(False, error_code=type(e).__name__, message=str(e)[:200])


def _outcome(ctx: CallContext) -> Outcome:
    """Tool-recorded facts win over the model's own label."""
    if ctx.outcome in (Outcome.DNC, Outcome.WRONG_PERSON):
        return ctx.outcome
    if ctx.has_order:
        return Outcome.ORDER
    if ctx.has_escalation:
        return Outcome.ESCALATED
    if ctx.has_callback:
        return Outcome.CALLBACK
    return ctx.outcome or Outcome.DECLINED


def _render(r: ToolResult) -> str:
    import json
    return json.dumps({"ok": r.ok, "data": r.data, "error": r.error_code, "message": r.message},
                      ensure_ascii=False, default=str)
