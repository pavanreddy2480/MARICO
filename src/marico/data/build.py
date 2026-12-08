"""Factory for the data layer."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from marico.data.clock import SimClock
from marico.data.inventory import SqliteInventory
from marico.data.loader import DEFAULT_SYNTHETIC, DEFAULT_WORKBOOK, init_db
from marico.data.reference import SqliteReferenceData


@dataclass
class DataBundle:
    clock: SimClock
    reference: SqliteReferenceData
    inventory: SqliteInventory
    conn: sqlite3.Connection   # shared connection, for modules that add their own tables


def build_data(db_path: Optional[Union[str, Path]] = None, clock: Optional[SimClock] = None,
               workbook: Path = DEFAULT_WORKBOOK, synthetic: Path = DEFAULT_SYNTHETIC) -> DataBundle:
    """In-memory DB when db_path is None; otherwise a file (rebuilt from the workbook each time)."""
    if db_path is not None:
        p = Path(db_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.unlink(missing_ok=True)
    conn = sqlite3.connect(":memory:" if db_path is None else str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if db_path is not None:
        conn.execute("PRAGMA journal_mode=WAL")
    init_db(conn, workbook, synthetic)
    clk = clock or SimClock()
    return DataBundle(clk, SqliteReferenceData(conn), SqliteInventory(conn, clk), conn)
