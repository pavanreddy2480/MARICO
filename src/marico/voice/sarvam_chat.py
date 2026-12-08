"""LLMClient for Sarvam's OpenAI-compatible chat API (streaming + tool calls) over httpx.

Offline-tested against a local fake server (tests/test_sarvam_chat.py). The live endpoint
is untested until SARVAM_API_KEY is available. Works with any OpenAI-compatible server
by changing base_url/model, which is how the 'any other LLM' option is kept open.
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Optional, Sequence

import httpx

from marico.contracts import LLMEvent, LLMMessage, Tool, ToolCall


def _wire_messages(messages: Sequence[LLMMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id or "", "content": m.content})
        elif m.role == "assistant" and m.tool_calls:
            out.append({"role": "assistant", "content": m.content or None, "tool_calls": [
                {"id": c.call_id, "type": "function",
                 "function": {"name": c.name, "arguments": json.dumps(c.args)}} for c in m.tool_calls]})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def _wire_tools(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {
        "name": t.name, "description": t.description, "parameters": dict(t.parameters_schema)}}
        for t in tools]


class SarvamChatClient:
    def __init__(self, api_key: str, model_id: str = "sarvam-105b",
                 base_url: str = "https://api.sarvam.ai/v2", timeout_s: float = 20.0,
                 extra_body: Optional[dict[str, Any]] = None,
                 transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.model_id = model_id
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"api-subscription-key": api_key, "Authorization": f"Bearer {api_key}",
                         "Content-Type": "application/json"}
        self._extra = extra_body or {}
        self._client = httpx.AsyncClient(timeout=timeout_s, transport=transport)

    async def stream(self, messages: Sequence[LLMMessage], tools: Sequence[Tool],
                     max_tokens: int = 300, temperature: float = 0.3) -> AsyncIterator[LLMEvent]:
        body: dict[str, Any] = {"model": self.model_id, "messages": _wire_messages(messages),
                                "max_tokens": max_tokens, "temperature": temperature,
                                "stream": True, **self._extra}
        if tools:
            body["tools"] = _wire_tools(tools)
        pending: dict[int, dict[str, str]] = {}
        async with self._client.stream("POST", self._url, headers=self._headers, json=body) as r:
            if r.status_code >= 400:
                detail = (await r.aread()).decode("utf-8", "replace")[:300]
                raise RuntimeError(f"LLM HTTP {r.status_code}: {detail}")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    choice = json.loads(data)["choices"][0]
                except (KeyError, IndexError, ValueError):
                    continue
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    yield LLMEvent("text_delta", text=delta["content"])
                for tc in delta.get("tool_calls") or []:
                    slot = pending.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["args"] += fn.get("arguments") or ""
        for i in sorted(pending):
            s = pending[i]
            try:
                args = json.loads(s["args"] or "{}")
            except ValueError:
                args = {}
            yield LLMEvent("tool_call", tool_call=ToolCall(s["id"] or f"call_{i}", s["name"], args))
        yield LLMEvent("done")

    async def aclose(self) -> None:
        await self._client.aclose()
