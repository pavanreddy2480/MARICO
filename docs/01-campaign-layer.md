# Campaign Layer

Decides who to call and when, runs the live conversation, and handles whatever the retailer throws at it.

Part of the Marico AI telecalling agent. See [system-components.md](system-components.md) for the overview and how the three layers connect. Open decisions are marked **[DECIDE]**. Section numbers are kept from the first draft.

---

## 2. Campaign planner ("when to call")

**What it does:** builds the day's call list and the order of calls.

- Leaves out retailers on the suppression list (the workbook's do-not-call flag is imported into it at load), and anything else the compliance gate blocks.
- Due score: `Days_Since_Last_Order` compared with `Purchase_Frequency_Days`. Retailers who are due or overdue go first.
- Value weight: Typical_Order_Value and Segment.
- Schedules each call in the retailer's `Preferred_Calling_Window` when possible (a preference, see section 2a).
- Retries if nobody answers, and adds callbacks that were requested earlier.

**Output:** a call queue `[retailer_id, scheduled_time, priority, reason]`.
**Deliverable link:** Business logic, "When to call a retailer".

---

## 2a. Campaign rules: scoring, retries and callbacks

> Every call task now passes the compliance gate (calling hours, do-not-call, consent, frequency caps) at planning, slot assignment and just before dialing. See [04-compliance-and-scheduler.md](04-compliance-and-scheduler.md). It replaces the placeholder calling hours and the retry rule below where they differ.

**Decisions:** 100 retailers simulated in text mode; up to 3 attempts a day (the first call plus 2 retries), at least **60 minutes** apart; a callback goes to the **next free slot at or after** the requested time. The retailer's preferred window is a preference for scheduled calls and retries (every window in the data is 2 hours wide), and the legal calling hours are the only hard limit. Callbacks ignore the preferred window.

**Due score (who to call first)**
- `due_ratio = days_since_last_order / Purchase_Frequency_Days`. Retailers with a ratio of 0.8 or more are in today's list, and a higher ratio ranks higher. (Days since last order is per SKU in the sheet, so use the most recent order across the retailer's SKUs.)
- Priority = `due_ratio` weighted by `Typical_Order_Value_INR` (and segment as a tie-breaker). The weights are for us to tune.
- Excluded: DNC = Yes, retailers already ordered today, retailers with an open escalation, and retailers with a callback booked for later today (they are handled by the callback).

**Call task** (one row per attempt, in a `call_tasks` table)
`task_id, retailer_id, type (SCHEDULED | RETRY | CALLBACK), scheduled_at, window_start, window_end, attempt_no, priority, status (PENDING | IN_PROGRESS | DONE | CANCELLED), reason, source_call_id`

**Slots and capacity**
- Time is cut into slots (for example 5 minutes). A slot has a limited number of simultaneous calls (the concurrency limit). "Next free slot" means the first slot at or after the requested time that has capacity.
- Scheduled calls are placed inside the retailer's preferred window when possible. If the window is full, the task moves to another time in the legal hours the same day, or to the next day's window, and gets lower priority.
- Never schedule outside the calling hours in the compliance doc (09:00 to 21:00 IST).

**When someone says "call me at 5"**
1. The dialogue manager calls `schedule_callback(when_text)`. The LLM only passes what was said ("after 5", "tomorrow morning", "in an hour"). A parser turns it into an absolute time using the retailer's local timezone, and the agent reads the time back to the retailer to confirm it.
2. The planner creates a `CALLBACK` task for the next free slot at or after that time, then the agent tells the retailer the actual time.
3. A callback has higher priority than normal calls at its slot, because a promise was made.
4. If they say "after 5" with no exact time, the target is 5:00 and the call goes at the next free slot after it.
5. Vague requests ("later", "some other day") trigger one question for a rough time. If there's no answer, default to the retailer's next preferred window.
6. If the callback call isn't answered, retry using the same rule as other calls, then log it as missed and flag it for a human rep.
7. The callback task is linked to the original call (`source_call_id`), so the agent can open with "You asked me to call at 5".

**Retries (no answer, busy, dropped call)**
- Max 2 retries per retailer per day, at least 60 minutes apart, inside the preferred window if possible, otherwise at another time in the legal hours the same day, otherwise the next day's window.
- A dropped call after an order was already confirmed is not retried. If the order was still in progress, the retry says so and picks up where it stopped.
- Declined, DNC, wrong person and escalated outcomes never retry.

