# Run trace

| time | agent | event | detail |
|---|---|---|---|
| 2026-12-17T04:54:46 | orchestrator | run_start | month=2025-01 source=fare-split_2025-01.parquet `{"simulate": "20% of fare_amount moved into a new 'base_surcharge' column", "fault": null, "budgets": {"max_steps": 12, "max_repairs": 2, "max_llm_calls": 10, "max_llm_usd": 1.0}, "llm": "off (deterministic path)"}` |
| 2026-12-17T04:54:46 | orchestrator | start:profiler | `{"step": 1}` |
| 2026-12-17T04:54:49 | orchestrator | start:drift | `{"step": 2}` |
| 2026-12-17T04:54:49 | drift | finding:info | new column 'base_surcharge' (DOUBLE) not in contract `{"id": "new_column"}` |
| 2026-12-17T04:54:49 | drift | finding:block | new column(s) ['base_surcharge'] are part of total_amount AND revenue components moved {'fare_amount': -0.225} vs baseline: money may have moved out of revenue columns; a human must classify ['base_surcharge'] `{"id": "revenue_split_suspected"}` |
| 2026-12-17T04:54:49 | drift | decision | refuse `{"counts": {"info": 1, "adapt": 0, "warn": 0, "block": 1}, "blocking": ["new column(s) ['base_surcharge'] are part of total_amount AND revenue components moved {'fare_amount': -0.225} vs baseline: money may have moved out of revenue columns; a human must classify ['base_surcharge']"]}` |
| 2026-12-17T04:54:49 | orchestrator | start:refuse | `{"step": 3}` |
| 2026-12-17T04:54:49 | orchestrator | refused | new column(s) ['base_surcharge'] are part of total_amount AND revenue components moved {'fare_amount': -0.225} vs baseline: money may have moved out of revenue columns; a human must classify ['base_surcharge'] |
| 2026-12-17T04:54:49 | orchestrator | run_end | status=refused `{"steps": 3, "llm_calls": 0, "llm_usd": 0.0}` |
