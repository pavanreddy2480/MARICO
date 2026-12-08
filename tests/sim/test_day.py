import pytest
from marico.sim.day import run_day


@pytest.mark.asyncio
async def test_full_day_runs_and_respects_rules(tmp_path):
    app, rep = await run_day(tmp_path)
    print(rep.summary())
    assert rep.calls > 5
    assert rep.violations == []
    assert "R001" not in rep.persona_by_retailer      # do-not-call retailers never dialled
    assert rep.orders > 0 and rep.order_value_inr > 0


@pytest.mark.asyncio
async def test_hard_personas_and_three_days(tmp_path):
    import json
    from marico.sim.day import persona_for
    app, rep = await run_day(tmp_path, days=3)
    print(rep.summary())
    assert rep.violations == []
    assert rep.outcomes["ESCALATED"] > 0
    ref = app.data.reference
    for f in (tmp_path / "orders").glob("ORD-*.json"):
        order = json.loads(f.read_text())
        for ln in order["lines"]:
            assert ln["unit_price_inr"] == ref.get_product(ln["sku_id"]).billing_price_inr  # no invented discounts
    seen = {persona_for(r) for r in rep.persona_by_retailer}
    assert {"OVERSIZE", "DISCOUNT", "COMPLAINT"} <= seen
