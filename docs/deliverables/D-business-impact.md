# Deliverable D: Business Impact Assessment

This is a **model**, not a measurement. The synthetic data tells us about retailers and orders, but nothing about how a human telecaller performs or what calls cost. So every figure marked *assumption* is a placeholder that Marico should replace with real numbers. The structure (what to measure, and how each lever works) is the part to keep.

---

## 1. What the data does tell us

| Fact (from the workbook) | Value |
|---|---|
| Retailers | 100, across 10 languages and 10 distributors |
| Average typical order value | about ₹6,300 (median about ₹5,900) |
| Average ordering cycle | about 18 days |
| Retailers due to reorder on 2026-11-20 (due ratio 0.8 or more) | 31 of 100 |
| SKUs bought per retailer | **10 of the 20** (assortment penetration 50%) |
| Retailers with a cross-sell opportunity | 77% |
| History lines that exceed today's distributor stock | 174 of 1,000 (17%) |

## 2. Six levers and how the agent moves them

| KPI | How a human-only process limits it | How the agent changes it | How to measure it |
|---|---|---|---|
| **Retailer engagement** | A telecaller reaches a limited number of retailers a day, and misses those who are busy | Calls every due retailer, at their preferred time, with retries and promised callbacks | Calls placed and connect rate per due retailer; share of due retailers reached within 24 hours |
| **Calling productivity** | Roughly one conversation at a time per person | Thousands of calls at once, and people spend time only on escalations and complaints | Calls per person-day, hours of human time per order |
| **Order conversion** | Varies by team and market | The same quality in every call and language, with history-based suggestions | Orders / answered calls, by language and region |
| **Average order value** | Transactional calls, few suggestions | A restock basket sized to the retailer's usual order, plus one relevant extra | Order value per order, versus the retailer's typical order value |
| **Assortment penetration** | Cross-sell opportunities are missed | One tag-based suggestion per call, accepted or dropped | Distinct SKUs ordered per retailer per month; cross-sell acceptance |
| **Cost per order** | Salary and supervision per telecaller | Per-minute technology cost plus a small amount of human time on escalations | Total cost / orders (see section 4) |

## 3. A simple model (all inputs are assumptions)

Inputs:

| Input | Assumed value |
|---|---|
| Attempts a day | 500,000 |
| Answer rate | 60% |
| Conversion of answered calls | 30% (target to prove in the pilot) |
| Average order value | ₹6,300 (from the data) |
| Minutes per attempt | 2.0 (see deliverable B) |
| Technology cost per call minute | ₹3 (placeholder: telephony, speech, language model; replace with vendor prices) |
| Share of answered calls needing a person | 5% |
| Cost of a person per escalation | ₹60 (placeholder) |
| Human telecaller productivity (today) | 80 calls a day |

Results at 500,000 attempts a day:

- Answered calls: 300,000. Orders: **90,000** a day.
- Order value: 90,000 x ₹6,300 = about ₹57 crore a day of orders (an upper-end figure, because it assumes every one of 500,000 retailers orders at the average size).
- Technology cost: 1,000,000 minutes x ₹3 = ₹30 lakh a day. Human escalations: 15,000 x ₹60 = ₹9 lakh. Total ₹39 lakh.
- **Cost per order: about ₹43** (about ₹33 technology and ₹10 human), or about **0.7% of the average order value**.
- Capacity comparison: 500,000 attempts a day is about **6,250 telecaller-days** at 80 calls a day.

**Sensitivity (what moves the cost per order the most):** conversion (halving it doubles the cost per order), the cost per minute, and the share of calls that need a person. These three should be the first things measured in the pilot.

## 4. What would make the impact real

1. **A control group** in the pilot: some due retailers get the agent and some get the normal process, over the same weeks. Compare conversion, order value, SKUs per retailer and complaints.
2. **Quality guardrails** next to the headline numbers: order accuracy, complaint rate, do-not-call requests and escalation rate. A cheaper call that annoys retailers is not a win.
3. **Units of account:** cost per order, orders per due retailer per month, SKUs per retailer, and human hours per 1,000 orders.

## 5. Risks to the benefit

- Conversion lower than assumed, especially at first in less common languages.
- A high escalation rate shifts the work to people instead of removing it.
- Stock-outs: 17% of history lines exceed today's stock in the sample, so some demand cannot be served. The agent should capture this unmet demand for the supply team, which is itself a benefit.
- Retailer acceptance of an AI caller and regulatory change.

## 6. What the dashboard reports

The metrics in this page are the same ones defined in the analytics doc (05) and shown on the dashboard (09), so the pilot results fill this model directly.
