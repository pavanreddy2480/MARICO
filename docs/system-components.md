# Marico AI Telecalling Agent: System Components

Source: `challange.docx` (the brief) and `data.xlsx` (synthetic data).
Goal: an AI voice agent that calls a General Trade retailer, works out what they need, recommends products, captures an order with explicit confirmation, and writes a structured order record. It also has to handle exceptions such as callbacks, complaints and escalation.

This doc splits the system into components so we can plan each one separately. Open decisions are marked **[DECIDE]**.

---

## 0. Big picture

```
            ┌───────────────────────────── Call Orchestrator ─────────────────────────────┐
 Campaign   │                                                                             │
 Planner ──►│  Telephony / Voice I/O  ⇄  STT  ⇄  Dialogue Manager (LLM + state)  ⇄  TTS  │
 (who/when) │                                   │        ▲                                │
            └───────────────────────────────────┼────────┼────────────────────────────────┘
                                                │ tools  │ context
                    ┌───────────────────────────▼────────┴───────────────────┐
                    │ Data layer: Retailer / Product / History / Inventory /  │
                    │ Preferences   +  Recommendation Engine  +  Order Engine │
                    └───────────────────────────┬────────────────────────────┘
                                                ▼
                 Outputs: Order records (OMS JSON) · Callback tasks · Complaints /
                 escalations · DNC flags · Market insights · Call logs + transcripts
                                                ▼
                               Ops dashboard / demo UI · Evaluation harness
```

---

## 1. Data layer (ingestion and access)

**What it does:** loads the workbook into a queryable store and exposes clean read and write functions for every other component.

| Sheet | Rows | Key | Notes |
|---|---|---|---|
| Retailer_Master | 100 | Retailer_ID | 10 languages (Hindi 30, Tamil 15, Gujarati/Marathi/Telugu 10 each, others 5). 10 distributors D001–D010 with 10 retailers each. |
| Product_Master | 20 SKUs | SKU_ID | Brands: Parachute, Saffola, Livon, Set Wet, Nihar. Has a billing price, MRP, selling unit and MOQ (all MOQs are 1). |
| Purchase_History | 1,000 | Retailer_ID + SKU_ID | One row per retailer and SKU (no duplicates). Has last, previous and average monthly quantity and days since last order. |
| Distributor_Inventory | 200 | Distributor_ID + SKU_ID | 141 Available, 43 Low stock, 16 Out of stock. One snapshot dated 2026-11-20. |
| Retailer_Preferences | 100 | Retailer_ID | Calling window, preferred brands, purchase frequency, typical order value, cross-sell tag and DNC flag (3 retailers are Yes). |
| Call_Scenarios | 19 | Scenario_ID | The brief says 20, but the sheet has 19 (CS01–CS19). We use these as test cases. |

**Things in the data to handle:**
- The README says 100 inventory rows, but the sheet has 200.
- **R001 Sharma Traders, the retailer in the brief's sample call, has `Do_Not_Call = Yes`.** The agent must not call R001. We should show that it gets skipped on purpose.
- Selling units vary: piece, sachet, 1-litre pack, 5-litre pack. "10 litres of Saffola Gold" could mean 10 × P006 or 2 × P007. The README says to treat it as 10 × 1 L.
- No box or case size is given, so the agent can't convert boxes to pieces and has to ask (CS07).

**[DECIDE]** Storage: SQLite (simple and queryable) vs pandas in memory vs Postgres. Recommendation: SQLite for the prototype.

**Write tables we add:** `orders`, `order_lines`, `callbacks`, `escalations`, `complaints`, `dnc_updates`, `market_insights`, `call_log`.

---

## 2. Campaign planner ("when to call")

**What it does:** builds the day's call list and the order of calls.

- Leaves out retailers with DNC = Yes.
- Due score: `Days_Since_Last_Order` compared with `Purchase_Frequency_Days`. Retailers who are due or overdue go first.
- Value weight: Typical_Order_Value and Segment.
- Schedules each call inside `Preferred_Calling_Window`.
- Retries if nobody answers, and adds callbacks that were requested earlier.

**Output:** a call queue `[retailer_id, scheduled_time, priority, reason]`.
**Deliverable link:** Business logic, "When to call a retailer".

---

## 3. Retailer context builder (pre-call brief)

**What it does:** before each call, puts together a compact context pack for the LLM:
- Name, city, language, outlet type, segment and distributor.
- The top SKUs from history (last and previous quantities, average monthly quantity, days since last order).
- Which SKUs are due for replenishment.
- Live stock at the retailer's distributor for the relevant SKUs.
- Preferred brands, the cross-sell tag and the typical order value.
- Any open complaints or callbacks.

