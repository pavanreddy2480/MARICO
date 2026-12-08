from datetime import datetime, timedelta

import pytest

from marico.contracts import (Clock, InsufficientStock, Inventory, InvalidQuantity, ReferenceData,
                              UnknownSku)
from marico.data import IST, SimClock, build_data


@pytest.fixture
def d():
    return build_data()


def test_protocols(d):
    assert isinstance(d.clock, Clock)
    assert isinstance(d.reference, ReferenceData)
    assert isinstance(d.inventory, Inventory)


def test_clock():
    c = SimClock()
    assert c.now() == datetime(2026, 11, 20, 9, 0, tzinfo=IST)
    c.advance(minutes=10)
    assert c.now().minute == 10
    c.set(datetime(2026, 12, 1, 10, 0))
    assert c.today().day == 1 and c.now().tzinfo is not None


def test_reference(d):
    r = d.reference
    assert len(r.list_retailers()) == 100 and len(r.list_products()) == 20
    r1 = r.get_retailer("R001")
    assert r1.name == "Sharma Traders" and r1.distributor_id == "D001"
    p = r.get_preferences("R001")
    assert p.do_not_call and p.calling_window == ("15:00", "17:00")
    assert p.preferred_brands == ("Set Wet", "Nihar", "Saffola")
    assert sum(r.get_preferences(x.retailer_id).do_not_call for x in r.list_retailers()) == 3
    assert len(r.get_history("R001")) >= 1
    assert r.get_product("P001").billing_price_inr == 176
    with pytest.raises(UnknownSku):
        r.get_product("PXXX")


def test_search(d):
    hits = d.reference.search_products("parachute 500 ml")
    assert hits and hits[0].sku_id == "P001"
    assert d.reference.search_products("parashoot")[0].brand == "Parachute"
    assert d.reference.search_products("") == []


def test_synthetic_tables_loaded(d):
    n = d.conn.execute("SELECT COUNT(*) FROM contact_consent").fetchone()[0]
    assert n == 116
    assert d.conn.execute("SELECT COUNT(*) FROM calling_policy").fetchone()[0] == 1


def test_file_db(tmp_path):
    b = build_data(tmp_path / "x" / "m.sqlite")
    assert len(b.reference.list_retailers()) == 100


def test_level_and_holds(d):
    inv = d.inventory
    lv = inv.level("D001", "P001")
    assert lv.snapshot_units == 134 and lv.available_units == 134 and lv.held_or_reserved_units == 0
    inv.place_hold("C1", "D001", "P001", 30)
    assert inv.level("D001", "P001").available_units == 104
    inv.place_hold("C1", "D001", "P001", 50)  # replaces
    assert inv.level("D001", "P001").available_units == 84
    with pytest.raises(InsufficientStock) as e:
        inv.place_hold("C2", "D001", "P001", 85)
    assert e.value.available == 84
    inv.place_hold("C1", "D001", "P001", 134)  # own hold excluded
    inv.release_hold("C1", "P001")
    assert inv.level("D001", "P001").available_units == 134
    with pytest.raises(InvalidQuantity):
        inv.place_hold("C1", "D001", "P001", -1)
    with pytest.raises(UnknownSku):
        inv.level("D001", "NOPE")


def test_ttl_and_refresh(d):
    inv, clk = d.inventory, d.clock
    inv.place_hold("C1", "D001", "P001", 10)
    clk.advance(500)
    inv.place_hold("C1", "D001", "P001", 10)  # refresh
    clk.advance(500)
    assert inv.level("D001", "P001").available_units == 124
    clk.advance(101)
    assert inv.level("D001", "P001").available_units == 134


def test_commit_firm_and_reset(d):
    inv, clk = d.inventory, d.clock
    inv.place_hold("C1", "D001", "P001", 20)
    inv.place_hold("C1", "D001", "P002", 5)
    inv.commit("C1", "ORD-1")
    clk.advance(5000)  # firm does not expire
    assert inv.level("D001", "P001").available_units == 114
    inv.release_hold("C1")  # does not touch firm
    assert inv.level("D001", "P001").available_units == 114
    inv.reset("RUN-1")
    assert inv.level("D001", "P001").available_units == 134


def test_commit_fails_after_expiry_and_competition(d):
    inv, clk = d.inventory, d.clock
    inv.place_hold("C1", "D001", "P001", 100)
    clk.advance(601)
    inv.place_hold("C2", "D001", "P001", 120)
    with pytest.raises(InsufficientStock):
        inv.commit("C1", "ORD-1")


def test_override(d):
    inv, clk = d.inventory, d.clock
    inv.set_override("D001", "P001", 0, "unavailable", clk.now() + timedelta(hours=1), "ops")
    lv = inv.level("D001", "P001")
    assert lv.available_units == 0 and lv.status == "Out of stock"
    with pytest.raises(InsufficientStock):
        inv.place_hold("C1", "D001", "P001", 1)
    clk.advance(hours=2)
    assert inv.level("D001", "P001").available_units == 134
    inv.set_override("D001", "P001", 10, "cap", clk.now() + timedelta(hours=1), "ops")
    assert inv.level("D001", "P001").available_units == 10
    inv.reset("R")
    assert inv.level("D001", "P001").available_units == 134
