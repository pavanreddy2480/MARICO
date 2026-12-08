# 16. Module build report (parallel build, 2026-12-08)

Six modules were built in parallel against `contracts.py` 1.2.0. All 84 tests pass together.

| Module | Path | Notes |
|---|---|---|
| Data | `src/marico/data/` | SimClock, SQLite reference data and inventory, `build_data()` |
| Orders | `src/marico/orders/` | `CartOrderService`, `JsonOrderSink` |
| Recommendations | `src/marico/reco/` | `RulesEngine` v1 (reproduces the R043 example), guarded service |
| Compliance and scheduler | `src/marico/compliance/`, `src/marico/scheduler/` | gate, audit, "call at 5" parser |
| Agent | `src/marico/agent/` | 16 tools, prompt, `build_agent` |
| Records and harness | `src/marico/records/`, `src/marico/harness/` | events, call log, profile, follow-ups, CS01-CS19 fixtures (placeholders) |

## Contract gaps: status after the fix pass (contract 1.3.0)

| # | Gap | Resolution |
|---|---|---|
| 1 | Call result was always DECLINED | `CallContext` now holds outcome, flags and order id; tools set them; `AgentLoop.end_call` builds the real `CallResult` (tool facts win over the model's label) |
| 2 | `OrderService` takes no `CallContext` | Kept: identity gate lives in the `confirm_identity` tool (data tools refuse until YES). `require_identity` in the service is an optional second lock |
| 3 | Gate lacked reason enum and hours | Added `SuppressReason` and `CALLING_HOURS_IST`. The scheduler keeps using the concrete SQLite gate (record-attempt, audit, `task_id` are implementation features); they ship together |
| 4 | No reco context builder | Added `RecoContextBuilder` protocol; `SqliteRecoContextBuilder` in `app.py` |
| 5 | `CallResult` has no order lines; `CallLog` no tool log | Open: deferred (order lines are in the order JSON; add a tool log when the dashboard needs it) |
| 6 | CS01-CS19 fixtures are placeholders | Open: tune when run with a live model |
| 7 | No box or case sizes in data | Open: documented limit; the agent asks for units |

## Integration

`src/marico/app.py` wires data, gate, scheduler, orders (submitting to the JSON sink on confirm), reco, records and the agent. `tests/test_app.py` runs a whole ordering call through all real modules with a scripted fake model: identity, quantity, confirmation, order file, call result ORDER.

## Next

Run CS01-CS19 with a live model (needs `SARVAM_API_KEY`), connect `app.py` to the voice `bot.py` in place of the stub, tune fixtures.

## Scenario fixture pass (CS01-CS19)

Fixtures now use concrete real data (R043, P001/P003/P007/P008) and each has a **reference path**: the ideal model behaviour replayed by `ReferencePathLLM` against the real modules (`tests/harness/test_fixtures.py`, all 19 pass). Expectations cover outcome, flags, tools called or forbidden, tool order, expected tool errors, exact order lines, and text rules. With a live model the same fixtures run without the path.

Real gaps the fixtures found and fixed:
1. **Product search ignored the alias table** ("nariyal tel", "chhota", "saffola" found nothing). `search_products` now resolves aliases first (brand/category/SKU narrowed by pack words), then falls back to fuzzy matching. "nariyal tel" now returns several products, so the agent must ask which.
2. **Out-of-stock had no alternatives** (CS03). `check_stock` now returns in-stock alternatives when stock is 0.
3. **No way to switch language** (CS05). New tool `switch_language` (17 tools now); it updates the call language and the switch count.
4. **Low speech confidence was ignored** (CS18). Utterances under 0.6 confidence are marked for the model as unclear, so it asks to repeat instead of guessing.
5. **Tool calls were not recorded.** `AgentLoop.tool_log` records name, args, result, error per call.

Not covered by these fixtures: wording and understanding quality (needs the live model), and the lines are romanised text rather than real speech.
