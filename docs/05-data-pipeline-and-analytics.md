# Data Organization for Pipelines and Analytics

Everything the system collects or generates (calls, turns, orders, recommendations, tasks, compliance decisions, stock) has to be easy for a person to query and for a pipeline to load. This doc sets the rules for that. It sits across all layers and builds on section 14 (memory and retention) of the data-layer doc and the compliance doc. Open decisions are marked **[DECIDE]**.

> **One-day prototype scope (see doc 13).** Build only: the event log as JSON Lines, the operational SQLite tables, the transcript folders, and a simple report that DuckDB runs over them. The Parquet silver and gold zones, the star schema, the quality-check suite and the generated data dictionary are design for later, written so the prototype's data can feed them without change.

---

## 1. Principles

1. **Capture events once, derive everything else.** The system writes immutable, timestamped facts. Tables for analysis are built from them, never edited by hand.
2. **Operational store is not the analytics store.** The call-time database (SQLite, then Postgres) serves the agent. Analytics reads a copy in a columnar format so queries never slow down a live call.
3. **Same names, same keys, everywhere.** One ID format and one vocabulary for every table.
4. **Record what was offered, not just what was ordered.** Conversion and recommendation quality cannot be measured without offers and refusals.
5. **Personal data is separated, not scattered.** Analytics tables use pseudonymous IDs. Names and phone numbers stay in one restricted table.
6. **Every table has a data dictionary and automated quality checks.**

---

## 2. Three storage zones

| Zone | What is in it | Format | Who uses it |
|---|---|---|---|
| **Operational** | Live state: tasks, cart, profile, reservations, suppression list | SQLite (prototype), Postgres (production), Redis for live call state | The agent and scheduler |
| **Raw (bronze)** | Immutable copies as written: event log, transcripts, tool logs, audio, source workbook | JSON Lines, original files | Pipelines, audits, replays |
| **Clean and modelled (silver, gold)** | Typed, deduplicated tables, then facts and dimensions with business metrics | Parquet, partitioned by date | Analysts, dashboards, ML |

Folder layout (extends section 14 of the data-layer doc):

```
data/
  operational/marico.sqlite
  raw/
    source/data_<load_date>.xlsx           # the workbook as received
    events/dt=YYYY-MM-DD/events.jsonl      # append-only event log
    calls/YYYY/MM/DD/<call_id>/            # transcript.json, tool_calls.json, summary.md, audio
  synthetic/                               # generated inputs (doc 14); the workbook itself is data.xlsx at the repo root
  silver/<table>/dt=YYYY-MM-DD/*.parquet   # cleaned, typed tables
  gold/<table>/dt=YYYY-MM-DD/*.parquet     # facts, dimensions, metrics
  docs/data_dictionary.md                  # generated from the schemas
```

**Prototype tooling:** Python plus DuckDB. It reads Parquet and JSON Lines directly, runs SQL and needs no server. Transformations are SQL models (dbt-style) so they are versioned and testable. **Production (not needed now):** Postgres plus a warehouse (BigQuery, Snowflake or similar) and an orchestrator (Airflow, Dagster or Prefect).

---

## 3. Conventions (apply to every table)

- **IDs:** readable and stable. `call_id` = `CALL-YYYYMMDD-NNNNN`, `order_id` = `ORD-YYYYMMDD-NNNNN`, `task_id`, `event_id` (UUID). Business keys from the workbook keep their form (`R003`, `P001`, `D001`). Every table has a primary key.
- **Time:** timestamps stored in **UTC** as ISO 8601, plus the IST date and hour as derived columns. Dates are `YYYY-MM-DD`. In simulation, every row also carries `run_id` and the simulation clock time (`sim_time`), so test runs never mix with real data and can be filtered or compared. A reset command (see the data-layer doc) clears a run's stock.
- **Money:** whole INR as integers (or paise as integers if fractions appear). Column names carry the unit: `unit_price_inr`, `order_value_inr`.
- **Quantities:** in sellable units, as integers, with a `unit_type` column (piece, sachet, 1-litre pack, 5-litre pack).
- **Enums:** one controlled list per field, stored as upper-case text, and documented. Examples: `call_class` (SERVICE, PROMOTIONAL), `outcome` (ORDER, CALLBACK, ESCALATED, DECLINED, DNC, WRONG_PERSON, NO_ANSWER; one primary value per call, plus the flags `has_order`, `has_callback`, `has_complaint`, `has_escalation`, `has_insight`), `task_type` (SCHEDULED, RETRY, CALLBACK), `decision` (ALLOW, BLOCK, DEFER).
- **Names:** snake_case, singular table names for dimensions (`dim_retailer`), `fct_` for facts. No abbreviations beyond the standard ones.
- **Nulls:** a missing value is NULL, never an empty string, 0 or "NA". CSV files cannot hold NULL, so in the generated CSVs an empty field means NULL, and the loader converts it.
- **Versioning:** every event and table carries `schema_version`. Changes are additive where possible, and each change is noted in the data dictionary.
- **Idempotency:** each event has a unique `event_id`, so a pipeline can reload a day without duplicates.

