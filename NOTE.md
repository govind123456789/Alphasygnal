# Design note: monthly revenue squad

## The shape

```
profiler ─► drift triage ─proceed─► builder ─► verifier ─accept─► publish
                │                     ▲          │
                └─refuse─► refuse ◄───┼──────────┴─reject (after 2 repairs) = escalate
                                      └─reject, retries left: failures (not answers) go back
```

It's hand-wired in LangGraph, and every node is checkpointed to SQLite before the next one starts. A
killed run resumes at the next unfinished node: the committed `rename` trace dies before the
verifier and resumes there. Each run is bounded by 12 node executions, 2 repairs, 10 LLM calls and
$1 of LLM spend. Without an API key the squad is fully deterministic, and every committed run was
produced that way.

## Agent boundaries, and why each split earns its place

| agent | sees | decides | never does |
|---|---|---|---|
| **Profiler** | the raw file | nothing; it measures (types, nulls, ranges, code sets, date window) | reads the contract, so it can't be biased toward what we expect |
| **Drift triage** | profile, contract, baseline, SQL | how physical columns map to logical ones; adapt / warn / refuse | compute revenue |
| **Builder** | contract, approved mapping, SQL; on retry, *which checks failed and by how much* | the query | judge its own output |
| **Verifier** | staged output, contract, declared mapping, baseline, raw files | accept / reject | see the builder's SQL or reasoning, or import any other agent's code |
| **Orchestrator** | state | routing and budgets | touch numbers |

**Why the splits are real.** Drift and building are different questions. Drift asks "is this still
the data we think it is?", and building asks "what does the data say?" Mixing them is how a schema
change ends up silently patched inside a query. The profiler is separate so the measurements that
justify a decision don't come from the agent making it. The builder/verifier split is what the brief
requires, and it is the one that catches real bugs (see the `builder-once` run).

**Where the LLM sits, and where it doesn't.** The LLM proposes a column when a required one is
missing and the deterministic matcher finds zero or several candidates. It can also propose a units
change, for example cents. Separately, it diagnoses a rejected query. It runs SQL to do both. No
LLM output is ever accepted directly: a proposed mapping passes the same deterministic evidence
gate as the heuristic, and the verifier then re-proves it independently. Acceptance is deliberately
not an LLM decision, because a model can be talked into a number and a recomputation can't.

## Revenue, defined and defended

Revenue here is **operator revenue**: fare, extras and tips. It excludes MTA tax, tolls, the
improvement surcharge, and the congestion, airport and CBD fees. Those are collected for the state,
MTA or Port Authority and passed on, so counting them would also make 2025 (with the CBD fee) look
artificially better than 2024. Refunds are netted.

The obvious formula, `fare + extra + tip`, is **wrong for about 1 trip in 4**. Profiling showed that
`total_amount` does not reconcile with its components for 26% (2024-01) and 32% (2025-01) of rows,
in two systematic patterns:

- **VendorID 1 double-reports surcharges.** It puts the congestion, airport and CBD fees inside
  `extra` *and* in their own columns, so `extra` contains pass-through money.
- **Flex-fare trips leave a charge unitemized.** `total_amount` carries a $2.50 congestion charge
  while the congestion column is null.

So each trip is read two ways: **A** = fare + extra + tip, and **B** = total − itemized
pass-throughs. Revenue is the smaller-magnitude of the two. Money counts as revenue only when both
readings agree it is. This moves 2.4% of revenue (−$1.60M in 2024-01), and every cell carries a
`reconciliation_adj` column so finance can see exactly how much. A useful side effect: any new,
unknown fee folded into `total_amount` can never leak into revenue.

Known understatement: TLC does not record cash tips.

## Verifier independence: would it catch a wrong number?

The verifier is independent in **information**, **code** and **engine**:

- **Information:** it gets the output, the builder's claimed exclusion counts and the declared
  mapping, never the SQL or anyone's rationale.
- **Code:** it imports nothing from the other agents.
- **Engine:** it recomputes from the raw parquet with PyArrow compute, not DuckDB SQL, so a shared
  SQL bug can't pass twice.

It re-proves any mapping that isn't a plain contract alias. When it rejects, the builder receives
only *which* checks failed and the size of the gap, never the expected values. That forces the
builder to find the defect instead of fitting the answer.

Its 18 checks include:

