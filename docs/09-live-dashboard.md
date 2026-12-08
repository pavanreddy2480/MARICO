# Live Operations and Analytics Dashboard

**Decision: keep it simple and eventually consistent.** The screens show data that is a few seconds to a few minutes behind, each with a "last updated" time. They do not need to match the database exactly. If a number is briefly off, the next refresh fixes it. This means no locking, no synchronous reads and no extra load on the agent. Only the controls need to be reliable: a command is either recorded and applied, or rejected with a message.

Purpose: let a human watch the campaign as it runs and make decisions in real time (pause, redirect, hand over, fix), and look back at results. This replaces the small "ops dashboard" in section 11 of the output-layer doc. Open decisions are marked **[DECIDE]**.

**Main rule: the dashboard must never slow a call.** It reads from the event stream and the analytics tables, never from the agent's in-memory call state, and its writes (controls) go through a small, audited command path.

---

## 1. Who uses it and what they decide

| User | Decisions they make with it |
|---|---|
| Campaign operator | Pause or resume the campaign, change the call rate, skip a retailer, re-run failed calls |
| Sales rep / supervisor | Take over escalations and callbacks, handle complaints, listen in on a call (if consent allows) |
| Supply or distributor owner | See stock-out demand and mark a SKU as unavailable so the agent stops offering it |
| Analyst / product owner | Judge conversion, recommendation quality, languages and costs, and tune rules |

---

## 2. Screens

**1. Live now** (refresh every few seconds)
- Calls in progress: retailer, language, stage, how long, cart value so far, and a flag if a turn is slow or speech recognition is struggling.
- Queue: planned, due in the next hour, deferred (by reason code), blocked.
- **Human inbox:** escalations, callbacks to a rep, complaints, with the call summary and a button to claim them.
- Alerts (section 4).

**2. Today** (refresh about once a minute)
- Calls placed, answered, connect rate, orders, conversion, average order value, lines per order, cross-sell acceptance, escalation rate.
- Against a target, with a simple on-track / behind marker.
- Outcome breakdown and a language breakdown.

**3. Stock and demand**
- Units requested but not available by SKU and distributor (from `fct_stock_checks`), reservations in force, SKUs about to run out.
- Market insights logged by the agent (for example a competitor promotion).

**4. Recommendation quality**
- Offers, acceptance, modification and decline by kind (replenish, cross-sell, upsell), by SKU and by engine version. Shadow engine results next to the active one.

**5. Quality and compliance**
- Latency by step (median and 95th percentile), speech-recognition confidence, fallbacks, failed tool calls.
- Compliance blocks and defers by reason code, do-not-call additions, open erasure requests.

**6. Call explorer**
- Search any call and open its summary, stage timeline, tool calls, cart changes and transcript (transcript view is permission-restricted).

---

## 3. Controls (human actions)

Every control is a **command** that writes a row to `ops_commands` (who, when, what, why) and then takes effect, so every change is audited and can be reviewed. A command never edits history.

| Control | Effect | Who |
|---|---|---|
| Pause / resume campaign | Stops dialing new tasks. Calls in progress finish. | Operator |
| Emergency stop | Ends dialing at once and lets calls in progress close politely. | Operator |
| Set concurrency or calls per minute | Changes the scheduler's slot capacity | Operator |
| Skip or defer a retailer | Cancels or reschedules a task, with a reason | Operator |
| Mark SKU unavailable or limit a quantity | A **human stock override**, stored as a reservation row with a reason and an expiry, so the guard layer respects it | Supply owner |
| Claim, resolve or reassign an inbox item | Updates the follow-up record | Rep |
| Add a retailer to do-not-call | Writes to the suppression list immediately | Operator, rep |
| Switch recommendation engine, or run one in shadow | Uses the engine API (doc 07) | Analyst, with approval |
| Edit a retailer profile field | Writes a `profile_changes` row (human edits win) | Rep |

Not available from the dashboard in v1: lifting a do-not-call entry, changing legal calling hours, or editing past orders.

---

## 4. Alerts

Alerts come from rules on the live metrics. Each has a threshold, a severity and an owner.

