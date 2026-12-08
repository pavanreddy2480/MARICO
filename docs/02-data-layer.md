# Data Layer

Holds everything the agent knows: master data, history, stock, recommendations and memory of past calls.

Part of the Marico AI telecalling agent. See [system-components.md](system-components.md) for the overview and how the three layers connect. Open decisions are marked **[DECIDE]**. Section numbers are kept from the first draft.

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

**Decided:** SQLite (WAL mode) for the prototype, Postgres later.

**Tables we add** (the canonical list; each is defined in the doc named):
- Orders and stock (docs 03, 02 section 15): `orders`, `order_lines`, `stock_reservations`, `outbox`.
- Calls and tasks (docs 01, 04): `call_tasks`, `call_attempts`, `calls`, `follow_ups` (callbacks, complaints, escalations and market insights, told apart by `kind`).
- Compliance (doc 04): `suppression_list`, `contact_consent`, `dnd_registry_cache`, `holiday_calendar`, `calling_policy`, `compliance_audit`.
- Memory (section 14): `retailer_profile`, `profile_changes`, `settings`.
- Configuration and helper data, generated or handwritten (doc 14): `cross_sell_map`, `product_aliases`, `number_words`, `cost_rates`, `past_orders`, `past_order_lines`.
- Events (doc 05): the event log files.

---

## 3. Retailer context builder (pre-call brief)

> **Partly superseded.** The opening context is small (section 15, item 6). Use this section for what the builder *can* fetch, and load the rest through tools on demand.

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

> **Superseded by [07-recommendation-api-and-async.md](07-recommendation-api-and-async.md)**, which defines the API, the guard layer and the v1 rules.

**What it does:** gives a ranked list of SKUs with suggested quantities.

- **Replenishment:** a suggested quantity based on `Average_Monthly_Quantity × (days since last order / 30)`, blended with the last order quantity. This is capped at the distributor's available stock.
- **Cross-sell:** uses the `Cross_Sell_Opportunity` tag (Saffola Gold replenishment, Oats cross-sell, Livon/Set Wet, Parachute 200 → 500 ml trade-up). At most **one** suggestion per call, and the agent accepts a "no" (CS14).
- **Upsell:** a pack trade-up such as 200 ml → 500 ml or 1 L → 5 L where it lowers the per-unit price.
- Never suggests out-of-stock SKUs. If a SKU is out of stock, it offers the closest in-stock alternative (same category or brand) without pushing (CS03).

**Deliverable link:** Business logic, "what to recommend, how much, when to cross-sell".
**Decided:** rules only for the prototype behind a swappable API (see doc 07). Scoring is a roadmap item.

---

## 14. Memory, call records and retention

**Decisions so far (from our discussion):** no vector search for now; files in nested folders; 6-month default retention that can be changed in settings; the LLM and humans can both edit the retailer profile.

**Storage layout**
The canonical folder layout is in [05-data-pipeline-and-analytics.md](05-data-pipeline-and-analytics.md), section 2. In short:
```
data/
  operational/marico.sqlite             # structured records and the retailer profile
  raw/calls/<YYYY>/<MM>/<DD>/<call_id>/
      transcript.json                   # turns, timestamps, STT confidence (the only place spoken text lives)
      summary.md                        # 3-5 line summary used as next-call context
      tool_calls.json                   # every tool call and result
      audio.<ext>                       # only if audio recording is enabled (not in the prototype)
  raw/events/dt=YYYY-MM-DD/events.jsonl # the event log
  synthetic/                            # generated inputs (doc 14)
  exports/retailers/<retailer_id>/profile.json  # exported snapshot, for humans
```

**Tables:** see the list in section 1.

**Retention**
- Default 6 months, set in `settings` (`retention_days`). A daily job deletes call folders and rows older than the limit.
- Orders, complaints and the DNC flag are kept longer than transcripts and audio. **Decided defaults (configurable, legal to confirm):** orders and complaints 24 months, do-not-call records until erased, transcripts and audio 6 months.
- A DNC request or erasure request takes effect right away.

**Profile editing** (the edit rules in section 15, item 9, replace the older rule here; the LLM may only write notes and preferences)
- The LLM can update the profile after a call without human approval, using validated structured updates. Low-confidence facts are not written.
- A human can view and edit any field at any time, and a human edit wins over the LLM.
- Every change goes into `profile_changes` (who, when, old value, new value, source call_id). That gives a visible history and a way to undo a change.
- A query view lets a human see the profile, recent calls and open items for any retailer.

