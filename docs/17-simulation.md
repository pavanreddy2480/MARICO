# 17. Simulating the system without a live model

Run a whole calling day offline: `python -m marico.sim.day out/sim` (test: `tests/sim/test_day.py`).

## What it is
- **Sim clock** (2026-11-20 09:00 IST) moves forward as calls happen.
- **Real modules:** planner, compliance gate, scheduler, tools, order service, inventory, recommendations, records.
- **`PolicyLLM`:** a rule-based stand-in for the model. It follows the call stages and calls the real tools according to a **persona** per retailer (deterministic from the seed): ORDER (takes all suggestions), DECLINE, CALLBACK, AWAY, WRONG_NUMBER, DNC, NO_ANSWER, COMPLAINT (logs and escalates), OVERSIZE (asks for 100,000 units, must be refused), DISCOUNT (asks about price, must stay at billing price).
- **Loop:** `plan_day` -> `next_due` (PRE_DIAL gate) -> call -> `complete` (retries, callbacks, suppression).

## What it checks
No call outside 09:00-21:00, no suppressed retailer dialled, orders written with values, callbacks and retries created, outcomes recorded. Also: no more than 3 attempts a day, and order lines always at billing price. One-day run: 40 calls, 8 orders, INR 34,792, 0 violations.

## What it cannot check
Language, wording, understanding of colloquial quantities, interruptions, speech, latency. Those need the real model (scenario fixtures CS01-CS19 with a live key).

## Extending
Add personas (e.g. asks for a discount, disputes a delivery), change the seed, run with `force_all=True` to call every retailer, or run several days by advancing the clock.

## Findings from the hard cases

- **Open escalations were not wired:** retailers with a human follow-up were being called again the next day (22 escalated calls in 3 days). `App.finish_call` now marks the escalation open, so the gate defers further calls (8 in 3 days). Clearing the flag when a human resolves it belongs to the dashboard (doc 09).
- Three-day run: 109 calls, 29 orders, INR 123,048, 0 violations. Use `run_day(out, days=3)`.
