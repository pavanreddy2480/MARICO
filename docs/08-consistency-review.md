# Consistency Review of the Design (docs 01 to 07)

This review checks the docs against each other and against the workbook. Items marked **checked** were computed from `data.xlsx` as of 2026-11-20. Each item has a fix. **Status: all the fixes below have been applied to docs 01 to 07** (the product owner approved them on 2026-12-08), except C6 (renumbering) and C5, which stay as notes. Each fix is in the doc that owns the topic.

Severity: **A** = the parts cannot work together as written; **B** = confusing or wrong in some cases; **C** = cleanup.

---

## A. Parts that conflict

**A1. Two different definitions of "due" disagree (checked).**
- The planner (campaign doc 2a) decides *who to call* from the retailer's most recent order divided by `Purchase_Frequency_Days`. 31 of 100 retailers pass at 0.8.
- The recommendation engine (doc 07) decides *what to suggest* from a per-SKU rule. With that rule 646 of 1,000 history rows are "due", and **every** retailer has at least 2 due SKUs (mean 6.5, max 9). So 69 retailers the planner skips still have a lot of due SKUs, and the engine is not selective for the retailers we do call.
- Also, the suggested basket (suggested quantity x billing price) is a median of 1.3 times the retailer's typical order value, and up to 3.5 times for some. The agent would suggest far more than a retailer normally buys.
- **Fix:** use one idea of "due" at two levels. The planner keeps the retailer-level ratio. The engine then picks the SKUs, ranked by how overdue each is, and **stops when the basket reaches about the retailer's `Typical_Order_Value_INR`** (a budget cap, for example 1.2 times), with the 5 item limit as a second cap. Tune the per-SKU rule so a smaller share of SKUs is due.

**A2. Retries cannot fit the preferred windows (checked).**
- Every preferred calling window is exactly 2 hours wide (10 to 12, 12 to 14, 15 to 17, 17 to 19). The rule says "2 retries, 2 hours apart, inside the window", and the compliance doc sets `min_gap_minutes = 120`. A retry 2 hours after the first attempt always falls outside the window.
- **Fix:** treat the preferred window as a *preference*, not a limit. First attempt inside the window. Retries at least 60 minutes later (set `min_gap_minutes = 60`), inside the window if possible, otherwise anywhere in the legal hours (09:00 to 21:00) the same day, otherwise next day's window. Keep 3 attempts a day.

**A3. Callbacks vs preferred windows.** The compliance doc says a slot must be inside the retailer's preferred window. But a retailer who says "call me at 5" might have a 10 to 12 window. The retailer's own request must win over the preferred window, and only the legal hours limit it.
- **Fix:** the SLOT check uses: legal hours always, preferred window only for SCHEDULED and RETRY tasks, never for CALLBACK tasks.

**A4. The clock.** Docs use `as_of_date` (a date) for the data, but the gate, slots, calling hours and preferred windows need a **time of day**. A date alone cannot say whether a simulated call is at 09:00 or 22:00.
- **Fix:** replace the date with a configurable **simulation clock** (start date and time, speed factor, default 2026-11-20 09:00 IST). `as_of_date` becomes the date part of it. In production the clock is the real clock.

**A5. Stock reservation can fail at the last step.** The flow is read-back, retailer says yes, then reserve stock. If another call reserved the same units in between, the agent has already asked for confirmation and now has to take it back. Doc 03 also calls reservation "optional" while the data-layer doc requires it.
- **Fix:** reservation is required. Place a short **soft hold** (for example 2 minutes) when the SKU goes into the cart, convert it to a firm reservation on confirmation, and release it on timeout or removal. If a firm reservation still fails, the agent says so honestly and offers the available quantity. Update doc 03.

**A6. Personal text in the event log vs retention.** The analytics doc puts `turn.*` events with the spoken text into the daily event log, but the retention job deletes transcripts and erasure removes a retailer's text. Rewriting daily JSON Lines files to remove lines is awkward and easy to get wrong.
- **Fix:** keep spoken text out of the event log. Events carry `turn_id` and non-identifying measures (language, STT confidence, latency, intent label). The words live only in the transcript file, which the retention job and erasure delete by call folder.