**Privacy rule (CS15):** this context is only revealed after the person on the call confirms they are the named retailer.

---

## 4. Recommendation engine ("what to recommend and how much")

**What it does:** gives a ranked list of SKUs with suggested quantities.

- **Replenishment:** a suggested quantity based on `Average_Monthly_Quantity × (days since last order / 30)`, blended with the last order quantity. This is capped at the distributor's available stock.
- **Cross-sell:** uses the `Cross_Sell_Opportunity` tag (Saffola Gold replenishment, Oats cross-sell, Livon/Set Wet, Parachute 200 → 500 ml trade-up). At most **one** suggestion per call, and the agent accepts a "no" (CS14).
- **Upsell:** a pack trade-up such as 200 ml → 500 ml or 1 L → 5 L where it lowers the per-unit price.
- Never suggests out-of-stock SKUs. If a SKU is out of stock, it offers the closest in-stock alternative (same category or brand) without pushing (CS03).

**Deliverable link:** Business logic, "what to recommend, how much, when to cross-sell".
**[DECIDE]** Rules only, or rules plus a simple score (for example recency × frequency × margin)? Recommendation: rules for the prototype, with the scoring explained as a roadmap item.

---

## 5. Voice I/O (telephony, STT and TTS)

**What it does:** handles the audio in and out.

- **Telephony:** a simulated call is enough. The brief requires simulated or consent-based calling only. Options are a browser WebRTC "phone", Twilio, or Exotel/Plivo for India.
- **STT:** needs Indian languages and code-mixed Hindi-English. Candidates: Sarvam, Deepgram, Google STT, Whisper, AI4Bharat IndicConformer.
- **TTS:** natural Indic voices. Candidates: Sarvam Bulbul, ElevenLabs, Google, Azure.
- Needs to handle barge-in (the retailer interrupting), voice activity detection, low latency (target under about 1.5 s per turn) and STT confidence scores (CS18 unclear speech).

**[DECIDE]** Whether to use a voice-agent platform (Vapi, Retell, LiveKit Agents, Pipecat) or connect STT, LLM and TTS ourselves. Recommendation: LiveKit or Pipecat for control, or Vapi/Retell for speed.
**[DECIDE]** Which languages to demo. Recommendation: Hindi and English (with switching) as the main pair, plus one southern language, for example Tamil.

---

## 6. Dialogue manager (LLM + conversation state)

**What it does:** the agent's brain. An LLM with a system prompt, the retailer context and tool calls, wrapped in an explicit state machine so the call can't skip steps.

**Call stages:**
`GREET → VERIFY_IDENTITY → PERMISSION ("2 minutes?") → STOCK_CHECK / NEEDS → RECOMMEND → CAPTURE_ITEMS ⇄ CLARIFY → CROSS_SELL (max 1) → READ_BACK → CONFIRM → CLOSE`
Side exits: `CALLBACK`, `ESCALATE`, `COMPLAINT`, `NOT_INTERESTED`, `WRONG_PERSON`, `DNC`.

**Tools the LLM can call:**
`get_retailer_context`, `search_product(text)`, `check_stock(sku)`, `get_recommendations()`, `add_item / update_item / remove_item`, `get_cart_summary()`, `confirm_order()`, `schedule_callback(time)`, `log_complaint(text)`, `escalate(reason)`, `set_dnc()`, `log_insight(text)`.

**Guardrails:**
- No discounts that aren't authorised (CS08).
- Never guesses quantities or SKUs (CS11, CS12, CS18).
- Never discloses history before identity is verified (CS15).
- Replies in the retailer's language and follows a switch mid-call without losing context (CS05).

**[DECIDE]** Which LLM: a fast model for live turns (latency matters) vs a stronger model. Needs tool calling and good Hinglish.

---

## 7. Product and quantity understanding (NLU helpers)

