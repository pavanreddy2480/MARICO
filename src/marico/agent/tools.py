"""Tools: thin, validated wrappers over contract services. The LLM passes ids and numbers only."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable, Mapping, Sequence

from marico.contracts import (CallContext, Clock, ComplianceGate, ContractError, FollowUpKind,
                              FollowUpStore, IdentityNotVerified, Inventory, OrderService,
                              Outcome, ProfileStore, ProfileUpdate, RecoRequest, RecommendationService,
                              ReferenceData, Scheduler, SuppressReason, Tool, ToolResult)

CALL_HOURS = (9, 21)
IDENTITY_ANSWERS = ("YES", "WRONG_NUMBER", "RETAILER_AWAY")
OUTCOMES = ("ORDER", "CALLBACK", "ESCALATED", "DECLINED", "DNC", "WRONG_PERSON", "NO_ANSWER")


def _schema(props: Mapping[str, Any], required: Sequence[str] = ()) -> Mapping[str, Any]:
    return {"type": "object", "properties": dict(props), "required": list(required)}


_STR = {"type": "string"}
_INT = {"type": "integer"}


class BaseTool:
    """Template: gate on identity, validate args, run, map ContractError to a safe result."""
    name = ""
    description = ""
    parameters_schema: Mapping[str, Any] = _schema({})
    needs_identity = True

    def run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        try:
            if self.needs_identity and not ctx.identity_verified:
                raise IdentityNotVerified("identity not confirmed yet; call confirm_identity first")
            return self._run(ctx, args)
        except ContractError as e:
            return ToolResult(False, error_code=e.code, message=str(e))
        except (KeyError, TypeError, ValueError) as e:
            return ToolResult(False, error_code="BAD_ARGUMENTS", message=f"bad arguments: {e}")

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        raise NotImplementedError


def _qty(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("qty must be an integer")
    return v


def _text(args: Mapping[str, Any], key: str) -> str:
    v = args[key]
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{key} must be non-empty text")
    return v.strip()


class GetCurrentTime(BaseTool):
    name, description, needs_identity = "get_current_time", "Current date, time and weekday in IST.", False

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        n = self._clock.now()
        return ToolResult(True, {"now_ist": n.strftime("%Y-%m-%d %H:%M"), "weekday": n.strftime("%A"),
                                 "within_calling_hours": CALL_HOURS[0] <= n.hour < CALL_HOURS[1]})


class ConfirmIdentity(BaseTool):
    name = "confirm_identity"
    description = "Record who answered: YES (is the retailer), WRONG_NUMBER, or RETAILER_AWAY."
    parameters_schema = _schema({"answer": {"type": "string", "enum": list(IDENTITY_ANSWERS)}}, ["answer"])
    needs_identity = False

    def __init__(self, gate: ComplianceGate, orders: OrderService, reco: RecommendationService,
                 reference: ReferenceData, follow_ups: FollowUpStore, clock: Clock,
                 opening_items: int = 3) -> None:
        self._gate, self._orders, self._reco, self._ref = gate, orders, reco, reference
        self._fu, self._clock, self._n = follow_ups, clock, opening_items

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        ans = args["answer"]
        if ans == "WRONG_NUMBER":
            self._gate.suppress(ctx.retailer.retailer_id, SuppressReason.WRONG_NUMBER.value, ctx.call_id)
            ctx.end_requested = True
            ctx.outcome = Outcome.WRONG_PERSON
            return ToolResult(True, message="Apologise briefly, disclose nothing, end the call.")
        if ans == "RETAILER_AWAY":
            return ToolResult(True, message="Disclose nothing. Ask for a good time and call schedule_callback.")
        if ans != "YES":
            raise ValueError("answer must be YES, WRONG_NUMBER or RETAILER_AWAY")
        ctx.identity_verified = True
        self._orders.open_cart(ctx.call_id, ctx.retailer.retailer_id)
        return ToolResult(True, self._opening_context(ctx), message="Identity confirmed.")

    def _opening_context(self, ctx: CallContext) -> Mapping[str, Any]:
        rid = ctx.retailer.retailer_id
        res = self._reco.recommend(RecoRequest(rid, ctx.run_id, ctx.call_id, ctx.task.call_class,
                                               max_items=self._n))
        return {"time_ist": self._clock.now().strftime("%Y-%m-%d %H:%M"),
                "suggestions": [_reco_row(self._ref, res, i) for i in res.items],
                "open_items": [dict(x) for x in self._fu.open_items(rid)]}


def _reco_row(ref: ReferenceData, res: Any, item: Any) -> Mapping[str, Any]:
    p = ref.get_product(item.sku_id)
    return {"sku_id": item.sku_id, "name": p.name, "pack_size": p.pack_size, "kind": item.kind.value,
            "suggested_qty": item.suggested_qty, "reason": item.reason_text,
            "unit_price_inr": res.unit_price_inr.get(item.sku_id, p.billing_price_inr),
            "stock_available": res.stock_available.get(item.sku_id)}


def _product_row(p: Any) -> Mapping[str, Any]:
    return {"sku_id": p.sku_id, "brand": p.brand, "name": p.name, "pack_size": p.pack_size,
            "selling_unit": p.selling_unit, "moq_units": p.moq_units,
            "billing_price_inr": p.billing_price_inr, "mrp_inr_reference_only": p.mrp_inr}


class GetProductInfo(BaseTool):
    name = "get_product_info"
    description = "Product details and billing price by sku_id or search text. Several matches means ask which."
    parameters_schema = _schema({"text": _STR, "sku_id": _STR})

    def __init__(self, reference: ReferenceData) -> None:
        self._ref = reference

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        if args.get("sku_id"):
            return ToolResult(True, {"products": [_product_row(self._ref.get_product(str(args["sku_id"])))]})
        found = self._ref.search_products(_text(args, "text"))
        return ToolResult(True, {"products": [_product_row(p) for p in found],
                                 "ambiguous": len(found) > 1})


class CheckStock(BaseTool):
    name, description = "check_stock", "Available units of a SKU for this retailer's distributor."
    parameters_schema = _schema({"sku_id": _STR}, ["sku_id"])

    def __init__(self, inventory: Inventory, reco: RecommendationService, reference: ReferenceData) -> None:
        self._inv, self._reco, self._ref = inventory, reco, reference

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        sku = _text(args, "sku_id")
        lv = self._inv.level(ctx.retailer.distributor_id, sku)
        data: dict[str, Any] = {"sku_id": lv.sku_id, "available_units": lv.available_units,
                                "status": lv.status}
        if lv.available_units <= 0:   # out of stock: offer in-stock alternatives (CS03)
            alt = self._reco.alternatives(ctx.retailer.retailer_id, sku, ctx.call_id)
            data["alternatives"] = [_reco_row(self._ref, alt, i) for i in alt.items]
        return ToolResult(True, data)


class GetRecommendations(BaseTool):
    name, description = "get_recommendations", "Suggested SKUs with quantities, prices and stock."
    parameters_schema = _schema({"max_items": _INT})

    def __init__(self, reco: RecommendationService, orders: OrderService, reference: ReferenceData) -> None:
        self._reco, self._orders, self._ref = reco, orders, reference

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        n = max(1, min(int(args.get("max_items", 3)), 5))
        cart = {ln.sku_id: ln.qty_units for ln in self._orders.view(ctx.call_id).lines}
        res = self._reco.recommend(RecoRequest(ctx.retailer.retailer_id, ctx.run_id, ctx.call_id,
                                               ctx.task.call_class, max_items=n, cart=cart))
        return ToolResult(True, {"request_id": res.request_id,
                                 "items": [_reco_row(self._ref, res, i) for i in res.items]})


def _cart(c: Any) -> Mapping[str, Any]:
    return {"version": c.version, "order_value_inr": c.order_value_inr,
            "lines": [asdict(ln) for ln in c.lines]}


class SetQuantity(BaseTool):
    name, description = "set_quantity", "Set (not add) the quantity of a SKU in the cart; 0 removes it."
    parameters_schema = _schema({"sku_id": _STR, "qty": _INT}, ["sku_id", "qty"])

    def __init__(self, orders: OrderService) -> None:
        self._o = orders

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        return ToolResult(True, _cart(self._o.set_quantity(ctx.call_id, _text(args, "sku_id"), _qty(args["qty"]))))


class RemoveItem(BaseTool):
    name, description = "remove_item", "Remove a SKU from the cart."
    parameters_schema = _schema({"sku_id": _STR}, ["sku_id"])

    def __init__(self, orders: OrderService) -> None:
        self._o = orders

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        return ToolResult(True, _cart(self._o.remove_item(ctx.call_id, _text(args, "sku_id"))))


class GetCart(BaseTool):
    name, description = "get_cart", "Current cart with lines, total and version, for the read-back."

    def __init__(self, orders: OrderService) -> None:
        self._o = orders

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        return ToolResult(True, _cart(self._o.view(ctx.call_id)))


class ConfirmOrder(BaseTool):
    name = "confirm_order"
    description = "Place the order after read-back and the retailer's explicit yes. Needs the version read back."
    parameters_schema = _schema({"cart_version": _INT, "confirmation_text": _STR},
                                ["cart_version", "confirmation_text"])

    def __init__(self, orders: OrderService) -> None:
        self._o = orders

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        rec = self._o.confirm(ctx.call_id, _qty(args["cart_version"]), str(args["confirmation_text"]))
        ctx.has_order, ctx.order_id = True, rec.order_id
        return ToolResult(True, {"order_id": rec.order_id, "order_value_inr": rec.order_value_inr,
                                 "status": rec.confirmation_status})


class ScheduleCallback(BaseTool):
    name = "schedule_callback"
    description = "Book a callback from the retailer's own words (e.g. 'after 5'). Returns the real time."
    parameters_schema = _schema({"when_text": _STR}, ["when_text"])
    needs_identity = False  # also used for RETAILER_AWAY, before identity

    def __init__(self, scheduler: Scheduler) -> None:
        self._s = scheduler

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        r = self._s.request_callback(ctx.retailer.retailer_id, _text(args, "when_text"), ctx.call_id)
        ctx.has_callback = True
        return ToolResult(True, {"scheduled_at": r.task.scheduled_at.strftime("%Y-%m-%d %H:%M"),
                                 "adjusted": r.adjusted, "reason": r.reason})


class _FollowUpTool(BaseTool):
    kind = FollowUpKind.COMPLAINT
    arg = "text"
    needs_identity = False
    parameters_schema = _schema({"text": _STR}, ["text"])

    def __init__(self, follow_ups: FollowUpStore) -> None:
        self._f = follow_ups

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        fid = self._f.create(self.kind, ctx.retailer.retailer_id, ctx.call_id, _text(args, self.arg))
        flag = {FollowUpKind.COMPLAINT: "has_complaint", FollowUpKind.ESCALATION: "has_escalation",
                FollowUpKind.INSIGHT: "has_insight"}.get(self.kind)
        if flag:
            setattr(ctx, flag, True)
        return ToolResult(True, {"follow_up_id": fid})


class LogComplaint(_FollowUpTool):
    name, description, kind = "log_complaint", "Log a complaint (acknowledge only; no admission of fault).", FollowUpKind.COMPLAINT


class Escalate(_FollowUpTool):
    name, description, kind = "escalate", "Escalate to a human sales rep (reason in text).", FollowUpKind.ESCALATION
    parameters_schema = _schema({"reason": _STR}, ["reason"])
    arg = "reason"


class LogInsight(_FollowUpTool):
    name, description, kind = "log_insight", "Log market or competitor information.", FollowUpKind.INSIGHT


class SetDnc(BaseTool):
    name, description = "set_dnc", "Retailer asked not to be called again: suppress immediately."
    needs_identity = False

    def __init__(self, gate: ComplianceGate) -> None:
        self._g = gate

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        self._g.suppress(ctx.retailer.retailer_id, SuppressReason.DNC_REQUEST.value, ctx.call_id)
        ctx.outcome = Outcome.DNC
        return ToolResult(True, message="Do-not-call recorded.")


class NotePreference(BaseTool):
    name, description = "note_preference", "Remember a lasting preference. field is 'notes' or 'preferences.<x>'."
    parameters_schema = _schema({"field": _STR, "value": _STR, "confidence": {"type": "number"}},
                                ["field", "value", "confidence"])

    def __init__(self, profiles: ProfileStore) -> None:
        self._p = profiles

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        ok = self._p.apply(ProfileUpdate(ctx.retailer.retailer_id, _text(args, "field"),
                                         _text(args, "value"), float(args["confidence"]), ctx.call_id))
        return ToolResult(ok, {"saved": ok}, None if ok else "REJECTED", "" if ok else "not saved")


class EndCall(BaseTool):
    name, description = "end_call", "Hang up after saying goodbye. outcome is the primary result of the call."
    parameters_schema = _schema({"outcome": {"type": "string", "enum": list(OUTCOMES)}})
    needs_identity = False

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        ctx.end_requested = True
        label = str(args.get("outcome", "DECLINED"))
        if label in Outcome.__members__ and ctx.outcome is None:
            ctx.outcome = Outcome[label]
        return ToolResult(True, {"outcome": label})


class SwitchLanguage(BaseTool):
    name = "switch_language"
    description = "The retailer changed language (e.g. 'please speak English'). Speak that language from now on."
    parameters_schema = _schema({"language": _STR}, ["language"])
    needs_identity = False

    def _run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult:
        lang = _text(args, "language").title()
        if lang != ctx.language:
            ctx.language, ctx.language_switches = lang, ctx.language_switches + 1
        return ToolResult(True, {"language": ctx.language})


def build_tools(*, clock: Clock, reference: ReferenceData, inventory: Inventory,
                orders: OrderService, reco: RecommendationService, scheduler: Scheduler,
                follow_ups: FollowUpStore, profiles: ProfileStore, gate: ComplianceGate) -> list[Tool]:
    tools: list[Any] = [
        GetCurrentTime(clock), ConfirmIdentity(gate, orders, reco, reference, follow_ups, clock),
        GetProductInfo(reference), CheckStock(inventory, reco, reference), GetRecommendations(reco, orders, reference),
        SetQuantity(orders), RemoveItem(orders), GetCart(orders), ConfirmOrder(orders),
        ScheduleCallback(scheduler), LogComplaint(follow_ups), Escalate(follow_ups),
        LogInsight(follow_ups), SetDnc(gate), NotePreference(profiles), SwitchLanguage(), EndCall()]
    return list(tools)
