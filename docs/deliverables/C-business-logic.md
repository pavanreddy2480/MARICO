# Deliverable C: Business Logic

How the agent decides **when to call, what to recommend, how much, when to cross-sell and when to escalate**. All numbers are the starting values in `rules` v1 and the planner. They are settings that can be tuned.

---

## 1. When to call a retailer

**Step 1. Who is eligible.** Everyone except:
- retailers on the do-not-call list (3 in the data: R001, R025, R082) or marked erased,
- retailers with an open escalation or complaint (a person handles it first),
- retailers already ordered from today,
- retailers whose consent or the registry check blocks the call (doc 04).

**Step 2. Who is due.** `due_ratio = days since last order / the retailer's usual days between orders`. A retailer is due at **0.8 or more**. In the synthetic data this is **31 of 100** retailers on 2026-11-20. Higher ratios and higher typical order value go first.

**Step 3. What time.**
- Inside legal calling hours, **09:00 to 21:00 IST**.
- The retailer's **preferred window** (for example 17:00 to 19:00) is tried first. Every window in the data is 2 hours.
- At most **3 attempts a day** and 6 a week, at least **60 minutes apart**.
- A callback the retailer asked for goes at the next free slot at or after the requested time, and ignores the preferred window.

**Step 4. Final check just before dialing**, because a do-not-call request may have arrived after planning.

## 2. What to recommend

For a retailer who is due, the agent proposes a **restock list** from their own history:
1. A SKU is a candidate when the last order should be running out: `days since last order >= 0.8 x (30 x last order quantity / average monthly quantity)`.
2. Candidates are ranked: **preferred brands first**, then **most overdue**, then highest value.
3. Out-of-stock SKUs are never offered. If a retailer asks for one, the agent offers an in-stock alternative of the same brand or category, once, without pressure.

## 3. How much to recommend

- **Quantity per SKU:** the average monthly quantity times days since last order divided by 30, never more than **1.5 times the last order quantity**, and never more than the stock available (after other calls' reservations).
- **Basket size:** items are added in rank order and stop when the basket reaches **1.2 times the retailer's typical order value**, or at 5 items.
- **Why:** without the budget cap the suggested basket was a median 1.3 times a typical order and up to 3.5 times, which is not credible to a retailer.
- The retailer's own number always wins; the agent offers, never insists.

### Worked example (real data)

Retailer **R043, Sai Kirana Store, Delhi** (Hindi). Due ratio 1.6, typical order ₹10,512, so the budget is ₹12,614. Preferred brands: Saffola, Nihar, Parachute.

| SKU | Product | Last order | Days since | Overdue ratio | Suggested | Stock | Value |
|---|---|---|---|---|---|---|---|
| P019 | Saffola Honey 500 g | 10 | 44 | 2.49 | 15 | 124 | ₹2,700 |
| P016 | Parachute Hair Cream 100 g | 11 | 36 | 2.07 | 17 | 17 | ₹1,292 |
| P017 | Nihar Naturals Coconut Oil 200 ml | 31 | 32 | 0.86 | 15 | 15 | ₹1,140 |
| P013 | Livon Serum 50 ml | 33 | 31 | 0.97 | 32 | 168 | ₹2,688 |
| | **Total** | | | | | | **₹7,820** |

Preferred-brand SKUs come first, and two items are capped by the stock the distributor has (17 and 15 units). The total is within the budget.

## 4. When to cross-sell

- **Only after the retailer has finished their restock order**, never at the start.
- **One unprompted extra suggestion per call**, chosen from the retailer's cross-sell tag in the data:

| Tag (share of retailers with a tag: 77%) | What is offered |
|---|---|
| Saffola Gold replenishment | Saffola Gold 1 L or 5 L |
| Parachute 200 ml to 500 ml trade-up | Parachute 500 ml |
| Livon / Set Wet personal care cross-sell | Livon or Set Wet items |
| Saffola Oats cross-sell | Saffola Oats items |
| No clear opportunity | nothing |

- Quantity: the retailer's average monthly quantity if they have bought it, otherwise a small trial of 2 units, within stock.
- **Dropped after the first "no".** It is never repeated on the same call.
- A cross-sell is made on a restock (service) call only as an incidental suggestion. A call whose main purpose is selling is classed as promotional and gets the stricter checks (doc 04).

## 5. When to escalate or hand over

| Situation | What the agent does |
|---|---|
| Retailer asks for a person | Offers a callback from a sales rep, logs an escalation |
| Complaint, such as a wrong quantity last time | Acknowledges, logs the complaint with the retailer's recent order lines as context, escalates. It does not admit fault or promise a fix |
| Asks for a discount | Does not promise one; offers to pass the request to a rep |
| Speech not understood after two tries | Asks to repeat, then offers a callback instead of guessing |
| Slow system or tool failure | A safe line and a callback from a colleague |
| Quantity or product unclear | Asks a question first; never guesses (CS07, CS11, CS12, CS18) |
| Language with no supported voice | Callback from a person who speaks it |
| Wrong person on the phone | Apologises, shares nothing, ends |
| "Don't call again" | Adds the do-not-call record at once and ends |
| Busy | Records the callback time and does not push an order |

## 6. Guard rules that always apply

- The order service checks the SKU, the minimum quantity and the stock, and computes the value at the **distributor billing price**. MRP is only for reference.
- The agent reads back the full order and needs the retailer's explicit confirmation of **that** version of the order.
- Nothing about a retailer's history is said until the person confirms they are that retailer.
