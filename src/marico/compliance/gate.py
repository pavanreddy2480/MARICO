"""SQLite-backed ComplianceGate. See docs/04-compliance-and-scheduler.md."""
from __future__ import annotations

import csv
import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from marico.contracts import (CallClass, Checkpoint, Clock, Decision, GateResult,
                              ReasonCode, ReferenceData, RetailerId, TaskType)

IST = timezone(timedelta(hours=5, minutes=30))

SCHEMA = """
CREATE TABLE IF NOT EXISTS suppression_list (
  suppression_id INTEGER PRIMARY KEY AUTOINCREMENT, retailer_id TEXT NOT NULL,
  contact_hash TEXT, reason TEXT NOT NULL, source_call_id TEXT, created_at TEXT NOT NULL,
  created_by TEXT NOT NULL, lifted_at TEXT, lifted_by TEXT, lifted_reason TEXT);
CREATE INDEX IF NOT EXISTS ix_supp_retailer ON suppression_list(retailer_id);
CREATE TABLE IF NOT EXISTS contact_consent (
  consent_id TEXT, retailer_id TEXT, purpose TEXT, status TEXT, evidence TEXT,
  granted_at TEXT, withdrawn_at TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS dnd_registry_cache (
  contact_hash TEXT, retailer_id TEXT PRIMARY KEY, status TEXT, categories TEXT, checked_at TEXT);
CREATE TABLE IF NOT EXISTS holiday_calendar (
  date TEXT, scope TEXT, state TEXT, name TEXT, no_call INTEGER);
CREATE TABLE IF NOT EXISTS open_escalation (retailer_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS call_attempts (
  attempt_id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, retailer_id TEXT NOT NULL,
  started_at TEXT NOT NULL, result TEXT NOT NULL, counted_toward_cap INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS compliance_audit (
  audit_id INTEGER PRIMARY KEY AUTOINCREMENT, retailer_id TEXT, task_id TEXT, checked_at TEXT,
  checkpoint TEXT, decision TEXT, reason_code TEXT, detail TEXT);
"""


@dataclass(frozen=True)
class Policy:
    window_start: time = time(9, 0)
    window_end: time = time(21, 0)
    max_per_day: int = 3
    max_per_week: int = 6
    min_gap_minutes: int = 60
    registry_max_age_days: int = 7


