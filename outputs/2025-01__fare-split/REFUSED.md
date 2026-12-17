# REFUSED - no revenue number shipped for 2025-01

**Reason:** new column(s) ['base_surcharge'] are part of total_amount AND revenue components moved {'fare_amount': -0.225} vs baseline: money may have moved out of revenue columns; a human must classify ['base_surcharge']

## Drift findings

- [info] new column 'base_surcharge' (DOUBLE) not in contract
- [block] new column(s) ['base_surcharge'] are part of total_amount AND revenue components moved {'fare_amount': -0.225} vs baseline: money may have moved out of revenue columns; a human must classify ['base_surcharge']

## Decision needed from a human

- Confirm what the changed column(s) mean, then update `squad/contract.yaml` (aliases, payment codes or thresholds) and re-run. The squad will not guess.

Run directory: `runs/2025-01__fare-split-a93cae0048`
