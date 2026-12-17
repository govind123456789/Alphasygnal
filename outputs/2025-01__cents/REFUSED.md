# REFUSED - no revenue number shipped for 2025-01

**Reason:** mean fare_amount = 1708.18 outside allowed band [10.25, 29.08] (units or meaning changed?); total_amount no longer reconciles to its components for 100.0% of rows (baseline <= 32.0%); cannot tell what revenue means in this file

## Drift findings

- [block] mean fare_amount = 1708.18 outside allowed band [10.25, 29.08] (units or meaning changed?)
- [block] total_amount no longer reconciles to its components for 100.0% of rows (baseline <= 32.0%); cannot tell what revenue means in this file
- [warn] 98.76% of component revenue removed by the A/B reconciliation (baseline <= 2.35%)

## Decision needed from a human

- Confirm what the changed column(s) mean, then update `squad/contract.yaml` (aliases, payment codes or thresholds) and re-run. The squad will not guess.

Run directory: `runs/2025-01__cents-3d6baaca30`
