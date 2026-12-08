from datetime import datetime, timedelta

from conftest import IST
from marico.contracts import (CallClass, Checkpoint, ComplianceBlocked, Outcome, TaskStatus,
                              TaskType)
from marico.scheduler import SqliteScheduler, resolve_when
import pytest


def at(h: int, m: int = 0, day: int = 20) -> datetime:
    return datetime(2026, 11, day, h, m, tzinfo=IST)


@pytest.fixture
def sched(db, clock, ref, gate):
    return SqliteScheduler(db, clock, ref, gate, slot_capacity=3)


def test_plan_excludes_dnc_even_with_force_all(sched, gate):
    for force in (False, True):
        ids = {t.retailer_id for t in sched.plan_day("RUN-0001", force_all=force)}
        assert not ids & {"R001", "R025", "R082"}
    assert any(r["decision"] == "BLOCK" and r["checkpoint"] == "PLAN" for r in gate.audit_rows("R001"))


def test_plan_prefers_window_and_respects_capacity(sched):
    tasks = sched.plan_day("RUN-0001")
    assert len(tasks) == 97
    in_window = [t for t in tasks if at(15) <= t.scheduled_at < at(17)]
    assert len(in_window) == 24 * 3  # 2h of 5-minute slots x capacity 3
    others = [t for t in tasks if t not in in_window]
    assert others and all(at(9) <= t.scheduled_at < at(21) for t in others)
    assert all(t.scheduled_at.minute % 5 == 0 for t in tasks)
    # idempotent
    assert sched.plan_day("RUN-0001") == []


def test_plan_after_hours_goes_to_next_day(sched, clock):
    clock.set(at(21, 30))
    t = sched.plan_day("RUN-0001")[0]
    assert t.scheduled_at >= at(15, day=21) and t.scheduled_at < at(17, day=21)


def test_next_due_and_pause(sched, clock):
    sched.plan_day("RUN-0001")
    t = sched.next_due()
    assert t is not None and t.scheduled_at <= clock.now()
    sched.set_paused(True, "ops")
    assert sched.next_due() is None
    sched.set_paused(False, "ops")
    assert sched.next_due() is not None


def test_pre_dial_cancels_after_suppression(sched, clock, gate):
    sched.plan_day("RUN-0001")
    t = sched.next_due()
    gate._suppressed.add(t.retailer_id)  # a suppression that did not go through cancel
    nxt = sched.next_due()
    assert nxt is None or nxt.retailer_id != t.retailer_id
    assert sched.get_task(t.task_id).status is TaskStatus.CANCELLED
    assert any(r["checkpoint"] == "PRE_DIAL" and r["decision"] == "BLOCK"
               for r in gate.audit_rows(t.retailer_id))


def test_suppress_cancels_pending_tasks(sched, gate):
    t = sched.plan_day("RUN-0001")[0]
    gate.suppress(t.retailer_id, "RETAILER_REQUEST", "CALL-1")
    assert sched.get_task(t.task_id).status is TaskStatus.CANCELLED


def test_retry_after_no_answer_and_caps(sched, clock):
    t = sched.plan_day("RUN-0001")[0]
    rid = t.retailer_id
    clock.set(t.scheduled_at)
    sched.mark_started(t.task_id, "CALL-1")
    r1 = sched.complete(t.task_id, Outcome.NO_ANSWER)
    assert r1 and r1.task_type is TaskType.RETRY and r1.attempt_no == 2
    assert r1.scheduled_at >= t.scheduled_at + timedelta(minutes=60)
    clock.set(r1.scheduled_at)
    sched.mark_started(r1.task_id, "CALL-2")
    r2 = sched.complete(r1.task_id, Outcome.NO_ANSWER)
    assert r2 and r2.attempt_no == 3 and r2.scheduled_at >= r1.scheduled_at + timedelta(minutes=60)
    clock.set(r2.scheduled_at)
    sched.mark_started(r2.task_id, "CALL-3")
    assert sched.complete(r2.task_id, Outcome.NO_ANSWER) is None  # 3 attempts used
    assert sched._gate.check(rid, CallClass.SERVICE, TaskType.RETRY, clock.now() + timedelta(hours=2),
                             Checkpoint.SLOT).reason.value == "DAILY_CAP"


def test_no_retry_after_other_outcomes_and_dnc_suppresses(sched, clock, gate):
    t = sched.plan_day("RUN-0001")[0]
    clock.set(t.scheduled_at)
    sched.mark_started(t.task_id, "CALL-1")
    assert sched.complete(t.task_id, Outcome.DNC) is None
    assert gate.is_suppressed(t.retailer_id)


def test_callback_at_five_ignores_preferred_window(sched, clock):
    clock.set(at(10))
    res = sched.request_callback("R002", "call at 5", "CALL-9")
    assert res.task.task_type is TaskType.CALLBACK
    assert res.task.scheduled_at == at(17) and not res.adjusted
    assert res.task.source_call_id == "CALL-9"


def test_callback_late_night_moves_to_next_morning(sched, clock):
    clock.set(at(10))
    res = sched.request_callback("R002", "call me at 10 pm", "CALL-9")
    assert res.task.scheduled_at == at(9, day=21) and res.adjusted
    assert res.reason == "OUTSIDE_HOURS"


def test_callback_next_free_slot_when_full(sched, clock):
    clock.set(at(10))
    got = [sched.request_callback(f"R{n:03d}", "at 5", "C").task.scheduled_at for n in range(2, 7)]
    assert got == [at(17)] * 3 + [at(17, 5)] * 2


def test_callback_replaces_pending_and_blocked_raises(sched, clock, gate):
    sched.plan_day("RUN-0001")
    res = sched.request_callback("R002", "in an hour", "C")
    pend = [t for t in sched.tasks(TaskStatus.PENDING) if t.retailer_id == "R002"]
    assert [t.task_id for t in pend] == [res.task.task_id]
    with pytest.raises(ComplianceBlocked):
        sched.request_callback("R001", "at 5", "C")


def test_callback_beats_scheduled_at_dial_time(sched, clock):
    clock.set(at(10))
    sched.plan_day("RUN-0001")
    cb = sched.request_callback("R050", "at 3", "C")
    clock.set(cb.task.scheduled_at)
    assert sched.next_due().task_id == cb.task.task_id


def test_resolve_when():
    now = at(10, 30)
    d = at(15).time()
    assert resolve_when("call at 5", now, d) == (at(17), False)
    assert resolve_when("after 5", now, d)[0] == at(17)
    assert resolve_when("in an hour", now, d)[0] == at(11, 30)
    assert resolve_when("in 2 hours", now, d)[0] == at(12, 30)
    assert resolve_when("in half an hour", now, d)[0] == at(11, 0)
    assert resolve_when("5:30 pm", now, d)[0] == at(17, 30)
    assert resolve_when("10 baje", now, d)[0] == at(10, 0, day=21)
    assert resolve_when("tomorrow morning", now, d)[0] == at(9, 0, day=21)
    assert resolve_when("kal shaam", now, d)[0] == at(17, 0, day=21)
    assert resolve_when("later", now, d) == (at(15), True)
