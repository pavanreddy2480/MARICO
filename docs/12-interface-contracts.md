# Interface Contracts

The contracts are in [`src/marico/contracts.py`](../src/marico/contracts.py). It is one Python file of typed interfaces (`typing.Protocol`), small frozen data classes, enums and errors. It imports nothing from the rest of the project, and it type-checks (`mypy`) and loads on its own. It is an interface contract, not an API: there is no network call in it, and a REST layer can be added later as an adapter over the same interfaces.

---

## 1. Rules

1. **Modules depend on `contracts.py` and nothing else of each other.** The agent never imports the SQLite code, and the SQLite code never imports the agent. Implementations are wired together in one place at start-up.
2. **Engines and policies are pure.** A recommendation engine receives a `RecoContext` (retailer, history, products, stock, time, cart) and returns items. It does no reads or writes of its own, so swapping it cannot break anything else.
3. **Money and quantities are computed in one place** (`OrderService`). The language model passes ids and numbers and never does the math.
4. **Failures are typed.** A call raises `UnknownSku`, `InvalidQuantity`, `InsufficientStock`, `NotConfirmed` or `ComplianceBlocked`. Each has a `code` the agent tools turn into a short message for the model. Nothing fails silently.
5. **The time comes from `Clock`**, so simulation and real use behave the same.
6. **Anything slow or optional is non-blocking.** `EventSink.emit`, `RecommendationService.feedback` and `OrderSink.submit` return at once and finish in the background.
7. **Versioning.** `CONTRACT_VERSION` (now 1.3.0) is stamped on events and order records. Adding an optional field with a default is a minor change. Renaming, removing or changing the meaning of a field or method is a major change and needs a bump and a note here.
8. **Identity gate.** Until `identity_verified` is true, the prompt holds no retailer data, and every tool that returns retailer data raises `IdentityNotVerified`. `CallContext` is the only mutable object in the contract: it is per-call session state owned by the agent.
9. **Test doubles come with the contract.** For every Protocol there is an in-memory fake in `tests/fakes/`, so any module can be tested alone.

---

## 2. The interfaces at a glance

| Contract | What it hides | First implementation | Swap later for |
|---|---|---|---|
| `Clock` | simulated vs real time | simulation clock (default 2026-11-20 09:00 IST) | real clock |
| `ReferenceData` | master data and history | SQLite loaded from the workbook | Postgres, the real master data service |
| `Inventory` | stock, soft holds, firm reservations | SQLite table with expiry | the distributor's live stock service |
| `RecommendationEngine` | how suggestions are chosen | `rules` v1 | ML, an LLM, an external service |
| `RecommendationService` | context, timeout, fallback, guard rules, logging | in-process module | a separate service |
| `OrderService` | cart, validation, totals, confirmation | in-process, backed by `Inventory` | no change expected |
| `OrderSink` | hand-off to the distributor system | mock `POST /orders` plus JSON and CSV files | the real order system |
| `ComplianceGate` | hours, do-not-call, consent, caps | SQLite plus an in-memory suppression set | add the real DND registry |
| `Scheduler` | who to call, when, retries, callbacks | in-process planner with a task table | a job queue |
| `Tool` | one action the model can take | thin wrappers over the services above | none |
| `LLMClient` | model vendor | one chosen after the text-mode test | any other vendor |
| `ConversationAgent` | prompts, stages and tool use for one call | LLM plus a stage guard | a different framework |
| `SpeechToText` and `TextToSpeech` | speech vendors | Sarvam, or another after measurement | other vendors |
| `Channel` | where the retailer is | browser phone and a scripted test channel | a telephony provider |
| `ProfileStore` | retailer memory and edit rules | SQLite with a change log | no change expected |
| `FollowUpStore` | callbacks, complaints, escalations, insights | SQLite | a CRM |
| `CallLog` | call records and transcripts | SQLite plus call folders | a data store |
| `EventSink` | the event log | queue plus JSON Lines files | a message broker |

---

## 3. What the model can do (tools) and what backs each one

The model never calls a service directly. It calls a `Tool`, and each tool checks its input and calls one contract method.

| Tool | Arguments | Backed by |
|---|---|---|
| `get_current_time` | none | `Clock` |
| `confirm_identity` | `answer` (`YES`, `WRONG_NUMBER`, `RETAILER_AWAY`) | sets `CallContext.identity_verified`; `WRONG_NUMBER` also calls `ComplianceGate.suppress` |
| `get_product_info` | `text` or `sku_id` | `ReferenceData.search_products` or `get_product` (pack size, billing price, MRP for reference) |
| `check_stock` | `sku_id` | `Inventory.level` |
| `get_recommendations` | `max_items` | `RecommendationService.recommend` |
| `set_quantity` | `sku_id`, `qty` | `OrderService.set_quantity` |
| `remove_item` | `sku_id` | `OrderService.remove_item` |
| `get_cart` | none | `OrderService.view` |
| `confirm_order` | `cart_version`, `confirmation_text` | `OrderService.confirm` |
| `schedule_callback` | `when_text` | `Scheduler.request_callback` |
| `log_complaint`, `escalate`, `log_insight` | `text` | `FollowUpStore.create` |
| `set_dnc` | none | `ComplianceGate.suppress` |
| `note_preference` | `field`, `value`, `confidence` | `ProfileStore.apply` |
| `switch_language` | `language` | updates `CallContext.language` and the switch count (17 tools in total) |
| `end_call` | `outcome` | `ConversationAgent.end_call` |

**Price rule (brief item 6):** when asked about price, the agent states the **billing price** as the retailer's price per unit, and the MRP only as reference. It never invents a discount (CS08).

---

## 4. How to extend the system (examples)

- **New recommendation engine:** write a class with `name`, `version`, `recommend` and `alternatives`, register it, run it in shadow mode, then switch. Nothing else changes, and the guard layer still protects every order.
- **New speech vendor or language:** implement `SpeechToText` and `TextToSpeech` and list the languages in `supported_languages`. Retailers whose language is unsupported go to the human callback path.
- **Real telephony:** implement `Channel` over the provider. The agent already only exchanges text.
- **Real distributor system:** implement `OrderSink`.
- **Real stock service:** implement `Inventory` (holds can map to its reservation API).
- **A REST API or dashboard backend:** write an adapter that calls these interfaces. The contract file stays the same.

---

## 5. Not in the contract on purpose

- Prompts, the stage machine, retry timing and scoring constants. They change often and are internal to their module.
- Database schemas. Those belong to the implementation and to the analytics doc.
- Dashboard commands (doc 09). They use the same services through an audited command layer, and are added when the dashboard is built.

## Change in 1.2.0 (voice)

`ConversationAgent.opening` and `handle_utterance` now return an async stream of `AgentChunk` (replacing `AgentReply`) so speech can start on the first sentence. `LLMMessage` carries `tool_calls` / `tool_call_id`, `LLMEvent` carries a `ToolCall`, `CallContext` has `end_requested`, and `Channel.send` takes an `AgentChunk`. See [15-voice-agent.md](15-voice-agent.md).

## Change in 1.3.0

`CallContext` records outcome, flags and order id; new `SuppressReason`, `CALLING_HOURS_IST` and `RecoContextBuilder`. All additions are optional or new, so modules built on 1.2.0 still work. See [16-module-build-report.md](16-module-build-report.md).