- Exact trip counts in every (zone × payment) cell.
- Revenue to the cent in every cell, plus grand totals and payment-type totals.
- Row conservation: output + exclusions = raw rows.
- The exclusion counts match the builder's claim.
- `revenue = fare + extra + tip + adj` in every row, with the adjustment bounded.
- Zone labels match the lookup, and payment codes are known (or declared by drift).
- Plausibility against the baseline.

`tests/test_squad.py` tampers with a verified output in 8 ways, and every one is rejected:

- +$1 in one cell
- −1 trip in one cell
- a row dropped
- ×1.0001 on all revenue
- payment types swapped
- one zone label changed
- a duplicated row
- pass-through money counted back as revenue

## Drift: how it's caught, adapted or refused

Drift triage compares the profile with the contract (names, types, codes) and with a baseline built
from the two approved months (row counts, per-column means, null rates, and how well
`total_amount` reconciles). Every difference becomes a finding:

- **info:** recorded.
- **adapt:** an explicit, evidenced mapping change, written into `lineage.json`.
- **warn:** shipped as a caveat in `summary.md`.
- **block:** refuse.

| change | rule | result in committed runs / tests |
|---|---|---|
| column renamed or retyped | contract alias, then case-insensitive alias, then a candidate whose cast values match the baseline (zone ids ⊂ lookup, codes ⊂ contract, money means within 10%); exactly one candidate must pass | `rename` → adapted, verifier re-proved it |
| optional fee absent, or present but 100% null | treated as 0, because it's pass-through, not revenue | 2019 / 2020 files → warn |
| same name, new meaning (units) | revenue-component mean outside a band around the baseline | `cents` → **refused** |
| required column gone, nothing passes the evidence gate | refuse | `drop-tip` → **refused** |
| new column that takes part in `total_amount` | test it: adding the column must reconcile rows. If revenue columns didn't move, it's a new pass-through fee (warn); if they moved more than 10%, money left revenue (refuse) | `new-fee` → warn; `fare-split` → **refused** |
| unknown payment code | refuse above 0.5% of rows, warn below | `new-payment-code` → **refused** |
| out-of-month rows, unknown zones, null spikes, identity break | thresholds in `contract.yaml` | — |

I also ran it on months it had never seen, to find where it breaks:

| month | result | why |
|---|---|---|
| 2025-06, 2025-09, 2025-10, 2025-11 | published | warns that flex-fare growth raises congestion-fee nulls to 22–28% |
| 2023-01, 2022-03 | published | no CBD column, recorded as info |
| 2020-04 (COVID, 238k trips) | published | row-count and reconciliation warnings |
| 2019-01 | published | `airport_fee` typed NULL |

The 2019 file found a real gap: it was **refused** until I added the "present but 100% null"
rule.

## What I escalate to a human, and where this breaks

**Refusals name the decision a human has to make.** For example: "is `base_surcharge` revenue or
pass-through?", or "what is payment code 9?". The squad never makes that call itself, because the
answer is a business definition, not something you can read off the data. An escalation (the
verifier keeps rejecting) points to the staged attempts and the evidence.

Honest limits:

- **The verifier checks the computation, not the truth of the source.** If the TLC publishes a
  plausible-but-wrong file whose values stay inside the drift bands (say, fares 8% too high), both
  drift and verification pass it. The only defences are the plausibility bands and the baseline.
- **Shared definitions.** The verifier and builder share the contract and the declared mapping. If
  the contract's revenue definition is wrong, they agree on the wrong answer.
- **Evidence-gated renames can be fooled** if two columns with similar distributions are renamed at
  once. The gate requires exactly one passing candidate, so this usually refuses rather than guesses.
- **The baseline is two months**, so the bands are judgement calls. A month far from the baseline
  (COVID, or a fare change) produces warnings and may refuse. That's the intended bias.
- **The A/B revenue rule** is validated against the two discrepancy patterns found in 2024 and 2025.
  A new pattern that increases the gap between the two readings raises a reconciliation warning; a
  large one trips the verifier's 6% bound and escalates.
- **The LLM path** (ambiguous-rename proposer, query repair) is wired and bounded, but the committed
  runs are deterministic. With no LLM, the repair step regenerates the query from the contract, which
  only fixes defects that came from the builder.
- **Scope:** one file per month, with no reassignment of late-arriving trips. Cash tips are missing
  from the source.
