# External Dependencies and Legal Items

These items cannot be settled by us in the design. Each one is explained below with what it is, why it matters, what we assumed for the prototype, and who or what resolves it. None of them blocks building the prototype, because all calls are simulated. All of them matter before any real calling.

**Not legal advice.** The rules we found came from secondary summaries read in December 2026 and need to be checked by Marico's legal team and a telecom provider.

---

## 1. Legal confirmation of the call rules

**What:** three assumptions in the compliance doc ([04](04-compliance-and-scheduler.md)):
1. A restock or reorder call to an existing retailer is a **service** call, not a promotional call, so it is not scrubbed against the DND registry.
2. **One incidental cross-sell suggestion** on such a call does not turn it into a promotional call.
3. Saying "I am an AI assistant, and this call may be recorded" at the start is enough disclosure.

**Why it matters:** if a call counts as promotional, calls to numbers on the DND registry without consent are not allowed, and the penalty we found quoted was up to INR 1,000 per complaint per day. If legal disagrees with point 2, the agent stops cross-selling on service calls (a one-line setting).

**Prototype assumption:** all three hold. The gate and the call classes already support the stricter reading.

**Who resolves it:** Marico's legal or compliance team, with the telecom operator.

---

## 2. Telecom setup for real calls (production only)

**What:**
- A **registered number series** for commercial calls (the sources we found describe 140 for promotional and 1600 or 1601 for some regulated sectors; no series for FMCG service calls was named).
- A **declaration to the operator** that calls are automated or AI-voiced (reported as a TRAI requirement in September 2026).
- Registration on the operator's DLT platform.

**Why it matters:** calls that are not registered and declared can be treated as spam and blocked. Ordinary 10-digit numbers cannot be used for commercial calls.

**Prototype assumption:** not needed, because there are no real calls.

**Who resolves it:** Marico with the chosen telephony provider (for example Exotel, Twilio or Plivo). Ask the provider for the series and the declaration steps in writing.

---

## 3. Data protection (DPDP) obligations

**What:** the DPDP Rules were notified on 13 November 2025, and most duties start about 18 months later (around May 2027). They include a clear notice and consent, using data only for the stated purpose, answering access and erasure requests within 90 days, and telling people about a breach.

**Why it matters:** the retailers' owners are individuals, so their names, contact details and call recordings are personal data.

**Prototype assumption:** the data model already has consent records, erasure, retention and personal-data separation. A **breach plan** (who is told, how fast) is not designed, because it needs an owner inside Marico.

**Who resolves it:** Marico's data protection or security team.

---

## 4. Real retention periods

**What:** our defaults are transcripts 6 months, orders and complaints 24 months, do-not-call records until erased.

**Why it matters:** financial and tax records may legally need to be kept longer than 24 months, and we do not know Marico's policy.

**Prototype assumption:** the defaults, all set in the `settings` table.

**Who resolves it:** Marico's finance and legal teams.

---

## 5. Vendors, language coverage and costs

**What:**
- **Languages:** the data has 10 retailer languages. Sarvam's pages disagree on Malayalam and Odia and show no voice for Assamese. Probe the live API before relying on any of them (see 15).
- **Costs:** the cost-per-order view needs the price per minute of telephony and speech, and per million tokens for the LLM. These depend on the vendors chosen.
- **Streaming and latency:** Sarvam's docs page did not state streaming support, latency or tool calling, so these have to be measured.

**Prototype assumption:** demo Hindi, English and Tamil. For any retailer language without a voice, the agent would hand over to a human callback.

**Who resolves it:** you, by trying the vendors. Test them in text mode first, then with audio.

---

## 6. The distributor order system (OMS)

**What:** the brief says the order record should be ready to integrate with the distributor's system, but gives no format.

**Prototype assumption:** a mock `POST /orders` endpoint and JSON and CSV export, sent asynchronously with retries. The retailer is told the order is captured, not that the distributor has processed it.

**Who resolves it:** Marico's distributor-systems team, who would provide the real format and say whether the agent must wait for an acknowledgement.

---

## 7. Targets and thresholds from the business

**What:** the dashboard needs conversion, connect-rate and cost targets, and alert thresholds. The brief does not give any.

**Prototype assumption:** placeholder values, tuned after the first runs.

**Who resolves it:** the business owner at Marico, or you if you are setting your own for the demo.

---

## 8. Still missing from us

- **The deadline** for the build and the demo. It decides how much of the design we build and what we cut. Please tell me when you have it.

---

## Summary table

| # | Item | Blocks the prototype? | Needed before real calls? | Owner |
|---|---|---|---|---|
| 1 | Legal view on service vs promotional calls, one cross-sell, AI disclosure | No | Yes | Marico legal |
| 2 | Number series and operator declaration | No | Yes | Marico and telephony provider |
| 3 | DPDP breach plan and owner | No | Yes | Marico data protection |
| 4 | Real retention periods | No | Yes | Marico finance and legal |
| 5 | Vendor language coverage and costs | Partly (demo languages) | Yes | You |
| 6 | Distributor system format | No | Yes | Marico systems |
| 7 | Business targets | No | No | Marico business owner |
| 8 | Deadline | Yes, for planning | n/a | You |
