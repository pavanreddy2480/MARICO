"""Interface contracts for the Marico AI telecalling agent.

This file is the only thing modules are allowed to depend on from each other.
It contains:
  1. shared types (ids, enums, small frozen dataclasses),
  2. errors,
  3. Protocols (the interfaces), one per module boundary.

Rules (see docs/12-interface-contracts.md):
  * Implementations live elsewhere and import only this file.
  * Changing a Protocol or a dataclass field is a contract change: bump CONTRACT_VERSION.
  * Adding an optional field with a default is backward compatible.
  * Engines and policies are pure functions of what they are given (no hidden I/O).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import (Any, AsyncIterator, Mapping, Optional, Protocol, Sequence,
                    runtime_checkable)

CONTRACT_VERSION = "1.3.0"

# --------------------------------------------------------------------------
# 1. Shared types
# --------------------------------------------------------------------------
RetailerId = str      # "R003"
SkuId = str           # "P001"
DistributorId = str   # "D001"
CallId = str          # "CALL-20261120-00012"
TaskId = str
OrderId = str         # "ORD-20261120-00001"
RunId = str           # "RUN-0001"
Language = str        # "Hindi", "English", "Tamil" (the workbook's names)


class CallClass(str, Enum):
    SERVICE = "SERVICE"
    PROMOTIONAL = "PROMOTIONAL"


class TaskType(str, Enum):
    SCHEDULED = "SCHEDULED"
    RETRY = "RETRY"
    CALLBACK = "CALLBACK"


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


class Outcome(str, Enum):
    ORDER = "ORDER"
    CALLBACK = "CALLBACK"
    ESCALATED = "ESCALATED"
    DECLINED = "DECLINED"
    DNC = "DNC"
    WRONG_PERSON = "WRONG_PERSON"
    NO_ANSWER = "NO_ANSWER"


class SuppressReason(str, Enum):
    """Values for ComplianceGate.suppress(reason=...)."""
    DNC_REQUEST = "DNC_REQUEST"
    WRONG_NUMBER = "WRONG_NUMBER"
    RETAILER_REQUEST = "RETAILER_REQUEST"
    IMPORTED_FLAG = "IMPORTED_FLAG"


class Checkpoint(str, Enum):
    PLAN = "PLAN"
    SLOT = "SLOT"
    PRE_DIAL = "PRE_DIAL"


class Decision(str, Enum):
    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    DEFER = "DEFER"


class ReasonCode(str, Enum):
    OK = "OK"
    DNC_RETAILER = "DNC_RETAILER"
    DNC_REGISTRY = "DNC_REGISTRY"
    REGISTRY_UNKNOWN = "REGISTRY_UNKNOWN"
    NO_CONSENT = "NO_CONSENT"
    OUTSIDE_HOURS = "OUTSIDE_HOURS"
    HOLIDAY = "HOLIDAY"
    DAILY_CAP = "DAILY_CAP"
    WEEKLY_CAP = "WEEKLY_CAP"
    MIN_GAP = "MIN_GAP"
    OPEN_ESCALATION = "OPEN_ESCALATION"
    ERASED = "ERASED"


class RecoKind(str, Enum):
    REPLENISH = "REPLENISH"
    CROSS_SELL = "CROSS_SELL"
    UPSELL = "UPSELL"
    ALTERNATIVE = "ALTERNATIVE"


class RecoAnswer(str, Enum):
    ACCEPTED = "ACCEPTED"
    MODIFIED = "MODIFIED"
    DECLINED = "DECLINED"
    NO_RESPONSE = "NO_RESPONSE"


class FollowUpKind(str, Enum):
    CALLBACK = "CALLBACK"
    COMPLAINT = "COMPLAINT"
    ESCALATION = "ESCALATION"
    INSIGHT = "INSIGHT"


@dataclass(frozen=True)
class Retailer:
    retailer_id: RetailerId
    name: str
    city: str
    state: str
    language: Language
    outlet_type: str
    segment: str
    distributor_id: DistributorId
    contact_id: str                       # synthetic contact id; hashed for suppression
    monthly_sales_inr: int


@dataclass(frozen=True)
class RetailerPreferences:
    retailer_id: RetailerId
    calling_window: tuple[str, str]       # ("15:00", "17:00")
    preferred_brands: tuple[str, ...]
    purchase_frequency_days: int
    typical_order_value_inr: int
    cross_sell_tag: str
    do_not_call: bool                     # workbook flag; imported once into suppression list


@dataclass(frozen=True)
class Product:
    sku_id: SkuId
    brand: str
    name: str
    pack_size: str
    category: str
    mrp_inr: int                          # reference only
    billing_price_inr: int                # used for all order values
    selling_unit: str                     # piece, sachet, 1-litre pack, 5-litre pack
    moq_units: int


@dataclass(frozen=True)
class HistoryLine:
    retailer_id: RetailerId
    sku_id: SkuId
    last_order_date: date
    last_qty: int
    previous_qty: int
    avg_monthly_qty: int
    days_since_last_order: int            # as in the workbook; recompute from the clock if needed


@dataclass(frozen=True)
class StockLevel:
    distributor_id: DistributorId
    sku_id: SkuId
    snapshot_units: int                   # workbook snapshot
    held_or_reserved_units: int           # open holds and firm reservations
    available_units: int                  # snapshot minus held/reserved; never below 0
    status: str                           # Available | Low stock | Out of stock
    updated: date


@dataclass(frozen=True)
class CallTask:
    task_id: TaskId
    run_id: RunId
    retailer_id: RetailerId
    task_type: TaskType
    call_class: CallClass
    scheduled_at: datetime
    attempt_no: int
    priority: float
    reason: str
    source_call_id: Optional[CallId] = None
    status: TaskStatus = TaskStatus.PENDING


@dataclass(frozen=True)
class Event:
    """One immutable fact. Never contains spoken text (see docs/05)."""
    event_id: str
    event_type: str                       # "call.started", "reco.offered", ...
    occurred_at: datetime
    run_id: RunId
    payload: Mapping[str, Any]
    call_id: Optional[CallId] = None
    task_id: Optional[TaskId] = None
    retailer_id: Optional[RetailerId] = None
    actor: str = "SYSTEM"                 # AGENT | RETAILER | HUMAN | SYSTEM
    schema_version: str = CONTRACT_VERSION


# --------------------------------------------------------------------------
# 2. Errors (a failing call raises one of these, never returns None silently)
# --------------------------------------------------------------------------
class ContractError(Exception):
    code = "CONTRACT_ERROR"


class UnknownSku(ContractError):
    code = "UNKNOWN_SKU"


class InvalidQuantity(ContractError):
    code = "INVALID_QUANTITY"


class InsufficientStock(ContractError):
    code = "INSUFFICIENT_STOCK"

    def __init__(self, sku_id: SkuId, requested: int, available: int):
        super().__init__(f"{sku_id}: requested {requested}, available {available}")
        self.sku_id, self.requested, self.available = sku_id, requested, available


class IdentityNotVerified(ContractError):
    code = "IDENTITY_NOT_VERIFIED"   # a tool that reveals retailer data was used before identity was confirmed


class NotConfirmed(ContractError):
    code = "NOT_CONFIRMED"           # confirm() without explicit confirmation evidence


class ComplianceBlocked(ContractError):
    code = "COMPLIANCE_BLOCKED"


# --------------------------------------------------------------------------
# 3. Protocols: the interfaces
# --------------------------------------------------------------------------
@runtime_checkable
class Clock(Protocol):
    """Simulation clock in tests and demos; real clock in production. Always IST, tz-aware."""
    def now(self) -> datetime: ...
    def today(self) -> date: ...


@runtime_checkable
class ReferenceData(Protocol):
    """Read-only master data and history. Backed by SQLite now, anything later."""
    def get_retailer(self, retailer_id: RetailerId) -> Retailer: ...
    def list_retailers(self) -> Sequence[Retailer]: ...
    def get_preferences(self, retailer_id: RetailerId) -> RetailerPreferences: ...
    def get_product(self, sku_id: SkuId) -> Product: ...
    def list_products(self) -> Sequence[Product]: ...
    def search_products(self, text: str, limit: int = 5) -> Sequence[Product]:
        """Fuzzy match on brand, name and pack size. Returns candidates, never guesses one."""
    def get_history(self, retailer_id: RetailerId) -> Sequence[HistoryLine]: ...


@runtime_checkable
class Inventory(Protocol):
    """Stock with soft holds. All quantities are sellable units."""
    def level(self, distributor_id: DistributorId, sku_id: SkuId) -> StockLevel: ...
    def place_hold(self, call_id: CallId, distributor_id: DistributorId,
                   sku_id: SkuId, qty: int, ttl_seconds: int = 600) -> None:
        """Replaces this call's hold on the SKU and refreshes its expiry (10 minutes by default,
        longer than a typical call). Raises InsufficientStock."""
    def release_hold(self, call_id: CallId, sku_id: Optional[SkuId] = None) -> None: ...
    def commit(self, call_id: CallId, order_id: OrderId) -> None:
        """Turns this call's holds into firm reservations. Raises InsufficientStock."""
    def set_override(self, distributor_id: DistributorId, sku_id: SkuId, max_units: int,
                     reason: str, expires_at: datetime, by: str) -> None:
        """A human limit on a SKU (for example "mark unavailable"). Counted like a reservation."""
    def reset(self, run_id: RunId) -> None:
        """Restore the workbook snapshot and clear holds (simulation only)."""