def to_ist(dt: datetime) -> datetime:
    """IST, whole seconds. Naive datetimes are taken as IST."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return to_ist(dt).isoformat(timespec="seconds")


def contact_hash(contact_id: str) -> str:
    return hashlib.sha256(("marico-demo:" + contact_id).encode()).hexdigest()[:16]


def _hm(text: str) -> time:
    h, m = text.split(":")
    return time(int(h), int(m))


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class SqliteComplianceGate:
    def __init__(self, conn: sqlite3.Connection, data_dir: Path, clock: Clock,
                 reference: ReferenceData) -> None:
        self._db = conn
        self._clock = clock
        self._ref = reference
        self._listeners: list[Callable[[RetailerId, str], Any]] = []
        self._db.executescript(SCHEMA)
        self._load(Path(data_dir))
        self._suppressed: set[RetailerId] = {
            r[0] for r in self._db.execute(
                "SELECT retailer_id FROM suppression_list WHERE lifted_at IS NULL")}
        self._import_flags()

    # ---- loading -----------------------------------------------------------
    def _load(self, d: Path) -> None:
        db = self._db
        pol = _rows(d / "calling_policy.csv")[-1]
        self.policy = Policy(_hm(pol["window_start"]), _hm(pol["window_end"]),
                             int(pol["max_attempts_per_day"]), int(pol["max_attempts_per_week"]),
                             int(pol["min_gap_minutes"]), int(pol["registry_max_age_days"]))
        if not db.execute("SELECT 1 FROM contact_consent LIMIT 1").fetchone():
            db.executemany("INSERT INTO contact_consent VALUES (?,?,?,?,?,?,?,?)",
                           [(r["consent_id"], r["retailer_id"], r["purpose"], r["status"],
                             r["evidence"], r["granted_at"], r["withdrawn_at"], r["source"])
                            for r in _rows(d / "contact_consent.csv")])
        if not db.execute("SELECT 1 FROM dnd_registry_cache LIMIT 1").fetchone():
            db.executemany("INSERT INTO dnd_registry_cache VALUES (?,?,?,?,?)",
                           [(r["contact_hash"], r["retailer_id"], r["status"], r["categories"],
                             r["checked_at"]) for r in _rows(d / "dnd_registry_cache.csv")])
        if not db.execute("SELECT 1 FROM holiday_calendar LIMIT 1").fetchone():
            db.executemany("INSERT INTO holiday_calendar VALUES (?,?,?,?,?)",
                           [(r["date"], r["scope"].upper(), r["state"], r["name"],
                             1 if r["no_call"].strip().lower() == "true" else 0)
                            for r in _rows(d / "holiday_calendar.csv")])
        db.commit()

    def _import_flags(self) -> None:
        """The workbook do-not-call flag is imported once; afterwards the list is the only source."""
        for r in self._ref.list_retailers():
            if self._ref.get_preferences(r.retailer_id).do_not_call:
                self._add_suppression(r.retailer_id, "IMPORTED_FLAG", None, "import")

    # ---- suppression -------------------------------------------------------
    def _add_suppression(self, rid: RetailerId, reason: str, call_id: Optional[str],
                         by: str) -> bool:
        if rid in self._suppressed:
            return False
        h = contact_hash(self._ref.get_retailer(rid).contact_id)
        self._db.execute(
            "INSERT INTO suppression_list(retailer_id, contact_hash, reason, source_call_id,"
            " created_at, created_by) VALUES (?,?,?,?,?,?)",
            (rid, h, reason, call_id, iso(self._clock.now()), by))
        self._db.commit()
        self._suppressed.add(rid)
        return True

    def add_suppress_listener(self, fn: Callable[[RetailerId, str], Any]) -> None:
        self._listeners.append(fn)

    def suppress(self, retailer_id: RetailerId, reason: str, call_id: Optional[str] = None) -> None:
        self._add_suppression(retailer_id, reason, call_id, "agent")
        for fn in self._listeners:
            fn(retailer_id, f"SUPPRESSED:{reason}")

    def is_suppressed(self, retailer_id: RetailerId) -> bool:
        return retailer_id in self._suppressed

    def set_open_escalation(self, retailer_id: RetailerId, is_open: bool) -> None:
        if is_open:
            self._db.execute("INSERT OR IGNORE INTO open_escalation VALUES (?)", (retailer_id,))
        else:
            self._db.execute("DELETE FROM open_escalation WHERE retailer_id=?", (retailer_id,))
        self._db.commit()

    # ---- attempts ----------------------------------------------------------
    def record_attempt(self, task_id: str, retailer_id: RetailerId, started_at: datetime,
                       result: str = "DIALED") -> None:
        self._db.execute(
            "INSERT INTO call_attempts(task_id, retailer_id, started_at, result) VALUES (?,?,?,?)",
            (task_id, retailer_id, iso(started_at), result))
        self._db.commit()

    def set_attempt_result(self, task_id: str, result: str) -> None:
        self._db.execute("UPDATE call_attempts SET result=? WHERE task_id=?", (result, task_id))
        self._db.commit()

    def attempt_started_at(self, task_id: str) -> Optional[datetime]:
        row = self._db.execute("SELECT started_at FROM call_attempts WHERE task_id=? "
                               "ORDER BY attempt_id DESC", (task_id,)).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    # ---- calendar helpers --------------------------------------------------
    def _is_holiday(self, d: date, state: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM holiday_calendar WHERE date=? AND no_call=1 AND "
            "(scope='NATIONAL' OR (scope='STATE' AND lower(state)=lower(?)))",
            (d.isoformat(), state)).fetchone()
        return row is not None

    def next_legal(self, dt: datetime, state: str) -> datetime:
        """The first allowed moment at or after dt."""
        p = self.policy
        dt = to_ist(dt)
        if dt.time() < p.window_start:
            dt = datetime.combine(dt.date(), p.window_start, IST)
        elif dt.time() >= p.window_end:
            dt = datetime.combine(dt.date() + timedelta(days=1), p.window_start, IST)
        while self._is_holiday(dt.date(), state):
            dt = datetime.combine(dt.date() + timedelta(days=1), p.window_start, IST)
        return dt

    # ---- the gate ----------------------------------------------------------
    def check(self, retailer_id: RetailerId, call_class: CallClass, task_type: TaskType,
              at: datetime, checkpoint: Checkpoint, *, task_id: Optional[str] = None) -> GateResult:
        res = self.probe(retailer_id, call_class, task_type, at, checkpoint)
        self._db.execute(
            "INSERT INTO compliance_audit(retailer_id, task_id, checked_at, checkpoint, decision,"
            " reason_code, detail) VALUES (?,?,?,?,?,?,?)",
            (retailer_id, task_id, iso(at), checkpoint.value, res.decision.value,
             res.reason.value, res.detail))
        self._db.commit()
        return res

    def audit_rows(self, retailer_id: Optional[str] = None) -> list[dict[str, Any]]:
        cur = self._db.execute(
            "SELECT retailer_id, task_id, checked_at, checkpoint, decision, reason_code, detail "
            "FROM compliance_audit WHERE (? IS NULL OR retailer_id=?) ORDER BY audit_id",
            (retailer_id, retailer_id))
        keys = ["retailer_id", "task_id", "checked_at", "checkpoint", "decision", "reason_code",
                "detail"]
        return [dict(zip(keys, r)) for r in cur.fetchall()]

    def probe(self, retailer_id: RetailerId, call_class: CallClass, task_type: TaskType,
              at: datetime, checkpoint: Checkpoint) -> GateResult:
        """Same decision as check() without writing an audit row (used when searching slots)."""
        at = to_ist(at)
        block = lambda r, d="": GateResult(Decision.BLOCK, r, None, d)  # noqa: E731
        # 1. suppression / erasure
        if retailer_id in self._suppressed:
            row = self._db.execute(
                "SELECT reason FROM suppression_list WHERE retailer_id=? AND lifted_at IS NULL "
                "ORDER BY suppression_id DESC", (retailer_id,)).fetchone()
            reason = row[0] if row else ""
            return block(ReasonCode.ERASED if reason == "ERASURE" else ReasonCode.DNC_RETAILER,
                         reason)
        # 2 and 3. consent and registry
        if call_class is CallClass.SERVICE:
            if not self._consent(retailer_id, "ORDER_CALLS"):
                return block(ReasonCode.NO_CONSENT, "ORDER_CALLS")
        elif not self._consent(retailer_id, "PROMOTIONAL"):
            reg = self._db.execute(
                "SELECT status, checked_at FROM dnd_registry_cache WHERE retailer_id=?",
                (retailer_id,)).fetchone()
            age_ok = reg is not None and (
                at - to_ist(datetime.fromisoformat(reg[1]))
                <= timedelta(days=self.policy.registry_max_age_days))
            if reg is not None and age_ok and reg[0] == "DND":
                return block(ReasonCode.DNC_REGISTRY)
            if reg is None or not age_ok:
                return GateResult(Decision.DEFER, ReasonCode.REGISTRY_UNKNOWN,
                                  at + timedelta(days=1), "registry record missing or stale")
            return block(ReasonCode.NO_CONSENT, "PROMOTIONAL")
        # 4. open escalation
        if self._db.execute("SELECT 1 FROM open_escalation WHERE retailer_id=?",
                            (retailer_id,)).fetchone():
            return GateResult(Decision.DEFER, ReasonCode.OPEN_ESCALATION,
                              at + timedelta(minutes=60), "a human must handle it first")
        if checkpoint is Checkpoint.PLAN:
            return GateResult(Decision.ALLOW, ReasonCode.OK)
        # 5. hours and holidays
        state = self._ref.get_retailer(retailer_id).state
        p = self.policy
        if self._is_holiday(at.date(), state):
            return GateResult(Decision.DEFER, ReasonCode.HOLIDAY,
                              self.next_legal(datetime.combine(at.date() + timedelta(days=1),
                                                                  time(0, 0), IST), state))
        if not (p.window_start <= at.time() < p.window_end):
            return GateResult(Decision.DEFER, ReasonCode.OUTSIDE_HOURS, self.next_legal(at, state))
        # 6. caps and gap
        return self._caps(retailer_id, at, state)

    def _consent(self, rid: RetailerId, purpose: str) -> bool:
        return self._db.execute(
            "SELECT 1 FROM contact_consent WHERE retailer_id=? AND purpose=? AND status='GRANTED'"
            " AND (withdrawn_at IS NULL OR withdrawn_at='')", (rid, purpose)).fetchone() is not None

    def _caps(self, rid: RetailerId, at: datetime, state: str) -> GateResult:
        p = self.policy
        times = sorted(datetime.fromisoformat(r[0]) for r in self._db.execute(
            "SELECT started_at FROM call_attempts WHERE retailer_id=? AND counted_toward_cap=1",
            (rid,)))
        today = [t for t in times if t.date() == at.date()]
        if len(today) >= p.max_per_day:
            return GateResult(Decision.DEFER, ReasonCode.DAILY_CAP,
                              self.next_legal(datetime.combine(
                                  at.date() + timedelta(days=1), time(0, 0), IST), state),
                              f"{len(today)} attempts today")
        week = [t for t in times if at.date() - timedelta(days=6) <= t.date() <= at.date()]
        if len(week) >= p.max_per_week:
            free_on = week[len(week) - p.max_per_week].date() + timedelta(days=7)
            return GateResult(Decision.DEFER, ReasonCode.WEEKLY_CAP,
                              self.next_legal(datetime.combine(free_on, time(0, 0), IST), state),
                              f"{len(week)} attempts this week")
        gap = timedelta(minutes=p.min_gap_minutes)
        near = [t for t in times if abs(t - at) < gap]
        if near:
            return GateResult(Decision.DEFER, ReasonCode.MIN_GAP,
                              self.next_legal(max(near) + gap, state))
        return GateResult(Decision.ALLOW, ReasonCode.OK)
