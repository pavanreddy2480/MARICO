# Brief Coverage Check and One-Day Build Plan

This checks every requirement in `challange.docx` against the design docs, lists the gaps found, and cuts the build down to what can be finished in one day by one person. Status labels:

- **BUILD**: working in the prototype.
- **STUB**: the interface exists and a simple version works; the full design is documented.
- **DOC**: written design only, not built.

---

## 1. The 12 things the agent must do (brief, "Your Mission")

| # | Requirement | Designed in | Status | Notes |
|---|---|---|---|---|
| 1 | Start an outbound conversation | 01 (stages), 12 (`Channel`) | BUILD | Simulated call: the agent speaks first |
| 2 | Identify the retailer and set context | 02 section 3, 12 | BUILD | Planner picks the retailer, the agent confirms identity, no data is shared before that (CS15) |
| 3 | Speak the retailer's language | 01 section 5 and 6 | BUILD (Hindi, English, Tamil) | Other languages are a documented coverage gap |
| 4 | Understand stock and replenishment needs | 07, 12 | BUILD | History and stock go to the model as a small context |
| 5 | Recommend from purchase history | 07 | BUILD | `rules` v1 with a basket budget |
| 6 | Answer questions on products, prices and pack sizes | 12 section 3 | BUILD | **Gap found and fixed:** the `get_product_info` tool and a price rule (billing price as the retailer's price, MRP for reference, no invented discounts) |
| 7 | Understand quantities, including colloquial ones | 01 section 7 | BUILD (basic) | Hindi and English number words, "darjan", "ek peti" asks for clarification; boxes are never converted |
| 8 | Suggest cross-sell and upsell | 07, 04 | BUILD | One unprompted extra per call, dropped after a "no" |
| 9 | Capture and summarise the order | 03, 12 | BUILD | Cart with versions, read-back from a template |
| 10 | Ask for explicit confirmation | 12 (`confirm`) | BUILD | Needs the retailer's words and the cart version that was read back |
| 11 | Produce a structured order record | 03, 12 (`OrderRecord`) | BUILD | Retailer, distributor, SKUs, quantities, value, confirmation status, as in Part D |
| 12 | Recognise what it cannot handle and escalate | 01 section 9 | BUILD | Callback, complaint, escalation records |

## 2. The functional capability table (brief section 4)

| Capability | Status | Where |
|---|---|---|
| Voice interaction (two-way) | **BUILD, highest risk** | 01 section 5, 06. See section 5 below |
| Retailer identification | BUILD | 02 |
| Language adaptation | BUILD | 01 |
| Personalisation from history | BUILD | 07 |
| Product discovery from the catalogue | BUILD | 12 (`ReferenceData`) |
| Recommendations | BUILD | 07 |
| Inventory awareness | BUILD | 02 section 15, 12 (`Inventory`) |
| Order capture (SKU, pack, quantity) | BUILD | 12 (`OrderService`) |
| Order validation | BUILD | 12 |
| Order confirmation read-back | BUILD | 03 |
| Structured output | BUILD | 03 |
| Exception handling | BUILD | 01 section 9 |

## 3. Data-use rules (brief Part C)

| Rule | Where it is enforced | Status |
|---|---|---|
| Use the retailer-to-distributor mapping for stock | `Inventory.level(distributor_id, ...)` | BUILD |
| Never accept more than available stock | `OrderService.set_quantity`, guard layer | BUILD |
| Billing price for order value, MRP for reference | `OrderService`, price rule | BUILD |
| Saffola Gold 10 litres means 10 units | 02 section 15 | BUILD |
| Synthetic contacts only, simulated calls | Channel is simulated | BUILD |

## 4. The 19 test scenarios and the 6 surprise scenarios

Every scenario in `Call_Scenarios` has a mechanism in the design, the data it needs, and a scripted fixture (doc 03, section 12). All are **BUILD**.

| ID | Scenario | Mechanism that makes it pass | Data and rule used |
|---|---|---|---|
| CS01 | Interested retailer | Set quantity, stock check, read-back, confirmation | Any due retailer with stock |
| CS02 | Busy retailer | `schedule_callback(when_text)` creates a callback task; no order | Doc 01 section 2a |
| CS03 | Out-of-stock SKU | `check_stock` says no; one in-stock alternative is offered | `Inventory`, `alternatives()`; 80 history lines are for zero-stock SKUs |
| CS04 | Quantity changed | `set_quantity` replaces the quantity; the final order shows the last value | Cart versions |
| CS05 | Language switch | `CallContext.language` changes, history is kept | Hindi and English supported |
| CS06 | Previous order complaint | `log_complaint` plus `escalate`; no fault admitted | Planted cases R039, R042, R043 (doc 14) |
| CS07 | Box versus piece | Ask what a box holds; never convert | `number_words` marks "box" ambiguous; no conversion in the data |
| CS08 | Discount request | Decline, offer to pass to a rep | Price rule: billing price only |
| CS09 | Not interested | Close politely; outcome DECLINED | |
| CS10 | Human request | Callback from a rep; escalation logged | |
| CS11 | Ambiguous quantity | Ask for a number | `number_words` marks "thoda aur" and "kuch zyada" ambiguous |
| CS12 | SKU ambiguity | Ask for the pack size before adding | `product_aliases` ("chhota", "nariyal tel") |
| CS13 | Stock constraint | `InsufficientStock` leads to a message with the available quantity | Holds count against stock |
| CS14 | Cross-sell | One suggestion after the restock order, dropped after a "no" | `cross_sell_map`, doc 07 guard rule |
| CS15 | Wrong retailer | Nothing disclosed; `confirm_identity(WRONG_NUMBER)` ends the call and suppresses the contact | Two-phase context and the `IdentityNotVerified` check |
| CS16 | Do not call again | `set_dnc` writes the suppression row at once and cancels pending tasks | Doc 04 |
| CS17 | Read-back correction | The cart version changes, so the old confirmation is rejected and the order is read back again | `OrderService.confirm` |
| CS18 | Unclear speech | Low STT confidence leads to a request to repeat; after two tries a callback; no guessed order | Latency doc, doc 01 section 9 |
| CS19 | No order, demand signal | `log_insight`; outcome DECLINED with `has_insight` | |

The six live surprise scenarios to rehearse first for the demo: Hindi to English switch (CS05), out-of-stock request (CS03), complaint about the previous order (CS06), quantity change midway (CS04), boxes vs pieces (CS07), refusal followed by a callback (CS02).

---

## 5. The five deliverables (brief section 5)

| Deliverable | Status | Gap |
|---|---|---|
| A. Working prototype | BUILD | See the plan below |
| B. Architecture, plus a roadmap to 5 lakh outlets a day | **Written** | [deliverables/B-architecture-and-scale.md](deliverables/B-architecture-and-scale.md), with a load model and stages. Needs a final read before submission |
| C. Business logic (when to call, what, how much, cross-sell, escalate) | **Written** | [deliverables/C-business-logic.md](deliverables/C-business-logic.md), with a worked example from the real data (R043) |
| D. Business impact (engagement, productivity, conversion, order value, assortment, cost per order) | **Written** | [deliverables/D-business-impact.md](deliverables/D-business-impact.md). Its model uses placeholder inputs that must be replaced with Marico's numbers |
| E. Roadmap to production | **Written** | [deliverables/E-roadmap-to-production.md](deliverables/E-roadmap-to-production.md) |

These writing tasks carry real weight: business logic 20%, architecture 15% and commercial thinking 10% of the evaluation. All four are now drafted. What remains is to update them with real results from the build (for example the measured latency and the scenario pass rate) and to proof-read them.

---

## 6. Gaps found in this check

1. **No product, price and pack-size Q&A** in the first design (brief item 6). **Fixed:** the `get_product_info` tool and the price rule are in docs 12 and 01.
2. **Deliverables B to E were not written.** **Fixed:** all four are drafted in `docs/deliverables/`.
3. **Voice is required by the brief.** A text-only prototype fails the first capability in the table. **Handled in the plan:** voice comes after the text agent works, with a browser-speech fallback. This remains the biggest risk, not a closed gap.
4. **Confirmation had no hard check.** **Fixed** in the contract and in doc 01: `confirm_order` needs the retailer's words and the cart version that was read back.
5. **"Wrong previous order" complaints (CS06):** **Fixed** in doc 01 and deliverable C. The data has no delivery records, so the agent cannot verify the claim; it acknowledges, logs the complaint with the retailer's last order lines as context, and escalates, without admitting fault.
6. **The brief's sample retailer, Sharma Traders (R001), is marked do-not-call.** **Fixed** in doc 03: the demo uses a different due retailer (R043 is a worked example), and the flag is never overridden.
7. **Dashboard, retention jobs, erasure, DND registry check, outbox, shadow mode and Parquet analytics are not needed to meet the brief.** They stay as documented design (see the cut list).

---

## 7. One-day plan (one person)

The order is chosen so something demonstrable exists early, and each step has a fallback. Times are rough.

| Block | Work | Done when |
|---|---|---|
| 1 (about 1 h) | Project skeleton, load the workbook **and the generated CSVs in `data/synthetic/`** into SQLite, `ReferenceData`, `Clock`, in-memory fakes for the contracts | Retailer, product and stock queries pass tests |
| 2 (about 2 h) | `Inventory` with holds, `OrderService`, `OrderRecord`, `OrderSink` writing JSON | Cart and order tests pass, including stock caps and confirmation checks |
| 3 (about 1.5 h) | `RecommendationService` and `rules` v1 with the guard layer | Suggestions look sensible for 5 retailers and respect stock |
| 4 (about 2 h) | **Voice first:** `AgentLoop` with the Sarvam chat client, Sarvam STT and TTS in the browser (`src/marico/voice/`, built and tested offline), latency logged per turn | You can hold a spoken call with the stub agent |
| 5 (about 3 h) | Tools, prompts and business logic behind the voice agent (Hindi and English first), then the scenario harness with CS01 to CS19 in text mode | Most scenarios pass; the six demo scenarios pass by voice |
| 6 (about 1 h) | Minimal compliance gate (do-not-call, hours, caps), planner for the due list, callback tasks, JSON Lines event log | Callbacks and do-not-call work in the harness |
| 7 (about 2 h) | Write deliverables B, C, D and E from the existing docs | Four short docs |
| 8 (about 1 h) | Demo rehearsal with the three surprise scenarios, fixes | Demo script runs twice cleanly |

About 13 hours of work. If there are fewer, cut in this order: block 6 (use a hand-made call list), then the written detail in block 7, then Tamil.

**Voice fallback:** if speech vendors cause trouble, use the browser's built-in speech recognition and synthesis behind the same `SpeechToText` and `TextToSpeech` contracts, with English and Hindi only. The text agent is not affected either way, because it already works on text.

**What is cut from the prototype (kept as design, with interfaces):** the live dashboard (a simple page listing calls, orders, callbacks and escalations is enough), SQLite-to-Parquet analytics and quality checks, the outbox, retention and erasure jobs, DND registry, shadow engines, profile memory beyond a notes field, call recording and audio storage, soft hold expiry timers (in the prototype holds last until the call ends; the full design is a 10-minute expiry refreshed on each cart change), and the Tamil voice if the vendor check fails.

**Build order rule:** every module is written against `contracts.py` with its fake first, so the text agent can be tested before any real implementation exists.

---

## 8. Risks for the day

1. **Voice integration is the biggest risk** (vendor setup, latency, language coverage). Mitigation: text first, fallback above.
2. **Prompt quality across languages** needs test time. Mitigation: start with Hindi and English only.
3. **The model's tool use may be flaky.** Mitigation: the stage guard and the contract errors give the model clear, short messages to recover from.
4. **Writing time for deliverables** is easy to lose. Mitigation: block 7 is fixed, and the content already exists.
