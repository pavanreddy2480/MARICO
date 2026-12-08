"""Load data.xlsx and data/synthetic/*.csv into SQLite."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any, Iterable

import openpyxl

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_WORKBOOK = ROOT / "data.xlsx"
DEFAULT_SYNTHETIC = ROOT / "data" / "synthetic"

SCHEMA = """
CREATE TABLE retailers (retailer_id TEXT PRIMARY KEY, name TEXT, city TEXT, state TEXT,
  language TEXT, outlet_type TEXT, segment TEXT, distributor_id TEXT, contact_id TEXT,
  monthly_sales_inr INTEGER);
CREATE TABLE products (sku_id TEXT PRIMARY KEY, brand TEXT, name TEXT, pack_size TEXT,
  category TEXT, mrp_inr INTEGER, billing_price_inr INTEGER, selling_unit TEXT, moq_units INTEGER);
CREATE TABLE history (retailer_id TEXT, sku_id TEXT, last_order_date TEXT, last_qty INTEGER,
  previous_qty INTEGER, avg_monthly_qty INTEGER, days_since_last_order INTEGER,
  PRIMARY KEY (retailer_id, sku_id));
CREATE TABLE preferences (retailer_id TEXT PRIMARY KEY, window_start TEXT, window_end TEXT,
  language TEXT, preferred_brands TEXT, purchase_frequency_days INTEGER,
  typical_order_value_inr INTEGER, cross_sell_tag TEXT, do_not_call INTEGER);
CREATE TABLE inventory_snapshot (distributor_id TEXT, sku_id TEXT, units INTEGER, status TEXT,
  updated TEXT, PRIMARY KEY (distributor_id, sku_id));
CREATE TABLE call_scenarios (scenario_id TEXT PRIMARY KEY, name TEXT, setup TEXT,
  expected TEXT, pass_criteria TEXT);
CREATE TABLE stock_reservations (call_id TEXT, distributor_id TEXT, sku_id TEXT, qty INTEGER,
  status TEXT, expires_at TEXT, order_id TEXT, PRIMARY KEY (call_id, distributor_id, sku_id));
CREATE TABLE stock_overrides (distributor_id TEXT, sku_id TEXT, max_units INTEGER, reason TEXT,
  expires_at TEXT, by TEXT);
"""


def _rows(wb: Any, sheet: str) -> Iterable[tuple[Any, ...]]:
    it = wb[sheet].iter_rows(values_only=True)
    next(it)  # header
    return [r for r in it if r and r[0] is not None]


def load_workbook_tables(conn: sqlite3.Connection, workbook: Path) -> None:
    wb = openpyxl.load_workbook(workbook, read_only=True, data_only=True)
    conn.executemany("INSERT INTO retailers VALUES (?,?,?,?,?,?,?,?,?,?)",
                     [tuple(r[:10]) for r in _rows(wb, "Retailer_Master")])
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?)",
                     [tuple(r[:9]) for r in _rows(wb, "Product_Master")])
    conn.executemany(
        "INSERT INTO history VALUES (?,?,?,?,?,?,?)",
        [(r[1], r[2], str(r[3])[:10], r[4], r[5], r[6], r[7]) for r in _rows(wb, "Purchase_History")])
    prefs = []
    for r in _rows(wb, "Retailer_Preferences"):
        start, end = str(r[1]).replace(" ", "").split("-")
        prefs.append((r[0], start, end, r[2], r[3], r[4], r[5], r[6],
                      1 if str(r[7]).strip().lower() == "yes" else 0))
    conn.executemany("INSERT INTO preferences VALUES (?,?,?,?,?,?,?,?,?)", prefs)
    conn.executemany("INSERT INTO inventory_snapshot VALUES (?,?,?,?,?)",
                     [(r[0], r[1], r[2], r[3], str(r[4])[:10]) for r in _rows(wb, "Distributor_Inventory")])
    conn.executemany("INSERT INTO call_scenarios VALUES (?,?,?,?,?)",
                     [tuple(r[:5]) for r in _rows(wb, "Call_Scenarios")])


def load_synthetic_csvs(conn: sqlite3.Connection, folder: Path) -> list[str]:
    """One TEXT-column table per CSV, named after the file. Returns table names."""
    names: list[str] = []
    for path in sorted(folder.glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader)
            cols = ", ".join(f'"{h}" TEXT' for h in header)
            conn.execute(f'CREATE TABLE "{path.stem}" ({cols})')
            marks = ",".join("?" * len(header))
            conn.executemany(f'INSERT INTO "{path.stem}" VALUES ({marks})', list(reader))
        names.append(path.stem)
    return names


def init_db(conn: sqlite3.Connection, workbook: Path = DEFAULT_WORKBOOK,
            synthetic: Path = DEFAULT_SYNTHETIC) -> None:
    conn.executescript(SCHEMA)
    load_workbook_tables(conn, workbook)
    if synthetic.is_dir():
        load_synthetic_csvs(conn, synthetic)
    conn.commit()
