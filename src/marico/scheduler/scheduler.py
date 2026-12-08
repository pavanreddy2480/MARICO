"""SQLite scheduler: planner, retries, callbacks, pause. See docs/04 section 4 and docs/01 2a."""
from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta
from typing import Any, Optional, Sequence

from marico.scheduler.when_text import resolve_when
from marico.compliance.gate import IST, SqliteComplianceGate, iso, to_ist
from marico.contracts import (CallbackResult, CallClass, CallId, CallTask, Checkpoint, Clock,
                              ComplianceBlocked, Decision, Outcome, ReferenceData, RetailerId,
                              RunId, TaskId, TaskStatus, TaskType)

SCHEMA = """
CREATE TABLE IF NOT EXISTS call_tasks (
  task_id TEXT PRIMARY KEY, run_id TEXT, retailer_id TEXT NOT NULL, task_type TEXT, call_class TEXT,
  scheduled_at TEXT, attempt_no INTEGER, priority REAL, reason TEXT, source_call_id TEXT,
  status TEXT, call_id TEXT, outcome TEXT, cancel_reason TEXT);
CREATE TABLE IF NOT EXISTS scheduler_state (paused INTEGER, by TEXT);
"""
COLS = ("task_id, run_id, retailer_id, task_type, call_class, scheduled_at, attempt_no, "
        "priority, reason, source_call_id, status")
SLOT = timedelta(minutes=5)
DUE_THRESHOLD = 0.8
CALLBACK_PRIORITY = 1000.0
HORIZON_DAYS = 8
MAX_PROBES = 3000


def _ceil5(dt: datetime) -> datetime:
    dt = to_ist(dt)
    base = dt.replace(minute=dt.minute - dt.minute % 5, second=0)
    return base if base == dt else base + SLOT


def _hm(text: str) -> time:
    h, m = text.split(":")
    return time(int(h), int(m))


