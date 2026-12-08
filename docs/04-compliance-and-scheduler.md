# Compliance, Calling Hours, Do-Not-Call and the Scheduler

This doc covers the rules a call must pass before it is placed, and how the scheduler uses them. It cuts across all three layers: policy and suppression data live in the Data layer, the gate and scheduler run in the Campaign layer, and audit records go to the Output layer. Open decisions are marked **[DECIDE]**.

**Not legal advice.** The rules below come from secondary summaries (Exotel, Ringg, PIB) read in December 2026. Have Marico's legal team and the telecom provider confirm them before any real calling. In the prototype all calls are simulated to synthetic numbers, as the brief requires.

---

## 1. What the rules say (as far as we could verify)

| Topic | Summary | Design choice |
|---|---|---|
| Calling hours | Promotional calls: 9 AM to 9 PM IST. Transactional and service calls: no time limit. | Use **09:00 to 21:00 IST** for every call. |
| DND registry | Promotional calls to DND-registered numbers are not allowed without recorded consent. Transactional and service calls to existing customers are generally allowed. Penalty quoted: up to INR 1,000 per complaint per day. | Most of our calls are restock and reorder calls to existing retailers, which are service calls. We classify each call (see section 1a) and only scrub promotional calls against DND. |
| Number series and registration | Commercial calls must use designated number series (140 promotional, 1600 and 1601 for some regulated sectors). Automated and AI-voice calls must be declared to the operator in advance (DLT). A TRAI amendment on this was reported in September 2026. | Production needs a registered series and a DLT declaration. Not applicable to the prototype. |
| AI disclosure | No Indian rule found for business calls, but disclosing is the safe default. | The agent says it is an AI assistant in its first sentence and offers a human. |
| Recording | Required in some sectors (for example insurance). Not clearly required for FMCG. | Tell the retailer the call may be recorded. If they object, stop recording and keep only the structured outcome. **Decided.** |
| Data protection (DPDP Act, Rules notified 13 November 2025) | Separate notice and consent, purpose limit, withdrawal at any time, erasure and access requests answered within 90 days. Most duties start in about May 2027. | Build consent, purpose and erasure into the data model now. |

### 1a. Call class: service or promotional

**v1 creates only SERVICE tasks.** The planner only calls retailers who are due to reorder. PROMOTIONAL is reserved for a later campaign mode, and one test creates a promotional task by hand to exercise the gate.

Every call task has a `call_class`, set by the planner when the task is created:

| Class | When | DND registry | Consent needed | Hours |
|---|---|---|---|---|
| **SERVICE** (default) | The retailer is due to restock or reorder, a promised callback, or a follow-up on a complaint | Not scrubbed (existing trade relationship) | `ORDER_CALLS` | 09:00 to 21:00 IST |
| **PROMOTIONAL** | The main purpose is to push something: a trade-up or new-product campaign for a retailer who is not due to reorder | Scrubbed unless promotional consent is on file | `PROMOTIONAL` | 09:00 to 21:00 IST |

- **Both classes** honor the retailer's own do-not-call request, the frequency caps and the calling hours. We keep the 09:00 to 21:00 window for service calls too, as a courtesy and to stay safe.
- **Cross-selling on a service call:** the agent may make at most **one** suggestion, only when the retailer is already ordering, and drops it after a "no". The call is logged with `cross_sell_offered` so it can be audited. If a retailer's tag is a pure new-product push and they are not due to reorder, the call is PROMOTIONAL. **Decided by the product owner: acceptable.** Legal should still confirm before production.
- A retailer on the DND registry who is due to reorder is still called as SERVICE, but their number is flagged in the audit log.

---

## 2. Data model

All tables are in SQLite for the prototype (Postgres in production). The suppression check must be fast and exact, so the contact identifier (a hash of the synthetic contact id, or of the phone number in production) is stored with a unique index, and a copy of the active suppression set is held in memory (a Redis set in production).

**`calling_policy`** (versioned; one active row)
`policy_id, effective_from, window_start (09:00), window_end (21:00), timezone (Asia/Kolkata), max_attempts_per_day (3), max_attempts_per_week (6), min_gap_minutes (60), registry_scrub_classes ([PROMOTIONAL]), registry_max_age_days (7), basket_budget_factor (1.2), origin`

**`holiday_calendar`** `date, scope (national | state), state, name, no_call (bool), origin`