---

## 5. Voice I/O (telephony, STT and TTS)

**What it does:** handles the audio in and out.

- **Telephony:** a simulated call is enough. The brief requires simulated or consent-based calling only. Options are a browser WebRTC "phone", Twilio, or Exotel/Plivo for India.
- **STT:** needs Indian languages and code-mixed Hindi-English. Candidates: Sarvam, Deepgram, Google STT, Whisper, AI4Bharat IndicConformer.
- **TTS:** natural Indic voices. Candidates: Sarvam Bulbul, ElevenLabs, Google, Azure.
- Needs to handle barge-in (the retailer interrupting), voice activity detection, low latency (targets in [06-latency-budget.md](06-latency-budget.md)) and STT confidence scores (CS18 unclear speech).

**Decided:** build our own pipeline on **Pipecat** (not a managed platform such as Vapi or Retell), with **Sarvam** for speech-to-text, text-to-speech and the first-choice chat model. Other models stay possible behind `LLMClient`, and the live model is chosen by measuring latency and tool-call reliability. The calls are simulated (a browser "phone" plus a text-mode harness). Full design in [15-voice-agent.md](15-voice-agent.md).
**Language coverage:** the data has 10 retailer languages. Sarvam's pages list text-to-speech for 10 of them plus English (Malayalam and Odia included on the newer pages), with **Assamese the one language without a voice**; the pages disagree with each other, so verify with a live probe before the demo. A retailer whose language has no voice is spoken to in Hindi or English (`languages.tts_language`) or gets a human callback.
**Decided:** demo Hindi and English (with switching), plus Tamil (the second largest group in the data, 15 retailers).

---

## 6. Dialogue manager (LLM + conversation state)

**What it does:** the agent's brain. An LLM with a system prompt, the retailer context and tool calls, wrapped in an explicit state machine so the call can't skip steps.

**Call stages:**
`GREET (AI disclosure, recording notice) → VERIFY_IDENTITY (`confirm_identity`) → PERMISSION ("2 minutes?") → STOCK_CHECK / NEEDS → RECOMMEND → CAPTURE_ITEMS ⇄ CLARIFY → CROSS_SELL (max 1) → READ_BACK → CONFIRM → CLOSE`
Side exits: `CALLBACK`, `ESCALATE`, `COMPLAINT`, `NOT_INTERESTED`, `WRONG_PERSON`, `DNC`.

**Tools the LLM can call:**
`get_current_time()`, `confirm_identity(answer)`, `get_product_info(text or sku_id)`, `check_stock(sku_id)`, `get_recommendations(max_items)`, `set_quantity(sku_id, qty)`, `remove_item(sku_id)`, `get_cart()`, `confirm_order(cart_version, confirmation_text)`, `schedule_callback(when_text)`, `log_complaint(text)`, `escalate(reason)`, `log_insight(text)`, `set_dnc()`, `note_preference(field, value, confidence)`, `end_call(outcome)`. The full table of tools and what backs each one is in [12-interface-contracts.md](12-interface-contracts.md), section 3. `confirm_identity` takes `YES`, `WRONG_NUMBER` or `RETAILER_AWAY` and sets `identity_verified` (see the next paragraph).

**Two-phase context (CS15):** until the person is confirmed as the retailer, the prompt holds only the retailer's display name, language and the call rules. **No history, suggestions, stock or follow-ups are in the prompt.** After `confirm_identity(YES)`, code adds the opening context (3 to 5 suggested SKUs with quantities, stock for them, open items), prepared in memory before the call so there is no delay. As a second line of defense, every tool that returns retailer data raises `IdentityNotVerified` while the flag is false.

**Price and product questions (brief item 6):** `get_product_info` returns pack size, selling unit and the **billing price**, with the MRP for reference. The agent quotes the billing price as the retailer's price per unit, mentions the MRP only if asked, and never invents or promises a discount (CS08).

**Confirmation:** the agent reads back the full order, and `confirm_order` needs the cart version that was read back and the retailer's confirming words. If the cart changed after the read-back, the confirmation is rejected and the agent reads back again (CS04, CS17).

