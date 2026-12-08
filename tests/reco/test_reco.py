import time
from datetime import date, datetime

from marico.contracts import (
    CallClass, Event, HistoryLine, Product, RecoAnswer, RecoContext, RecoItem, RecoKind,
    RecoRequest, Retailer, RetailerPreferences, StockLevel,
)
from marico.reco import GuardedRecommendationService, RulesEngine

NOW = datetime(2026, 11, 20, 10, 0)


def prod(sku, brand, price, cat="Oil", moq=1, name=None):
    return Product(sku, brand, name or sku, "100g", cat, price, price, "piece", moq)


def stock(sku, units):
    return StockLevel("D1", sku, units, 0, units, "Available" if units else "Out of stock", date(2026, 11, 20))


def hist(sku, last, days, avg):
    return HistoryLine("R043", sku, date(2026, 10, 1), last, last, avg, days)


def make_ctx(tag="No clear opportunity", cart=None, offered=None, extra_products=(), extra_stock=None):
    products = {p.sku_id: p for p in [
        prod("P019", "Saffola", 180), prod("P016", "Parachute", 76), prod("P017", "Nihar", 76),
        prod("P013", "Livon", 84), prod("P006", "Saffola", 300), prod("P007", "Saffola", 900),
        *extra_products]}
    st = {"P019": 124, "P016": 17, "P017": 15, "P013": 168, "P006": 50, "P007": 0}
    st.update(extra_stock or {})
    return RecoContext(
        retailer=Retailer("R043", "Sai Kirana Store", "Delhi", "Delhi", "Hindi", "Kirana", "A", "D1", "c", 50000),
        preferences=RetailerPreferences("R043", ("15:00", "17:00"), ("Saffola", "Nihar", "Parachute"),
                                        30, 10512, tag, False),
        history=[hist("P019", 10, 44, 17), hist("P016", 11, 36, 19), hist("P017", 31, 32, 25),
                 hist("P013", 33, 31, 31)],
        products=products, stock={k: stock(k, v) for k, v in st.items()}, now=NOW,
        call_class=CallClass.SERVICE, cart=cart or {}, already_offered=offered or {})


REQ = RecoRequest("R043", "RUN-1", kinds=(RecoKind.REPLENISH,))


def test_worked_example_r043():
    items = RulesEngine().recommend(make_ctx(), REQ)
    assert [(i.sku_id, i.suggested_qty) for i in items] == [
        ("P019", 15), ("P016", 17), ("P017", 15), ("P013", 32)]
    ctx = make_ctx()
    total = sum(i.suggested_qty * ctx.products[i.sku_id].billing_price_inr for i in items)
    assert total == 7820 <= 12614
    assert items[0].reason_code == "PREFERRED_BRAND" and items[3].reason_code == "DUE_BY_HISTORY"


def test_engine_is_pure_and_deterministic():
    ctx = make_ctx()
    assert RulesEngine().recommend(ctx, REQ) == RulesEngine().recommend(ctx, REQ)


def test_not_due_excluded():
    ctx = make_ctx()
    ctx = RecoContext(**{**ctx.__dict__, "history": [hist("P019", 10, 5, 17)]})
    assert RulesEngine().recommend(ctx, REQ) == ()


def test_budget_trims_last_item():
    ctx = make_ctx()
    prefs = RetailerPreferences("R043", ("15:00", "17:00"), ("Saffola",), 30, 4000, "x", False)
    ctx = RecoContext(**{**ctx.__dict__, "preferences": prefs})
    items = RulesEngine().recommend(ctx, REQ)
    total = sum(i.suggested_qty * ctx.products[i.sku_id].billing_price_inr for i in items)
    assert total <= 4800 and items[0].sku_id == "P019" and len(items) >= 2


def test_max_items_and_cart_and_declined():
    ctx = make_ctx(cart={"P019": 5}, offered={"P016": RecoAnswer.DECLINED})
    skus = [i.sku_id for i in RulesEngine().recommend(ctx, REQ)]
    assert skus == ["P017", "P013"]
    two = RecoRequest("R043", "RUN-1", kinds=(RecoKind.REPLENISH,), max_items=2)
    assert len(RulesEngine().recommend(make_ctx(), two)) == 2


def test_cross_sell_from_tag_skips_out_of_stock():
    ctx = make_ctx(tag="Saffola Gold replenishment")
    items = RulesEngine().recommend(ctx, RecoRequest("R043", "RUN-1"))
    cross = [i for i in items if i.kind == RecoKind.CROSS_SELL]
    assert len(cross) == 1 and cross[0].sku_id == "P006" and cross[0].suggested_qty == 2
    assert items[-1] is not None and items[-1].sku_id == "P006"


