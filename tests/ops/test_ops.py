import pytest
from marico.app import build_app
from marico.contracts import CallClass
from marico.ops.commands import CommandRejected
from marico.sim.day import PolicyLLM, run_day
from marico.dashboard import build_dashboard


def app_(tmp_path):
    return build_app(PolicyLLM(), out_dir=tmp_path)


def test_pause_resume_stops_and_restarts_dialing(tmp_path):
    a = app_(tmp_path)
    tasks = a.scheduler.plan_day("RUN-0001")
    a.data.clock.set(min(t.scheduled_at for t in tasks))
    assert a.scheduler.next_due() is not None
    a.ops.pause("meera", "OPERATOR", "system check")
    assert a.scheduler.next_due() is None
    a.ops.resume("meera", "OPERATOR", "all clear")
    assert a.scheduler.next_due() is not None
    assert [r["action"] for r in a.ops.log()] == ["pause", "resume"]


def test_skip_retailer_cancels_pending(tmp_path):
    a = app_(tmp_path)
    tasks = a.scheduler.plan_day("RUN-0001")
    rid = tasks[0].retailer_id
    n = a.ops.skip_retailer("meera", "OPERATOR", rid, "owner asked us to wait")
    assert n >= 1
    assert all(t.retailer_id != rid for t in [a.scheduler.next_due()] if t)


def test_rejections_are_logged_and_have_no_effect(tmp_path):
    a = app_(tmp_path)
    with pytest.raises(CommandRejected):
        a.ops.pause("ravi", "SUPPLY", "wrong role")
    with pytest.raises(CommandRejected):
        a.ops.pause("meera", "OPERATOR", "  ")
    assert not a.scheduler.paused
    assert [r["result"] for r in a.ops.log()] == ["REJECTED", "REJECTED"]


def test_stock_override_marks_sku_unavailable(tmp_path):
    a = app_(tmp_path)
    r = a.data.reference.get_retailer("R043")
    assert a.data.inventory.level(r.distributor_id, "P001").available_units > 0
    a.ops.stock_override("ravi", "SUPPLY", r.distributor_id, "P001", 0, "plant shutdown")
    assert a.data.inventory.level(r.distributor_id, "P001").available_units == 0


def test_dnc_by_human_is_immediate_and_cannot_be_lifted(tmp_path):
    a = app_(tmp_path)
    a.ops.add_dnc("asha", "REP", "R043", "retailer phoned the office")
    assert a.gate.is_suppressed("R043")
    assert not hasattr(a.ops, "remove_dnc") and not hasattr(a.ops, "lift_dnc")


@pytest.mark.asyncio
async def test_clear_escalation_allows_calls_again_and_dashboard_shows_log(tmp_path):
    app, rep = await run_day(tmp_path)
    esc = [c["retailer_id"] for c in __import__("marico.dashboard", fromlist=["collect"]).collect(tmp_path)["calls"]
           if c["has_escalation"]]
    assert esc
    rid = esc[0]
    from marico.contracts import Checkpoint, TaskType
    at = app.data.clock.now()
    blocked = app.gate.probe(rid, CallClass.SERVICE, TaskType.SCHEDULED, at, Checkpoint.PRE_DIAL)
    assert blocked.reason.value == "OPEN_ESCALATION"
    app.ops.clear_escalation("asha", "REP", rid, "spoke to the retailer, delivery fixed")
    after = app.gate.probe(rid, CallClass.SERVICE, TaskType.SCHEDULED, at, Checkpoint.PRE_DIAL)
    assert after.reason.value != "OPEN_ESCALATION"
    html = build_dashboard(tmp_path, app.data.conn).read_text(encoding="utf-8")
    assert "clear_escalation" in html and "delivery fixed" in html