**A7. Source of truth for orders and events.** Doc 05 says events are the source of facts. Docs 03 and 07 say the order is a synchronous database row and events are written asynchronously. If an event is lost, analytics and the database disagree.
- **Fix:** the operational tables are the source of truth for current state. Each state change writes its event to an **outbox table in the same transaction**, and the background job publishes it. Analytics is rebuilt from the published events, and a nightly check compares order counts and values between the two.

---

## B. Confusing or wrong in some cases

**B1. Simulations will use up stock.** Reservations accumulate and nothing replenishes the workbook snapshot, so a 100-retailer run drains stock and a second run starts depleted. Test results will depend on run order.
- **Fix:** every run gets a `run_id` carried on tasks, calls, orders, reservations and events. A reset command restores the snapshot, and analytics can filter by run. Add `run_id` to the conventions in doc 05.

**B2. The do-not-call flag lives in two places.** `Retailer_Preferences.Do_Not_Call_Flag` (3 retailers: R001, R025, R082) and the new `suppression_list`. The compliance doc does not say how they relate, and the suppression list is keyed by a phone hash, but the workbook has only `Synthetic_Contact_ID` and no phone number.
- **Fix:** at load, import each flagged retailer into `suppression_list` with `reason = IMPORTED_FLAG`. After that the suppression list is authoritative and the workbook flag is ignored. Key it by `retailer_id` and a hash of the contact ID (a hashed phone number in production).

**B3. The three DNC retailers never get tested (checked).** None of R001, R025, R082 is among the 31 due retailers, so a normal run never touches them. The test "never planned or dialed" passes trivially.
- **Fix:** the test must run the planner in `force_all` mode.

**B4. The promotional class is never used.** The planner only calls due retailers, and those calls are SERVICE. Nothing creates a PROMOTIONAL task, so that branch of the gate is untested code.
- **Fix:** say it plainly: v1 creates only SERVICE tasks. PROMOTIONAL is reserved for a later campaign mode, and one test creates a promotional task by hand to exercise the gate.

**B5. Outcome codes are a single value, but calls can have several results.** A call can end with an order *and* a complaint, or a decline *and* a market insight (CS19), or a callback after a partial order. A single `outcome` loses this.
- **Fix:** one primary `outcome` (ORDER, CALLBACK, ESCALATED, DECLINED, DNC, WRONG_PERSON, NO_ANSWER) plus boolean flags (`has_order`, `has_callback`, `has_complaint`, `has_escalation`, `has_insight`).

**B6. Cross-sell limit is ambiguous (CS14).** Doc 07 limits to one CROSS_SELL or UPSELL item. CS14 expects a Saffola suggestion for a retailer who already buys Saffola, which the engine would classify as REPLENISH, not CROSS_SELL, and only if that SKU is due.
- **Fix:** define the one-suggestion limit as "one *unprompted extra* beyond what the retailer asks for", counting a REPLENISH suggestion for an SKU the retailer did not mention. Count both kinds, and log it.

**B7. SQLite and the async writer.** The agent's synchronous order write and the background flusher both write to SQLite, which allows one writer at a time.
- **Fix:** turn on WAL mode, give the flusher its own connection, and batch its writes. Mention it as a known limit.

**B8. Language coverage.** The data has 10 retailer languages. Sarvam's pages disagree on Malayalam and Odia; only Assamese clearly has no voice (updated in doc 15). Doc 01 recommends Hindi, English and one more.
- **Fix:** before choosing a vendor, check coverage for the 10 languages and write the supported list into doc 01. For any unsupported language the agent hands over to a human callback.

---

## C. Cleanup

- **C1.** Doc 02 sections 3 and 4 still describe a large pre-call context and an older recommendation design. Section 15 and doc 07 replace them. Mark those sections as superseded and point to doc 07.
- **C2.** Section 14 of doc 02 has the older profile-edit rule, and section 15 replaces it. Merge them so there is one statement.
- **C3.** The latency target is stated three ways: under about 1.5 s (doc 01), about 1.0 to 1.4 s (doc 06), and median under 1.2 s and 95th percentile under 2.0 s (doc 06). Keep the doc 06 numbers and point doc 01 to them.
- **C4.** Doc 01 section 10 lists outcome codes without NO_ANSWER. Use the list in B5 everywhere.
- **C5.** The brief says 20 scenarios and the workbook has 19, and the README says 100 inventory rows and the sheet has 200. Both are noted, but the demo script should say "19 scenarios" so nobody looks for a twentieth.
- **C6.** Doc numbering in the data, campaign and output docs is kept from the first draft (1 to 15 with gaps). Renumber once the design settles.

