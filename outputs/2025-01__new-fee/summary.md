# Revenue summary - 2025-01

**Status:** VERIFIED (18/18 checks passed, attempt 1)

**Revenue definition:** operator revenue = fare + extra + tip, reconciled against total_amount minus pass-through charges (per trip, the smaller-magnitude reading wins, so double-reported or unitemized surcharges never count). Taxes, tolls and congestion/airport/CBD fees excluded; refunds netted; cash tips are not recorded by TLC.

- Reconciliation adjustment applied: $-1,182,160.62 (surcharges that vendors also report inside `extra`).
- Trips included: **3,475,204**  |  Revenue: **$73,045,886.57**  |  Revenue/trip: $21.02
- Rows excluded (counted, not dropped silently): outside_month=22

## By payment type

| payment type | trips | revenue |
|---|---:|---:|
| Credit card | 2,444,377 | $56,664,780.17 |
| Flex Fare | 540,149 | $8,558,060.90 |
| Cash | 390,423 | $6,811,778.08 |
| Dispute | 76,481 | $892,281.24 |
| No charge | 23,773 | $118,986.18 |
| Unknown | 1 | $0.00 |

## By pickup borough

| borough | revenue |
|---|---:|
| Manhattan | $53,502,965.33 |
| Queens | $17,165,719.98 |
| Brooklyn | $1,613,069.77 |
| Bronx | $414,411.74 |
| Unknown | $189,594.07 |
| N/A | $119,215.64 |
| EWR | $34,447.49 |
| Staten Island | $6,462.55 |

## Caveats shipped with this number

- [warn] new column(s) ['bridge_fee'] are part of total_amount; revenue components unchanged vs baseline (shifts {'fare_amount': -0.031, 'extra': -0.048, 'tip_amount': -0.06}), so treated as a new pass-through charge. By the contract's A/B rule unitemized money never becomes revenue.

Full table: `revenue_by_zone_payment.csv`. Evidence: `verification_evidence.json`. Column mapping and drift findings: `lineage.json`.