**Time and the clock:**
- `get_current_time()` returns the current time from the simulation clock (the real clock in production) in IST, with the date, weekday and whether it is inside the legal calling hours. The model can call it at the start of a run or whenever it needs the time.
- **To avoid an extra LLM round trip, the time is also put in the prompt for free.** The opening context contains the time at the start of the call, and the per-turn "lookup results" block (see the latency doc) carries the current time at the end of the prompt, after the cached part. In normal turns the model never needs to call the tool, so it is a fallback.
- **The model never works out times itself.** `schedule_callback` takes the retailer's words (`when_text`, for example "after 5" or "in an hour"). Code resolves them against the clock, checks the legal hours and slots, and returns the real time for the agent to read back.

**Guardrails:**
- No discounts that aren't authorised (CS08).
- Never guesses quantities or SKUs (CS11, CS12, CS18).
- Never discloses history before identity is verified (CS15).
- Replies in the retailer's language and follows a switch mid-call without losing context (CS05).

**Decided:** choose the live LLM by measurement. Test 2 or 3 models in text mode on the same scripted calls (including Sarvam-105B Conversations) and pick on latency, tool calling and Hindi and Hinglish quality.

---

## 7. Product and quantity understanding (NLU helpers)

**What it does:** turns what the retailer says into a SKU and a quantity, so the LLM isn't left to do it unchecked.
- **SKU resolver:** fuzzy and alias matching ("Parachute chhota" or "small bottle" → P002, P004 or P005, so the agent asks which one). It also handles brand nicknames and transliteration.
- **Quantity parser:** Hindi and regional numbers ("darjan" = 12, "aadha", "pandrah"), litres vs packs, and "boxes" (ask, don't convert).
- Relative quantities ("same as last time", "a few more") either map to history or trigger a clarifying question.

---

## 9. Exception handling and escalation

| Trigger | Action | Scenario |
|---|---|---|
| Busy / call later | Create a callback task with the time, and don't push an order | CS02 |
| Complaint about the last order | Acknowledge, log a complaint with the retailer's recent order lines as context (the data has no delivery records, so the agent cannot verify the claim), escalate. Never admit fault or promise a fix | CS06 |
| Asks for a human | Offer a callback from a sales rep and log the escalation | CS10 |
| Not interested | Close politely, no order | CS09 |
| Wrong person (not connected to the retailer) | Apologise, disclose nothing, end the call, suppress the contact as `WRONG_NUMBER` and flag a data fix | CS15 |
| Retailer away (the person works at the shop) | Disclose nothing, ask for a good time to call, create a callback task | CS15 |
| "Don't call again" | Set the DNC flag and close | CS16 |
| Discount request | Politely decline and offer to pass it to the rep | CS08 |
| Competitor promo or market info | Log a market insight, no forced order | CS19 |
| Repeated STT failure or confusion | Escalate after N retries | CS18 |

**Deliverable link:** Business logic, "When to escalate".

---

## 10. Call orchestrator and logging

- Runs the queue from component 2, starts each call, and handles retries and no-answer.
- Stores the full transcript, the stage timeline, tool calls and latency metrics.
- Each call has one **primary outcome** (ORDER, CALLBACK, ESCALATED, DECLINED, DNC, WRONG_PERSON, NO_ANSWER) plus flags (`has_order`, `has_callback`, `has_complaint`, `has_escalation`, `has_insight`), because one call can have several results (an order and a complaint, or a decline and a market insight as in CS19).
- Every task, call and event carries the `run_id` of the simulation run it belongs to.

---

## 15. Design decisions (after the first review)

- **Time:** the planner and gate use the **simulation clock** (default 2026-11-20 09:00 IST, see the data layer doc, section 15), not the real clock, so results are repeatable.
- **Test mode:** a `force_all` option calls every non-DNC retailer regardless of the due score. With the default 0.8 threshold only about 31 of 100 are due, which is too few for a demo or a test run.
- **Stock:** the agent checks stock through the reservation-aware `check_stock` tool, and a confirmed order reserves stock right away.
- **Context size:** after identity is confirmed the opening context is small (3 to 5 suggested SKUs plus open items). The agent fetches anything else through tools. Before that, nothing about the retailer's history is in the prompt.
- **Who computes the order:** only the order engine computes quantities and prices. The LLM passes SKU IDs and quantities.
- **Wrong person or retailer away:** these are two cases (see section 9). A wrong number ends the call and suppresses the contact. If the retailer is only away, share no data, ask for a good time and create a callback task. Preferences are not touched in either case.
