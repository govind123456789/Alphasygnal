# Run trace

| time | agent | event | detail |
|---|---|---|---|
| 2026-12-17T04:54:23 | orchestrator | run_start | month=2024-01 source=yellow_tripdata_2024-01.parquet `{"simulate": null, "fault": null, "budgets": {"max_steps": 12, "max_repairs": 2, "max_llm_calls": 10, "max_llm_usd": 1.0}, "llm": "off (deterministic path)"}` |
| 2026-12-17T04:54:23 | orchestrator | start:profiler | `{"step": 1}` |
| 2026-12-17T04:54:26 | orchestrator | start:drift | `{"step": 2}` |
| 2026-12-17T04:54:26 | drift | finding:info | cbd_congestion_fee absent; treated as 0 (pass-through, not revenue) `{"id": "optional_column_absent"}` |
| 2026-12-17T04:54:26 | drift | decision | proceed `{"counts": {"info": 1, "adapt": 0, "warn": 0, "block": 0}, "blocking": []}` |
| 2026-12-17T04:54:26 | orchestrator | start:builder | `{"step": 3}` |
| 2026-12-17T04:54:26 | builder | built | 1105 rows via contract template `{"attempt": 1, "exclusions": {"included": 2964606, "outside_month": 18}}` |
| 2026-12-17T04:54:26 | orchestrator | start:verifier | `{"step": 4}` |
| 2026-12-17T04:54:27 | verifier | verdict | accept `{"attempt": 1, "passed": 18, "total": 18, "failed": []}` |
| 2026-12-17T04:54:27 | orchestrator | start:publish | `{"step": 5}` |
| 2026-12-17T04:54:27 | publisher | published | outputs/2024-01 trips=2,964,606 revenue=$66,472,637.42 |
| 2026-12-17T04:54:27 | orchestrator | run_end | status=published `{"steps": 5, "llm_calls": 0, "llm_usd": 0.0}` |
