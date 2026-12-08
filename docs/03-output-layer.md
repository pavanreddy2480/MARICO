# Output Layer

Everything the system produces: orders, tasks, dashboards, test results and the written deliverables.

Part of the Marico AI telecalling agent. See [system-components.md](system-components.md) for the overview and how the three layers connect. Open decisions are marked **[DECIDE]**. Section numbers are kept from the first draft.

---

## 8. Order engine (cart, validation and the OMS record)

**What it does:** the single source of truth for the order during the call.
- Cart state with add, update and remove, so the latest quantity wins (CS04, CS17).
- Validation: the SKU exists, quantity ≥ MOQ, and quantity ≤ the stock available at the retailer's distributor (the workbook snapshot minus other calls' holds and reservations) (CS13: tell the retailer what's available and offer to revise).
- Order value = Σ qty × `Distributor_Billing_Price_INR`. MRP is for reference only.
- Read-back text is generated from the cart, not written freely by the LLM.
- When the retailer explicitly confirms, it writes the structured record:

```json
{
  "order_id": "ORD-20261120-00001",
  "call_id": "CALL-20261120-00001", "run_id": "RUN-0001",
  "retailer_id": "R003", "distributor_id": "D001",
  "lines": [{"sku_id": "P001", "product_name": "Parachute Coconut Oil", "pack_size": "500 ml",
             "qty_units": 15, "unit_price_inr": 176, "line_value_inr": 2640}],
  "order_value_inr": 2640,
  "confirmation_status": "CONFIRMED",
  "confirmed_at": "2026-11-20T10:07:41+05:30",
  "language": "Hindi", "schema_version": "1.3.0"
}
```
- Stock reservation is **required**: a soft hold when an item is added to the cart, a firm reservation on confirmation (see section 15 of the data-layer doc). If the firm reservation fails, the agent tells the retailer and offers the available quantity.
- Each confirmed order writes its event to the outbox in the same transaction.

**Decided:** a mock OMS endpoint (FastAPI `POST /orders`) plus JSON and CSV export. The order is sent asynchronously with retries, and the retailer is told the order is captured, not processed.

---

## 11. Ops dashboard / demo UI

> The live operations and analytics dashboard is designed in [09-live-dashboard.md](09-live-dashboard.md). This section covers only the demo flow.

For the live demo and for judges to see what's happening (the brief warns that UI polish isn't scored on its own):
- Pick a retailer, then "Call" (a browser mic or a phone).
- A live transcript, plus a side panel showing the retailer context, the cart and stock checks as they happen.
- Lists of orders, callbacks, escalations and DNC.
- KPI tiles: calls, conversion rate, AOV, lines per order, cross-sell acceptance.

---

## 12. Evaluation and test harness

- **Scripted fixtures (the main tests):** each of the 19 Call_Scenarios has a scripted retailer, a list of retailer turns written by hand, run in text mode against the agent. Each fixture has pass checks on the outcome (order lines, callbacks, flags, nothing disclosed and so on). Scripted fixtures are repeatable, so they are used for regression.
- **LLM-played retailer (optional extra):** an LLM can play the retailer for variety and for the live demo rehearsal. Its runs are explored by a person, not used as pass or fail tests.
- **Demo retailer:** the brief's sample retailer, Sharma Traders (R001), is marked do-not-call, so it is never called and the flag is never overridden. The demo uses another retailer from the due list (see the worked example in deliverable C for R043, Sai Kirana Store, a Hindi retailer who is due).
- Rehearses the six surprise scenarios (Hindi→English switch, out-of-stock request, complaint, mid-call quantity change, boxes vs pieces, refusal followed by a callback).
- Regression tests on the order engine: stock caps, totals and the latest quantity winning.

---

## 13. Written deliverables (non-code)

| Deliverable | Comes mostly from |
|---|---|
| A. Working prototype | Components 1–12 |
| B. Architecture plus a roadmap to scale to 5 lakh calls a day (written: [deliverables/B-architecture-and-scale.md](deliverables/B-architecture-and-scale.md)) | 5, 6, 10, plus a scaling note: horizontal workers, telephony concurrency, cost per call, caching, batching with the planner |
| C. Business logic (when to call, what and how much, cross-sell, escalation) (written: [deliverables/C-business-logic.md](deliverables/C-business-logic.md)) | 2, 4, 9 |
| D. Business impact (engagement, productivity, conversion, AOV, assortment, cost per order) (written: [deliverables/D-business-impact.md](deliverables/D-business-impact.md)) | 11 KPIs plus assumptions |
| E. Roadmap from prototype to production (written: [deliverables/E-roadmap-to-production.md](deliverables/E-roadmap-to-production.md)) | Integrations (DMS/OMS), consent and TRAI compliance, more languages, learning from outcomes, human-in-the-loop |