def test_trade_up_is_upsell():
    ctx = make_ctx(tag="Parachute 200 ml to 500 ml trade-up",
                   extra_products=[prod("P001", "Parachute", 400)], extra_stock={"P001": 9})
    items = RulesEngine().recommend(ctx, RecoRequest("R043", "RUN-1", kinds=(RecoKind.UPSELL,)))
    assert [(i.sku_id, i.kind, i.reason_code) for i in items] == [("P001", RecoKind.UPSELL, "TRADE_UP")]


def test_alternatives_same_brand_first_in_stock_only():
    ctx = make_ctx()
    alts = RulesEngine().alternatives(ctx, "P019", 3)
    assert [a.sku_id for a in alts][0] == "P006"  # same brand, in stock
    assert "P007" not in [a.sku_id for a in alts] and "P019" not in [a.sku_id for a in alts]
    assert all(a.reason_code == "STOCK_ALTERNATIVE" for a in alts)


# ---- service ---------------------------------------------------------------
class BadEngine:
    name, version = "bad", "0"

    def recommend(self, ctx, request):
        return [RecoItem("P007", RecoKind.REPLENISH, 1, 9999, "X", "out of stock"),
                RecoItem("NOPE", RecoKind.REPLENISH, 2, 5, "X", "unknown"),
                RecoItem("P016", RecoKind.REPLENISH, 3, 500, "X", "huge"),
                RecoItem("P016", RecoKind.REPLENISH, 4, 5, "X", "dup"),
                RecoItem("P019", RecoKind.REPLENISH, 5, 3, "X", "in cart"),
                RecoItem("P006", RecoKind.CROSS_SELL, 6, 2, "X", "extra1"),
                RecoItem("P013", RecoKind.UPSELL, 7, 2, "X", "extra2")]

    def alternatives(self, ctx, sku_id, limit=3):
        return []


class SlowEngine(BadEngine):
    name = "slow"

    def recommend(self, ctx, request):
        time.sleep(0.3)
        return []


class Sink:
    def __init__(self):
        self.events: list[Event] = []

    def emit(self, event):
        self.events.append(event)


def svc(ctx=None, **kw):
    ctx = ctx or make_ctx(cart={"P019": 1})
    return GuardedRecommendationService(lambda r: ctx, lambda r, c: ctx, **kw), ctx


def test_guard_corrects_bad_engine():
    s, _ = svc(engines={"bad": BadEngine()}, active="bad")
    res = s.recommend(RecoRequest("R043", "RUN-1"))
    assert [i.sku_id for i in res.items] == ["P016"]  # cart non-empty: replenish is the one extra
    assert res.items[0].suggested_qty == 17 and res.stock_available["P016"] == 17
    assert res.unit_price_inr["P016"] == 76
    assert {"STOCK_CAP", "UNKNOWN_SKU", "NO_DUPLICATES", "NOT_IN_CART",
            "MAX_ONE_UNPROMPTED_EXTRA"} <= set(res.constraints_applied)
    assert [i.rank for i in res.items] == [1] and res.engine_name == "bad"


def test_swap_engine_by_name():
    s, _ = svc(engines={"bad": BadEngine()})
    assert s.recommend(RecoRequest("R043", "RUN-1")).engine_name == "rules"
    s.set_active_engine("bad")
    assert s.recommend(RecoRequest("R043", "RUN-1")).engine_name == "bad"


def test_slow_engine_falls_back_within_budget():
    sink = Sink()
    s, _ = svc(engines={"slow": SlowEngine()}, active="slow", event_sink=sink)
    t = time.perf_counter()
    res = s.recommend(RecoRequest("R043", "RUN-1"))
    assert time.perf_counter() - t < 0.2
    assert res.fallback_used and res.engine_name == "rules" and res.items
    assert sink.events[0].event_type == "reco.offered" and sink.events[0].payload["fallback"] is True


def test_shadow_never_changes_served_result():
    sink = Sink()
    plain, _ = svc()
    s, _ = svc(engines={"bad": BadEngine()}, shadow=["bad"], event_sink=sink)
    a, b = plain.recommend(RecoRequest("R043", "RUN-1")), s.recommend(RecoRequest("R043", "RUN-1"))
    for f in s.shadow_futures:
        f.result(timeout=2)
    assert a.items == b.items and b.engine_name == "rules"
    assert "reco.shadow" in [e.event_type for e in sink.events]


def test_alternatives_and_feedback():
    sink = Sink()
    s, _ = svc(event_sink=sink)
    res = s.alternatives("R043", "P007")
    assert res.items and all(i.sku_id != "P007" for i in res.items)
    s.feedback("r1", "P016", RecoAnswer.DECLINED)
    assert sink.events[-1].event_type == "reco.responded"