**Privacy rules**
- Profile and history are only used in a call after identity is verified (CS15).
- Free-text notes are stored but not read aloud to the retailer.
- Access to transcripts and profiles is limited to authorised roles (**decided**: operators see the live screen, reps and supervisors see transcripts, analysts see data without personal details, admins manage settings). The prototype has one user who holds all roles.

---

## 15. Design decisions (after the first review)

1. **Simulation clock.** One config value with a start date and time (default **2026-11-20 09:00 IST**, the date of the history and stock snapshots) and a speed factor. The planner, gate, slots, stock checks and demo all read it, and in production it is the real clock. The agent gets the time through the `get_current_time()` tool and a line in each turn's prompt (see the campaign doc, section 6). `as_of_date` is the date part. "Days since last order" is recomputed as `as_of_date - Order_Date`.
2. **History is per SKU, not per order.** Use the rows to decide which SKUs to suggest and how much. `Typical_Order_Value_INR` is the target basket size. Do not add up last quantities and compare them to it (that sum is about 2.8 times the typical value).
3. **Stock reservation (required).** About 10 retailers share each distributor's stock. When an item goes into the cart, the order engine places a **soft hold** in `stock_reservations` (status HELD, expires after 10 minutes and is refreshed on every cart change, so it outlasts a typical call; it is released when the call ends). When the retailer confirms, holds become firm (status RESERVED). Holds are released if the item is removed, the hold expires or the order is cancelled. `check_stock` returns `Available_Stock_Units` minus open holds and reservations. If a firm reservation still fails at confirmation, the agent says so and offers the quantity that is available.
4. **Language.** Always the retailer's own `Preferred_Language`, never inferred from the state (Maharashtra has both Hindi and Marathi retailers).
5. **Units.** Quantities are sellable units. Saffola Gold 10 litres is 10 x P006 (1 L), per the README. Boxes, cases or kg with no conversion in the data are never converted; the agent asks.
6. **Small, two-phase context.** Before identity is confirmed the prompt holds only the display name, language and rules. After `confirm_identity(YES)` it gets: 3 to 5 suggested SKUs with quantities, stock for them, and open items (callbacks, complaints), all prepared in memory beforehand. Everything else comes from tools when needed: `get_product_info`, `check_stock`, `get_recommendations`. Never load all 20 SKUs or all history.
7. **The LLM never computes money or quantities.** The order engine does. The LLM passes SKU IDs and quantities.
8. **Where data lives.**

| Data | Store |
|---|---|
| Reference data (retailers, products, history, preferences, inventory) | SQLite tables, loaded from the workbook |
| Call tasks, orders, reservations, callbacks, complaints, escalations, profiles, profile changes, settings, **outbox** | SQLite (prototype), Postgres in production |
| Transcripts, summaries, tool logs, audio | Files in the nested folders from section 14 |
| Live call state (cart, stage, identity verified) | In memory, written to the database at key moments |

   SQLite handles one writer at a time, so the 5 lakh calls a day roadmap needs Postgres (and Redis for live state). In the prototype, turn on WAL mode and give the background writer its own connection that writes in batches.

   **Outbox:** every change to an order, task, reservation, suppression or profile writes its event row to an `outbox` table in the **same transaction**. A background job publishes outbox rows to the event log, so the database and the events cannot disagree. A nightly check compares order counts and values between the two.

9. **Profile edit rules (replaces the open edit rule in section 14).** The LLM may write only notes and preferences (language habits, best time to call, product likes and dislikes, objections). It may never write prices, discounts, DNC or business rules. Each LLM edit stores a confidence score and the source call. Low-confidence facts are dropped. A human edit cannot be overwritten by the LLM. Any change can be undone from `profile_changes`.
10. **Consent and compliance.** Designed in [04-compliance-and-scheduler.md](04-compliance-and-scheduler.md). Call recording, disclosing that the caller is an AI, permitted calling hours, and the do-not-call registry. These affect the planner and retention.
11. **Run IDs and reset.** Every simulation run has a `run_id`, carried on tasks, calls, orders, reservations and events. A reset command restores the stock snapshot and clears reservations, so a second run does not start with the first run's depleted stock. Analytics can filter by `run_id`.
12. **Do-not-call flag.** The workbook's `Do_Not_Call_Flag` is imported once into the suppression list at load (see the compliance doc). After that the suppression list is the only source.
