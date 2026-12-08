"""Fixtures are bound to real data, and every scenario is achievable on the real modules."""
import json
import pytest
from marico.app import build_app
from marico.contracts import CallContext
from marico.data import build_data
from marico.harness.reference import ReferencePathLLM
from marico.harness.runner import default_task, run_scenario
from marico.harness.scenarios import SCENARIOS, SURPRISE_IDS


def test_all_19_present_and_surprise_ids_exist():
    ids = [s.scenario_id for s in SCENARIOS]
    assert ids == [f"CS{n:02d}" for n in range(1, 20)]
    assert set(SURPRISE_IDS) <= set(ids)


def test_fixture_facts_match_data():
    d = build_data()
    r = d.reference.get_retailer("R043")
    assert not d.reference.get_preferences("R043").do_not_call and r.language == "Hindi"
    lvl = lambda s: d.inventory.level(r.distributor_id, s).available_units
    assert lvl("P001") >= 50 and lvl("P007") == 0 and lvl("P003") == 13 and lvl("P008") >= 6
    assert d.reference.get_product("P001").billing_price_inr == 176
    assert len(d.reference.search_products("nariyal tel")) > 1


@pytest.mark.asyncio
@pytest.mark.parametrize("sc", SCENARIOS, ids=lambda s: s.scenario_id)
async def test_scenario_passes_on_real_modules(sc, tmp_path):
    llm = ReferencePathLLM(sc.path)
    app = build_app(llm, out_dir=tmp_path)

    def lookup(order_id):
        o = json.loads((tmp_path / "orders" / f"{order_id}.json").read_text())
        return {ln["sku_id"]: ln["qty_units"] for ln in o["lines"]}

    rep = await run_scenario(app.agent, sc, lambda s: default_task(s, app.data.clock.now()), lookup)
    app.close()
    assert rep.passed, rep.failures
    assert llm.finished, f"{sc.scenario_id}: {len(sc.path) - llm.i} reference steps unused"
    if sc.scenario_id in ("CS15", "CS16"):
        assert app.gate.is_suppressed("R043")


@pytest.mark.asyncio
async def test_cs03_alternative_is_offered_by_the_system(tmp_path):
    sc = next(s for s in SCENARIOS if s.scenario_id == "CS03")
    app = build_app(ReferencePathLLM(sc.path), out_dir=tmp_path)
    rep = await run_scenario(app.agent, sc, lambda s: default_task(s, app.data.clock.now()))
    app.close()
    alt = next(t for t in rep.tool_log if t["name"] == "check_stock")["data"]["alternatives"]
    assert "P008" in [a["sku_id"] for a in alt], alt