**`suppression_list`** (the do-not-call list; append-only)
`suppression_id, retailer_id, contact_hash, reason (IMPORTED_FLAG | RETAILER_REQUEST | REGISTRY_DND | LEGAL | COMPLAINT | ERASURE | WRONG_NUMBER), source_call_id, created_at, created_by (agent | human | import), lifted_at, lifted_by, lifted_reason`
A retailer is suppressed if a row exists with `lifted_at` empty. `contact_hash` is a hash of the contact identifier (`Synthetic_Contact_ID` in the workbook, a phone number in production). **At load**, each retailer flagged `Do_Not_Call_Flag = Yes` in `Retailer_Preferences` (R001, R025, R082) is imported with `reason = IMPORTED_FLAG`. After that the suppression list is the only source: the workbook flag is ignored. Lifting needs a human and a reason, and is only allowed for registry or wrong-number entries, never for a retailer request unless the retailer asks to be called again (recorded as consent).

**`dnd_registry_cache`** `contact_hash, retailer_id, status (DND | NOT_DND), categories, checked_at, origin`
Only used for PROMOTIONAL calls. Refreshed before each campaign run and whenever a record is older than 7 days (**decided**, set in the policy). No record means "unknown" and defers a PROMOTIONAL call.

**`contact_consent`** `consent_id, retailer_id, purpose (ORDER_CALLS | PROMOTIONAL), status (GRANTED | WITHDRAWN), evidence (reference to the record), granted_at, withdrawn_at, source`
The synthetic data has no consent field, so the prototype assumes an existing trade relationship and creates one `ORDER_CALLS` consent row per retailer at import, marked `source = ASSUMED_SYNTHETIC`.

**`call_attempts`** (every dial counts, answered or not)
`attempt_id, task_id, retailer_id, started_at, result (ANSWERED | NO_ANSWER | BUSY | DROPPED), counted_toward_cap (bool)`

**`compliance_audit`** (one row for every gate decision)
`audit_id, retailer_id, task_id, checked_at, checkpoint (PLAN | SLOT | PRE_DIAL), decision (ALLOW | BLOCK | DEFER), reason_code, detail`

Reason codes: `OK, DNC_RETAILER, DNC_REGISTRY, REGISTRY_UNKNOWN, NO_CONSENT, OUTSIDE_HOURS, HOLIDAY, DAILY_CAP, WEEKLY_CAP, MIN_GAP, OPEN_ESCALATION, ERASED`.

---

## 3. The gate: `can_call(retailer, time)`

One function, called from three places, with the task's `call_class`. It returns ALLOW, BLOCK (never, until something changes) or DEFER (not now, try at a given time).

Checks, in this order:
1. **Erased or suppressed:** a `suppression_list` row not lifted, or the retailer is erased -> BLOCK.
2. **Consent:** no `GRANTED` consent for the class (`ORDER_CALLS` for SERVICE, `PROMOTIONAL` for PROMOTIONAL) -> BLOCK.
3. **DND registry (PROMOTIONAL only):** cached status is DND without promotional consent -> BLOCK. No cache entry -> DEFER until the scrub has run. SERVICE calls skip this check.
4. **Open escalation or complaint:** a human must handle it first -> DEFER.
5. **Calling hours:** the time is outside 09:00 to 21:00 IST, or on a no-call holiday -> DEFER to the next allowed moment.
6. **Frequency caps:** attempts today or this week at the limit, or the last attempt is less than `min_gap_minutes` ago -> DEFER to when the cap clears.

Every decision is written to `compliance_audit`.

**The three checkpoints**
1. **PLAN:** when the campaign list is built. Blocked retailers never enter the queue.
2. **SLOT:** when a task is given a time slot. The slot must be inside the legal calling hours and a free slot, so the scheduler only offers slots that pass the gate. For `SCHEDULED` and `RETRY` tasks the retailer's preferred window is a preference: the scheduler tries it first, and it falls back to other legal hours the same day (then the next day's window) only when the window is full or closed. For `CALLBACK` tasks the preferred window is ignored, because the retailer asked for the time.
3. **PRE_DIAL:** a moment before the call is placed. This is the one that matters most, because a retailer may have said "don't call again" or an erasure request may have arrived after the task was created.

---

## 4. How the scheduler changes

The scheduler from section 2a of the campaign doc is now:

