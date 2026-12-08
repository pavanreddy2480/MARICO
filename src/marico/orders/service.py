"""CartOrderService: implements contracts.OrderService on top of Inventory and ReferenceData."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from marico.contracts import (
    CallId, CartLine, CartView, Clock, ContractError, Event, EventSink,
    IdentityNotVerified, Inventory, InvalidQuantity, NotConfirmed, OrderId,
    OrderRecord, ReferenceData, Retailer, RetailerId, RunId, SkuId, UnknownSku,
)


@dataclass
class _Cart:
    call_id: CallId
    retailer: Retailer
    qty: dict[SkuId, int] = field(default_factory=dict)   # insertion order = line order
    version: int = 0
    verified: bool = False
    confirmed: Optional[OrderRecord] = None


class CartOrderService:
    """Money and quantities are computed only here.

    Identity gate: the contract's OrderService methods take no CallContext, so the gate is
    opt-in. With require_identity=True, every cart call raises IdentityNotVerified until the
    caller (the tool layer) has called mark_identity_verified(call_id).
    """

    def __init__(self, inventory: Inventory, reference: ReferenceData, clock: Clock,
                 events: EventSink, run_id: RunId = "RUN-0001",
                 require_identity: bool = False, hold_ttl_seconds: int = 600) -> None:
        self._inv, self._ref, self._clock, self._events = inventory, reference, clock, events
        self._run_id = run_id
        self._require_identity = require_identity
        self._ttl = hold_ttl_seconds
        self._carts: dict[CallId, _Cart] = {}
        self._seq: dict[str, int] = {}

    # ---- extras beyond the contract -------------------------------------
    def set_run_id(self, run_id: RunId) -> None:
        self._run_id = run_id

    def mark_identity_verified(self, call_id: CallId) -> None:
        self._cart(call_id, gate=False).verified = True

    # ---- OrderService ---------------------------------------------------
    def open_cart(self, call_id: CallId, retailer_id: RetailerId) -> CartView:
        cart = self._carts.get(call_id)
        if cart is None:
            cart = _Cart(call_id, self._ref.get_retailer(retailer_id))
            self._carts[call_id] = cart
            self._emit("cart.opened", cart, {})
        return self._view(cart) if cart.verified or not self._require_identity else self._empty(cart)

    def set_quantity(self, call_id: CallId, sku_id: SkuId, qty: int) -> CartView:
        cart = self._cart(call_id)
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
            raise InvalidQuantity(f"{sku_id}: quantity must be a whole number >= 0")
        product = self._product(sku_id)
        if qty == 0:
            return self.remove_item(call_id, sku_id)
        if qty < product.moq_units:
            raise InvalidQuantity(f"{sku_id}: minimum order quantity is {product.moq_units}")
        # Raises InsufficientStock; the cart is untouched in that case.
        self._inv.place_hold(call_id, cart.retailer.distributor_id, sku_id, qty, self._ttl)
        cart.qty[sku_id] = qty
        cart.version += 1
        self._emit("cart.changed", cart, {"sku_id": sku_id, "qty": qty})
        return self._view(cart)

    def remove_item(self, call_id: CallId, sku_id: SkuId) -> CartView:
        cart = self._cart(call_id)
        self._product(sku_id)
        if sku_id in cart.qty:
            self._inv.release_hold(call_id, sku_id)
            del cart.qty[sku_id]
            cart.version += 1
            self._emit("cart.changed", cart, {"sku_id": sku_id, "qty": 0})
        return self._view(cart)

    def view(self, call_id: CallId) -> CartView:
        return self._view(self._cart(call_id))

    def confirm(self, call_id: CallId, cart_version: int, confirmation_text: str) -> OrderRecord:
        cart = self._cart(call_id)
        if cart.confirmed is not None:
            if cart_version == cart.version:
                return cart.confirmed          # idempotent repeat
            raise NotConfirmed("order already confirmed")
        if not confirmation_text or not confirmation_text.strip():
            raise NotConfirmed("no confirmation words from the retailer")
        if cart_version != cart.version:
            raise NotConfirmed("cart changed since the read-back")
        view = self._view(cart)
        if not view.lines:
            raise NotConfirmed("cart is empty")
        order_id = self._peek_order_id()
        self._inv.commit(call_id, order_id)    # InsufficientStock propagates, cart stays open
        self._seq[self._clock.today().strftime("%Y%m%d")] += 1
        now = self._clock.now()
        record = OrderRecord(
            order_id=order_id, call_id=call_id, run_id=self._run_id,
            retailer_id=cart.retailer.retailer_id,
            distributor_id=cart.retailer.distributor_id,
            lines=view.lines, order_value_inr=view.order_value_inr,
            confirmation_status="CONFIRMED", confirmed_at=now,
            language=cart.retailer.language)
        cart.confirmed = record
        self._emit("order.confirmed", cart, {
            "order_id": order_id, "order_value_inr": record.order_value_inr,
            "lines": len(record.lines), "cart_version": cart_version})
        return record

    def cancel(self, call_id: CallId) -> None:
        cart = self._carts.get(call_id)
        if cart is None or cart.confirmed is not None:
            return                              # confirmed holds are firm; nothing to release
        self._inv.release_hold(call_id)
        cart.qty.clear()
        cart.version += 1
        self._emit("cart.cancelled", cart, {})

    # ---- internals ------------------------------------------------------
    def _gate(self, cart: _Cart) -> None:
        if self._require_identity and not cart.verified:
            raise IdentityNotVerified("identity not verified for this call")

    def _cart(self, call_id: CallId, gate: bool = True) -> _Cart:
        cart = self._carts.get(call_id)
        if cart is None:
            raise ContractError(f"no open cart for {call_id}")
        if gate:
            self._gate(cart)
        return cart

    def _product(self, sku_id: SkuId):  # type: ignore[no-untyped-def]
        try:
            return self._ref.get_product(sku_id)
        except (KeyError, LookupError, ContractError) as exc:
            raise UnknownSku(f"unknown SKU {sku_id}") from exc

    @staticmethod
    def _empty(cart: _Cart) -> CartView:
        return CartView(cart.call_id, cart.retailer.retailer_id, (), 0, cart.version)

    def _view(self, cart: _Cart) -> CartView:
        lines = []
        for sku_id, qty in cart.qty.items():
            p = self._product(sku_id)
            lines.append(CartLine(sku_id, p.name, p.pack_size, qty,
                                  p.billing_price_inr, qty * p.billing_price_inr))
        return CartView(cart.call_id, cart.retailer.retailer_id, tuple(lines),
                        sum(line.line_value_inr for line in lines), cart.version)

    def _peek_order_id(self) -> OrderId:
        day = self._clock.today().strftime("%Y%m%d")
        return f"ORD-{day}-{self._seq.setdefault(day, 0) + 1:05d}"

    def _emit(self, event_type: str, cart: _Cart, payload: dict[str, object]) -> None:
        now = self._clock.now()
        self._events.emit(Event(
            event_id=f"{event_type}:{cart.call_id}:{cart.version}:{now.isoformat()}",
            event_type=event_type, occurred_at=now, run_id=self._run_id,
            payload=payload, call_id=cart.call_id,
            retailer_id=cart.retailer.retailer_id, actor="SYSTEM"))