# ---- Recommendation -------------------------------------------------------
@dataclass(frozen=True)
class RecoContext:
    """Everything an engine may look at. Engines do no I/O of their own."""
    retailer: Retailer
    preferences: RetailerPreferences
    history: Sequence[HistoryLine]
    products: Mapping[SkuId, Product]
    stock: Mapping[SkuId, StockLevel]
    now: datetime
    call_class: CallClass
    cart: Mapping[SkuId, int] = field(default_factory=dict)
    already_offered: Mapping[SkuId, RecoAnswer] = field(default_factory=dict)


@dataclass(frozen=True)
class RecoRequest:
    retailer_id: RetailerId
    run_id: RunId
    call_id: Optional[CallId] = None
    call_class: CallClass = CallClass.SERVICE
    mode: str = "INCALL"                  # PRECALL (batch, before the call) or INCALL (live re-rank)
    kinds: tuple[RecoKind, ...] = (RecoKind.REPLENISH, RecoKind.CROSS_SELL, RecoKind.UPSELL)
    max_items: int = 5
    cart: Mapping[SkuId, int] = field(default_factory=dict)
    already_offered: Mapping[SkuId, RecoAnswer] = field(default_factory=dict)
    request_id: Optional[str] = None


@dataclass(frozen=True)
class RecoItem:
    sku_id: SkuId
    kind: RecoKind
    rank: int
    suggested_qty: int
    reason_code: str                      # DUE_BY_HISTORY, PREFERRED_BRAND, TAG_CROSS_SELL, ...
    reason_text: str
    score: float = 0.0


