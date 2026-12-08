# Deliverable B: Product and Technology Architecture, and the Roadmap to 5 Lakh Outlets a Day

Detail for each part is in the numbered design docs (01 to 13). This page is the summary.

---

## 1. The architecture in one picture

```
 Retailer (phone / browser)
        |
   [ Channel ]  audio in/out        telephony provider (later)  or  browser phone (prototype)
        |
   [ Speech-to-text ] ---> text ---> [ Conversation agent ] ---> text ---> [ Text-to-speech ]
                                       |  LLM + stage guard
                                       |  tools (the only actions the model has)
        +------------+-----------+-----+------+--------------+------------+
        |            |           |            |              |            |
 [Recommendation] [Order      ] [Inventory] [Compliance   ] [Scheduler ] [Profile and
  service + engine  service]     (holds)     gate]            (tasks)      follow-ups]
        |            |           |            |              |            |
        +------------+-----------+------------+--------------+------------+
                                       |
                 [ Reference data + operational DB ]      [ Event log -> analytics ]
                                       |
                     Order record --> [ Distributor order system ]
```

Everything inside the box talks through typed interfaces in `src/marico/contracts.py` (doc 12), so every box can be replaced on its own.

## 2. Components and technology choices

| Part | Prototype | Why | Scale-up |
|---|---|---|---|
| Voice transport | Browser phone, scripted test channel | Brief allows simulated calls | SIP trunks and a media server (for example LiveKit or Pipecat on top of a telephony provider) |
| Speech-to-text | Sarvam or another, chosen by measurement | Indian languages, code-mixed Hindi and English | Several vendors behind one interface, per-language routing |
| Text-to-speech | Same | Natural Indian voices | Pre-rendered fixed lines cached per language |
| Language model | One fast model chosen in text-mode tests | Latency and Hinglish quality | Two tiers: a fast model for live turns, a larger one for summaries and review |
| Conversation logic | Stage machine plus LLM with tools | The code guards the flow, the model chooses the words | Same, with versioned prompts |
| Recommendation | `rules` v1 behind an engine interface | Simple, testable and swappable | ML engines run in shadow mode before they go live |
| Order and stock | In-process services, SQLite | Fast to build | Postgres, live distributor stock service, Redis for holds |
| Compliance | Gate with do-not-call, hours, caps | Meets the rules we found | Real DND registry, DLT registration, audit store |
| Data and analytics | Event log, DuckDB and Parquet | Clean data for people and pipelines | Warehouse and orchestrator |
| Integration | Mock `POST /orders` plus JSON and CSV | Matches the brief's structured output | Real order system, with retries and acknowledgement |

## 3. How a turn works (and why it is fast)

The retailer stops talking, streaming speech-to-text returns the text, the agent adds code-made lookup results (product match, quantity, stock, current time) to the prompt, the model streams a short reply, text-to-speech starts on the first sentence. Everything that is not needed to answer (logging, profile updates, analytics, hand-off to the distributor) runs in the background. Target: about 1 second from the retailer's last word to the agent's first, median under 1.2 s (doc 06).

## 4. Reliability and safety built in

- The model never computes money or quantities; the order service does, and refuses more than the available stock.
- An order needs the retailer's explicit words and the cart version that was read back.
- A single compliance gate runs at planning, scheduling and just before dialing.
- Errors are typed and the agent falls back to a safe line or a human callback, never a guess.
- Every state change writes an event in the same transaction (outbox), so data and events agree.

---

## 5. Roadmap to 5 lakh outlets a day

### 5.1 The load, with stated assumptions

These numbers are **illustrative assumptions**, to be replaced with Marico's real figures.

| Assumption | Value |
|---|---|
| Call attempts a day | 500,000 |
| Answer rate | 60% |
| Talk time of an answered call | 3 minutes |
| Ring or no-answer time | 0.5 minutes |
| Average minutes per attempt | 0.6 x 3 + 0.4 x 0.5 = **2.0** |

- Total: 500,000 x 2.0 = **1,000,000 call minutes a day**.
- Spread evenly over the 12 legal hours (720 min): about **1,400 calls at once**. Over a 10-hour working day: about 1,700.
- In the data, **40% of retailers prefer the 17:00 to 19:00 window**. If every call stayed inside its preferred window, that window alone would need 200,000 attempts x 2.0 min / 120 min = about **3,300 calls at once**. That is why the scheduler treats the window as a preference and spreads calls over the legal hours. **Design target: 3,500 simultaneous calls, with a goal of keeping typical load near 1,700.**
- Human follow-up: if 5% of answered calls need a person, that is 15,000 escalations or callbacks a day. At about 40 per rep a day (assumed), this needs roughly 375 reps, so the escalation rate is a main cost lever.

### 5.2 What must scale, and how

| Area | Bottleneck at 3,500 calls | Approach |
|---|---|---|
| Telephony | 3,500 channels, number series, registration | A provider with enough SIP capacity, registered series and declaration of AI calls; several providers for redundancy |
| Call workers | One lightweight agent per call | Stateless workers that autoscale; live state in Redis, keyed by call id; a call stays on one worker |
| Speech and model capacity | Concurrent streams and rate limits | Pre-agreed quotas, several vendors and regions, per-language routing, queueing of new calls when capacity is low |
| LLM cost and speed | Tokens per call | A small fast model, prompt caching of the fixed prefix, short context, no tool round trips for lookups (doc 06) |
| Database | Many writers | Postgres with a primary and replicas, Redis for holds and suppression, writes batched and asynchronous |
| Events | Volume of turn and tool events | A message broker (Kafka or Redis streams), partitioned by day and distributor |
| Stock | Many calls on one distributor's stock | Holds and firm reservations in Redis or the distributor's service, per-distributor ordering of reservations |
| Planner | 500,000 tasks | Batch planning per distributor and per window, then a task queue with capacity per time slot |
| Monitoring | Finding problems fast | Live metrics per minute, alerts, a kill switch (doc 09) |
| Compliance | Registry lookups and audit | A cached registry with refresh, an in-memory suppression set on every worker, an audit store |

### 5.3 Stages

| Stage | Volume | Goal | Exit check |
|---|---|---|---|
| 0. Prototype | 100 simulated retailers | Prove the flow and the scenarios | All 19 scenarios pass in text mode, the demo works in voice |
| 1. Pilot | 50 to 200 real retailers, one distributor, one or two languages | Real telephony, real stock, a person monitoring | Order accuracy and conversion at target, no compliance incidents, latency target met |
| 2. Region | About 10,000 a day, a few states and languages | Prove the cost and the escalation load | Cost per order at target, escalation rate known, rep capacity planned |
| 3. Scale up | 1 lakh a day, then 3 lakh | Capacity, autoscaling, several vendors | Stable at peak, graceful behavior when a vendor degrades |
| 4. Full | 5 lakh a day | All languages, all distributors | Target KPIs held for several weeks |

Each stage ends with a review of quality (order accuracy, complaints), compliance, cost and human workload before the next one starts.

### 5.4 Main risks

Telephony registration and capacity, speech coverage for all 10 languages (Assamese has no Sarvam voice; Malayalam and Odia are listed on some pages only), model rate limits and cost, stock data freshness at the distributor, and the number of human reps needed for escalations. Each has an owner and a plan in the roadmap deliverable (E).
