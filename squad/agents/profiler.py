"""Profiler: measures the source as it is. Knows nothing about the contract.

Output is a profile of PHYSICAL columns (types, nulls, ranges, code sets, time window).
Keeping it contract-blind means it cannot be biased toward what we expect to see.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .. import tools


def month_bounds(month: str) -> tuple[str, str]:
    y, m = map(int, month.split("-"))
    start = dt.date(y, m, 1)
    end = dt.date(y + (m == 12), m % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def profile(source: str, lookup: str, month: str) -> dict:
    con = tools.connect(source, lookup)
    cols = tools.describe(con)
    n = con.execute("SELECT count(*) FROM src").fetchone()[0]
    start, end = month_bounds(month)
    out = {"month": month, "row_count": n, "columns": {}}
    for name, typ in cols:
        fam = tools.type_family(typ)
        c = tools.q(name)
        info = {"type": typ, "family": fam}
        if fam in ("integer", "float"):
            r = con.execute(f"""SELECT count(*) - count({c}), min({c}), max({c}), avg({c}),
                                approx_quantile({c}, 0.5), approx_quantile({c}, 0.99),
                                count(*) FILTER (WHERE {c} < 0), approx_count_distinct({c}),
                                count(*) FILTER (WHERE {c} <> round({c}))
                                FROM src""").fetchone()
            info.update(null_rate=r[0] / n if n else 0, min=r[1], max=r[2], mean=r[3], p50=r[4], p99=r[5],
                        neg_share=r[6] / n if n else 0, distinct=r[7], non_integral=r[8])
            if r[7] is not None and r[7] <= 40:
                vc = con.execute(f"SELECT {c}, count(*) FROM src GROUP BY 1 ORDER BY 1").fetchall()
                info["value_counts"] = {str(k): v for k, v in vc}
        elif fam == "timestamp":
            r = con.execute(f"""SELECT count(*) - count({c}), min({c}), max({c}),
                                count(*) FILTER (WHERE {c} >= TIMESTAMP '{start}' AND {c} < TIMESTAMP '{end}')
                                FROM src""").fetchone()
            info.update(null_rate=r[0] / n if n else 0, min=str(r[1]), max=str(r[2]),
                        in_month_share=r[3] / n if n else 0)
        elif fam == "string":
            r = con.execute(f"""SELECT count(*) - count({c}), approx_count_distinct({c}),
                                count(TRY_CAST({c} AS DOUBLE)), avg(TRY_CAST({c} AS DOUBLE)),
                                count(TRY_CAST({c} AS TIMESTAMP))
                                FROM src""").fetchone()
            nn = n - r[0]
            info.update(null_rate=r[0] / n if n else 0, distinct=r[1],
                        numeric_parse_rate=(r[2] / nn) if nn else 0, numeric_mean=r[3],
                        timestamp_parse_rate=(r[4] / nn) if nn else 0,
                        sample=[x[0] for x in con.execute(f"SELECT DISTINCT {c} FROM src LIMIT 5").fetchall()])
        else:
            r = con.execute(f"SELECT count(*) - count({c}) FROM src").fetchone()
            info.update(null_rate=r[0] / n if n else 0)
        out["columns"][name] = info
    z = con.execute("SELECT count(*), count(DISTINCT LocationID) FROM zones").fetchone()
    out["zone_lookup"] = {"rows": z[0], "distinct_ids": z[1]}
    return out


def run(state: dict) -> dict:
    p = profile(state["source_path"], state["lookup_path"], state["month"])
    path = Path(state["run_dir"]) / "profile.json"
    path.write_text(json.dumps(p, indent=2, default=str))
    return {"profile_path": str(path), "row_count": p["row_count"],
            "physical_columns": {k: v["type"] for k, v in p["columns"].items()}}