**What it does:** turns what the retailer says into a SKU and a quantity, so the LLM isn't left to do it unchecked.
- **SKU resolver:** fuzzy and alias matching ("Parachute chhota" or "small bottle" → P002, P004 or P005, so the agent asks which one). It also handles brand nicknames and transliteration.
- **Quantity parser:** Hindi and regional numbers ("darjan" = 12, "aadha", "pandrah"), litres vs packs, and "boxes" (ask, don't convert).
- Relative quantities ("same as last time", "a few more") either map to history or trigger a clarifying question.

---

## 8. Order engine (cart, validation and the OMS record)

**What it does:** the single source of truth for the order during the call.
- Cart state with add, update and remove, so the latest quantity wins (CS04, CS17).
- Validation: the SKU exists, quantity ≥ MOQ, and quantity ≤ `Available_Stock_Units` at the retailer's distributor (CS13: tell the retailer what's available and offer to revise).
- Order value = Σ qty × `Distributor_Billing_Price_INR`. MRP is for reference only.
- Read-back text is generated from the cart, not written freely by the LLM.
- When the retailer explicitly confirms, it writes the structured record:

```json
{
  "order_id": "ORD-20261208-0001",
  "retailer_id": "R003", "distributor_id": "D001",
  "lines": [{"sku_id": "P001", "qty_units": 15, "unit_price_inr": 176, "line_value_inr": 2640}],
  "order_value_inr": 2640,
  "confirmation_status": "CONFIRMED",
  "language": "Hindi", "call_id": "...", "created_at": "..."
}
```
- Optionally reserves stock so that two orders in one session can't use the same units.

**[DECIDE]** How to integrate with the OMS: a REST endpoint (for example FastAPI `POST /orders`) plus JSON or CSV export.

---

## 9. Exception handling and escalation

| Trigger | Action | Scenario |
|---|---|---|
| Busy / call later | Create a callback task with the time, and don't push an order | CS02 |
| Complaint about the last order | Acknowledge, log a complaint, escalate | CS06 |
| Asks for a human | Offer a callback from a sales rep and log the escalation | CS10 |
| Not interested | Close politely, no order | CS09 |
| Wrong person | Apologise, disclose nothing, end the call | CS15 |
| "Don't call again" | Set the DNC flag and close | CS16 |
| Discount request | Politely decline and offer to pass it to the rep | CS08 |
| Competitor promo or market info | Log a market insight, no forced order | CS19 |
| Repeated STT failure or confusion | Escalate after N retries | CS18 |

**Deliverable link:** Business logic, "When to escalate".

---

## 10. Call orchestrator and logging

- Runs the queue from component 2, starts each call, and handles retries and no-answer.
- Stores the full transcript, the stage timeline, tool calls, the outcome code (ORDER / CALLBACK / ESCALATED / DECLINED / DNC / WRONG_PERSON) and latency metrics.

---

## 11. Ops dashboard / demo UI

For the live demo and for judges to see what's happening (the brief warns that UI polish isn't scored on its own):
- Pick a retailer, then "Call" (a browser mic or a phone).
- A live transcript, plus a side panel showing the retailer context, the cart and stock checks as they happen.
- Lists of orders, callbacks, escalations and DNC.
- KPI tiles: calls, conversion rate, AOV, lines per order, cross-sell acceptance.

---

## 12. Evaluation and test harness

- A text-mode simulator, where an LLM plays the retailer, runs all 19 Call_Scenarios automatically and checks each one's pass criteria.
- Rehearses the six surprise scenarios (Hindi→English switch, out-of-stock request, complaint, mid-call quantity change, boxes vs pieces, refusal followed by a callback).
- Regression tests on the order engine: stock caps, totals and the latest quantity winning.

---

## 13. Written deliverables (non-code)

| Deliverable | Comes mostly from |
|---|---|
| A. Working prototype | Components 1–12 |
| B. Architecture plus a roadmap to scale to 5 lakh calls a day | 5, 6, 10, plus a scaling note: horizontal workers, telephony concurrency, cost per call, caching, batching with the planner |
| C. Business logic (when to call, what and how much, cross-sell, escalation) | 2, 4, 9 |
| D. Business impact (engagement, productivity, conversion, AOV, assortment, cost per order) | 11 KPIs plus assumptions |
| E. Roadmap from prototype to production | Integrations (DMS/OMS), consent and TRAI compliance, more languages, learning from outcomes, human-in-the-loop |

---

## Suggested build order

1. Data layer and order engine (pure Python, testable).
2. Recommendation engine and context builder.
3. Dialogue manager in **text mode**, plus the scenario harness. Get CS01–CS19 passing.
4. Add voice I/O (STT and TTS) on top.
5. Demo UI and dashboard.
6. Campaign planner and the written deliverables.

## Open questions for us

1. Tech stack: Python + FastAPI? Which voice platform and which LLM?
2. Demo languages: Hindi + English + one regional language?
3. Real phone calls (Twilio/Exotel to our own numbers) or a browser-only simulated call?
4. Deadline and team split per component?
