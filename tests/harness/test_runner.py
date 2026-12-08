from datetime import datetime, timedelta, timezone
from typing import AsyncIterator

import yaml

from marico.contracts import (AgentChunk, CallClass, CallContext, CallResult, CallTask,
                              Outcome, Retailer, TaskType)
from marico.harness import (SCENARIOS, Scenario, ScenarioLine, TextChannel, load_scenarios,
                            run_scenario, run_scenarios)

R = Retailer("R043", "Sai Kirana Store", "c", "s", "Hindi", "o", "g", "D1", "x", 1)


class FakeAgent:
    """Orders when it hears 'confirm'; hangs up on 'bye'."""
    def __init__(self) -> None:
        self.heard: list[tuple[str, float]] = []

    def start_call(self, task: CallTask) -> CallContext:
        return CallContext("CALL-1", task.run_id, task, R, "Hindi")

    async def opening(self, ctx: CallContext) -> AsyncIterator[AgentChunk]:
        yield AgentChunk("Namaste", "Hindi")

    async def handle_utterance(self, ctx, text, stt_confidence=1.0) -> AsyncIterator[AgentChunk]:
        self.heard.append((text, stt_confidence))
        yield AgentChunk("ok " + text, "Hindi", end_call=text == "bye")

    def end_call(self, ctx, reason=""):
        order = any("confirm" in t for t, _ in self.heard)
        return CallResult("CALL-1", Outcome.ORDER if order else Outcome.DECLINED, has_order=order)


def sc(lines, expect, sid="X"):
    return Scenario(sid, "t", "R043", tuple(ScenarioLine(l) for l in lines), expect)


async def test_pass_and_fail():
    a = FakeAgent()
    ok = await run_scenario(a, sc(["hi", "confirm"], dict(outcome="ORDER", has_order=True,
                                                          has_callback=False)))
    assert ok.passed and a.heard[1] == ("confirm", 1.0)
    bad = await run_scenario(FakeAgent(), sc(["hi"], dict(outcome="ORDER", has_order=True)))
    assert not bad.passed and len(bad.failures) == 2


async def test_hangup_stops_script():
    a = FakeAgent()
    await run_scenario(a, sc(["bye", "never heard"], {}))
    assert [t for t, _ in a.heard] == ["bye"]


async def test_text_checks():
    r = await run_scenario(FakeAgent(), sc(["hello"], dict(
        forbid_in_agent_text=["{retailer_name}"], require_in_agent_text_any=["HELLO"])))
    assert r.passed
    r = await run_scenario(FakeAgent(), sc(["Sai Kirana Store"], dict(
        forbid_in_agent_text=["{retailer_name}"])))
    assert not r.passed


async def test_channel():
    ch = TextChannel([ScenarioLine("a"), ScenarioLine("b")])
    got = [t.text async for t in ch.receive()]
    assert got == ["a", "b"]
    ch.hang_up()
    assert [t async for t in ch.receive()] == []


def test_fixtures_cover_cs01_to_cs19():
    assert [s.scenario_id for s in SCENARIOS] == [f"CS{i:02d}" for i in range(1, 20)]
    assert all(s.lines and s.expect for s in SCENARIOS)


async def test_all_fixtures_run_against_fake():
    reports = await run_scenarios(FakeAgent(), SCENARIOS)
    assert len(reports) == 19 and all(r.result for r in reports)


def test_yaml_loader(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump([dict(scenario_id="Y1", name="n", retailer_id="R1",
                                      lines=["a", dict(text="b", stt_confidence=0.2)],
                                      expect=dict(outcome="DECLINED"))]))
    (s,) = load_scenarios(p)
    assert s.lines[1].stt_confidence == 0.2