@dataclass(frozen=True)
class RecoResult:
    request_id: str
    engine_name: str
    engine_version: str
    items: tuple[RecoItem, ...]           # after the guard layer
    stock_available: Mapping[SkuId, int]  # for the items above
    unit_price_inr: Mapping[SkuId, int]
    constraints_applied: tuple[str, ...]
    fallback_used: bool = False
    latency_ms: int = 0


@runtime_checkable
class RecommendationEngine(Protocol):
    """A pure backend. Swap it by registering another class with these members."""
    name: str
    version: str
    def recommend(self, ctx: RecoContext, request: RecoRequest) -> Sequence[RecoItem]: ...
    def alternatives(self, ctx: RecoContext, sku_id: SkuId, limit: int = 3) -> Sequence[RecoItem]: ...


@runtime_checkable
class RecommendationService(Protocol):
    """What the rest of the system calls. Builds the context, runs the active engine
    with a timeout and fallback, applies the guard layer, logs events."""
    def recommend(self, request: RecoRequest) -> RecoResult: ...
    def alternatives(self, retailer_id: RetailerId, sku_id: SkuId, call_id: Optional[CallId] = None) -> RecoResult: ...
    def feedback(self, request_id: str, sku_id: SkuId, answer: RecoAnswer, final_qty: int = 0) -> None:
        """Fire and forget. Must never block a call."""
    def set_active_engine(self, name: str) -> None: ...
    def set_shadow_engine(self, name: Optional[str]) -> None: ...


# ---- Orders ---------------------------------------------------------------
@dataclass(frozen=True)
class CartLine:
    sku_id: SkuId
    product_name: str
    pack_size: str
    qty_units: int
    unit_price_inr: int
    line_value_inr: int


@dataclass(frozen=True)
class CartView:
    call_id: CallId
    retailer_id: RetailerId
    lines: tuple[CartLine, ...]
    order_value_inr: int
    version: int                          # increments on every change; read-back refers to a version


@dataclass(frozen=True)
class OrderRecord:
    """The structured record handed to the distributor system."""
    order_id: OrderId
    call_id: CallId
    run_id: RunId
    retailer_id: RetailerId
    distributor_id: DistributorId
    lines: tuple[CartLine, ...]
    order_value_inr: int
    confirmation_status: str              # "CONFIRMED"
    confirmed_at: datetime
    language: Language
    schema_version: str = CONTRACT_VERSION


@runtime_checkable
class RecoContextBuilder(Protocol):
    """Builds the engine input (history, stock, preferences) for a request. Pure reads."""
    def build(self, request: RecoRequest) -> RecoContext: ...


