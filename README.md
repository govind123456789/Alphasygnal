# Taxi revenue squad

An agent squad that produces a **monthly revenue summary by pickup zone and payment type** from
NYC TLC yellow-taxi trip records. It notices when the source has changed shape and either adapts
(with evidence) or refuses. It never ships a number an independent verifier has not reproduced.

## Run it (≈10 minutes, most of it the download)

Requires Python 3.10+ and internet access to `d37ci6vzurychx.cloudfront.net` (the TLC's public files).

```bash
git clone <this repo> && cd taxi-revenue-squad
./run.sh 2025-03            # creates .venv, installs requirements, runs the squad for March 2025
```

Equivalent without the script:

```bash
pip install -r requirements.txt
python -m squad run 2025-03
```

- **Exit code:** `0` published, `2` refused (drift it would not absorb), `3` escalated (verifier kept rejecting), `4` source unavailable (month not published by TLC or download failed; writes `REFUSED.md`), `5` the same run is already in progress (per-run lock).
- **Month** must be `YYYY-MM`; anything else is rejected before any work starts.
- **Output:** `outputs/<month>/`
  - `revenue_by_zone_payment.csv`
  - `summary.md`
  - `verification_evidence.json`
  - `lineage.json` (column mapping plus drift findings)
  - or `REFUSED.md` in place of all of these
- **Trace:** `runs/<run-id>/trace.md`, with the raw events in `trace.jsonl`.
- **Optional LLM:** `export ANTHROPIC_API_KEY=...` turns on the LLM proposer for ambiguous column renames and LLM-driven builder repair. Without a key the squad runs fully deterministically and refuses anything it cannot evidence. The committed runs used no LLM.

### Operator UI (optional)

```bash
streamlit run ui/app.py      # opens http://localhost:8501
```

The UI is a thin console over the same CLI, with two pages:

- **Overview:** verified headline numbers for 2024-01 and 2025-01, an assignment scorecard computed from the committed traces (not hard-coded), and 2024 vs 2025 comparisons by payment type and borough.
- **Inspect runs:** committed runs are labelled by what they demonstrate (from `runs/index.json`). Pick a month, a drift scenario, a builder fault or a simulated crash, then press **Run squad**; it streams the agents live, then opens the new run, showing:

- the result (`summary.md` or `REFUSED.md`)
- the revenue table, with filters and charts
- the verifier's checks, per attempt
- drift findings and the column mapping
- the full trace

Committed runs can be browsed too. The UI computes no numbers itself.

**Reviewer (read-only) mode.** On the hosted app, open **Settings → Secrets** and add:

```toml
READ_ONLY = "true"
ADMIN_PASSWORD = "choose-a-password"   # optional
```

With `READ_ONLY` on, the run controls are hidden and reviewers can only browse runs. If you also set `ADMIN_PASSWORD`, the owner can re-enable runs from **Owner unlock** in the sidebar. Locally, set the same two names as environment variables.

### Other commands

```bash
python -m squad run 2025-01 --simulate rename        # inject a drift scenario (see squad/simulate.py)
python -m squad run 2024-01 --fault builder-once     # inject a builder bug: verifier rejects, builder repairs
SQUAD_KILL_AT=verifier python -m squad run 2025-01   # die before the verifier; re-run the same command to resume
python -m squad run 2025-01 --fresh                  # discard this run's checkpoint and start over
python -m squad baseline 2024-01 2025-01             # rebuild the reference profile drift is measured against
python -m pytest -q                                  # verifier tamper tests + drift scenario tests (15)
```

Scenarios: `rename`, `new-fee`, `cents`, `drop-tip`, `fare-split`, `new-payment-code`.

## What is in the repo

| path | what |
|---|---|
| `squad/graph.py` | orchestrator: LangGraph state machine, SQLite checkpointer, step/repair/LLM budgets |
| `squad/agents/profiler.py` | measures the file as it is (contract-blind) |
| `squad/agents/drift.py` | compares the profile to contract + baseline; adapt / warn / refuse |
| `squad/agents/builder.py` | runs the revenue SQL (DuckDB) under the approved mapping; repairs on rejection |
| `squad/agents/verifier.py` | independent recompute (PyArrow) and acceptance checks |
| `squad/agents/reporter.py` | publish or refuse; a refusal says what a human must decide |
| `squad/contract.yaml` | the data contract: revenue definition, columns, codes, thresholds |
| `ui/app.py` | optional Streamlit operator console |
| `squad/baseline.json` | reference profile from the two approved months (2024-01, 2025-01) |
| `NOTE.md` | the two-page design note |
| `runs/`, `outputs/` | committed traces and outputs (index below) |

## Committed runs

`runs/index.json` lists the runs below with what each demonstrates; the UI and its scorecard read it.

| run | what it shows | result |
|---|---|---|
| `runs/2024-01-*` | **clean pass** (2024 schema) | published, 18/18 checks |
| `runs/2025-01-*` | **clean pass** (2025 schema: adds `cbd_congestion_fee`, 4× more flex-fare trips) | published, 18/18 checks |
| `runs/2025-01__rename-*` | **drift caught and handled**: `PULocationID` → `pickup_location_id` as text, `Airport_fee` → `AIRPORT_FEE`; **killed before the verifier, then resumed** | adapted with evidence, published |
| `runs/2025-01__cents-*` | **refusal**: `fare_amount` silently switched to cents under the same name | refused |
| `runs/2025-01__new-fee-*` | an unknown fee added into `total_amount` | adapted with caveat, published |
| `runs/2025-01__fare-split-*` | 20% of the fare moved into a new column | refused (needs a human to classify it) |
| `runs/2024-01__fault-builder-once-*` | builder drops refunds; verifier rejects; builder repairs | published on attempt 2 |
| `runs/2024-01__fault-builder-always-*` | builder cannot fix it | escalated after 3 attempts |

Headline numbers (both verified to the cent against an independent recompute):

| month | trips | operator revenue | rows excluded |
|---|---:|---:|---|
| 2024-01 | 2,964,606 | $66,472,637.42 | 18 outside month |
| 2025-01 | 3,475,204 | $72,798,197.76 | 22 outside month |

## Assumptions (where the brief is silent)

- A trip belongs to the month of its **pickup** timestamp; rows in the file dated outside that month are excluded and counted.
- **Revenue is operator revenue**, defined and defended in `NOTE.md`. Pass-through taxes, tolls and surcharges are excluded, and refunds are netted.
- `payment_type = 0` is labelled **Flex Fare**, following the TLC's 2025 data dictionary.
- Zones 264/265 ("Unknown" / "N/A") stay as rows, as the lookup defines them. They are not dropped.
- The baseline is the two months we were asked to build against. Adding more approved months narrows the drift bands.
- Late or corrected TLC re-publications of a month are treated as a new source (new fingerprint, new run).
