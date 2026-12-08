"""SQLite-backed ProfileStore and FollowUpStore."""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional, Sequence

from marico.contracts import CallId, FollowUpKind, ProfileUpdate, RetailerId


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _Db:
    def __init__(self, path: str, schema: str) -> None:
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(schema)


_PROFILE_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile(
  retailer_id TEXT, field TEXT, value TEXT, confidence REAL, by TEXT,
  source_call_id TEXT, updated_at TEXT, PRIMARY KEY(retailer_id, field));
CREATE TABLE IF NOT EXISTS profile_log(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, retailer_id TEXT, field TEXT, old TEXT, new TEXT,
  confidence REAL, by TEXT, source_call_id TEXT, changed_at TEXT);
"""


class SqliteProfileStore:
    def __init__(self, path: str = ":memory:", min_confidence: float = 0.7,
                 now: Callable[[], datetime] = _utcnow) -> None:
        self._db = _Db(path, _PROFILE_SCHEMA)
        self.min_confidence = min_confidence
        self._now = now

    @staticmethod
    def allowed_field(field: str) -> bool:
        return field == "notes" or (field.startswith("preferences.") and len(field) > len("preferences."))

    def get(self, retailer_id: RetailerId) -> Mapping[str, Any]:
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT field, value FROM profile WHERE retailer_id=?", (retailer_id,)).fetchall()
        return {r["field"]: r["value"] for r in rows}

    def apply(self, u: ProfileUpdate) -> bool:
        if not self.allowed_field(u.field) or u.by not in ("LLM", "HUMAN"):
            return False
        if u.by == "LLM" and u.confidence < self.min_confidence:
            return False
        with self._db.lock, self._db.conn:
            cur = self._db.conn.execute(
                "SELECT value, by FROM profile WHERE retailer_id=? AND field=?",
                (u.retailer_id, u.field)).fetchone()
            if cur is not None and cur["by"] == "HUMAN" and u.by == "LLM":
                return False
            ts = self._now().isoformat()
            self._db.conn.execute(
                "INSERT OR REPLACE INTO profile VALUES(?,?,?,?,?,?,?)",
                (u.retailer_id, u.field, u.value, u.confidence, u.by, u.source_call_id, ts))
            self._db.conn.execute(
                "INSERT INTO profile_log(retailer_id,field,old,new,confidence,by,source_call_id,changed_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (u.retailer_id, u.field, cur["value"] if cur else None, u.value,
                 u.confidence, u.by, u.source_call_id, ts))
        return True

    def change_log(self, retailer_id: RetailerId) -> Sequence[Mapping[str, Any]]:
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT * FROM profile_log WHERE retailer_id=? ORDER BY seq", (retailer_id,)).fetchall()
        return [dict(r) for r in rows]


_FOLLOWUP_SCHEMA = """
CREATE TABLE IF NOT EXISTS follow_up(
  follow_up_id TEXT PRIMARY KEY, kind TEXT, retailer_id TEXT, call_id TEXT, text TEXT,
  due_at TEXT, status TEXT, created_at TEXT);
"""


class SqliteFollowUpStore:
    def __init__(self, path: str = ":memory:", now: Callable[[], datetime] = _utcnow) -> None:
        self._db = _Db(path, _FOLLOWUP_SCHEMA)
        self._now = now

    def create(self, kind: FollowUpKind, retailer_id: RetailerId, call_id: CallId, text: str,
               due_at: Optional[datetime] = None) -> str:
        fid = f"FU-{uuid.uuid4().hex[:12]}"
        with self._db.lock, self._db.conn:
            self._db.conn.execute(
                "INSERT INTO follow_up VALUES(?,?,?,?,?,?,?,?)",
                (fid, kind.value, retailer_id, call_id, text,
                 due_at.isoformat() if due_at else None, "OPEN", self._now().isoformat()))
        return fid

    def open_items(self, retailer_id: RetailerId) -> Sequence[Mapping[str, Any]]:
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT * FROM follow_up WHERE retailer_id=? AND status='OPEN' ORDER BY created_at, rowid",
                (retailer_id,)).fetchall()
        return [dict(r) for r in rows]

    def close(self, follow_up_id: str) -> None:
        with self._db.lock, self._db.conn:
            self._db.conn.execute("UPDATE follow_up SET status='DONE' WHERE follow_up_id=?",
                                  (follow_up_id,))