@runtime_checkable
class OrderService(Protocol):
    """The only place quantities and prices are computed. The LLM passes ids and numbers."""
    def open_cart(self, call_id: CallId, retailer_id: RetailerId) -> CartView: ...
    def set_quantity(self, call_id: CallId, sku_id: SkuId, qty: int) -> CartView:
        """Sets (not adds) the quantity; 0 removes the line. Validates SKU, MOQ and stock,
        places the soft hold. Raises UnknownSku, InvalidQuantity or InsufficientStock."""
    def remove_item(self, call_id: CallId, sku_id: SkuId) -> CartView: ...
    def view(self, call_id: CallId) -> CartView: ...
    def confirm(self, call_id: CallId, cart_version: int, confirmation_text: str) -> OrderRecord:
        """Needs the retailer's explicit confirmation words and the cart version that was read back.
        Raises NotConfirmed if the cart changed since the read-back or the text is empty,
        InsufficientStock if a firm reservation fails."""
    def cancel(self, call_id: CallId) -> None: ...


@runtime_checkable
class OrderSink(Protocol):
    """Hand-off to the distributor system. Called asynchronously with retries."""
    def submit(self, order: OrderRecord) -> None: ...


# ---- Compliance and scheduling -----------------------------------------------
@dataclass(frozen=True)
class GateResult:
    decision: Decision
    reason: ReasonCode
    retry_at: Optional[datetime] = None   # set for DEFER
    detail: str = ""


CALLING_HOURS_IST = ("09:00", "21:00")    # legal window; the gate enforces it, tools may quote it


@runtime_checkable
class ComplianceGate(Protocol):
    def check(self, retailer_id: RetailerId, call_class: CallClass, task_type: TaskType,
              at: datetime, checkpoint: Checkpoint) -> GateResult:
        """Writes a compliance audit row for every call."""
    def suppress(self, retailer_id: RetailerId, reason: str, call_id: Optional[CallId] = None) -> None:
        """Takes effect immediately and cancels pending tasks for the retailer."""
    def is_suppressed(self, retailer_id: RetailerId) -> bool: ...


@dataclass(frozen=True)
class CallbackResult:
    task: CallTask
    requested_text: str
    adjusted: bool                        # True if moved by hours, holidays, caps or capacity
    reason: str = ""


@runtime_checkable
class Scheduler(Protocol):
    def plan_day(self, run_id: RunId, force_all: bool = False) -> Sequence[CallTask]: ...
    def next_due(self) -> Optional[CallTask]: ...
    def mark_started(self, task_id: TaskId, call_id: CallId) -> None: ...
    def complete(self, task_id: TaskId, outcome: Outcome) -> Optional[CallTask]:
        """May create a RETRY task (NO_ANSWER etc.). Returns it if so."""
    def request_callback(self, retailer_id: RetailerId, when_text: str,
                         source_call_id: CallId) -> CallbackResult:
        """when_text is the retailer's own words ("after 5", "in an hour"); code resolves it."""
    def cancel_pending(self, retailer_id: RetailerId, reason: str) -> int: ...
    def set_paused(self, paused: bool, by: str) -> None:
        """Stops (or resumes) dialing new tasks. Calls in progress finish."""


# ---- Conversation ------------------------------------------------------------
@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Mapping[str, Any] = field(default_factory=dict)
    error_code: Optional[str] = None      # e.g. INSUFFICIENT_STOCK
    message: str = ""                     # short, safe to show the model


@dataclass
class CallContext:
    """Mutable per-call session state, owned by the ConversationAgent. Tools may update
    `language` and `identity_verified`. Tools that return retailer data (history, suggestions,
    cart, follow-ups) must raise IdentityNotVerified while `identity_verified` is False."""
    call_id: CallId
    run_id: RunId
    task: CallTask
    retailer: Retailer
    language: Language                    # current language; may change during the call
    identity_verified: bool = False
    end_requested: bool = False           # set by the end_call tool; the agent hangs up after speaking
    # Facts recorded by tools during the call; ConversationAgent.end_call turns them into CallResult.
    outcome: Optional[Outcome] = None     # explicit outcome (end_call tool, wrong number, DNC)
    has_order: bool = False
    has_callback: bool = False
    has_complaint: bool = False
    has_escalation: bool = False
    has_insight: bool = False
    order_id: Optional[OrderId] = None
    language_switches: int = 0


@runtime_checkable
class Tool(Protocol):
    """One thing the model can do. Registered by name; the schema is shown to the model."""
    name: str
    description: str
    parameters_schema: Mapping[str, Any]  # JSON Schema
    def run(self, ctx: CallContext, args: Mapping[str, Any]) -> ToolResult: ...


