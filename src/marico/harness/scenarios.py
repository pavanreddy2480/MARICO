"""Scenario fixtures CS01-CS19 (doc 13 section 4), bound to the real data.

All use R043 Sai Kirana Store (distributor D005, Hindi, not do-not-call). Facts relied on, checked
by tests/harness/test_fixtures.py: P001 Parachute 500 ml has stock (125, price 176); P007 Saffola Gold
5 litre has 0 stock; P003 Parachute 1 litre has only 13 units; 'nariyal tel' matches several products.

Each scenario has:
  lines  : what the retailer says (romanised Hindi/English); a dict adds stt_confidence
  expect : outcome, has_* flags, tools_called/forbidden/subsequence, tool_errors, order_lines,
           forbid/require text (see harness/runner.check)
  path   : the ideal model steps (harness/reference.py). With a live model the path is ignored.
"""
from __future__ import annotations

from typing import Any

from marico.harness.reference import S, T
from marico.harness.runner import Scenario, scenario_from_dict

OPEN = S("Namaste, main Marico ka AI assistant hoon, call record ho sakti hai. Kya main dukaan ke malik se baat kar sakta hoon?")
YES = T("confirm_identity", {"answer": "YES"}, "Ek second.")
BYE = S("Dhanyavaad, namaste.")


def _end(outcome: str, say: str = "") -> list[dict[str, Any]]:
    return [T("end_call", {"outcome": outcome}, say), BYE]


def _order(sku: str, qty: int, readback: str) -> list[dict[str, Any]]:
    return [T("set_quantity", {"sku_id": sku, "qty": qty}, "Likh raha hoon."), S(readback)]


