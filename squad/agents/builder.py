"""Builder: turns the approved mapping into the revenue table, by running SQL.

It sees the contract and the mapping from drift triage. On a retry it also sees the
verifier's failed checks (what was wrong, by how much) but never how the verifier works.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .. import llm, tools
from ..trace import log
from .drift import expr, load_contract, revenue_sql
from .profiler import month_bounds

FAULTS = {
    # Chaos switches to prove the verifier and repair loop. Off unless --fault is passed.
    # A plausible bug: dropping refunds/voids instead of netting them.
    "drop-negatives": "AND t.revenue >= 0",
}


def base_sql(contract: dict, mapping: dict, month: str) -> str:
    start, end = month_bounds(month)
    e = {k: expr(contract, mapping, k) for k in contract["columns"]}
    a, b, rev = revenue_sql(contract, e)
    return f"""
    WITH base AS (
      SELECT {e['pickup_ts']} AS pickup_ts, {e['pickup_zone_id']} AS pickup_zone_id,
             {e['payment_type']} AS payment_type, {e['fare_amount']} AS fare_amount,
             {e['extra']} AS extra, {e['tip_amount']} AS tip_amount, {e['total_amount']} AS total_amount,
             {rev} AS revenue, {a} AS components_revenue
      FROM src),
    tagged AS (
      SELECT *, CASE
        WHEN pickup_ts IS NULL OR pickup_ts < TIMESTAMP '{start}' OR pickup_ts >= TIMESTAMP '{end}' THEN 'outside_month'
        WHEN pickup_zone_id IS NULL OR payment_type IS NULL THEN 'null_key'
        WHEN fare_amount IS NULL OR extra IS NULL OR tip_amount IS NULL THEN 'null_revenue'
        ELSE NULL END AS excluded_reason
      FROM base)"""


def summary_sql(contract: dict, mapping: dict, month: str, fault: str = "") -> str:
    labels = " ".join(f"WHEN {k} THEN '{v}'" for k, v in contract["payment_types"].items())
    return base_sql(contract, mapping, month) + f"""
    SELECT t.pickup_zone_id, z.Borough AS borough, z.Zone AS zone, t.payment_type,
           CASE t.payment_type {labels} ELSE 'Unmapped code ' || t.payment_type END AS payment_label,
           count(*) AS trips,
           round(sum(t.revenue), 2) AS revenue,
           round(sum(t.fare_amount), 2) AS fare_amount, round(sum(t.extra), 2) AS extra,
           round(sum(t.tip_amount), 2) AS tip_amount,
           round(sum(t.revenue - t.components_revenue), 2) AS reconciliation_adj,
           round(sum(coalesce(t.total_amount, 0)), 2) AS total_amount
    FROM tagged t LEFT JOIN zones z ON z.LocationID = t.pickup_zone_id
    WHERE t.excluded_reason IS NULL {fault}
    GROUP BY ALL ORDER BY t.pickup_zone_id, t.payment_type"""


def exclusions_sql(contract, mapping, month) -> str:
    return base_sql(contract, mapping, month) + """
    SELECT coalesce(excluded_reason, 'included') AS reason, count(*) AS rows FROM tagged GROUP BY 1 ORDER BY 1"""


def _execute(con, sql: str, out_csv: Path) -> int:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    return len(rows)


REPAIR_SYSTEM = """You are the builder in a finance pipeline. Your revenue-by-zone-and-payment query
was rejected by an independent verifier. You see which checks failed and by how much, not how the
verifier computes. Investigate with SQL (views `src` and `zones`), find the defect, and return a
corrected full SELECT that produces exactly the same output columns. Revenue = fare_amount + extra +
tip_amount reconciled against total_amount (column `revenue` in the CTE), netting negatives; excluded rows
follow the contract's exclusion rules. Keep the CTEs; fix only the defect."""

REPAIR_SCHEMA = {
    "type": "object",
    "properties": {"diagnosis": {"type": "string"}, "sql": {"type": "string"}},
    "required": ["diagnosis", "sql"],
    "additionalProperties": False,
}


def run(state: dict) -> dict:
    run_dir, month = state["run_dir"], state["month"]
    attempt = state.get("attempt", 0) + 1
    contract = load_contract()
    mapping = state["mapping"]
    con = tools.connect(state["source_path"], state["lookup_path"])
    fault_mode = state.get("fault") or ""
    fault = FAULTS["drop-negatives"] if (fault_mode == "builder-always" or (fault_mode == "builder-once" and attempt == 1)) else ""
    sql = summary_sql(contract, mapping, month, fault)
    how = "contract template"

    if attempt > 1:
        rejected = state.get("verifier_failures", [])
        log(run_dir, "builder", "repair_start", attempt=attempt, summary=f"verifier rejected: {[f['check'] for f in rejected]}")
        # Diagnose with real queries before changing anything.
        diag = tools.run_sql(con, base_sql(contract, mapping, month) + """
            SELECT count(*) FILTER (WHERE excluded_reason IS NULL) AS in_scope_rows,
                   count(*) FILTER (WHERE excluded_reason IS NULL AND revenue < 0) AS negative_rows,
                   round(sum(revenue) FILTER (WHERE excluded_reason IS NULL AND revenue < 0), 2) AS negative_revenue,
                   (SELECT count(*) - count(DISTINCT LocationID) FROM zones) AS duplicate_zone_keys
            FROM tagged""")
        log(run_dir, "builder", "diagnostic_query", result=dict(zip(diag["columns"], diag["rows"][0])))
        if llm.available() and fault_mode != "builder-always":
            try:
                ans = llm.run_agent(state, con, REPAIR_SYSTEM,
                                    f"Rejected SQL:\n{sql if not fault else summary_sql(contract, mapping, month, fault)}\n\n"
                                    f"Failed checks:\n{json.dumps(rejected, default=str)[:4000]}\n\nDiagnostics: {diag}",
                                    REPAIR_SCHEMA, "builder", run_dir)
            except llm.LLMUnavailable:
                ans = None
            if ans and ans.get("sql"):
                try:
                    tools.run_sql(con, ans["sql"], limit=1)  # read-only guard + syntax check
                    sql, how = ans["sql"], f"LLM repair: {ans.get('diagnosis', '')[:300]}"
                except Exception as e:
                    log(run_dir, "builder", "llm_sql_rejected", summary=str(e)[:200])
        if how == "contract template":
            how = "regenerated from contract template" + (" (fault still active)" if fault else "")

    out_csv = Path(run_dir) / "staging" / f"attempt_{attempt}.csv"
    nrows = _execute(con, sql, out_csv)
    (Path(run_dir) / "staging" / f"attempt_{attempt}.sql").write_text(sql)
    excl = {r[0]: r[1] for r in con.execute(exclusions_sql(contract, mapping, month)).fetchall()}
    excl_path = Path(run_dir) / "staging" / f"attempt_{attempt}_exclusions.json"
    excl_path.write_text(json.dumps(excl, indent=2))
    log(run_dir, "builder", "built", attempt=attempt, summary=f"{nrows} rows via {how}", exclusions=excl)
    return {"attempt": attempt, "staging_csv": str(out_csv), "exclusions_path": str(excl_path)}