@dataclass(frozen=True)
class ToolCall:
    call_id: str                          # id the model gave the call (echoed in the tool result)
    name: str
    args: Mapping[str, Any]


@dataclass(frozen=True)
class LLMMessage:
    role: str                             # system | user | assistant | tool
    content: str = ""
    tool_calls: Sequence[ToolCall] = ()   # on assistant messages
    tool_call_id: Optional[str] = None    # on tool messages
    name: Optional[str] = None            # on tool messages: the tool name


@dataclass(frozen=True)
class LLMEvent:
    kind: str                             # "text_delta" | "tool_call" | "done"
    text: str = ""
    tool_call: Optional[ToolCall] = None


@runtime_checkable
class LLMClient(Protocol):
    """Streaming chat with tool calling. Swap vendors behind this."""
    model_id: str
    def stream(self, messages: Sequence[LLMMessage], tools: Sequence[Tool],
               max_tokens: int = 300, temperature: float = 0.3) -> AsyncIterator[LLMEvent]: ...


@dataclass(frozen=True)
class AgentChunk:
    """One piece of what the agent says. Streamed so TTS can start on the first sentence."""
    text: str
    language: Language
    final: bool = False                   # last chunk of this turn
    end_call: bool = False                # hang up after this is spoken
    stage: str = ""


@dataclass(frozen=True)
class CallResult:
    call_id: CallId
    outcome: Outcome
    has_order: bool = False
    has_callback: bool = False
    has_complaint: bool = False
    has_escalation: bool = False
    has_insight: bool = False
    order_id: Optional[OrderId] = None
    summary: str = ""
    language_switches: int = 0


@runtime_checkable
class ConversationAgent(Protocol):
    """The brain for one call. Channel-agnostic: text in, streamed text out."""
    def start_call(self, task: CallTask) -> CallContext: ...
    def opening(self, ctx: CallContext) -> AsyncIterator[AgentChunk]: ...
    def handle_utterance(self, ctx: CallContext, text: str, stt_confidence: float = 1.0) -> AsyncIterator[AgentChunk]: ...
    def end_call(self, ctx: CallContext, reason: str = "") -> CallResult: ...


# ---- Channels (voice or text) --------------------------------------------------
@dataclass(frozen=True)
class Transcript:
    text: str
    is_final: bool
    language: Language
    confidence: float


@runtime_checkable
class SpeechToText(Protocol):
    def stream(self, audio: AsyncIterator[bytes], language_hint: Optional[Language] = None) -> AsyncIterator[Transcript]: ...


@runtime_checkable
class TextToSpeech(Protocol):
    def synthesize(self, text: str, language: Language, voice: Optional[str] = None) -> AsyncIterator[bytes]: ...
    def supported_languages(self) -> Sequence[Language]: ...


@runtime_checkable
class Channel(Protocol):
    """Where the retailer is: a browser phone, a test script, later a telephony provider."""
    def receive(self) -> AsyncIterator[Transcript]: ...
    def send(self, chunk: AgentChunk) -> None: ...
    def hang_up(self) -> None: ...


# ---- Records, memory and events ------------------------------------------------
@dataclass(frozen=True)
class ProfileUpdate:
    retailer_id: RetailerId
    field: str                            # only "notes" and "preferences.*" are accepted
    value: str
    confidence: float
    source_call_id: Optional[CallId] = None
    by: str = "LLM"                       # LLM | HUMAN


@runtime_checkable
class ProfileStore(Protocol):
    def get(self, retailer_id: RetailerId) -> Mapping[str, Any]: ...
    def apply(self, update: ProfileUpdate) -> bool:
        """Rejects forbidden fields and low confidence (returns False). Logs every change.
        A HUMAN value is never overwritten by an LLM update."""


@runtime_checkable
class FollowUpStore(Protocol):
    def create(self, kind: FollowUpKind, retailer_id: RetailerId, call_id: CallId, text: str,
               due_at: Optional[datetime] = None) -> str: ...
    def open_items(self, retailer_id: RetailerId) -> Sequence[Mapping[str, Any]]: ...


@runtime_checkable
class CallLog(Protocol):
    def save_call(self, result: CallResult, ctx: CallContext) -> None: ...
    def save_transcript(self, call_id: CallId, turns: Sequence[Mapping[str, Any]]) -> None:
        """Spoken text lives only here, in the call folder."""


@runtime_checkable
class EventSink(Protocol):
    """Non-blocking. Implementations queue and flush in the background."""
    def emit(self, event: Event) -> None: ...
