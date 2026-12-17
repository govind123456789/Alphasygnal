# ESCALATED - no revenue number shipped for 2024-01

**Reason:** verifier rejected the output after bounded repair attempts

## Drift findings

- [info] cbd_congestion_fee absent; treated as 0 (pass-through, not revenue)

## Verifier failures (last attempt)

- row_conservation: {"raw_rows": 2964624, "output_trips": 2927640, "independent_exclusions": {"outside_month": 18, "null_key": 0, "null_revenue": 0}}
- grand_total_revenue: {"output": 67215913.53, "independent": 66472637.42, "delta": 743276.11, "tolerance": 5.54}
- grand_total_amount_reconciles: {"output": 80344764.56, "independent": 79455941.5, "delta": 888823.06}
- every_cell_matches: {"mismatched": 568, "missing": 0, "unexpected": 0, "examples": [{"cell": [186, 2], "trips": [16199, 16462], "revenue": [267614.61, 262989.68]}, {"cell": [236, 1], "trips": [111494, 111495], "revenue": [1854411.12, 1854400.0]}, {"cell": [79, 1], "trips": [51984, 51985], "revenue": [969603.75, 969517.
- payment_type_totals: {"output": {"0": 3045345.57, "1": 55011376.52, "2": 8393567.82, "3": 248349.49, "4": 517274.13}, "independent": {"2": 8211079.43, "1": 55010204.76, "4": 67774.9, "3": 139522.92, "0": 3044055.41}}
- components_match_raw: {"delta": 744358.61}

## Decision needed from a human

- The builder could not produce a table the verifier accepts in 3 attempts. Inspect the staged attempts and the verifier evidence in the run directory.

Run directory: `runs/2024-01__fault-builder-always-a226cd26a1`
