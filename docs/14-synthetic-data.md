# Synthetic Data We Generate

The workbook (`data.xlsx`) has retailers, products, history, stock, preferences and scenarios. The design needs more than that: consent records, a DND registry, holidays, delivery records for complaints, product nicknames, number words and so on. Where the workbook has nothing, we generate it with code and document it here. This doc says what is generated, why, how, and how far to trust it.

Everything is **synthetic and illustrative**. None of it is real Marico or retailer data.

---

## 1. Rules

1. **The workbook is never changed.** Generated data is added in separate files and tables.
2. **Deterministic.** The same workbook, seed and date give byte-identical files. The default seed is `20261120`. A `manifest.json` records the generator version, seed, date, the workbook's SHA-256 and each file's row count and SHA-256, so a change is easy to detect.
3. **Marked.** Every row has an `origin` column: `SYNTHETIC_GENERATED` (random or derived from the workbook, by code) or `SYNTHETIC_HANDWRITTEN` (lists a person wrote, such as the number words). Real data added later would use another value, so the two never mix.
4. **Consistent with the workbook.** The generator checks that every retailer and SKU it mentions exists, that delivered quantities never exceed ordered quantities, and that ids are unique. It stops if a check fails.
5. **Planted test cases.** Some rows are chosen on purpose so that the rules in the other docs get exercised (section 4). The manifest lists them.
6. **Never used as evidence.** Generated data may drive tests and demos. It must not be quoted as a measured result about real retailers.

## 2. How to run it

```
python -I src/marico/synthetic/generate.py \
    --workbook data.xlsx --out data/synthetic [--seed 20261120] [--as-of 2026-11-20]
```

It needs `openpyxl` and the standard library. Output goes to `data/synthetic/`. The outputs are committed so that anyone can use them without running the generator.

**Changing something:** edit the generator, bump `GENERATOR_VERSION`, regenerate, and note the change in section 7.

---

## 3. What is generated and why

What the design needed that the workbook does not have:

| Needed by | Missing from the workbook | Generated dataset |
|---|---|---|
| Compliance gate (doc 04) | Consent records, DND registry result, holidays, the policy values | `contact_consent`, `dnd_registry_cache`, `holiday_calendar`, `calling_policy` |
| Recommendation engine (doc 07) | A mapping from the cross-sell tag text to SKUs | `cross_sell_map` |
| Understanding retailer speech (doc 01 section 7) | Nicknames for products and packs, number words | `product_aliases`, `number_words` |
| Complaints about a previous order (CS06) | Orders with delivered quantities | `past_orders`, `past_order_lines` |
| Memory (doc 02 section 14) | Starting notes for some retailers | `retailer_profile_seed` |
| Cost per order (docs 05 and D) | Vendor prices | `cost_rates` |

| File | Rows | Origin | Key columns | How it is made |
|---|---|---|---|---|
| `contact_consent.csv` | 116 | generated | `retailer_id`, `purpose`, `status`, `granted_at`, `withdrawn_at` | One `ORDER_CALLS` consent per retailer, `GRANTED` on a random date between January and September 2026. The 3 retailers with the workbook's do-not-call flag have it `WITHDRAWN` 5 to 60 days before the run date. 16 retailers also get a `PROMOTIONAL` consent. Source is `ASSUMED_SYNTHETIC` (the data has no consent field) |
| `dnd_registry_cache.csv` | 98 | generated | `contact_hash`, `retailer_id`, `status`, `checked_at` | 13 retailers are `DND`, the rest `NOT_DND`, all checked on the run date. `contact_hash` is a hash of the synthetic contact id. 2 retailers have no record, to test the "unknown" case |
| `holiday_calendar.csv` | 2 | handwritten | `date`, `scope`, `no_call` | 2026-12-25 and 2027-01-26 as national no-call days. A short, illustrative list |
| `calling_policy.csv` | 1 | handwritten | all policy values | The decided values: 09:00 to 21:00 IST, 3 attempts a day, 6 a week, 60 minutes apart, DND scrub for promotional calls, 7-day registry age, basket budget factor 1.2 |
| `cross_sell_map.csv` | 5 | handwritten | `tag`, `sku_ids`, `kind`, `trial_qty` | The mapping from doc 07, with a trial quantity of 2 |
| `product_aliases.csv` | 35 | handwritten | `alias`, `applies_to`, `match_value`, `ambiguous`, `verified` | Brand spellings (for example "parashoot"), generic words that match several brands ("nariyal tel"), and pack words ("chhota", "bada", "aadha litre"). Words that match more than one SKU are marked `ambiguous`, so the agent asks (CS12) |
| `number_words.csv` | 71 | handwritten | `word`, `value`, `language`, `kind` | Hindi and English numbers up to 20 plus common larger ones, "darjan" (12), a first set of Tamil numbers in Latin script, and phrases that must **not** become numbers ("thoda aur", "same as last time", "box", "peti"), marked `AMBIGUOUS` so the agent asks (CS07, CS11) |
| `past_orders.csv` and `past_order_lines.csv` | 897 and 1,000 | generated | `order_id`, `retailer_id`, `ordered_qty`, `delivered_qty`, `delivery_status` | Built from the workbook's history: one order per retailer and date, with the history quantity as the ordered quantity. About 4% of lines are short-delivered by 1 to a third of the quantity |
| `retailer_profile_seed.csv` | 12 | generated | `retailer_id`, `field`, `value`, `confidence`, `by` | 12 random retailers get one short note or preference (for example "declined cross-sell suggestions twice"), a quarter written by a human, the rest by the LLM |
| `cost_rates.csv` | 5 | handwritten | `item`, `unit`, `rate_inr`, `status` | Placeholders only (status `PLACEHOLDER`), to be replaced with vendor prices |