---

## 4. The event log (the single source of facts)

Every meaningful step writes one row to `events` (a JSON Lines file per day, and a table in the operational DB):

`event_id, event_type, occurred_at_utc, run_id, sim_time, call_id, task_id, retailer_id, actor (AGENT | RETAILER | HUMAN | SYSTEM), payload (JSON), schema_version`

| Event type | Payload (key fields) |
|---|---|
| `task.created / task.rescheduled / task.cancelled` | type, scheduled_at, call_class, priority, reason |
| `compliance.checked` | checkpoint, decision, reason_code |
| `call.started / call.ended` | language, outcome and flags (`has_order` and so on), duration_s, ended_by |
| `turn.retailer / turn.agent` | turn_id, language, stt_confidence, latency_ms, intent label (**no spoken text**; the words are only in the transcript file) |
| `tool.called` | tool, args, result_status, latency_ms |
| `reco.offered` | sku_id, kind (REPLENISH, CROSS_SELL, UPSELL, ALTERNATIVE), suggested_qty, rank, reason |
| `reco.responded` | sku_id, response (ACCEPTED, MODIFIED, DECLINED, NO_RESPONSE), final_qty |
| `cart.changed` | action, sku_id, qty, cart_value_inr |
| `stock.checked` | sku_id, available_units, reserved_units, requested_units, result |
| `order.confirmed / order.cancelled` | order_id, value_inr, line_count |
| `callback.requested`, `complaint.logged`, `escalation.created` | details |
| `suppression.added / suppression.lifted` | reason |
| `profile.changed` | field, old, new, by |
| `insight.logged` | text, category (for example COMPETITOR_PROMO) |

Events are append-only. A correction is a new event, never an update.

**Events never contain personal text.** The words people say stay only in `transcript.json` in the call folder, so retention and erasure remove them by deleting the folder, with no need to rewrite event files.

**Outbox:** the operational tables are the source of truth for current state. Each state change writes its event to an `outbox` table in the same database transaction, and a background job publishes it to the event log. The analytics tables are built from the published events, and a nightly check compares order counts and values with the database.

---

## 5. Modelled tables (gold)

A small star schema, so any question is a join of a fact to a few dimensions.

**Dimensions**
- `dim_retailer`: retailer_id, city, state, language, outlet_type, segment, distributor_id (no name or phone; those are in the restricted table).
- `dim_sku`: sku_id, brand, product_name, pack_size, category, mrp_inr, billing_price_inr, unit_type.
- `dim_distributor`, `dim_date` (with IST hour and calling-window bands), `dim_scenario` (CS01 to CS19 for test runs).

**Facts**
| Table | One row per | Why it exists |
|---|---|---|
| `fct_calls` | call | outcome and flags, duration, language(s) used and switches, turns, escalated, call_class, cost fields |
| `fct_call_turns` | spoken turn | quality, latency and STT confidence analysis |
| `fct_orders` and `fct_order_lines` | order and order line | order value, lines, units, SKUs |
| `fct_recommendations` | offer | offered vs accepted, by kind, SKU, rank and quantity (this is how we judge the recommender) |
| `fct_call_tasks` | scheduled attempt | scheduling, retries, callbacks, no-answer rates, time to call |
| `fct_compliance_checks` | gate decision | blocks and defers by reason code |
| `fct_stock_checks` | stock lookup | out-of-stock demand: units requested but not available |
| `fct_stock_snapshots` | distributor, SKU, date | stock history (the workbook only has one snapshot) |
| `fct_followups` | callback, complaint, escalation | open and closed counts, time to resolution |
| `fct_insights` | market insight | competitor and demand signals |

