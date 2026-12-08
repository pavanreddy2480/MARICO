import pytest
from marico.dashboard import build_dashboard, collect
from marico.sim.day import run_day


@pytest.mark.asyncio
async def test_dashboard_from_a_simulated_day(tmp_path):
    app, rep = await run_day(tmp_path)
    d = collect(tmp_path, app.data.conn)
    assert d["kpi"]["orders"] == rep.orders and d["kpi"]["order_value_inr"] == rep.order_value_inr
    assert d["kpi"]["calls_answered"] == sum(1 for c in d["calls"])
    path = build_dashboard(tmp_path, app.data.conn)
    html = path.read_text(encoding="utf-8")
    assert "Human inbox" in html and "Sai Kirana" in html or "Outcomes" in html
    assert f'₹{rep.order_value_inr:,}' in html
    assert "ALLOW" in html            # compliance audit counts shown


def test_dashboard_empty_dir(tmp_path):
    assert "No data yet" in build_dashboard(tmp_path).read_text(encoding="utf-8")