## 4. Test cases planted on purpose

The generator picks these so the rules in the other docs are not tested only by luck. They are recorded in `manifest.json` under `planted_cases` (this run, seed 20261120):

| Case | Planted data | What it tests |
|---|---|---|
| Due retailers on the DND registry | 4 retailers who are due (R027, R039, R092, R100) are `DND`; R027 also has promotional consent | A reorder (service) call is allowed, a promotional call is blocked, and DND plus promotional consent is allowed |
| Registry result missing | R029 and R034 (both due) have no registry record | A promotional call is deferred as `REGISTRY_UNKNOWN` |
| Do-not-call retailers | R001, R025, R082 have consent `WITHDRAWN` (and the workbook flag) | Never planned or dialed |
| Complaint about the last order | R039, R042 and R043 (due, Hindi) have a short delivery in their most recent order (`planted_complaint_case = true`) | CS06: the agent can mention the retailer's recent lines for context while acknowledging and escalating, without admitting fault |
| Ambiguous words | `chhota`, `bada`, `nariyal tel`, `box`, `peti` and relative-quantity phrases | CS07, CS11, CS12: the agent asks instead of guessing |

## 5. Assumptions and honest limits

1. **Consent and DND are assumptions.** The workbook has neither. Marking everyone as having order-call consent is a stand-in for an existing trade relationship. The 13 DND retailers (about 13%) is an arbitrary rate chosen to give us test cases, not a real statistic.
2. **Past orders are derived, not recorded.** The history has one date per retailer and SKU, so most derived orders have a single line (799 of 897). Treat `past_orders` as "order lines grouped by date", not as real baskets. The short deliveries are random, apart from the three planted cases.
3. **Nicknames and number words are unverified.** Everything is marked `verified = false`. The Hindi and English lists are common usage, but regional spellings vary. The Tamil words are a small Latin-script starter set. **A native speaker must review them** before they are used for anything beyond the demo. We have no aliases yet for Gujarati, Marathi, Telugu, Kannada, Malayalam, Bengali, Odia or Assamese.
4. **The holiday list is short and illustrative.** It is not a complete holiday calendar, and has no state holidays.
5. **Cost rates are placeholders.** Replace them once the vendors are chosen (doc 11).
6. **Conversion, answer-rate and escalation figures are not generated.** They are modelled assumptions in deliverable D, and in the real prototype they come out of simulation runs, not out of this generator.

## 6. What is not generated here

- **Test conversations.** The scenario scripts (CS01 to CS19 and the surprise scenarios) are hand-written fixtures, written with the test harness.
- **Call records, transcripts, events and orders from the agent.** These are produced by running the prototype, with `run_id` set, and are never mixed with the files above.
- **Extra retailers for scale tests** (for example 5,000 retailers to test the planner). Not needed for the demo. If wanted, add a `--scale N` mode that resamples the workbook's distributions, and mark the rows `SYNTHETIC_GENERATED` with new id ranges.

## 7. Change log

| Version | Date | Change |
|---|---|---|
| 1.0.0 | 2026-12-08 | First version: 11 datasets and the manifest |

## 8. How the files are used

- A loader reads the CSVs into the SQLite tables named in the data-layer doc (`contact_consent`, `dnd_registry_cache` and so on) at start-up, next to the workbook sheets. The `origin` column is kept.
- `calling_policy`, `cross_sell_map` and `cost_rates` are configuration. Editing the CSV (or the table) changes the behavior with no code change.
- The test harness reads `planted_cases` from the manifest to choose its retailers.