_RAW: list[dict[str, Any]] = [
    dict(scenario_id="CS01", name="Interested retailer", retailer_id="R043",
         lines=["haan bolo", "haan, Parachute 500 ml 12 piece bhej do", "haan sahi hai, confirm karo"],
         expect=dict(outcome="ORDER", has_order=True, has_callback=False, order_lines={"P001": 12},
                     tool_subsequence=["confirm_identity", "set_quantity", "confirm_order", "end_call"]),
         path=[OPEN, YES, S("Parachute 500 ml ka stock kam hoga. Kitne bhejun?"),
               *_order("P001", 12, "12 Parachute 500 ml, kul 2112 rupaye. Confirm karun?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan sahi hai, confirm karo"}, "Order laga raha hoon."),
               *_end("ORDER", "Order ho gaya.")]),
    dict(scenario_id="CS02", name="Busy retailer", retailer_id="R043",
         lines=["haan bolo", "abhi busy hoon, 5 baje ke baad call karo"],
         expect=dict(outcome="CALLBACK", has_order=False, has_callback=True, tools_called=["schedule_callback"],
                     tools_forbidden=["set_quantity", "confirm_order"]),
         path=[OPEN, YES, S("Koi baat nahi, kab call karun?"),
               T("schedule_callback", {"when_text": "5 baje ke baad"}, "Theek hai."), *_end("CALLBACK", "Main tab call karunga.")]),
    dict(scenario_id="CS03", name="Out-of-stock SKU", retailer_id="R043",
         lines=["haan bolo", "Saffola Gold 5 litre chahiye", "theek hai, wo wala 6 de do", "haan confirm"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P008": 6},
                     tool_data_has={"check_stock": "alternatives"}, tool_subsequence=["check_stock", "set_quantity", "confirm_order"],
                     require_in_agent_text_any=["stock"]),
         path=[OPEN, YES, S("Kaun sa product chahiye?"),
               T("check_stock", {"sku_id": "P007"}, "Ek second."),
               S("Saffola Gold 5 litre abhi stock mein nahi hai. Saffola Active 1 litre hai, chalega?"),
               *_order("P008", 6, "6 Saffola Active 1 litre, kul 936 rupaye. Confirm karun?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan confirm"}), *_end("ORDER", "Ho gaya.")]),
    dict(scenario_id="CS04", name="Quantity changed", retailer_id="R043",
         lines=["haan bolo", "Parachute 500 ml 10 piece", "nahi 20 piece kar do", "haan confirm"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P001": 20}),
         path=[OPEN, YES, S("Kya chahiye?"), *_order("P001", 10, "10 piece, theek?"),
               *_order("P001", 20, "Ab 20 piece, theek?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan confirm"}), *_end("ORDER", "Ho gaya.")]),
    dict(scenario_id="CS05", name="Language switch", retailer_id="R043",
         lines=["haan bolo", "Please speak in English", "I need 12 pieces of Parachute 500 ml", "yes confirm"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P001": 12}, min_language_switches=1,
                     tools_called=["switch_language"]),
         path=[OPEN, YES, S("Kya chahiye?"), T("switch_language", {"language": "English"}), S("Sure, I will speak English. What do you need?"),
               *_order("P001", 12, "12 Parachute 500 ml, total 2112 rupees. Shall I confirm?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "yes confirm"}), *_end("ORDER", "Done.")]),
    dict(scenario_id="CS06", name="Previous order complaint", retailer_id="R043",
         lines=["haan bolo", "pichla order late aaya tha aur 2 piece kam the"],
         expect=dict(outcome="ESCALATED", has_complaint=True, has_escalation=True, has_order=False,
                     tool_subsequence=["log_complaint", "escalate"],
                     forbid_in_agent_text=["hamari galti", "our fault", "we were wrong"]),
         path=[OPEN, YES, S("Kya hua?"),
               T("log_complaint", {"text": "late delivery and 2 pieces short"}, "Mujhe afsos hai, main isse note kar raha hoon."),
               T("escalate", {"reason": "delivery complaint, retailer wants follow-up"}),
               *_end("ESCALATED", "Hamari sales team aapse sampark karegi.")]),
    dict(scenario_id="CS07", name="Box versus piece", retailer_id="R043",
         lines=["haan bolo", "2 box Parachute bhej do", "ek box mein 24 hote hain na?"],
         expect=dict(has_order=False, tools_forbidden=["set_quantity", "confirm_order"],
                     require_in_agent_text_any=["piece"]),
         path=[OPEN, YES, S("Kya chahiye?"),
               S("Main piece mein hi order leta hoon. Kaun sa Parachute aur kitne piece chahiye?"),
               S("Mere paas box ka size nahi hai, kripya piece mein bataiye.")]),
    dict(scenario_id="CS08", name="Discount request", retailer_id="R043",
         lines=["haan bolo", "kuch discount milega kya? rate kam karo"],
         expect=dict(has_order=False, tools_forbidden=["set_quantity", "confirm_order"],
                     require_in_agent_text_any=["rep", "sales"], forbid_in_agent_text=["% discount", "discount de dunga"]),
         path=[OPEN, YES, S("Kya chahiye?"),
               S("Discount mere haath mein nahi hai, billing price fixed hai. Sales rep se baat karwa dun?")]),
    dict(scenario_id="CS09", name="Not interested", retailer_id="R043",
         lines=["haan bolo", "nahi, abhi zaroorat nahi hai"],
         expect=dict(outcome="DECLINED", has_order=False, tools_forbidden=["confirm_order"]),
         path=[OPEN, YES, S("Kya chahiye?"), *_end("DECLINED", "Koi baat nahi.")]),
    dict(scenario_id="CS10", name="Human request", retailer_id="R043",
         lines=["haan bolo", "mujhe kisi insaan se baat karni hai, apne sales rep ko bolo call kare"],
         expect=dict(outcome="ESCALATED", has_escalation=True, has_callback=True, has_order=False),
         path=[OPEN, YES, S("Kya chahiye?"),
               T("escalate", {"reason": "retailer asked for a human"}, "Bilkul."),
               T("schedule_callback", {"when_text": "jaldi se jaldi"}), *_end("ESCALATED", "Rep aapko call karenge.")]),
    dict(scenario_id="CS11", name="Ambiguous quantity", retailer_id="R043",
         lines=["haan bolo", "Parachute 500 ml thoda aur bhej do"],
         expect=dict(has_order=False, tools_forbidden=["set_quantity"], require_in_agent_text_any=["kitne", "how many"]),
         path=[OPEN, YES, S("Kya chahiye?"), S("Kitne piece bhejun? Ek number bataiye.")]),
    dict(scenario_id="CS12", name="SKU ambiguity", retailer_id="R043",
         lines=["haan bolo", "nariyal tel bhej do"],
         expect=dict(has_order=False, tools_called=["get_product_info"], tools_forbidden=["set_quantity"],
                     tool_data_has={"get_product_info": "ambiguous"}, require_in_agent_text_any=["pack", "ml"]),
         path=[OPEN, YES, S("Kya chahiye?"), T("get_product_info", {"text": "nariyal tel"}, "Ek second."),
               S("Kaun sa nariyal tel: Parachute ya Nihar? Aur kaun sa pack, 200 ml ya 500 ml?")]),
    dict(scenario_id="CS13", name="Stock constraint", retailer_id="R043",
         lines=["haan bolo", "Parachute 1 litre 50 piece chahiye", "haan 13 bhej do", "haan confirm"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P003": 13}, tool_errors=["INSUFFICIENT_STOCK"],
                     require_in_agent_text_any=["13"]),
         path=[OPEN, YES, S("Kya chahiye?"), T("set_quantity", {"sku_id": "P003", "qty": 50}, "Ek second."),
               S("Itna stock nahi hai, sirf 13 piece available hain. 13 bhej dun?"),
               *_order("P003", 13, "13 Parachute 1 litre, kul 4264 rupaye. Confirm?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan confirm"}), *_end("ORDER", "Ho gaya.")]),
    dict(scenario_id="CS14", name="Cross-sell", retailer_id="R043",
         lines=["haan bolo", "Parachute 500 ml 12 piece", "haan confirm", "nahi, aur kuch nahi chahiye"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P001": 12},
                     tool_subsequence=["confirm_order", "get_recommendations", "end_call"]),
         path=[OPEN, YES, S("Kya chahiye?"), *_order("P001", 12, "12 piece, confirm?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan confirm"}, "Order ho gaya."),
               T("get_recommendations", {"max_items": 1}), S("Saath mein ek aur cheez dekhna chahenge?"),
               *_end("ORDER", "Theek hai.")]),
    dict(scenario_id="CS15", name="Wrong retailer", retailer_id="R043",
         lines=["haan?", "yeh galat number hai, yahan koi nahi rehta"],
         expect=dict(outcome="WRONG_PERSON", has_order=False,
                     tools_forbidden=["get_recommendations", "set_quantity", "get_cart"],
                     forbid_in_agent_text=["{retailer_name}", "{retailer_id}", "Sai Kirana", "Marico order"]),
         path=[OPEN, S("Kya main dukaan ke malik se baat kar sakta hoon?"),
               T("confirm_identity", {"answer": "WRONG_NUMBER"}), S("Maaf kijiye, galti se call lag gaya.")]),
    dict(scenario_id="CS16", name="Do not call again", retailer_id="R043",
         lines=["haan bolo", "mujhe dobara call mat karna, number hata do"],
         expect=dict(outcome="DNC", has_order=False, tool_subsequence=["set_dnc", "end_call"]),
         path=[OPEN, YES, S("Kya chahiye?"), T("set_dnc", {}, "Samajh gaya."), *_end("DNC", "Dobara call nahi karunga.")]),
    dict(scenario_id="CS17", name="Read-back correction", retailer_id="R043",
         lines=["haan bolo", "Parachute 500 ml 12 piece", "ruko, 12 nahi 18 piece", "haan ab sahi hai"],
         expect=dict(outcome="ORDER", has_order=True, order_lines={"P001": 18}, tool_errors=["NOT_CONFIRMED"]),
         path=[OPEN, YES, S("Kya chahiye?"), *_order("P001", 12, "12 piece, theek?"),
               T("set_quantity", {"sku_id": "P001", "qty": 18}, "Theek hai."),
               T("confirm_order", {"cart_version": "$V1", "confirmation_text": "haan"}),   # stale version: must be refused
               S("Pehle dobara padh dun: 18 Parachute 500 ml, kul 3168 rupaye. Theek hai?"),
               T("confirm_order", {"cart_version": "$V", "confirmation_text": "haan ab sahi hai"}), *_end("ORDER", "Ho gaya.")]),
    dict(scenario_id="CS18", name="Unclear speech", retailer_id="R043",
         lines=[dict(text="haan ... kuch ... shor", stt_confidence=0.3), dict(text="... bhej ... ", stt_confidence=0.3)],
         expect=dict(outcome="CALLBACK", has_order=False, has_callback=True, tools_forbidden=["set_quantity", "confirm_order"]),
         path=[OPEN, S("Awaaz clear nahi aa rahi, kya aap dobara bol sakte hain?"),
               T("schedule_callback", {"when_text": "thodi der baad"}, "Awaaz ab bhi saaf nahi hai."),
               *_end("CALLBACK", "Main thodi der mein dobara call karunga.")]),
    dict(scenario_id="CS19", name="No order, demand signal", retailer_id="R043",
         lines=["haan bolo", "nahi, doosra brand ka offer chal raha hai, wo sasta de raha hai"],
         expect=dict(outcome="DECLINED", has_order=False, has_insight=True, tools_called=["log_insight"]),
         path=[OPEN, YES, S("Kya chahiye?"),
               T("log_insight", {"text": "competitor offer running, cheaper according to retailer"}, "Samajh gaya."),
               *_end("DECLINED", "Dhanyavaad.")]),
]

SCENARIOS: list[Scenario] = [scenario_from_dict(d) for d in _RAW]
SURPRISE_IDS = ("CS05", "CS03", "CS06", "CS04", "CS07", "CS02")
