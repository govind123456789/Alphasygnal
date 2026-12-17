# Run trace

| time | agent | event | detail |
|---|---|---|---|
| 2026-12-17T04:54:28 | orchestrator | run_start | month=2025-01 source=yellow_tripdata_2025-01.parquet `{"simulate": null, "fault": null, "budgets": {"max_steps": 12, "max_repairs": 2, "max_llm_calls": 10, "max_llm_usd": 1.0}, "llm": "off (deterministic path)"}` |
| 2026-12-17T04:54:28 | orchestrator | start:profiler | `{"step": 1}` |
| 2026-12-17T04:54:31 | orchestrator | start:drift | `{"step": 2}` |
| 2026-12-17T04:54:31 | drift | decision | proceed `{"counts": {"info": 0, "adapt": 0, "warn": 0, "block": 0}, "blocking": []}` |
| 2026-12-17T04:54:31 | orchestrator | start:builder | `{"step": 3}` |
| 2026-12-17T04:54:31 | builder | built | 1154 rows via contract template `{"attempt": 1, "exclusions": {"included": 3475204, "outside_month": 22}}` |
| 2026-12-17T04:54:31 | orchestrator | start:verifier | `{"step": 4}` |
| 2026-12-17T04:54:32 | verifier | verdict | accept `{"attempt": 1, "passed": 18, "total": 18, "failed": []}` |
| 2026-12-17T04:54:32 | orchestrator | start:publish | `{"step": 5}` |
| 2026-12-17T04:54:32 | publisher | published | outputs/2025-01 trips=3,475,204 revenue=$72,798,197.76 |
| 2026-12-17T04:54:32 | orchestrator | run_end | status=published `{"steps": 5, "llm_calls": 0, "llm_usd": 0.0}` |