| Alert | Example rule |
|---|---|
| Latency up | 95th percentile above 2.0 s over 5 minutes |
| Speech or tool failures | Failed tool calls or low-confidence turns above a set share |
| Conversion drop | Conversion more than a set amount below the day's target after N answered calls |
| Stock-outs | A SKU's requested quantity exceeds stock, or stock nearly gone |
| Escalation backlog | Open escalations older than X minutes |
| Compliance | Any attempt blocked at `PRE_DIAL`, or a do-not-call request unprocessed |
| Retailer complaints | More than N complaints in an hour for one distributor |
| Queue stuck | Tasks pending beyond their slot |

---

## 5. How it is built

```
agent / scheduler / order engine
        |  (state changes + outbox)
        v
   event log  ----> live metrics store (in memory / Redis, last few hours, per-minute buckets)
        |                   |
        v                   v
 analytics tables       Live now, Today, alerts
 (silver, gold)         (pushed to the browser every few seconds)
        |
        v
 Stock, Recommendation, Quality, Explorer screens (query the gold tables)

 dashboard controls ---> command API ---> ops_commands (audited) ---> scheduler / suppression list / overrides
```

- **Two data paths with two freshness levels.** The live screens read a small in-memory (later Redis) store that a background consumer updates from the event stream, with per-minute counters and the list of calls in progress. The analytic screens read the gold tables, refreshed every few minutes. Neither touches the agent's call state.
- **Prototype tooling:** a small web app (FastAPI plus a simple front end, or Streamlit) with Server-Sent Events or WebSockets for the live screens, and DuckDB on the gold tables for the others. **Decided:** use an existing BI tool (Metabase or Grafana) for screens 3 to 5, and build only the live screen and controls ourselves. It saves time, and the brief says the interface will not score on polish.
- **Commands** go through a separate small API with authentication and role checks, and are validated (for example a concurrency limit cannot exceed the system maximum).
- **Scale (5 lakh calls a day):** live metrics become pre-aggregated counters in Redis or a streaming engine, and per-call lists are paged and filtered by distributor, state or language.

---

## 6. Privacy and safety

- Roles decide what is visible. By default names and contact identifiers are masked (`R003`, not the owner's name), and transcripts are visible to rep and supervisor roles only.
- Listening to a live call and viewing transcripts are logged, and follow the consent and retention rules in the compliance doc.
- Every control action is audited with the user, time and reason.
- Stale or missing data is shown as stale (with the last update time), never as zero.
- Dashboard data lives under the same retention and erasure rules as the analytics tables.

---

## 7. What to build first

1. Event stream consumer and the live metrics store.
2. **Live now** screen with the human inbox, and the pause / resume and emergency-stop commands.
3. **Today** KPIs and the alerts for latency, escalation backlog and compliance.
4. Stock override control.
5. Screens 3 to 6 on the gold tables (or a BI tool).

## 8. Decisions

1. **Decided:** a BI tool for the reporting screens (section 5).
2. **Decided:** roles are operator, rep and supervisor, analyst and admin. The prototype has one user who holds all of them.
3. **Decided:** supervisors cannot listen in on live calls in v1.
4. **Decided:** alert thresholds and "Today" targets start as placeholder defaults and are tuned after the first runs. Alerts show on the dashboard only.

---

## 9. Built so far (v0, read-only)

`src/marico/dashboard/build.py` writes one self-contained `dashboard.html` from the files the system already writes (call results, order JSON, events) and, if given the database connection, compliance and task counts. It refreshes itself every 10 seconds and never touches a call.

Run: `python -m marico.dashboard out/sim`, or `build_dashboard(out_dir, conn=app.data.conn)` for retailer names and compliance counts. Test: `tests/dashboard/test_dashboard.py` (checks the page numbers against the simulated day).

Shown: tiles (calls answered, orders, value, conversion, average order, escalations, callbacks, complaints), human inbox, outcomes, languages, units by product, compliance checks, task status, orders.

**Controls built** (`src/marico/ops/commands.py`, reachable as `app.ops`): pause, resume, skip a retailer, add do-not-call, clear an open escalation, and a stock override (mark a SKU unavailable or capped, with expiry). Each checks the role (OPERATOR, REP, SUPPLY), needs an actor and a reason, takes effect at once, and writes one row to `ops_commands`; rejected and failed commands are logged too. Lifting a do-not-call entry is deliberately not offered. The dashboard shows the latest 20 actions. Clearing an escalation closes the gap found in doc 17: the gate stops automated calls while a human follow-up is open, and a rep clears it when done.

Not built yet: buttons in the page itself (the controls are Python calls for now; the page is read-only), claim/reassign for inbox items, latency and recommendation-quality screens, call explorer, alerts.
