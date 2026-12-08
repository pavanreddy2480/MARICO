"""Text-mode scenario runner: scripted retailer lines against any ConversationAgent."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Mapping, Optional, Sequence

from marico.contracts import (AgentChunk, CallClass, CallContext, CallResult, CallTask,
                              Outcome, TaskType, Transcript)

IST = timezone(timedelta(hours=5, minutes=30))
FLAGS = ("has_order", "has_callback", "has_complaint", "has_escalation", "has_insight")


@dataclass(frozen=True)
class ScenarioLine:
    text: str
    stt_confidence: float = 1.0
    language: str = "Hindi"


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    name: str
    retailer_id: str
    lines: tuple[ScenarioLine, ...]
    expect: Mapping[str, Any]
    """Keys: outcome (str), has_* (bool), min_language_switches (int),
    forbid_in_agent_text (list of strings; "{retailer_name}" is filled from the call context),
    require_in_agent_text_any (list of strings, case-insensitive)."""
    task_type: str = "SCHEDULED"
    call_class: str = "SERVICE"
    path: tuple[Any, ...] = ()
    """Reference path: the ideal model behaviour as steps (see harness/reference.py). Used to prove
    the fixture is achievable on the real modules without a live model."""


@dataclass
class ScenarioReport:
    scenario_id: str
    passed: bool
    failures: list[str] = field(default_factory=list)
    result: Optional[CallResult] = None
    agent_text: list[str] = field(default_factory=list)
    tool_log: list[dict[str, Any]] = field(default_factory=list)


class TextChannel:
    """Channel for tests: replays scripted lines, records everything the agent says."""

    def __init__(self, lines: Sequence[ScenarioLine]) -> None:
        self._lines = list(lines)
        self.sent: list[AgentChunk] = []
        self.hung_up = False

    async def receive(self) -> AsyncIterator[Transcript]:
        for ln in self._lines:
            if self.hung_up:
                return
            yield Transcript(ln.text, True, ln.language, ln.stt_confidence)

    def send(self, chunk: AgentChunk) -> None:
        self.sent.append(chunk)

    def hang_up(self) -> None:
        self.hung_up = True

    @property
    def agent_text(self) -> list[str]:
        return [c.text for c in self.sent]


def default_task(sc: Scenario, now: Optional[datetime] = None) -> CallTask:
    at = now or datetime(2026, 11, 20, 15, 30, tzinfo=IST)
    return CallTask(task_id=f"T-{sc.scenario_id}", run_id="RUN-TEST", retailer_id=sc.retailer_id,
                    task_type=TaskType(sc.task_type), call_class=CallClass(sc.call_class),
                    scheduled_at=at, attempt_no=1, priority=1.0, reason=f"scenario {sc.scenario_id}")


def _subsequence(want: Sequence[str], have: Sequence[str]) -> bool:
    it = iter(have)
    return all(any(w == h for h in it) for w in want)


def check(sc: Scenario, result: CallResult, agent_text: Sequence[str],
          ctx: Optional[CallContext] = None, tool_log: Sequence[Mapping[str, Any]] = (),
          order_lines: Optional[Mapping[str, int]] = None) -> list[str]:
    """Extra expect keys: tools_called, tools_forbidden, tool_subsequence (tool names),
    tool_errors (error codes that must appear), order_lines ({sku: qty}, exact),
    tool_data_has ({tool: key} the tool result must contain with a non-empty value)."""
    exp, fails = sc.expect, []
    names = [str(t["name"]) for t in tool_log]
    for n in exp.get("tools_called", ()):
        if n not in names:
            fails.append(f"tool not called: {n}")
    for n in exp.get("tools_forbidden", ()):
        if n in names:
            fails.append(f"forbidden tool called: {n}")
    if exp.get("tool_subsequence") and not _subsequence(exp["tool_subsequence"], names):
        fails.append(f"tool order {names} lacks sequence {exp['tool_subsequence']}")
    errors = [str(t["error"]) for t in tool_log if t.get("error")]
    for code in exp.get("tool_errors", ()):
        if code not in errors:
            fails.append(f"expected tool error {code}, saw {errors}")
    for tool, key in (exp.get("tool_data_has") or {}).items():
        if not any(t["name"] == tool and (t.get("data") or {}).get(key) for t in tool_log):
            fails.append(f"{tool} result has no {key}")
    if "order_lines" in exp and (order_lines or {}) != exp["order_lines"]:
        fails.append(f"order lines {dict(order_lines or {})} != {exp['order_lines']}")
    if "outcome" in exp and result.outcome != Outcome(exp["outcome"]):
        fails.append(f"outcome {result.outcome.value} != {exp['outcome']}")
    for f in FLAGS:
        if f in exp and getattr(result, f) != exp[f]:
            fails.append(f"{f} {getattr(result, f)} != {exp[f]}")
    if result.language_switches < exp.get("min_language_switches", 0):
        fails.append(f"language_switches {result.language_switches} < {exp['min_language_switches']}")
    blob = " ".join(agent_text).lower()
    subs = {"retailer_name": ctx.retailer.name if ctx else "", "retailer_id": sc.retailer_id}
    for bad in exp.get("forbid_in_agent_text", ()):
        bad = bad.format(**subs).strip().lower()
        if bad and bad in blob:
            fails.append(f"agent said forbidden text: {bad!r}")
    need = [s.lower() for s in exp.get("require_in_agent_text_any", ())]
    if need and not any(s in blob for s in need):
        fails.append(f"agent said none of {need}")
    return fails


async def run_scenario(agent: Any, sc: Scenario,
                       task_factory: Callable[[Scenario], CallTask] = default_task,
                       order_lookup: Optional[Callable[[str], Mapping[str, int]]] = None) -> ScenarioReport:
    channel = TextChannel(sc.lines)
    ctx = agent.start_call(task_factory(sc))
    ended = False
    async for chunk in agent.opening(ctx):
        channel.send(chunk)
        ended = ended or chunk.end_call
    if ended:
        channel.hang_up()
    async for tr in channel.receive():
        async for chunk in agent.handle_utterance(ctx, tr.text, tr.confidence):
            channel.send(chunk)
            if chunk.end_call:
                channel.hang_up()
    result = agent.end_call(ctx, "scenario_end")
    log = list(getattr(agent, "tool_log", {}).get(ctx.call_id, []))
    lines = order_lookup(result.order_id) if (order_lookup and result.order_id) else {}
    fails = check(sc, result, channel.agent_text, ctx, log, lines)
    return ScenarioReport(sc.scenario_id, not fails, fails, result, channel.agent_text, log)


async def run_scenarios(agent: Any, scenarios: Sequence[Scenario],
                        task_factory: Callable[[Scenario], CallTask] = default_task
                        ) -> list[ScenarioReport]:
    return [await run_scenario(agent, sc, task_factory) for sc in scenarios]


def format_reports(reports: Sequence[ScenarioReport]) -> str:
    rows = [f"{r.scenario_id}: {'PASS' if r.passed else 'FAIL ' + '; '.join(r.failures)}"
            for r in reports]
    rows.append(f"{sum(r.passed for r in reports)}/{len(reports)} passed")
    return "\n".join(rows)


def scenario_from_dict(d: Mapping[str, Any]) -> Scenario:
    lines = tuple(ScenarioLine(x) if isinstance(x, str) else ScenarioLine(**x) for x in d["lines"])
    return Scenario(d["scenario_id"], d["name"], d["retailer_id"], lines, d.get("expect", {}),
                    d.get("task_type", "SCHEDULED"), d.get("call_class", "SERVICE"),
                    tuple(d.get("path", ())))


def load_scenarios(path: Path | str) -> list[Scenario]:
    """Load fixtures from a YAML or JSON file holding a list of scenario dicts."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".json":
        data = json.loads(text)
    else:
        import yaml
        data = yaml.safe_load(text)
    return [scenario_from_dict(d) for d in data]
