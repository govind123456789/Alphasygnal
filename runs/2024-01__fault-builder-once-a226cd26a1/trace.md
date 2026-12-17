# Run trace

| time | agent | event | detail |
|---|---|---|---|
| 2026-12-17T04:54:50 | orchestrator | run_start | month=2024-01 source=yellow_tripdata_2024-01.parquet `{"simulate": null, "fault": "builder-once", "budgets": {"max_steps": 12, "max_repairs": 2, "max_llm_calls": 10, "max_llm_usd": 1.0}, "llm": "off (deterministic path)"}` |
| 2026-12-17T04:54:50 | orchestrator | start:profiler | `{"step": 1}` |
| 2026-12-17T04:54:52 | orchestrator | start:drift | `{"step": 2}` |
| 2026-12-17T04:54:52 | drift | finding:info | cbd_congestion_fee absent; treated as 0 (pass-through, not revenue) `{"id": "optional_column_absent"}` |
| 2026-12-17T04:54:53 | drift | decision | proceed `{"counts": {"info": 1, "adapt": 0, "warn": 0, "block": 0}, "blocking": []}` |
| 2026-12-17T04:54:53 | orchestrator | start:builder | `{"step": 3}` |
| 2026-12-17T04:54:53 | builder | built | 1105 rows via contract template `{"attempt": 1, "exclusions": {"included": 2964606, "outside_month": 18}}` |
| 2026-12-17T04:54:53 | orchestrator | start:verifier | `{"step": 4}` |
| 2026-12-17T04:54:54 | verifier | verdict | reject `{"attempt": 1, "passed": 12, "total": 18, "failed": ["row_conservation", "grand_total_revenue", "grand_total_amount_reconciles", "every_cell_matches", "payment_type_totals", "components_match_raw"]}` |
| 2026-12-17T04:54:54 | orchestrator | repair_loop | verifier rejected attempt 1; sending failures back to builder (2 retries left) |
| 2026-12-17T04:54:54 | orchestrator | start:builder | `{"step": 5}` |
| 2026-12-17T04:54:54 | builder | repair_start | verifier rejected: ['row_conservation', 'grand_total_revenue', 'grand_total_amount_reconciles', 'every_cell_matches', 'payment_type_totals', 'components_match_raw'] `{"attempt": 2}` |
| 2026-12-17T04:54:54 | builder | diagnostic_query | `{"result": {"in_scope_rows": 2964606, "negative_rows": 36966, "negative_revenue": -743276.11, "duplicate_zone_keys": 0}}` |
| 2026-12-17T04:54:55 | builder | built | 1105 rows via regenerated from contract template `{"attempt": 2, "exclusions": {"included": 2964606, "outside_month": 18}}` |
| 2026-12-17T04:54:55 | orchestrator | start:verifier | `{"step": 6}` |
| 2026-12-17T04:54:55 | verifier | verdict | accept `{"attempt": 2, "passed": 18, "total": 18, "failed": []}` |
| 2026-12-17T04:54:55 | orchestrator | start:publish | `{"step": 7}` |
| 2026-12-17T04:54:55 | publisher | published | outputs/2024-01__fault-builder-once trips=2,964,606 revenue=$66,472,637.42 |
| 2026-12-17T04:54:55 | orchestrator | run_end | status=published `{"steps": 7, "llm_calls": 0, "llm_usd": 0.0}` |
