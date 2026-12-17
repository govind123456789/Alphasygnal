# Revenue summary - 2024-01

**Status:** VERIFIED (18/18 checks passed, attempt 1)

**Revenue definition:** operator revenue = fare + extra + tip, reconciled against total_amount minus pass-through charges (per trip, the smaller-magnitude reading wins, so double-reported or unitemized surcharges never count). Taxes, tolls and congestion/airport/CBD fees excluded; refunds netted; cash tips are not recorded by TLC.

- Reconciliation adjustment applied: $-1,602,257.30 (surcharges that vendors also report inside `extra`).
- Trips included: **2,964,606**  |  Revenue: **$66,472,637.42**  |  Revenue/trip: $22.42
- Rows excluded (counted, not dropped silently): outside_month=18

## By payment type

| payment type | trips | revenue |
|---|---:|---:|
| Credit card | 2,319,036 | $55,010,204.76 |
| Cash | 439,185 | $8,211,079.43 |
| Flex Fare | 140,162 | $3,044,055.41 |
| No charge | 19,595 | $139,522.92 |
| Dispute | 46,628 | $67,774.90 |

## By pickup borough

| borough | revenue |
|---|---:|
| Manhattan | $48,489,482.26 |
| Queens | $16,544,197.86 |
| Brooklyn | $765,757.15 |
| Unknown | $263,291.47 |
| Bronx | $226,740.36 |
| N/A | $149,970.13 |
| EWR | $29,761.27 |
| Staten Island | $3,436.92 |

## Caveats shipped with this number

- none

Full table: `revenue_by_zone_payment.csv`. Evidence: `verification_evidence.json`. Column mapping and drift findings: `lineage.json`.
