# Recommendation API and Sync vs Async Rules

Two decisions from the product owner: (1) keep the first recommendation engine **simple**, but put it behind a clean API so the backend can be swapped later without touching the rest of the system; (2) keep everything that is not needed to answer the retailer **asynchronous**. Open decisions are marked **[DECIDE]**.

---

## 1. Recommendation API

> **Contract first.** The binding definition is `RecommendationEngine` and `RecommendationService` in [`src/marico/contracts.py`](../src/marico/contracts.py), explained in [12-interface-contracts.md](12-interface-contracts.md). The REST endpoints below are an optional adapter over those interfaces and are not needed for the prototype. The request and response fields below map to `RecoRequest`, `RecoItem` and `RecoResult`.

### Design rules
- The agent, planner and dashboard only talk to the API, never to an engine directly.
- An engine only proposes candidates. A **guard layer** that sits outside every engine applies the hard rules, so any backend (rules, ML, an LLM) is safe to plug in.
- Every response says which engine and version produced it, and every offer and answer is logged as an event (`reco.offered`, `reco.responded`, see the analytics doc), so engines can be compared on real results.

### Endpoints

**`POST /v1/recommendations`**: get suggestions for a retailer.

Request:
```json
{
  "request_id": "optional, for idempotency",
  "mode": "PRECALL",              // PRECALL (batch, before the call) or INCALL (live, re-rank)
  "retailer_id": "R003",
  "call_id": "CALL-20261120-00012",
  "sim_clock": "2026-11-20T10:02:00+05:30",   // the simulation clock (the real clock in production)
  "run_id": "RUN-0001",
  "call_class": "SERVICE",
  "cart": [{"sku_id": "P001", "qty": 15}],
  "already_offered": [{"sku_id": "P006", "response": "DECLINED"}],
  "kinds": ["REPLENISH", "CROSS_SELL", "UPSELL"],
  "max_items": 5
}
```

Response:
```json
{
  "request_id": "...",
  "engine": {"name": "rules", "version": "1.0.0"},
  "generated_at": "2026-11-20T10:02:11Z",
  "latency_ms": 7,
  "items": [{
    "sku_id": "P001", "kind": "REPLENISH", "rank": 1,
    "suggested_qty": 12, "max_qty": 134,
    "reason_code": "DUE_BY_HISTORY", "reason_text": "Last ordered 12 units 28 days ago",
    "stock_available": 134, "unit_price_inr": 176, "score": 0.82
  }],
  "constraints_applied": ["STOCK_CAP", "NO_REPEAT_DECLINED", "MAX_ONE_CROSS_SELL"]
}
```

**`GET /v1/alternatives?retailer_id=&sku_id=`**: in-stock substitutes when the retailer asks for something unavailable (CS03). Same item format.

**`POST /v1/recommendations/{request_id}/feedback`**: `sku_id`, `response` (ACCEPTED, MODIFIED, DECLINED, NO_RESPONSE), `final_qty`. Written as events, never blocks the call (see section 3).

**`GET /v1/engines`** and **`PUT /v1/engines/active`**: list backends and choose which one serves live traffic.

### Code interface
```python
class RecommendationEngine(Protocol):
    name: str
    version: str
    def recommend(self, req: RecoRequest, ctx: RetailerContext) -> list[Candidate]: ...
    def alternatives(self, retailer_id: str, sku_id: str, ctx: RetailerContext) -> list[Candidate]: ...
```
Engines are registered by name, and config selects the active one. To add a new engine, write a class with these two methods.

### Guard layer (applies to every engine)
1. The SKU exists and is in `dim_sku`.
2. Quantity is a whole number, at least the MOQ, and at most **stock minus open reservations** at the retailer's distributor. Out-of-stock SKUs never appear.
3. No duplicates, none already in the cart, none the retailer declined earlier on this call.
4. **One unprompted extra per call.** At most one item that the retailer did not ask for and that is not part of their normal restock: a `CROSS_SELL` or `UPSELL` item counts, and so does a `REPLENISH` item the retailer has not mentioned **when it is offered as an extra after they finish ordering** (for example the Saffola suggestion in CS14). Items offered in the opening restock proposal do not count. At most `max_items` in total, and the basket budget from section 2 applies.
5. Sorted by rank, with REPLENISH items before cross-sell.

### Operating modes
- **Timeouts and fallback:** in-call requests have a 50 ms limit. If the active engine is slow or fails, the API serves the list prepared before the call, or the baseline `rules` engine, and records `fallback = true`.
- **Shadow mode:** a candidate engine can run in parallel asynchronously on real requests. Its output is logged but never served, so we can compare it offline against the active engine before switching.
- **Version in every call:** `engine.name` and `engine.version` are stored on `fct_recommendations`, so results can be split by engine.

---

## 2. First engine (`rules` v1): deliberately simple

Inputs are the workbook sheets only, read at the simulation clock date.

