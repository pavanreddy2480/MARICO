"""Simple, read-only, eventually consistent dashboard (doc 09).

Reads only files the system already writes (call results, order JSON, events) and optionally the
SQLite connection for compliance and task counts. Writes one self-contained dashboard.html with
an auto-refresh. It never touches a live call.

    python -m marico.dashboard out/sim            # file data only
    build_dashboard(out_dir, conn=app.data.conn)  # plus compliance and task counts
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from html import escape
from pathlib import Path
from typing import Any, Optional

REFRESH_SECONDS = 10


def _jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def collect(out_dir: str | Path, conn: Optional[sqlite3.Connection] = None) -> dict[str, Any]:
    root = Path(out_dir)
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(root.glob("calls/**/result.json"))]
    orders = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(root.glob("orders/ORD-*.json"))]
    events: list[dict[str, Any]] = []
    for p in sorted(root.glob("events/**/events.jsonl")):
        events += _jsonl(p)
    names: dict[str, str] = {}
    audit: Counter[str] = Counter()
    tasks: Counter[str] = Counter()
    if conn is not None:
        names = {r[0]: r[1] for r in conn.execute("SELECT retailer_id, name FROM retailers")}
        for r in conn.execute("SELECT decision, reason_code, COUNT(*) FROM compliance_audit GROUP BY 1, 2"):
            audit[f"{r[0]} / {r[1]}"] = r[2]
        for r in conn.execute("SELECT status, COUNT(*) FROM call_tasks GROUP BY 1"):
            tasks[r[0]] = r[1]
    ops: list[dict[str, Any]] = []
    if conn is not None:
        try:
            cur = conn.execute("SELECT at, actor, role, action, target, reason, result FROM ops_commands "
                               "ORDER BY command_id DESC LIMIT 20")
            ops = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
        except sqlite3.OperationalError:
            pass
    answered = [c for c in calls]
    value = sum(int(o.get("order_value_inr", 0)) for o in orders)
    sku_units: Counter[str] = Counter()
    for o in orders:
        for ln in o.get("lines", []):
            sku_units[f'{ln["sku_id"]} {ln["product_name"]} {ln["pack_size"]}'] += int(ln["qty_units"])
    inbox = [c for c in calls if c.get("has_escalation") or c.get("has_complaint") or c.get("has_callback")]
    last = max([e.get("occurred_at", "") for e in events] + [c.get("scheduled_at", "") for c in calls] + [""])
    return {
        "ops": ops, "calls": calls, "orders": orders, "names": names, "audit": audit, "tasks": tasks,
        "kpi": {
            "calls_answered": len(answered), "orders": len(orders), "order_value_inr": value,
            "conversion": (len(orders) / len(answered)) if answered else 0.0,
            "avg_order_inr": (value / len(orders)) if orders else 0.0,
            "escalations": sum(1 for c in calls if c.get("has_escalation")),
            "callbacks": sum(1 for c in calls if c.get("has_callback")),
            "complaints": sum(1 for c in calls if c.get("has_complaint")),
            "insights": sum(1 for c in calls if c.get("has_insight")),
        },
        "outcomes": Counter(c["outcome"] for c in calls), "languages": Counter(c.get("language", "?") for c in calls),
        "sku_units": sku_units, "inbox": inbox, "last_event": last, "n_events": len(events),
    }


def _bars(counter: Counter[str], unit: str = "") -> str:
    if not counter:
        return '<p class="muted">No data yet.</p>'
    top = max(counter.values())
    rows = []
    for k, v in counter.most_common():
        w = max(2, round(100 * v / top))
        rows.append(f'<div class="row" title="{escape(k)}: {v}{unit}"><span class="lbl">{escape(k)}</span>'
                    f'<span class="track"><span class="bar" style="width:{w}%"></span></span>'
                    f'<span class="val">{v}</span></div>')
    return "".join(rows)


def _table(head: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return '<p class="muted">Nothing here.</p>'
    th = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


CSS = """
:root{--bg:#fff;--card:#f6f7f9;--ink:#1d2330;--mute:#5d6678;--line:#dfe3ea;--bar:#2a6fdb}
@media (prefers-color-scheme:dark){:root{--bg:#14171f;--card:#1c202b;--ink:#e8ebf2;--mute:#a0a8ba;--line:#2c3140;--bar:#6aa3ff}}
body{margin:0;padding:24px;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:0 0 10px}.muted{color:var(--mute)}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));margin-top:16px}
.tiles{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-top:16px}
.tile,.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.tile .n{font-size:26px;font-weight:600}.tile .t{color:var(--mute);font-size:12px}
.wide{grid-column:1/-1}
.row{display:grid;grid-template-columns:minmax(120px,40%) 1fr 36px;gap:8px;align-items:center;margin:4px 0}
.lbl{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.val{text-align:right}
.track{background:var(--line);height:10px;border-radius:4px;overflow:hidden}.bar{display:block;height:10px;background:var(--bar);border-radius:0 4px 4px 0}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--line)}
th{color:var(--mute);font-weight:600}
"""


def render(d: dict[str, Any]) -> str:
    k, names = d["kpi"], d["names"]
    nm = lambda rid: f"{rid} {names.get(rid, '')}".strip()
    tiles = [("Calls answered", k["calls_answered"]), ("Orders", k["orders"]),
             ("Order value", f'₹{k["order_value_inr"]:,}'), ("Conversion", f'{100 * k["conversion"]:.0f}%'),
             ("Avg order", f'₹{k["avg_order_inr"]:,.0f}'), ("Escalations", k["escalations"]),
             ("Callbacks", k["callbacks"]), ("Complaints", k["complaints"])]
    tile_html = "".join(f'<div class="tile"><div class="n">{escape(str(v))}</div><div class="t">{escape(t)}</div></div>'
                        for t, v in tiles)
    inbox = _table(["Retailer", "Why", "Outcome", "Language", "Scheduled"],
                   [[nm(c["retailer_id"]), ", ".join(x for x, f in (("escalation", "has_escalation"), ("complaint", "has_complaint"),
                                                                   ("callback", "has_callback")) if c.get(f)),
                     c["outcome"], c.get("language", ""), c.get("scheduled_at", "")[:16].replace("T", " ")]
                    for c in d["inbox"]])
    orders = _table(["Order", "Retailer", "Lines", "Value (₹)", "Confirmed"],
                    [[o["order_id"], nm(o["retailer_id"]), len(o["lines"]), f'{o["order_value_inr"]:,}',
                      o["confirmed_at"][:16].replace("T", " ")] for o in d["orders"]])
    comp = _bars(d["audit"]) if d["audit"] else '<p class="muted">Connect the database to see compliance checks.</p>'
    tasks = _bars(d["tasks"]) if d["tasks"] else '<p class="muted">Connect the database to see task counts.</p>'
    opslog = _table(["When", "Who", "Role", "Action", "Target", "Reason", "Result"],
                    [[o["at"][:16].replace("T", " "), o["actor"], o["role"], o["action"], o["target"], o["reason"],
                      o["result"]] for o in d.get("ops", [])])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{REFRESH_SECONDS}"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Marico calling: operations</title><style>{CSS}</style></head><body>
<h1>Marico calling: operations</h1>
<div class="muted">Read-only and eventually consistent. Latest activity: {escape(d["last_event"] or "none yet")}
 ({d["n_events"]} events). Refreshes every {REFRESH_SECONDS} s.</div>
<div class="tiles">{tile_html}</div>
<div class="grid">
<div class="card wide"><h2>Human inbox</h2>{inbox}</div>
<div class="card"><h2>Outcomes</h2>{_bars(d["outcomes"])}</div>
<div class="card"><h2>Languages</h2>{_bars(d["languages"])}</div>
<div class="card"><h2>Units ordered by product</h2>{_bars(d["sku_units"])}</div>
<div class="card"><h2>Compliance checks</h2>{comp}</div>
<div class="card"><h2>Task status</h2>{tasks}</div>
</div>
<div class="card" style="margin-top:16px"><h2>Orders</h2>{orders}</div>
<div class="card" style="margin-top:16px"><h2>Operator actions (latest 20)</h2>{opslog}</div>
</body></html>"""


def build_dashboard(out_dir: str | Path, conn: Optional[sqlite3.Connection] = None,
                    target: Optional[str | Path] = None) -> Path:
    html = render(collect(out_dir, conn))
    path = Path(target) if target else Path(out_dir) / "dashboard.html"
    path.write_text(html, encoding="utf-8")
    return path


if __name__ == "__main__":
    print(build_dashboard(sys.argv[1] if len(sys.argv) > 1 else "out/sim"))
