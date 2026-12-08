"""Generate the synthetic data the workbook does not contain.

Usage:
    python -I generate.py --workbook ../../../data.xlsx --out ../../../data/synthetic

Rules (see docs/14-synthetic-data.md):
  * The workbook is NEVER changed. Everything here is additional.
  * Deterministic: the same workbook + seed + as_of gives byte-identical files.
  * Every row has origin = SYNTHETIC_GENERATED (or SYNTHETIC_HANDWRITTEN for lists written by hand).
  * Needs only openpyxl and the standard library.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl

GENERATOR_VERSION = "1.0.0"
GEN = "SYNTHETIC_GENERATED"
HAND = "SYNTHETIC_HANDWRITTEN"


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def read_sheet(wb, name):
    ws = wb[name]
    rows = [r for r in ws.iter_rows(values_only=True)]
    header = rows[0]
    out = []
    for r in rows[1:]:
        if all(v is None for v in r):
            continue
        out.append(dict(zip(header, r)))
    return out


def contact_hash(contact_id: str) -> str:
    return hashlib.sha256(("marico-demo:" + contact_id).encode()).hexdigest()[:16]


def write_csv(path: Path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})
    return len(rows)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ----------------------------------------------------------------------------
# due list (same rule as the planner: retailer-level due ratio >= 0.8)
# ----------------------------------------------------------------------------
def due_retailers(history, prefs):
    min_days = defaultdict(lambda: 10 ** 6)
    for h in history:
        min_days[h["Retailer_ID"]] = min(min_days[h["Retailer_ID"]], h["Days_Since_Last_Order"])
    freq = {p["Retailer_ID"]: p["Purchase_Frequency_Days"] for p in prefs}
    return sorted(r for r in min_days if min_days[r] / freq[r] >= 0.8)


# ----------------------------------------------------------------------------
# generators
# ----------------------------------------------------------------------------
def gen_consent_and_dnd(rng, retailers, prefs, due, as_of):
    dnc = {p["Retailer_ID"] for p in prefs if p["Do_Not_Call_Flag"] == "Yes"}
    rid_to_contact = {r["Retailer_ID"]: r["Synthetic_Contact_ID"] for r in retailers}
    ids = [r["Retailer_ID"] for r in retailers]

    # --- DND registry: ~10% DND; guarantee test coverage among due retailers
    dnd = set(rng.sample(ids, k=10))
    due_ok = [r for r in due if r not in dnc]
    forced = rng.sample(due_ok, k=min(4, len(due_ok)))          # SERVICE allowed, PROMOTIONAL blocked
    dnd |= set(forced)
    # --- no registry record at all (REGISTRY_UNKNOWN test): 2 retailers not on the DNC list
    unknown_pool = [r for r in due_ok if r not in forced]
    unknown = set(rng.sample(unknown_pool, k=min(2, len(unknown_pool))))
    # --- promotional consent for ~15%, and for one forced-DND retailer (DND + consent => allowed)
    promo = set(rng.sample(ids, k=15)) | {forced[0]} if forced else set(rng.sample(ids, k=15))

    consent, dnd_rows = [], []
    n = 0
    for rid in ids:
        n += 1
        if rid in dnc:
            granted = date(2026, 1, 1) + timedelta(days=rng.randint(0, 270))
            withdrawn = as_of - timedelta(days=rng.randint(5, 60))
            consent.append(dict(consent_id=f"CON-{n:04d}", retailer_id=rid, purpose="ORDER_CALLS",
                                status="WITHDRAWN", evidence="SYNTHETIC-TRADE-RECORD",
                                granted_at=granted.isoformat(), withdrawn_at=withdrawn.isoformat(),
                                source="ASSUMED_SYNTHETIC", origin=GEN))
        else:
            granted = date(2026, 1, 1) + timedelta(days=rng.randint(0, 270))
            consent.append(dict(consent_id=f"CON-{n:04d}", retailer_id=rid, purpose="ORDER_CALLS",
                                status="GRANTED", evidence="SYNTHETIC-TRADE-RECORD",
                                granted_at=granted.isoformat(), withdrawn_at="",
                                source="ASSUMED_SYNTHETIC", origin=GEN))
        if rid in promo and rid not in dnc:
            n += 1
            granted = date(2026, 3, 1) + timedelta(days=rng.randint(0, 200))
            consent.append(dict(consent_id=f"CON-{n:04d}", retailer_id=rid, purpose="PROMOTIONAL",
                                status="GRANTED", evidence="SYNTHETIC-OPT-IN-FORM",
                                granted_at=granted.isoformat(), withdrawn_at="",
                                source="ASSUMED_SYNTHETIC", origin=GEN))
        if rid in unknown:
            continue
        dnd_rows.append(dict(contact_hash=contact_hash(rid_to_contact[rid]), retailer_id=rid,
                             status="DND" if rid in dnd else "NOT_DND",
                             categories="PROMOTIONAL" if rid in dnd else "",
                             checked_at=datetime.combine(as_of, datetime.min.time()).isoformat(),
                             origin=GEN))
    return consent, dnd_rows, dict(dnd=sorted(dnd), forced_due_dnd=sorted(forced),
                                   registry_unknown=sorted(unknown), promo_consent=sorted(promo))


def gen_holidays():
    rows = [
        ("2026-12-25", "NATIONAL", "", "Christmas"),
        ("2027-01-26", "NATIONAL", "", "Republic Day"),
    ]
    return [dict(date=d, scope=s, state=st, name=n, no_call="true", origin=HAND) for d, s, st, n in rows]


def gen_policy(as_of):
    return [dict(policy_id="POL-0001", effective_from=as_of.isoformat(), window_start="09:00",
                 window_end="21:00", timezone="Asia/Kolkata", max_attempts_per_day=3,
                 max_attempts_per_week=6, min_gap_minutes=60, registry_scrub_classes="PROMOTIONAL",
                 registry_max_age_days=7, basket_budget_factor=1.2, origin=HAND)]


def gen_cross_sell_map():
    rows = [
        ("Saffola Gold replenishment", "P006|P007", "CROSS_SELL", ""),
        ("Parachute 200 ml to 500 ml trade-up", "P001", "UPSELL", "from P002"),
        ("Livon / Set Wet personal care cross-sell", "P012|P013|P014|P015", "CROSS_SELL", ""),
        ("Saffola Oats cross-sell", "P009|P010|P011", "CROSS_SELL", ""),
        ("No clear opportunity", "", "NONE", ""),
    ]
    return [dict(tag=t, sku_ids=s, kind=k, note=n, trial_qty=2, origin=HAND) for t, s, k, n in rows]


def gen_product_aliases():
    """Colloquial names. UNVERIFIED: must be reviewed by native speakers before real use."""
    rows = []

    def add(alias, lang, typ, match, note=""):
        rows.append(dict(alias=alias, language=lang, applies_to=typ, match_value=match,
                         ambiguous="true" if ("|" in match or typ in ("PACK", "CATEGORY", "CATEGORY_NAME", "BRAND")) else "false",
                         verified="false", note=note, origin=HAND))

    # brands (Latin script spellings people may use)
    for a, b in [("parachute", "Parachute"), ("parashoot", "Parachute"), ("parachoot", "Parachute"),
                 ("saffola", "Saffola"), ("safola", "Saffola"), ("saffolla", "Saffola"),
                 ("livon", "Livon"), ("leevon", "Livon"), ("set wet", "Set Wet"), ("setwet", "Set Wet"),
                 ("nihar", "Nihar"), ("nihaar", "Nihar")]:
        add(a, "Any", "BRAND", b)
    # generic words that match several brands (ambiguity on purpose, CS12)
    add("nariyal tel", "Hindi", "CATEGORY", "Coconut oil", "matches Parachute and Nihar")
    add("coconut oil", "English", "CATEGORY", "Coconut oil", "matches Parachute and Nihar")
    add("khane ka tel", "Hindi", "CATEGORY", "Edible oil", "edible oil; Saffola in this catalogue")
    add("gel", "Any", "SKU", "P014", "Set Wet Hair Gel")
    add("deo", "Any", "SKU", "P015", "Set Wet Deodorant")
    add("oats", "Any", "CATEGORY_NAME", "Saffola Oats", "P009, P010, P011")
    # pack words
    for a, m in [("chhota", "40 g|50 ml|100 g|100 ml|200 ml"), ("small", "40 g|50 ml|100 g|100 ml|200 ml"),
                 ("bada", "1 kg|1 litre|5 litre"), ("big", "1 kg|1 litre|5 litre"),
                 ("aadha litre", "500 ml"), ("half litre", "500 ml"), ("500", "500 ml|500 g"),
                 ("do sau", "200 ml"), ("200", "200 ml"), ("ek litre", "1 litre"), ("1 litre", "1 litre"),
                 ("paanch litre", "5 litre"), ("5 litre", "5 litre"), ("ek kilo", "1 kg"), ("1 kg", "1 kg"),
                 ("sachet", "40 g"), ("pouch", "40 g")]:
        add(a, "Hindi" if a.split()[0] in {"chhota", "bada", "aadha", "do", "ek", "paanch"} else "Any", "PACK", m,
            "pack words are ambiguous without a brand" if "|" in m else "")
    return rows


def gen_number_words():
    rows = []

    def add(word, value, lang, kind="EXACT", note=""):
        rows.append(dict(word=word, value=value, language=lang, kind=kind, note=note,
                         verified="false", origin=HAND))

    hindi = ["ek", "do", "teen", "char", "paanch", "chhe", "saat", "aath", "nau", "das", "gyarah",
             "barah", "terah", "chaudah", "pandrah", "solah", "satrah", "atharah", "unnis", "bees"]
    for i, w in enumerate(hindi, 1):
        add(w, i, "Hindi")
    for w, v in [("pachees", 25), ("tees", 30), ("chalis", 40), ("pachas", 50), ("sau", 100)]:
        add(w, v, "Hindi")
    add("darjan", 12, "Hindi", "EXACT", "one dozen")
    add("dozen", 12, "English")
    add("aadha darjan", 6, "Hindi", "EXACT", "half a dozen")
    add("dedh", 1.5, "Hindi", "AMBIGUOUS", "one and a half: ask what unit")
    add("dhai", 2.5, "Hindi", "AMBIGUOUS", "two and a half: ask what unit")
    english = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
               "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
               "nineteen", "twenty"]
    for i, w in enumerate(english, 1):
        add(w, i, "English")
    for w, v in [("twenty five", 25), ("thirty", 30), ("forty", 40), ("fifty", 50), ("hundred", 100)]:
        add(w, v, "English")
    tamil = ["onru", "irandu", "moonru", "naangu", "ainthu", "aaru", "ezhu", "ettu", "onbathu", "pathu"]
    for i, w in enumerate(tamil, 1):
        add(w, i, "Tamil", "EXACT", "Latin-script spelling, native speaker must verify")
    # phrases that must NOT be turned into numbers (CS11, CS07)
    for w, note in [("thoda aur", "a bit more: ask for a number"), ("kuch zyada", "a few more: ask for a number"),
                    ("same as last time", "can map to the last quantity only if the agent confirms it"),
                    ("peti", "box: no conversion in the data, ask"), ("box", "box: no conversion in the data, ask"),
                    ("carton", "carton: no conversion in the data, ask")]:
        add(w, "", "Any", "AMBIGUOUS", note)
    return rows


def gen_past_orders(rng, history, retailers, prefs, due, as_of):
    """Orders derived from the history rows (one order per retailer and date), with delivered quantities."""
    by_order = defaultdict(list)
    for h in history:
        d = h["Order_Date"]
        d = d.date() if isinstance(d, datetime) else date.fromisoformat(str(d)[:10])
        by_order[(h["Retailer_ID"], d)].append(h)
    dist = {r["Retailer_ID"]: r["Distributor_ID"] for r in retailers}
    dnc = {p["Retailer_ID"] for p in prefs if p["Do_Not_Call_Flag"] == "Yes"}
    lang = {r["Retailer_ID"]: r["Preferred_Language"] for r in retailers}
    latest = {}
    for (rid, d) in by_order:
        latest[rid] = max(latest.get(rid, d), d)
    # complaint test cases: due, callable, Hindi; most recent order has a short delivery
    pool = [r for r in due if r not in dnc and lang[r] == "Hindi"]
    complaint = set(rng.sample(pool, k=min(3, len(pool))))
    orders, lines = [], []
    for (rid, d) in sorted(by_order):
        oid = f"PO-{rid}-{d:%Y%m%d}"
        total_ord = total_del = 0
        short_done = False
        for h in sorted(by_order[(rid, d)], key=lambda x: x["SKU_ID"]):
            q = h["Last_Order_Quantity_Units"]
            deliv = q
            force_short = rid in complaint and d == latest[rid] and not short_done and q >= 3
            if force_short:
                deliv = q - rng.randint(1, max(1, q // 3))
                short_done = True
            elif rng.random() < 0.04 and q >= 3:
                deliv = q - rng.randint(1, max(1, q // 3))
            lines.append(dict(order_id=oid, sku_id=h["SKU_ID"], ordered_qty=q, delivered_qty=deliv,
                              origin=GEN))
            total_ord += q
            total_del += deliv
        orders.append(dict(order_id=oid, retailer_id=rid, distributor_id=dist[rid], order_date=d.isoformat(),
                           delivery_status="DELIVERED" if total_ord == total_del else "PARTIAL",
                           planted_complaint_case="true" if rid in complaint and d == latest[rid] else "false",
                           origin=GEN))
    return orders, lines, sorted(complaint)


def gen_profile_seed(rng, retailers, due):
    notes = [("notes", "Prefers a short call, orders quickly.", 0.8),
             ("notes", "Asks about price before quantity.", 0.7),
             ("preferences.cross_sell", "Declined cross-sell suggestions twice.", 0.9),
             ("preferences.best_time", "Picks up best before noon.", 0.7),
             ("notes", "Switches to English when talking about numbers.", 0.6)]
    chosen = rng.sample([r["Retailer_ID"] for r in retailers], k=12)
    rows = []
    for rid in chosen:
        f, v, c = rng.choice(notes)
        rows.append(dict(retailer_id=rid, field=f, value=v, confidence=c, by="HUMAN" if rng.random() < 0.25 else "LLM",
                         source_call_id="", origin=GEN))
    return rows


def gen_cost_rates():
    rows = [("telephony", "minute", 0.8), ("speech_to_text", "minute", 0.6), ("text_to_speech", "minute", 0.8),
            ("llm", "call", 0.8), ("human_escalation", "case", 60.0)]
    return [dict(item=i, unit=u, rate_inr=r, status="PLACEHOLDER",
                 note="replace with vendor prices once chosen", origin=HAND) for i, u, r in rows]


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261120)
    ap.add_argument("--as-of", default="2026-11-20")
    a = ap.parse_args()
    as_of = date.fromisoformat(a.as_of)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    wbp = Path(a.workbook)
    wb = openpyxl.load_workbook(wbp, data_only=True, read_only=True)
    retailers = read_sheet(wb, "Retailer_Master")
    prefs = read_sheet(wb, "Retailer_Preferences")
    history = read_sheet(wb, "Purchase_History")
    products = read_sheet(wb, "Product_Master")
    due = due_retailers(history, prefs)
    rng = random.Random(a.seed)

    consent, dnd_rows, cases = gen_consent_and_dnd(rng, retailers, prefs, due, as_of)
    p_orders, p_lines, complaint = gen_past_orders(rng, history, retailers, prefs, due, as_of)
    tables = {
        "contact_consent": (["consent_id", "retailer_id", "purpose", "status", "evidence", "granted_at",
                             "withdrawn_at", "source", "origin"], consent),
        "dnd_registry_cache": (["contact_hash", "retailer_id", "status", "categories", "checked_at", "origin"], dnd_rows),
        "holiday_calendar": (["date", "scope", "state", "name", "no_call", "origin"], gen_holidays()),
        "calling_policy": (["policy_id", "effective_from", "window_start", "window_end", "timezone",
                            "max_attempts_per_day", "max_attempts_per_week", "min_gap_minutes",
                            "registry_scrub_classes", "registry_max_age_days", "basket_budget_factor", "origin"],
                           gen_policy(as_of)),
        "cross_sell_map": (["tag", "sku_ids", "kind", "trial_qty", "note", "origin"], gen_cross_sell_map()),
        "product_aliases": (["alias", "language", "applies_to", "match_value", "ambiguous", "verified", "note", "origin"],
                            gen_product_aliases()),
        "number_words": (["word", "value", "language", "kind", "verified", "note", "origin"], gen_number_words()),
        "past_orders": (["order_id", "retailer_id", "distributor_id", "order_date", "delivery_status",
                         "planted_complaint_case", "origin"], p_orders),
        "past_order_lines": (["order_id", "sku_id", "ordered_qty", "delivered_qty", "origin"], p_lines),
        "retailer_profile_seed": (["retailer_id", "field", "value", "confidence", "by", "source_call_id", "origin"],
                                  gen_profile_seed(rng, retailers, due)),
        "cost_rates": (["item", "unit", "rate_inr", "status", "note", "origin"], gen_cost_rates()),
    }

    # ---- validation against the workbook -------------------------------------------------------
    rids = {r["Retailer_ID"] for r in retailers}
    skus = {p["SKU_ID"] for p in products}
    assert all(r["retailer_id"] in rids for r in consent), "consent FK"
    assert all(r["retailer_id"] in rids for r in dnd_rows), "dnd FK"
    assert all(r["retailer_id"] in rids for r in p_orders), "past order FK"
    assert all(l["sku_id"] in skus for l in p_lines), "past order line FK"
    assert all(0 <= l["delivered_qty"] <= l["ordered_qty"] for l in p_lines), "delivered <= ordered"
    for row in tables["cross_sell_map"][1]:
        for s in filter(None, row["sku_ids"].split("|")):
            assert s in skus, f"cross-sell sku {s}"
    assert len({r["order_id"] for r in p_orders}) == len(p_orders), "unique order ids"

    manifest = dict(generator_version=GENERATOR_VERSION, seed=a.seed, as_of=a.as_of,
                    workbook_sha256=sha256_file(wbp), planted_cases=dict(
                        due_retailers=len(due), forced_due_dnd=cases["forced_due_dnd"],
                        registry_unknown=cases["registry_unknown"], promotional_consent=len(cases["promo_consent"]),
                        complaint_cases=complaint, dnd_total=len(cases["dnd"])),
                    tables={})
    for name, (fields, rows) in tables.items():
        p = out / f"{name}.csv"
        n = write_csv(p, fields, rows)
        manifest["tables"][name] = dict(rows=n, sha256=sha256_file(p))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v["rows"] for k, v in manifest["tables"].items()}, indent=1))
    print(json.dumps(manifest["planted_cases"], indent=1))


if __name__ == "__main__":
    main()
