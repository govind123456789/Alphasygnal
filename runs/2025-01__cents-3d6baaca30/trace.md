# Run trace

| time | agent | event | detail |
|---|---|---|---|
| 2026-12-17T04:54:38 | orchestrator | run_start | month=2025-01 source=cents_2025-01.parquet `{"simulate": "fare_amount silently switched to cents (same column name)", "fault": null, "budgets": {"max_steps": 12, "max_repairs": 2, "max_llm_calls": 10, "max_llm_usd": 1.0}, "llm": "off (deterministic path)"}` |
| 2026-12-17T04:54:38 | orchestrator | start:profiler | `{"step": 1}` |
| 2026-12-17T04:54:40 | orchestrator | start:drift | `{"step": 2}` |
| 2026-12-17T04:54:40 | drift | finding:block | mean fare_amount = 1708.18 outside allowed band [10.25, 29.08] (units or meaning changed?) `{"id": "value_scale_shift"}` |
| 2026-12-17T04:54:40 | drift | finding:block | total_amount no longer reconciles to its components for 100.0% of rows (baseline <= 32.0%); cannot tell what revenue means in this file `{"id": "total_identity_broken"}` |
| 2026-12-17T04:54:40 | drift | finding:warn | 98.76% of component revenue removed by the A/B reconciliation (baseline <= 2.35%) `{"id": "reconciliation_adjustment_high"}` |
| 2026-12-17T04:54:40 | drift | decision | refuse `{"counts": {"info": 0, "adapt": 0, "warn": 1, "block": 2}, "blocking": ["mean fare_amount = 1708.18 outside allowed band [10.25, 29.08] (units or meaning changed?)", "total_amount no longer reconciles to its components for 100.0% of rows (baseline <= 32.0%); cannot tell what revenue means in this file"]}` |
| 2026-12-17T04:54:40 | orchestrator | start:refuse | `{"step": 3}` |
| 2026-12-17T04:54:40 | orchestrator | refused | mean fare_amount = 1708.18 outside allowed band [10.25, 29.08] (units or meaning changed?); total_amount no longer reconciles to its components for 100.0% of rows (baseline <= 32.0%); cannot tell what revenue means in this file |
| 2026-12-17T04:54:40 | orchestrator | run_end | status=refused `{"steps": 3, "llm_calls": 0, "llm_usd": 0.0}` |