class SqliteScheduler:
    def __init__(self, conn: sqlite3.Connection, clock: Clock, reference: ReferenceData,
                 gate: SqliteComplianceGate, slot_capacity: int = 3) -> None:
        self._db = conn
        self._clock = clock
        self._ref = reference
        self._gate = gate
        self._capacity = slot_capacity
        self._run_id: RunId = "RUN-0001"
        self._db.executescript(SCHEMA)
        gate.add_suppress_listener(lambda rid, why: self.cancel_pending(rid, why))
        row = self._db.execute("SELECT paused FROM scheduler_state").fetchone()
        self._paused = bool(row[0]) if row else False

    # ---- task rows ---------------------------------------------------------
    @staticmethod
    def _task(row: Sequence[Any]) -> CallTask:
        return CallTask(row[0], row[1], row[2], TaskType(row[3]), CallClass(row[4]),
                        datetime.fromisoformat(row[5]), row[6], row[7], row[8], row[9],
                        TaskStatus(row[10]))

    def get_task(self, task_id: TaskId) -> CallTask:
        row = self._db.execute(f"SELECT {COLS} FROM call_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return self._task(row)

    def tasks(self, status: Optional[TaskStatus] = None) -> list[CallTask]:
        q = f"SELECT {COLS} FROM call_tasks" + (" WHERE status=?" if status else "") + " ORDER BY task_id"
        args = (status.value,) if status else ()
        return [self._task(r) for r in self._db.execute(q, args)]

    def _new_id(self) -> TaskId:
        n = self._db.execute("SELECT COUNT(*) FROM call_tasks").fetchone()[0]
        return f"TASK-{n + 1:05d}"

    def _insert(self, run_id: RunId, rid: RetailerId, ttype: TaskType, cclass: CallClass,
                at: datetime, attempt_no: int, priority: float, reason: str,
                source_call_id: Optional[CallId]) -> CallTask:
        tid = self._new_id()
        self._db.execute(
            "INSERT INTO call_tasks(task_id, run_id, retailer_id, task_type, call_class, scheduled_at,"
            " attempt_no, priority, reason, source_call_id, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tid, run_id, rid, ttype.value, cclass.value, iso(at), attempt_no, priority, reason,
             source_call_id, TaskStatus.PENDING.value))
        self._db.commit()
        return self.get_task(tid)

    # ---- slots -------------------------------------------------------------
    def _free(self, slot: datetime, ignore: Optional[TaskId] = None) -> bool:
        n = self._db.execute(
            "SELECT COUNT(*) FROM call_tasks WHERE status IN ('PENDING','IN_PROGRESS') "
            "AND scheduled_at=? AND task_id IS NOT ?", (iso(slot), ignore)).fetchone()[0]
        return n < self._capacity

    def _find_slot(self, rid: RetailerId, ttype: TaskType, cclass: CallClass, earliest: datetime,
                   ignore: Optional[TaskId] = None) -> Optional[datetime]:
        """First free slot at or after `earliest` that passes the gate. Preferred window first
        (not for callbacks), then other legal hours the same day, then the next days."""
        policy = self._gate.policy
        prefs = self._ref.get_preferences(rid)
        pw = (_hm(prefs.calling_window[0]), _hm(prefs.calling_window[1]))
        e = _ceil5(max(earliest, self._clock.now()))
        probes = 0
        while probes < MAX_PROBES:
            jumped = False
            seen: set[datetime] = set()
            for off in range(HORIZON_DAYS):
                d = e.date() + timedelta(days=off)
                segs = [(policy.window_start, policy.window_end)]
                if ttype is not TaskType.CALLBACK:
                    segs.insert(0, (max(pw[0], policy.window_start), min(pw[1], policy.window_end)))
                for s, en in segs:
                    t = max(_ceil5(datetime.combine(d, s, IST)), e)
                    end = datetime.combine(d, en, IST)
                    while t < end:
                        if t not in seen and self._free(t, ignore):
                            seen.add(t)
                            probes += 1
                            res = self._gate.probe(rid, cclass, ttype, t, Checkpoint.SLOT)
                            if res.decision is Decision.ALLOW:
                                return t
                            if res.decision is Decision.BLOCK:
                                return None
                            e = _ceil5(max(res.retry_at or t, t + SLOT))
                            jumped = True
                            break
                        t += SLOT
                    if jumped:
                        break
                if jumped:
                    break
            if not jumped:
                return None
        return None

    # ---- planning ----------------------------------------------------------
    def plan_day(self, run_id: RunId, force_all: bool = False) -> Sequence[CallTask]:
        self._run_id = run_id
        now = self._clock.now()
        today = self._clock.today()
        ranked: list[tuple[float, str, float]] = []
        for r in self._ref.list_retailers():
            rid = r.retailer_id
            hist = self._ref.get_history(rid)
            last = max((h.last_order_date for h in hist), default=None)
            prefs = self._ref.get_preferences(rid)
            if last == today or self._busy_or_done_today(rid, today):
                continue
            ratio = ((today - last).days / max(prefs.purchase_frequency_days, 1)) if last else 0.0
            if ratio < DUE_THRESHOLD and not force_all:
                continue
            res = self._gate.check(rid, CallClass.SERVICE, TaskType.SCHEDULED, now, Checkpoint.PLAN)
            if res.decision is not Decision.ALLOW:
                continue
            ranked.append((ratio * prefs.typical_order_value_inr / 1000.0, rid, ratio))
        ranked.sort(key=lambda x: (-x[0], x[1]))
        created: list[CallTask] = []
        for prio, rid, ratio in ranked:
            slot = self._find_slot(rid, TaskType.SCHEDULED, CallClass.SERVICE, now)
            if slot is None:
                continue
            task = self._insert(run_id, rid, TaskType.SCHEDULED, CallClass.SERVICE, slot, 1,
                                round(prio, 4), f"due_ratio={ratio:.2f}", None)
            res = self._gate.check(rid, task.call_class, task.task_type, slot, Checkpoint.SLOT,
                                   task_id=task.task_id)
            if res.decision is not Decision.ALLOW:
                self._cancel(task.task_id, f"SLOT:{res.reason.value}")
                continue
            created.append(task)
        return created

    def _busy_or_done_today(self, rid: RetailerId, today: Any) -> bool:
        for status, sched in self._db.execute(
                "SELECT status, scheduled_at FROM call_tasks WHERE retailer_id=? AND status!='CANCELLED'",
                (rid,)):
            if status in ("PENDING", "IN_PROGRESS") or sched[:10] == today.isoformat():
                return True
        return False

    # ---- dialing -----------------------------------------------------------
    def next_due(self) -> Optional[CallTask]:
        if self._paused:
            return None
        while True:
            now = iso(self._clock.now())
            row = self._db.execute(
                f"SELECT {COLS} FROM call_tasks WHERE status='PENDING' AND scheduled_at<=? "
                "ORDER BY (task_type='CALLBACK') DESC, priority DESC, scheduled_at, task_id LIMIT 1",
                (now,)).fetchone()
            if row is None:
                return None
            task = self._task(row)
            res = self._gate.check(task.retailer_id, task.call_class, task.task_type,
                                   self._clock.now(), Checkpoint.PRE_DIAL, task_id=task.task_id)
            if res.decision is Decision.ALLOW:
                return task
            if res.decision is Decision.BLOCK:
                self._cancel(task.task_id, f"PRE_DIAL:{res.reason.value}")
                continue
            slot = self._find_slot(task.retailer_id, task.task_type, task.call_class,
                                   res.retry_at or self._clock.now(), ignore=task.task_id)
            if slot is None:
                self._cancel(task.task_id, f"PRE_DIAL:{res.reason.value}:no_slot")
            else:
                self._db.execute("UPDATE call_tasks SET scheduled_at=? WHERE task_id=?",
                                 (iso(slot), task.task_id))
                self._db.commit()

    def mark_started(self, task_id: TaskId, call_id: CallId) -> None:
        task = self.get_task(task_id)
        self._db.execute("UPDATE call_tasks SET status='IN_PROGRESS', call_id=? WHERE task_id=?",
                         (call_id, task_id))
        self._db.commit()
        self._gate.record_attempt(task_id, task.retailer_id, self._clock.now())

    def complete(self, task_id: TaskId, outcome: Outcome) -> Optional[CallTask]:
        task = self.get_task(task_id)
        call_id = self._db.execute("SELECT call_id FROM call_tasks WHERE task_id=?",
                                   (task_id,)).fetchone()[0]
        self._db.execute("UPDATE call_tasks SET status='DONE', outcome=? WHERE task_id=?",
                         (outcome.value, task_id))
        self._db.commit()
        self._gate.set_attempt_result(task_id, "NO_ANSWER" if outcome is Outcome.NO_ANSWER
                                      else "ANSWERED")
        if outcome is Outcome.DNC:
            self._gate.suppress(task.retailer_id, "RETAILER_REQUEST", call_id)
        elif outcome is Outcome.WRONG_PERSON:
            self._gate.suppress(task.retailer_id, "WRONG_NUMBER", call_id)
        if outcome is not Outcome.NO_ANSWER or task.attempt_no >= self._gate.policy.max_per_day:
            return None
        started = self._gate.attempt_started_at(task_id) or self._clock.now()
        earliest = max(started, self._clock.now()) + timedelta(minutes=self._gate.policy.min_gap_minutes)
        slot = self._find_slot(task.retailer_id, TaskType.RETRY, task.call_class, earliest)
        if slot is None:
            return None
        retry = self._insert(task.run_id, task.retailer_id, TaskType.RETRY, task.call_class, slot,
                             task.attempt_no + 1, task.priority, "retry after no answer", call_id)
        self._gate.check(retry.retailer_id, retry.call_class, retry.task_type, slot,
                         Checkpoint.SLOT, task_id=retry.task_id)
        return retry

    # ---- callbacks ---------------------------------------------------------
    def request_callback(self, retailer_id: RetailerId, when_text: str,
                         source_call_id: CallId) -> CallbackResult:
        now = self._clock.now()
        prefs = self._ref.get_preferences(retailer_id)
        target, vague = resolve_when(when_text, now, _hm(prefs.calling_window[0]))
        row = self._db.execute("SELECT run_id FROM call_tasks WHERE call_id=?",
                               (source_call_id,)).fetchone()
        run_id = row[0] if row else self._run_id
        slot = self._find_slot(retailer_id, TaskType.CALLBACK, CallClass.SERVICE, target)
        if slot is None:
            raise ComplianceBlocked(f"no callback slot for {retailer_id}")
        # The new promise replaces earlier pending tasks for this retailer.
        self.cancel_pending(retailer_id, "REPLACED_BY_CALLBACK")
        task = self._insert(run_id, retailer_id, TaskType.CALLBACK, CallClass.SERVICE, slot, 1,
                            CALLBACK_PRIORITY, f"callback: {when_text}", source_call_id)
        self._gate.check(retailer_id, task.call_class, task.task_type, slot, Checkpoint.SLOT,
                         task_id=task.task_id)
        adjusted = slot != _ceil5(target)
        reason = "retailer gave no usable time; used preferred window" if vague else ""
        if adjusted and not vague:
            first = self._gate.probe(retailer_id, CallClass.SERVICE, TaskType.CALLBACK,
                                     _ceil5(target), Checkpoint.SLOT)
            reason = (first.reason.value if first.decision is not Decision.ALLOW
                      else "no free slot at the requested time")
        return CallbackResult(task, when_text, adjusted or vague, reason)

    # ---- cancel and pause --------------------------------------------------
    def _cancel(self, task_id: TaskId, reason: str) -> None:
        self._db.execute("UPDATE call_tasks SET status='CANCELLED', cancel_reason=? WHERE task_id=?",
                         (reason, task_id))
        self._db.commit()

    def cancel_pending(self, retailer_id: RetailerId, reason: str) -> int:
        cur = self._db.execute(
            "UPDATE call_tasks SET status='CANCELLED', cancel_reason=? "
            "WHERE retailer_id=? AND status='PENDING'", (reason, retailer_id))
        self._db.commit()
        return cur.rowcount

    def set_paused(self, paused: bool, by: str) -> None:
        self._paused = paused
        self._db.execute("DELETE FROM scheduler_state")
        self._db.execute("INSERT INTO scheduler_state VALUES (?,?)", (1 if paused else 0, by))
        self._db.commit()

    @property
    def paused(self) -> bool:
        return self._paused