**Metrics** (defined once in SQL views so every report uses the same math):
call connect rate, order conversion (orders / answered calls), average order value, lines per order, assortment penetration (distinct SKUs ordered per retailer), cross-sell acceptance, units lost to stock-outs, callback completion rate, escalation rate, average handling time, cost per order (see below), compliance blocks per 1,000 planned calls.

**Cost per order:** each call records measurable cost drivers (telephony minutes, STT seconds, TTS characters, LLM input and output tokens) in `fct_calls`. Costs are calculated in a view from the `cost_rates` table, so prices can change without touching history.

---

## 6. Cleaning and quality

**Pipeline stages:** raw -> silver (type, deduplicate, validate) -> gold (join, aggregate).

**Checks that run on every load** (failures stop the load and are reported):
- Primary keys are unique and not null; foreign keys exist (every `order_lines.sku_id` is in `dim_sku`).
- Enums only contain allowed values.
- Ranges: quantity is greater than 0 and at most stock, price equals the billing price, order value equals the sum of its lines.
- Time order: `call.ended` is after `call.started`; an order falls inside a call.
- Completeness: every call has an outcome; every confirmed order has an `order.confirmed` event and a stock reservation.
- Source workbook checks: 100 retailers, 20 SKUs, 1,000 history rows, 10 SKUs per retailer, the 200 inventory rows (the README says 100), the 19 scenarios (the brief says 20). Known mismatches are reported as warnings, not errors.

**Data dictionary:** one generated file, listing each table and column with type, meaning, allowed values and owner.

---

## 7. Privacy and retention in analytics

- **Pseudonymous IDs:** analytics uses `retailer_id` only. Names, phone numbers and the transcript text live in restricted tables (`pii_retailer_contact`, transcripts folder) with limited access. Phone numbers are hashed everywhere else.
- **Transcripts in analytics:** `fct_call_turns` has no spoken text, only non-identifying measures (intent labels, sentiment, latency, STT confidence), so it can stay after the transcript files are deleted. Any analysis that needs the words reads the transcript files while they exist.
- **Retention (default 6 months, from section 14):** a daily job deletes raw call folders (transcripts, summaries, tool logs and audio) past the limit. Aggregated metrics and order facts stay.
- **Erasure request:** removes the retailer's PII rows, transcripts, audio and profile, and replaces the `retailer_id` in remaining facts with an irreversible token, so counts stay correct. The suppression record stays.
- **Access:** analysts and pipelines read gold and silver. Only reps, supervisors and admins read raw transcripts and PII (roles decided in the data-layer doc).

---

## 8. Extra tables that make analytics possible

These are not in the workbook but we need them:
- `stock_snapshot_history`: each stock load is kept, not overwritten.
- `reco_offers`: what was suggested, with its rank and the reason.
- `cost_rates`: unit costs for telephony, speech and LLM usage.
- `experiments` (optional): which prompt, model or policy version handled each call, to compare versions. Each call stores `agent_version`, `prompt_version`, `model_id` and `policy_id`.

---

## 9. Build order

1. Define the event types and the table schemas, and write the data dictionary.
2. Load the workbook into the raw and operational zones with the checks from section 6.
3. Emit events from the order engine, scheduler and gate as they are built.
4. Build silver and gold with DuckDB SQL, and the metric views.
5. Add the quality checks to the test suite, and a notebook or dashboard on the gold tables.

## 10. Decisions and open items

1. **Decided:** the prototype uses Python and DuckDB. Production tooling (warehouse, orchestrator) is deferred.
2. **Decided:** raw transcripts and personal details are visible to reps, supervisors and admins only.
3. **Decided defaults:** transcripts and audio 6 months, orders and complaints 24 months, do-not-call records until erased (legal to confirm).
4. **Decided:** audio is not stored in the prototype, since the calls are simulated. Revisit with real calls.
5. **Open:** the cost rates for the cost-per-order view. They come from the vendors we pick (see [11-external-dependencies-and-legal.md](11-external-dependencies-and-legal.md)).