1. **Replenishment candidates.** For each of the retailer's SKUs in history, a SKU is a candidate when `days_since_last_order >= 0.8 x (30 x last_order_qty / average_monthly_qty)`, which means the last order should be running out. `overdue_ratio` = `days_since_last_order / (30 x last_order_qty / average_monthly_qty)`. Suggested quantity = `round(average_monthly_qty x days_since_last_order / 30)`, never more than 1.5 x the last order quantity. These constants are tunable.
   - **Why a basket budget is needed (checked):** the candidate rule alone marks 646 of 1,000 history rows as due, so every retailer has several candidates, and the full suggested basket is a median 1.3 times the retailer's typical order value (up to 3.5 times).
2. **Ranking and basket budget.** Rank candidates by preferred brand first, then by `overdue_ratio` (most overdue first), then by value. Add items in rank order and **stop when the suggested basket value reaches `basket_budget_factor x Typical_Order_Value_INR`** (default 1.2) or the item limit is reached, whichever comes first. The last item that would pass the budget is dropped, or its quantity is reduced to fit. The retailer-level "due" decision belongs to the planner, and this engine only chooses which SKUs to offer and how many.
3. **Cross-sell** from the retailer's `Cross_Sell_Opportunity` tag, using this mapping (to be stored in a config table, not code):

| Tag | SKUs |
|---|---|
| Saffola Gold replenishment | P006, P007 |
| Parachute 200 ml to 500 ml trade-up | P001 (as UPSELL from P002) |
| Livon / Set Wet personal care cross-sell | P012, P013, P014, P015 |
| Saffola Oats cross-sell | P009, P010, P011 |
| No clear opportunity | none |

   The suggested quantity is the retailer's average monthly quantity if they have bought the SKU, otherwise a small trial quantity (default 2). It is capped by stock.
4. **Alternatives** for an unavailable SKU: in-stock SKUs of the same brand and category first, then the same category, ordered by price distance.
5. **Reason codes:** `DUE_BY_HISTORY`, `PREFERRED_BRAND`, `TAG_CROSS_SELL`, `TRADE_UP`, `STOCK_ALTERNATIVE`.

Not in v1: learning from accepted or declined offers, margin, seasonality, promotions, basket analysis. All of these can arrive later as new engines behind the same API.

---

## 3. What is synchronous and what is asynchronous

**Rule: during a call, only work that changes what the agent says next is synchronous. Everything else goes through a queue.**

| Work | Mode | Notes |
|---|---|---|
| Speech-to-text, LLM, text-to-speech, barge-in | Sync | The conversation itself |
| Product match, quantity parse, stock check on the retailer's words | Sync, in memory, runs before the LLM call | The read-only pre-lookup (below) |
| Order engine: cart changes, totals, read-back text | Sync, in memory | Under 20 ms |
| Recommendations for the call | **Prepared before the call** (async), served from memory | In-call re-rank is optional and has a 50 ms limit |
| Confirming the order and reserving stock | Sync, one quick write | The only required write during a call |
| Setting do-not-call after "don't call again" | Sync to memory, async to the database | The in-memory set is updated before the agent replies |
| Compliance gate before dialing | Sync, just before the call starts | Not during the call |
| Events, turn logs, tool logs, transcripts | **Async** | Written to a queue and flushed in the background |
| Recommendation feedback | **Async** | |
| Profile updates and call summary | **Async, after hang-up** | |
| Callback, complaint and escalation records | Created in memory during the call, persisted async | The agent can say "done" without waiting for the database |
| Analytics tables, quality checks, metrics | **Async** (batch) | |
| Order sent to the distributor system | **Async with retries** | The retailer is told the order is captured, not that the distributor has processed it |
| Shadow engines | **Async** | |
| Cost and latency metrics | **Async** | |

**Queue and safety:** use an in-process queue with a local disk write-ahead log for the prototype, and a real broker later (Redis streams or similar). Each message has an `event_id` so a retry never creates a duplicate. If a background write fails, it retries, and a failure alert is raised. If the process stops, the log is replayed on restart. **Order confirmations are written to disk before the agent says "your order is confirmed".**

**Pre-lookup (read-only):** after each retailer utterance, code (not the LLM) resolves product names and quantities and checks stock, then puts the results in the LLM prompt as "lookup results". This saves a tool round trip on most turns (see the latency doc). It never makes changes such as adding to the cart, confirming or reserving.

---

## 4. Tests

- Swap the engine in config and confirm that nothing else changes and the guard layer still applies.
- A deliberately bad engine (returns out-of-stock SKUs and huge quantities) is fully corrected by the guard layer.
- A slow engine triggers the fallback within 50 ms and logs it.
- Shadow mode never changes what is served.
- Killing the process after an order confirmation loses no order, and replay creates no duplicate.
- Every offered item has a matching response event, even `NO_RESPONSE`.

## 5. Open decisions

1. The constants in the v1 rules (0.8 due ratio, 1.5 x cap, 1.2 basket budget factor, trial quantity 2). We tune these once we can see offer acceptance.
2. Whether the API runs as a separate service or as an in-process module in the prototype. Recommendation: in-process behind the same interface now, and a service later.
3. The queue technology for production.
4. Whether the distributor system handoff needs an acknowledgement before the agent confirms (a policy question for Marico).
