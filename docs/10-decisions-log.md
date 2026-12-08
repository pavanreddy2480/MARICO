# Decisions Log

Every decision made so far, with the reason and the doc that holds the detail. The project is built by one person, so there is no team split; the build order in [system-components.md](system-components.md) is the plan. The deadline has not been given yet.

| # | Decision | Reason | Detail in |
|---|---|---|---|
| 1 | Calls are **simulated** (browser "phone" plus a text-mode test harness), no real calls | The brief allows only simulated or consent-based calls, and this is cheapest | 01 section 5 |
| 2 | Demo languages: **Hindi, English (with switching) and Tamil** | Tamil is the second largest group (15 retailers) and is on Sarvam's list | 01 section 5 |
| 3 | **Own voice pipeline** on Pipecat with Sarvam speech and chat first (others behind `LLMClient`), not a managed platform | Control over latency and Indian languages | 01 section 5, 06 |
| 4 | **Live LLM chosen by measurement**: test 2 or 3 models in text mode | Latency and Hinglish quality matter more than reputation | 01 section 6, 06 |
| 5 | Sarvam is a first candidate for speech; **recommendations stay plain rules code** behind a swappable API | Rules are fast, testable and predictable | 07 |
| 6 | Storage: **SQLite (WAL) for the prototype**, Postgres later; analytics in **Parquet with DuckDB** | Simple now, clear upgrade path | 02 section 15, 05 |
| 7 | **Simulation clock** with date and time (default 2026-11-20 09:00 IST); the model gets `get_current_time()`, plus the time in each prompt | Repeatable runs, and no extra LLM round trip | 01 section 6, 02 section 15 |
| 8 | **Call class**: SERVICE (restock, reorder) is the default; PROMOTIONAL reserved for later campaigns | Most calls are reorders to existing retailers | 04 section 1a |
| 9 | **One cross-sell suggestion** per service call is allowed (legal to confirm) | Product owner decision | 04 section 1a |
| 10 | **Calling hours 09:00 to 21:00 IST**, DND scrub for promotional calls only, do-not-call list always honored | Safe default under the TRAI rules we found | 04 |
| 11 | Retries: up to 3 attempts a day, at least **60 minutes apart**; the preferred window is a preference; callbacks ignore it | Every window is 2 hours wide | 01 section 2a, 04 |
| 12 | Recording: tell the retailer; if they object, stop recording and keep only the outcome | Respects consent | 04 |
| 13 | DND registry result is refreshed at least every **7 days** | Balance of freshness and cost | 04 |
| 14 | Retention defaults: transcripts and audio **6 months**, orders and complaints **24 months**, do-not-call records until erased (all configurable, legal to confirm) | Privacy by default, but orders must outlive transcripts | 02 section 14, 04 |
| 15 | Profile edits: the LLM may write only notes and preferences, with confidence and source; humans always win; every change is logged | Safety against wrong or injected facts | 02 section 15 |
| 16 | Roles: operator, rep and supervisor, analyst, admin (one user holds all in the prototype); no supervisor listen-in in v1 | Simple now, ready for more users | 02, 09 |
| 17 | **One event log, outbox, three storage zones**, star schema for analytics | Clean data for pipelines and humans | 05 |
| 18 | Spoken text only in transcript files, never in events | Retention and erasure stay simple | 05 |
| 19 | **Stock reservation is required**: a soft hold in the cart, firm on confirmation | Prevents two calls promising the same units | 02 section 15, 03 |
| 20 | Recommendation basket stops at about **1.2 times the retailer's typical order value**; one unprompted extra per call | The data showed baskets of up to 3.5 times | 07 |
| 21 | Everything not needed to answer the retailer is **asynchronous** | Latency | 06, 07 |
| 22 | OMS handoff: a mock `POST /orders` plus JSON and CSV export, sent asynchronously with retries | Matches the brief's structured output | 03 |
| 23 | Dashboard: simple, **eventually consistent**; BI tool for reports, our own live screen and controls; alerts on the dashboard only | Keeps it cheap and off the call path | 09 |
| 24 | Placeholder alert thresholds and targets, tuned after the first runs | No data yet | 09 |
| 25 | A call has one primary outcome plus flags; every row carries a `run_id`, with a reset command | One call can have several results; repeated test runs must not drain stock | 01, 02, 05 |
| 26 | **Two-phase context and `confirm_identity`**: no retailer data in the prompt or in tools until identity is confirmed | CS15 and privacy | 01 section 6, 12 |
| 27 | **Stock holds last 10 minutes**, refreshed on each cart change, released when the call ends | A 2-minute hold would expire mid-call | 02 section 15, contracts |
| 28 | **Write turns start with a spoken acknowledgement** in the same model pass as the tool call | Keeps the first audio near one second | 06 |
| 29 | **Scripted fixtures** are the pass or fail tests; an LLM-played retailer is an optional extra | Repeatable regression tests | 03 section 12 |
| 30 | **Generated data** is documented, deterministic and marked by origin; unverified nicknames and number words need native-speaker review | Honest use of synthetic data | 14 |
| 31 | **One-day scope**: build the text agent, voice, orders, recommender, a minimal gate and planner, and the written deliverables; keep the rest as designed | Time | 13 |
| 32 | **Voice is the main build**, done first after the skeleton; the agent streams `AgentChunk`s so speech starts on the first sentence (contract 1.2.0) | The product is a voice agent; latency | 15, 12 |
| 33 | **Sarvam first** for STT, TTS and chat; live LLM chosen by measurement; Assamese has no voice (speak Hindi/English) | Indian-language coverage | 15, 01 |
