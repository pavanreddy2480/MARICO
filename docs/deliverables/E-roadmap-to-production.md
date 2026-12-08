# Deliverable E: Roadmap from Prototype to a Production-Ready Solution

What it takes to go from the working prototype to a service Marico can run. It follows the stages in deliverable B and the open items in doc 11.

---

## 1. What the prototype proves and what it does not

**Proves:** the conversation flow, the order rules (stock caps, billing price, explicit confirmation), the recommendation logic, the handling of the 19 scenarios, the structured order record, and the module boundaries that let parts be replaced.

**Does not yet prove:** real telephony, real distributor stock and order integration, all 10 languages in speech, behavior under real retailer noise and accents, cost at volume, and legal acceptance.

## 2. Workstreams

| Workstream | From (prototype) | To (production) |
|---|---|---|
| **Telephony and regulation** | Simulated calls | Registered number series, operator declaration for AI calls, DLT registration, provider with enough capacity and a backup |
| **Speech and languages** | Hindi, English, Tamil | All retailer languages (Assamese needs a vendor with a voice; Malayalam and Odia need a live check), tuned for noisy shops and local accents |
| **Integrations** | Mock `POST /orders`, a workbook snapshot of stock | The real distributor order system with acknowledgement and retries, live stock with reservations, live master data and history |
| **Recommendations** | Rules v1 behind a swappable interface | Engines that learn from accepted and declined offers, margin and promotions, tested in shadow mode first |
| **Human-in-the-loop** | A notes list of callbacks and complaints | A work queue for reps with service levels, a way to take over a call, a feedback loop into the agent |
| **Quality and safety** | A scripted test harness | Continuous evaluation on real calls (sampled review), regression tests per prompt and model version, a kill switch |
| **Data and analytics** | Event log and a simple report | Warehouse, orchestrated pipelines, the live dashboard with alerts, cost per order by day |
| **Privacy and compliance** | Consent records, suppression list, retention settings | Legal-approved retention periods, erasure workflow, breach plan with an owner, access control and audit, periodic review of the DND rules |
| **Platform and scale** | One process, SQLite | Autoscaling workers, Postgres and Redis, a message broker, several vendors per function, monitoring and on-call |
| **Cost control** | Placeholder rates | Real vendor prices, per-call cost tracking, a budget alert |
| **Change management** | None | Training for reps, communication to retailers and distributors, a plan to roll back to manual calling |

## 3. Phases and exit criteria

| Phase | Scope | Exit criteria |
|---|---|---|
| **A. Harden the prototype** (days) | All 19 scenarios, three languages, voice tested with several people, latency measured | Scenarios pass, median turn under 1.2 s |
| **B. Legal and setup** (in parallel with A) | Legal answers to the items in doc 11, telephony provider chosen, number series and declaration requested, vendors compared on cost and language coverage | Written approvals, signed provider terms |
| **C. Pilot** (weeks) | 50 to 200 real retailers, one distributor, one or two languages, a person listening to a sample of calls, a control group | Order accuracy near 100%, no compliance incident, conversion and cost per order within the target range |
| **D. Regional rollout** | About 10,000 calls a day, a few states and languages | Cost per order at target, escalation load staffed, stock and order integration stable |
| **E. Scale** | 1 lakh, 3 lakh, then 5 lakh calls a day | Stable at peak, graceful behavior when a vendor degrades, KPIs held for several weeks |

## 4. Production-readiness checklist

- [ ] Legal sign-off on the call classes, the cross-sell rule, the AI disclosure and retention
- [ ] Registered number series and operator declaration in place
- [ ] Do-not-call and DND handling tested end to end, including a request made during a call
- [ ] Order integration with acknowledgement, retries and a reconciliation report
- [ ] Live stock with reservations, and a defined behavior when stock data is stale
- [ ] Language coverage for every retailer, or a defined human callback for the rest
- [ ] Monitoring, alerts, a kill switch and an on-call owner
- [ ] Quality review process and a rollback plan
- [ ] Cost per order tracked daily against a budget
- [ ] Breach plan with a named owner, and access controls on transcripts and personal data
- [ ] Rep training and a service level for escalations

## 5. Main risks and what we do about them

| Risk | Plan |
|---|---|
| Speech quality in some languages or noisy shops | Measure per language, route to a better vendor, hand over to a person below a quality threshold |
| Legal or regulatory change | A policy table (hours, caps, classes) that can change without code, and a periodic review |
| Wrong orders or unhappy retailers | Explicit confirmation, a read-back, sampled call review, a quick path to a person |
| Cost above plan | Track cost per minute and per order from day one, use a smaller model, shorten calls, tune the escalation rate |
| Vendor outage or rate limits | Several vendors per function behind the same interface, queueing, a manual-calling fallback |
| Over-reliance on synthetic assumptions | Replace them in the pilot with measured numbers, using the control group |

## 6. Why the design makes this easier

Every part sits behind a typed interface (doc 12): real telephony is a new `Channel`, a real distributor system is a new `OrderSink`, live stock a new `Inventory`, a better recommender a new engine run in shadow mode. The prototype's code stays and the integrations change underneath it.