```
build list  ->  gate(PLAN)  ->  rank by due score  ->  find next free slot inside
(due retailers)   |                                     legal hours (preferred window first,
                  |                                     except callbacks)
                  v                                     |
             BLOCK: drop                                v
                                                  gate(SLOT) -> task PENDING
                                                        |
                                           slot arrives v
                                                  gate(PRE_DIAL)
                                          ALLOW -> dial   DEFER -> reschedule   BLOCK -> cancel
```

Rules:
- **Callbacks** follow the same path. If the retailer asks for a time outside 09:00 to 21:00 (for example "call me at 10 PM"), the callback goes to the next allowed slot (09:00 next day), and the agent tells them so. A retailer's request does not override the hours.
- **"Don't call again" mid-call:** the agent writes a `suppression_list` row immediately (before the call ends), cancels every pending task for that retailer, tells the retailer it is done, and ends the call. The in-memory suppression set is updated in the same step.
- **Erasure request:** creates a suppression row (`reason = ERASURE`), cancels tasks, and starts the erasure job (see section 5).
- **Retries:** each retry is a new attempt through the gate, and it counts toward the daily and weekly caps (3 attempts a day). Every preferred window in the data is exactly 2 hours wide, so retries are at least **60 minutes** apart, inside the window when possible, otherwise at another time in the legal hours the same day, and otherwise in the next day's window.
- **Wrong number:** suppress that phone number with `reason = WRONG_NUMBER`, and flag the retailer record for a data fix.
- **Time:** the gate reads the **simulation clock** (start date and time, speed factor; default 2026-11-20 09:00 IST) in simulation, and the real clock in production. The time zone is Asia/Kolkata.

---

## 5. Conduct on the call and data rights

**Opening line (first turn, in the retailer's language):** who is calling and for whom, that it is an AI assistant, that the call may be recorded, and a question whether this is the retailer. Only after identity is confirmed does the agent ask whether it is a good time. Example (Hindi): "Namaste, main Marico ki taraf se AI sahayak bol raha hoon. Call record ho sakti hai. Kya main Sharma ji se baat kar raha hoon?", then "Kya abhi do minute baat kar sakte hain?" The agent can switch to a human at any point on request (CS10).

**Stop words:** "don't call", "stop", "remove my number" in any language, trigger the do-not-call flow above.

**Data rights (DPDP)**
- Notice and consent record per retailer (`contact_consent`), with the purpose stated.
- Erasure or correction request: acknowledged right away, completed within 90 days (target: 7 days). Erasure deletes transcripts, audio and the profile, and keeps only a minimum record that the number is suppressed and the orders that must be kept for accounting.
- Retention: transcripts and audio follow the retention setting (default 6 months). Orders and suppression records are kept longer (**decided defaults**: orders and complaints 24 months, do-not-call records until erased; legal to confirm).
- Purpose limit: call data is used to run and improve this service only.
- A breach plan is needed for production. It is a production to-do, see [11-external-dependencies-and-legal.md](11-external-dependencies-and-legal.md).

---

## 6. Tests to add

- A retailer on the suppression list is never planned, scheduled or dialed. This test runs the planner in `force_all` mode, because none of R001, R025 and R082 is in the normal due list.
- A PROMOTIONAL call to a DND number without consent is blocked, and a missing registry record defers it. A SERVICE reorder call to the same number is allowed.
- A SERVICE call makes at most one cross-sell suggestion and logs it.
- A slot at 21:00 or later moves to 09:00 the next day.
- "Don't call again" mid-call cancels pending tasks before the call ends.
- A task created before a suppression is cancelled at PRE_DIAL.
- A retailer cannot receive more than 3 attempts in a day or 6 in a week.
- R001, R025 and R082 (the DNC retailers in the data) never appear in a campaign.
- Every block and defer has a row in `compliance_audit` with a reason code.

## 7. Decisions and open items

1. **Decided (legal to confirm):** one incidental cross-sell suggestion on a service call is acceptable. If legal disagrees, the agent drops cross-sell on SERVICE calls.
2. **Decided:** the registry check is refreshed at least every 7 days.
3. **Decided:** the retailer can decline recording, and then only the structured outcome is kept.
4. **Decided defaults (legal to confirm):** orders and complaints 24 months, do-not-call records until erased, transcripts and audio 6 months.
5. **Open (production):** the owner of the data breach plan, and who reviews lifted suppressions.
6. **Open (production):** the registered number series and the operator declaration for AI calls (see doc 11).