---

## What does hold together

- The suppression set, gate, scheduler and `can_call` checkpoints form a consistent flow, apart from A2 to A4.
- The recommendation API guard layer, the order engine and stock reservation agree once A5 is fixed.
- The latency rules and the async table agree with each other.
- Workbook keys (retailer, SKU, distributor) join cleanly: all 1,000 history rows have an inventory row, and every retailer has exactly 10 SKUs.

## Suggested order of fixes

1. A1, A2, A3, A4 (planner and scheduler logic).
2. A5, A7, B1 (orders, stock and runs).
3. A6, B2, B5 (data model).
4. The rest.

---

# Second review (2026-12-08, full read of docs 01 to 14 and the code)

After the first fixes, every doc was read in full and checked against the brief, against the other docs, the contracts and the generated data. Links between docs were checked by script (none broken). Fixes made:

| # | Problem found | Fix |
|---|---|---|
| R1 | **Privacy hole:** the retailer's history was in the opening prompt, before identity was confirmed (CS15) | Two-phase context: only name and language until `confirm_identity(YES)`; every tool that returns retailer data raises `IdentityNotVerified`. New tool `confirm_identity`; `CallContext` made mutable (docs 01, 02, 12, contracts) |
| R2 | **Soft hold expired mid-call:** a 2-minute hold is shorter than a typical 3-minute call, so the final reservation would often fail | 10-minute hold, refreshed on each cart change, released at call end (doc 02 and `Inventory.place_hold`) |
| R3 | **Write turns need two model passes**, which broke the one-second budget | The model starts its reply with a short acknowledgement in the same pass as the tool call, so first audio is not delayed (doc 06) |
| R4 | **Wrong person vs retailer away** were treated differently in two places | Split into two cases with different actions (doc 01 section 9 and 15) |
| R5 | **Three different folder layouts** (docs 02 and 05, and the repo) | One canonical layout in doc 05; doc 02 points to it; `data/synthetic/` added |
| R6 | **Table lists out of date** and in two places | One canonical list of tables in doc 02, section 1 |
| R7 | Planner and scheduler text still said "inside the preferred window" and "DNC = Yes" | Reworded to preference and suppression list (doc 01 section 2) |
| R8 | Callback tool signature differed between sections | `schedule_callback(when_text)` everywhere |
| R9 | Order record example did not match `OrderRecord`; order id used the wrong date | Example matches the contract; `ORD-20261120-00001` |
| R10 | Test approach said both "LLM plays the retailer" and "scripted fixtures" | Scripted fixtures are the tests; an LLM retailer is an optional extra (doc 03) |
| R11 | Doc 04 data model lacked columns that the generated CSVs have (`registry_max_age_days`, `basket_budget_factor`, `name`, `retailer_id`, `origin`) | Added; doc 04 section 7 updated to show what is decided |
| R12 | Opening line asked "good time?" before identity was confirmed | Ask whether this is the retailer first, then ask for time (doc 04 section 5) |
| R13 | Analytics doc described a Parquet and star-schema stack that the one-day plan cuts | Scope note added at the top of doc 05; naming fixes (`cost_rates`, event columns, `ALTERNATIVE` kind) |
| R14 | Contracts lacked pieces that the docs rely on | Added `Inventory.set_override`, `Scheduler.set_paused`, `RecoRequest.mode`, `IdentityNotVerified`; version 1.1.0 |
| R15 | Doc 13 said all 19 scenarios were covered but did not show how | A table mapping each scenario to its mechanism and data |

Known limits that remain (not fixable by editing docs): voice is not built or measured yet, the live model is not chosen, vendor language coverage is unconfirmed, legal confirmations are pending (doc 11), and the figures in deliverable D are modelled, not measured.
