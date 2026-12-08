# Marico AI telecalling agent

A voice agent that phones Marico General Trade retailers, mostly to **restock and reorder**, takes a confirmed order, and hands anything it cannot handle to a human. It speaks the retailer's language, follows calling-hour and do-not-call rules, and writes structured order, call and event records that a dashboard and later analytics read.

Everything here is a **prototype built in one day by one person**. Calls are simulated (a browser "phone" or scripts), the data is the supplied workbook plus documented generated data, and **nothing has been run against a live speech or chat service yet** (see [Status](#status-what-is-and-is-not-verified)).

- Brief: `challange.docx` (the problem statement). Data: `data.xlsx` (100 retailers, 20 SKUs, history, stock, call scenarios).
- Design: [`docs/`](docs/) (start with [`docs/system-components.md`](docs/system-components.md)).

---

## Contents

1. [Quick start](#quick-start)
2. [What the system does](#what-the-system-does)
3. [Architecture](#architecture)
4. [Repository layout](#repository-layout)
5. [Running things](#running-things)
6. [The interface contracts](#the-interface-contracts)
7. [Key rules the code enforces](#key-rules-the-code-enforces)
8. [Testing without a live model](#testing-without-a-live-model)
9. [Synthetic data](#synthetic-data)
10. [Dashboard and operator controls](#dashboard-and-operator-controls)
11. [Voice stack and going live](#voice-stack-and-going-live)
12. [Status: what is and is not verified](#status-what-is-and-is-not-verified)
13. [Known gaps and next steps](#known-gaps-and-next-steps)
14. [Documentation map](#documentation-map)

---

## Quick start

Needs Python 3.11 or newer (developed and tested on 3.13). No API key is needed for anything in this section.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[voice,dev]"     # or: pip install -r requirements.txt, then run commands with PYTHONPATH=src
cp .env.example .env            # only needed for the live voice bot

python -m pytest -q             # 123 tests, a few seconds, fully offline
python -m marico.sim.day out/sim          # simulate a whole calling day
python -m marico.dashboard out/sim        # write out/sim/dashboard.html, then open it
```

The simulated day prints something like: `calls=40 orders=8 value=INR 40536 ... violations=0`.

---

## What the system does

The brief asks for twelve things; each has a mechanism and a test (full table in [`docs/13-brief-coverage-and-one-day-plan.md`](docs/13-brief-coverage-and-one-day-plan.md)).

| Step of a call | How |
|---|---|
| Pick who to call and when | Planner ranks retailers whose last order is due (`days_since >= 0.8 x usual interval`), respects calling window, caps and gaps |
| Check it is legal | One compliance gate at plan, slot and pre-dial time: do-not-call, hours 09:00-21:00 IST, 3 attempts a day, 6 a week, 60 min apart, holidays, consent |
| Open the call | AI disclosure and recording notice first; asks whether this is the retailer **before** saying anything about them |
| Speak the right language | Retailer's language from the data; switches mid-call; Hindi voice used for Assamese (no voice exists) |
| Suggest what to order | `rules` recommendation engine from purchase history, stock and preferences, with a guard layer and one unprompted extra at most |
| Take the order | Cart with versions; stock held while the call runs; read-back; explicit confirmation required |
| Handle the rest | Callback ("call at 5" resolved in code), complaint, escalation, do-not-call, wrong number, market insight, out-of-stock alternatives |
| Record everything | Order JSON, call folder, event log, compliance audit, profile notes, follow-ups |

**The model never computes money or dates.** It passes ids and quantities to tools; code prices the cart, checks stock and resolves "after five" to a time.

---

## Architecture

Three layers plus cross-cutting concerns, wired together in [`src/marico/app.py`](src/marico/app.py).

```
                         +-------------------- Campaign layer --------------------+
 plan_day / next_due --> | Scheduler -> Compliance gate -> call -> complete(outcome)|
                         |                       |                                  |
 browser mic <-> Sarvam STT -> AgentBridge -> AgentLoop (LLM + 17 tools) -> Sarvam TTS -> speaker
                         +---------------------------|------------------------------+
                                                     | contracts only
        +------------------ Data layer --------------+--------------+------ Output layer ------+
        | ReferenceData  Inventory (holds)  Reco     |  OrderService -> OrderSink (JSON)       |
        | SQLite from data.xlsx + synthetic CSVs     |  EventSink (JSONL)  CallLog  Dashboard   |
        +--------------------------------------------+------------------------------------------+
```

Modules talk to each other **only through typed interfaces** in `src/marico/contracts.py` (Python `Protocol`s, not REST). That is what let six modules be built in parallel and lets any piece be swapped (a different recommendation engine, LLM, speech vendor, database) without touching the rest.

---

## Repository layout

```
challange.docx, data.xlsx        the brief and the supplied data
data/synthetic/*.csv             generated, documented, deterministic extra data (docs/14)
docs/                            design docs 01-17, deliverables B-E, decisions log
pyproject.toml, requirements.txt   packaging (`pip install -e .`) and pinned install list
src/marico/
  contracts.py                   THE interface file (version 1.3.0); modules import only this
  app.py                         build_app(llm): wires every module together
  data/                          SimClock, SQLite reference data, inventory with stock holds
  reco/                          RulesEngine (pure) + guarded RecommendationService
  orders/                        cart/order service, JSON order sink
  compliance/                    compliance gate (suppression, hours, caps, audit)
  scheduler/                     planner, retries, callbacks, "call at 5" parser
  agent/                         17 tools, system prompt, build_agent
  voice/                         AgentLoop, Sarvam chat client, Pipecat bridge, bot
  records/                       event sink, call log, profile store, follow-up store
  harness/                       scenario runner, CS01-CS19 fixtures, reference-path model
  sim/                           offline full-day simulation (stand-in model, personas)
  ops/                           audited operator commands (pause, skip, DNC, ...)
  dashboard/                     read-only static HTML dashboard
  synthetic/generate.py          the synthetic data generator
tests/                           123 tests, mirrors the modules
```

---

## Running things

### Tests

```bash
python -m pytest -q                      # everything
python -m pytest tests/harness -q        # the 19 scenarios on the real modules
python -m pytest tests/sim -q -s         # simulated days, prints the summary
```

### Simulated calling day (no model, no network)

```bash
python -m marico.sim.day out/sim
```

Plans the day, dials in the real order through the real gate, runs each call through the real tools with a rule-based stand-in model, and checks the rules (hours, do-not-call, 3 attempts a day, billing price only). Multi-day: `run_day(out_dir, days=3)`.

### Dashboard

```bash
python -m marico.dashboard out/sim       # writes out/sim/dashboard.html
```

From Python, `build_dashboard(out_dir, conn=app.data.conn)` also shows retailer names, compliance counts, task status and the operator action log.

### Use the system from Python

```python
import asyncio
from marico.app import build_app
from marico.sim.day import PolicyLLM          # or SarvamChatClient(key) for a real model

app = build_app(PolicyLLM(), out_dir="out/demo")
ctx = app.start_call("R043")                   # Sai Kirana Store; never use R001/R025/R082 (do-not-call)

async def go():
    async for chunk in app.agent.opening(ctx): print(chunk.text)
    async for chunk in app.agent.handle_utterance(ctx, "haan main hi hoon"): print(chunk.text)
asyncio.run(go())
print(app.finish_call(ctx))                    # CallResult; writes the call record
app.close()
```

### Live voice bot (needs a Sarvam key)

```bash
export SARVAM_API_KEY=...                      # or put it in .env
python -m marico.voice.bot                     # open the URL it prints, allow the mic, speak Hindi
```

Optional: `MARICO_RETAILER=R062`, `MARICO_LLM_MODEL=sarvam-105b`, `MARICO_OUT=out/live`. See [`docs/15-voice-agent.md`](docs/15-voice-agent.md).

### Regenerate the synthetic data

```bash
python -m marico.synthetic.generate --workbook data.xlsx --out data/synthetic
```

Deterministic (seed 20261120): the same inputs always give byte-identical files.

---

## The interface contracts

`src/marico/contracts.py` holds shared types, errors and 20 protocols: `Clock`, `ReferenceData`, `Inventory`, `RecommendationEngine`, `RecommendationService`, `RecoContextBuilder`, `OrderService`, `OrderSink`, `ComplianceGate`, `Scheduler`, `Tool`, `LLMClient`, `ConversationAgent`, `SpeechToText`, `TextToSpeech`, `Channel`, `ProfileStore`, `FollowUpStore`, `CallLog`, `EventSink`.

- Implementations import **only** this file. Changing a protocol or field means bumping `CONTRACT_VERSION` (now 1.3.0); adding an optional field is backward compatible.
- Swapping the recommendation engine is one constructor argument: engines are registered by name, with shadow mode and a 50 ms in-call fallback.
- Swapping the language model: implement `LLMClient.stream(...)`. `SarvamChatClient` works with any OpenAI-compatible endpoint by changing `base_url` and `model_id`.
- The agent streams `AgentChunk`s so speech can start on the first sentence.

Details and the tool-to-contract table: [`docs/12-interface-contracts.md`](docs/12-interface-contracts.md).

---

## Key rules the code enforces

| Rule | Where |
|---|---|
| No retailer data before identity is confirmed (`confirm_identity` first; wrong number discloses nothing and suppresses the contact) | `agent/tools.py` |
| Do-not-call is immediate and permanent from the dashboard (no way to lift it) | `compliance/gate.py`, `ops/commands.py` |
| Calling hours, daily/weekly caps, minimum gap, holidays, consent; every check audited | `compliance/gate.py` |
| Order needs the retailer's own words **and** the cart version that was read back; a stale version is refused | `orders/service.py` |
| Stock is held for 10 minutes, refreshed on each cart change, firm on confirmation | `data/inventory.py` |
| Retailer price is the billing price; MRP is reference only; no invented discounts | `agent/prompts.py`, tests |
| At most one unprompted extra suggestion per service call, dropped after a "no" | `reco/service.py` |
| Open escalation stops automated calls until a human clears it | `app.py`, `ops/commands.py` |
| Events never contain spoken text; transcripts live only in call folders | `records/` |
| Every operator action needs a role, a name and a reason, and is logged | `ops/commands.py` |

Call classes: **SERVICE** (default: reorder and restock; DND registry not scrubbed) and **PROMOTIONAL** (DND scrubbed). Whether restock calls count as service calls is a **legal question for you to confirm** ([`docs/11`](docs/11-external-dependencies-and-legal.md)).

---

## Testing without a live model

The language model is the one part that cannot be checked offline, so there are three layers of offline checks, each honest about what it proves:

| Layer | Stand-in | Proves | Does not prove |
|---|---|---|---|
| Unit tests per module | in-test fakes | each module obeys its contract | wiring |
| Scenario fixtures CS01-CS19 (`tests/harness`) | `ReferencePathLLM` replays the ideal model steps | each brief scenario is achievable on the **real** tools, stock, gate and orders, and the expectations match what the system does | wording, understanding |
| Simulated day (`marico.sim.day`) | `PolicyLLM` + retailer personas (orders, declines, busy, away, wrong number, do-not-call, no answer, complaint, oversize, discount) | planner, gate, retries, callbacks, escalation, orders and totals work together over one or several days | language quality |

Running these found real bugs, now fixed: the escalation flag was never set, product search ignored the nickname table, no alternatives for out-of-stock items, no language-switch tool, low-confidence speech was ignored, call folders had no date. The history is in [`docs/16`](docs/16-module-build-report.md) and [`docs/17`](docs/17-simulation.md).

---

## Synthetic data

The workbook has no consent records, DND registry, holidays, calling policy, product nicknames, number words, past order lines or cost rates, so `src/marico/synthetic/generate.py` creates them (11 CSVs in `data/synthetic/`). They are deterministic, marked with an `origin` column, include planted test cases (retailers that are due and on the DND list, retailers with no registry record, complaint cases), and are listed with their limits in [`docs/14-synthetic-data.md`](docs/14-synthetic-data.md). **Nicknames and number words are unverified** and need a native speaker's review before real use.

Data facts worth knowing: the README inside the workbook says 100 inventory rows but there are 200 (distributor x SKU); the brief says 20 scenarios but there are 19; R001 (the brief's example "Sharma Traders") is do-not-call, so it must never be dialled in a demo.

---

## Dashboard and operator controls

The dashboard is intentionally simple: one self-contained HTML file built from the files the system already writes, **read-only and eventually consistent**, refreshing every 10 seconds. It never touches a live call. It shows tiles (answered calls, orders, value, conversion, average order, escalations, callbacks, complaints), the human inbox, outcomes, languages, units by product, compliance checks, task status, orders and the latest operator actions.

Operator controls are Python calls for now (`app.ops`): `pause`, `resume`, `skip_retailer`, `add_dnc`, `clear_escalation`, `stock_override`. Roles are OPERATOR, REP and SUPPLY; each action needs an actor and a reason and is written to `ops_commands`. Buttons in the page, latency and recommendation-quality screens, a call explorer and alerts are designed ([`docs/09`](docs/09-live-dashboard.md)) but not built.

---

## Voice stack and going live

| Part | Choice |
|---|---|
| Pipeline | Pipecat 1.18, WebRTC in the browser |
| Speech to text | Sarvam realtime STT (language auto-detect) |
| Text to speech | Sarvam `bulbul:v3` |
| Chat model | Sarvam `sarvam-105b` first (OpenAI-compatible `/v2`, streaming and tools); others via `LLMClient` |
| Barge-in | the bridge cancels the running turn and interrupts speech when the caller starts talking |
| Languages | 10 retailer languages in the data; Hindi and English are the demo languages; Assamese has no Sarvam voice |

First live run checklist: [`docs/15-voice-agent.md`](docs/15-voice-agent.md) section 6. Latency target: first audio about 1.0-1.4 s, median under 1.2 s, 95th percentile under 2.0 s ([`docs/06`](docs/06-latency-budget.md)).

---

## Status: what is and is not verified

**Verified offline (123 tests pass; contracts pass `mypy --strict`):**
every module against its contract; all 19 brief scenarios on the real modules with a scripted model; whole simulated days (one and three) with zero rule violations; the dashboard against the simulated day; the voice bridge, barge-in, language frames and pipeline construction; the Sarvam chat client against a fake HTTP server.

**Not verified (needs a Sarvam key, a browser and a microphone):**
real speech recognition and synthesis; the live chat model's tool-calling reliability and Hindi quality; real latency; barge-in in practice (depends on Sarvam's speech-detection events reaching the bridge); `python -m marico.voice.bot` in a real browser; whether Malayalam and Odia have voices (Sarvam's own pages disagree).

**Not decided here (yours):** legal classification of restock calls, retention periods, real DND registry access, order management system integration, business targets, and the submission deadline. These are listed with explanations in [`docs/11`](docs/11-external-dependencies-and-legal.md).

---

## Known gaps and next steps

1. Run CS01-CS19 with the live model (fixtures already exist) and tune the system prompt.
2. Measure latency per turn; pick the live model by measurement.
3. Dashboard: page buttons for the controls, claim and reassign for inbox items, latency, recommendation-quality and call-explorer screens, alerts.
4. Contract gaps still open: `CallResult` has no order lines; `CallLog` has no tool-call log (the agent keeps one in memory); the scheduler uses the concrete SQLite gate, not only the protocol.
5. The workbook has no box or case sizes, so the agent asks for pieces and never converts boxes.
6. Written deliverables B to E exist as drafts in `docs/deliverables/` and still need your review, especially the business-impact numbers in D, which are a placeholder model.

---

## Documentation map

| Doc | Topic |
|---|---|
| [system-components](docs/system-components.md) | The system in layers; start here |
| [01](docs/01-campaign-layer.md) | Campaign layer: planning, voice, dialogue, exceptions |
| [02](docs/02-data-layer.md) | Data layer: reference data, context, memory, retention |
| [03](docs/03-output-layer.md) | Order engine, harness, deliverables |
| [04](docs/04-compliance-and-scheduler.md) | Compliance gate and scheduler |
| [05](docs/05-data-pipeline-and-analytics.md) | Events, storage zones, analytics |
| [06](docs/06-latency-budget.md) | Latency budget and decisions |
| [07](docs/07-recommendation-api-and-async.md) | Recommendation engine and service |
| [08](docs/08-consistency-review.md) | Consistency reviews |
| [09](docs/09-live-dashboard.md) | Dashboard and controls |
| [10](docs/10-decisions-log.md) | Every decision, with reasons |
| [11](docs/11-external-dependencies-and-legal.md) | Open legal and external items |
| [12](docs/12-interface-contracts.md) | The interface contracts |
| [13](docs/13-brief-coverage-and-one-day-plan.md) | Brief coverage, scenarios, one-day plan |
| [14](docs/14-synthetic-data.md) | Generated data |
| [15](docs/15-voice-agent.md) | Voice agent and first live run |
| [16](docs/16-module-build-report.md) | Parallel build report and gaps fixed |
| [17](docs/17-simulation.md) | Offline simulation |
| [deliverables B-E](docs/deliverables/) | Architecture and scale, business logic, impact, roadmap |
