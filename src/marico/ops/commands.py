"""Audited human controls for the dashboard (doc 09 section 3).

Every command: checks the role, requires a reason, takes effect, and writes one row to
`ops_commands` (who, role, when on the sim clock, action, target, reason, result). A rejected
command is logged too. Commands never edit history. Not offered: lifting do-not-call, changing
legal hours, editing past orders.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Optional

from marico.compliance.gate import SqliteComplianceGate
from marico.contracts import Clock, Inventory, Scheduler, SuppressReason

SCHEMA = """CREATE TABLE IF NOT EXISTS ops_commands(
  command_id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, role TEXT, action TEXT,
  target TEXT, reason TEXT, result TEXT, detail TEXT)"""

ROLES: dict[str, set[str]] = {
    "pause": {"OPERATOR"}, "resume": {"OPERATOR"}, "skip_retailer": {"OPERATOR"},
    "add_dnc": {"OPERATOR", "REP"}, "clear_escalation": {"REP", "OPERATOR"},
    "stock_override": {"SUPPLY"},
}


class CommandRejected(Exception):
    pass


@dataclass
class OpsCommands:
    conn: sqlite3.Connection
    clock: Clock
    scheduler: Scheduler
    gate: SqliteComplianceGate
    inventory: Inventory

    def __post_init__(self) -> None:
        self.conn.execute(SCHEMA)
        self.conn.commit()

    # --- commands -------------------------------------------------------
    def pause(self, actor: str, role: str, reason: str) -> None:
        self._do("pause", actor, role, "campaign", reason, lambda: self.scheduler.set_paused(True, actor))

    def resume(self, actor: str, role: str, reason: str) -> None:
        self._do("resume", actor, role, "campaign", reason, lambda: self.scheduler.set_paused(False, actor))

    def skip_retailer(self, actor: str, role: str, retailer_id: str, reason: str) -> int:
        return self._do("skip_retailer", actor, role, retailer_id, reason,
                        lambda: self.scheduler.cancel_pending(retailer_id, f"OPS_SKIP:{actor}"))

    def add_dnc(self, actor: str, role: str, retailer_id: str, reason: str) -> None:
        self._do("add_dnc", actor, role, retailer_id, reason,
                 lambda: self.gate.suppress(retailer_id, SuppressReason.RETAILER_REQUEST.value))

    def clear_escalation(self, actor: str, role: str, retailer_id: str, reason: str) -> None:
        """A human has handled the escalation: automated calls may resume (the gate still applies)."""
        self._do("clear_escalation", actor, role, retailer_id, reason,
                 lambda: self.gate.set_open_escalation(retailer_id, False))

    def stock_override(self, actor: str, role: str, distributor_id: str, sku_id: str, max_units: int,
                       reason: str, hours: int = 24) -> None:
        if max_units < 0:
            raise CommandRejected("max_units must be 0 or more")
        from datetime import timedelta
        until = self.clock.now() + timedelta(hours=hours)
        self._do("stock_override", actor, role, f"{distributor_id}/{sku_id}={max_units}", reason,
                 lambda: self.inventory.set_override(distributor_id, sku_id, max_units, reason, until, actor))

    # --- audit ----------------------------------------------------------
    def log(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT at, actor, role, action, target, reason, result, detail "
                                "FROM ops_commands ORDER BY command_id")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def _do(self, action: str, actor: str, role: str, target: str, reason: str, fn: Any) -> Any:
        problem: Optional[str] = None
        if role not in ROLES[action]:
            problem = f"role {role} may not {action}"
        elif not reason.strip():
            problem = "a reason is required"
        elif not actor.strip():
            problem = "an actor is required"
        if problem:
            self._write(action, actor, role, target, reason, "REJECTED", problem)
            raise CommandRejected(problem)
        try:
            out = fn()
        except Exception as e:
            self._write(action, actor, role, target, reason, "FAILED", str(e)[:200])
            raise
        self._write(action, actor, role, target, reason, "OK", "" if out is None else str(out))
        return out

    def _write(self, action: str, actor: str, role: str, target: str, reason: str, result: str, detail: str) -> None:
        self.conn.execute("INSERT INTO ops_commands(at, actor, role, action, target, reason, result, detail) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (self.clock.now().isoformat(), actor, role, action, target, reason, result, detail))
        self.conn.commit()
