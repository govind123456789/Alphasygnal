# Revenue summary - 2025-01

**Status:** VERIFIED (18/18 checks passed, attempt 1)

**Revenue definition:** operator revenue = fare + extra + tip, reconciled against total_amount minus pass-through charges (per trip, the smaller-magnitude reading wins, so double-reported or unitemized surcharges never count). Taxes, tolls and congestion/airport/CBD fees excluded; refunds netted; cash tips are not recorded by TLC.

- Reconciliation adjustment applied: $-1,429,849.43 (surcharges that vendors also report inside `extra`).
- Trips included: **3,475,204**  |  Revenue: **$72,798,197.76**  |  Revenue/trip: $20.95
- Rows excluded (counted, not dropped silently): outside_month=22

## By payment type

| payment type | trips | revenue |
|---|---:|---:|
| Credit card | 2,444,377 | $56,472,314.92 |
| Flex Fare | 540,149 | $8,553,145.59 |
| Cash | 390,423 | $6,778,159.58 |
| Dispute | 76,481 | $880,694.74 |
| No charge | 23,773 | $113,882.93 |
| Unknown | 1 | $0.00 |

## By pickup borough

| borough | revenue |
|---|---:|
| Manhattan | $53,276,330.56 |
| Queens | $17,146,852.72 |
| Brooklyn | $1,612,724.48 |
| Bronx | $414,287.09 |
| Unknown | $187,924.48 |
| N/A | $119,187.89 |
| EWR | $34,440.49 |
| Staten Island | $6,450.05 |

## Caveats shipped with this number

- [adapt] airport_fee found as 'AIRPORT_FEE' (case differs)
- [adapt] pickup_zone_id mapped to 'pickup_location_id' (scale 1) via evidence_match
- [adapt] pickup_zone_id ('pickup_location_id'): cast string->integer (100% numeric parse)

Full table: `revenue_by_zone_payment.csv`. Evidence: `verification_evidence.json`. Column mapping and drift findings: `lineage.json`.
