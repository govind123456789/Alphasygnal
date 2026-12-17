"""Drift triage: compares what the profiler measured with the contract and the baseline.

Decides per difference: INFO (record), ADAPT (explicit, evidenced, logged mapping
change), WARN (ship with a caveat) or BLOCK (refuse). It never edits numbers; it only
decides how physical columns map to the contract's logical columns, or that they can't.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from .. import config, llm, tools
from ..trace import log
from .profiler import month_bounds


def load_contract() -> dict:
    return yaml.safe_load(config.CONTRACT_PATH.read_text())


def load_baseline() -> dict | None:
    return json.loads(config.BASELINE_PATH.read_text()) if config.BASELINE_PATH.exists() else None


# ---------------------------------------------------------------- mapping helpers
def resolve_aliases(contract: dict, physical: dict[str, str]) -> tuple[dict, list[str]]:
    mapping, unresolved = {}, []
    lower = {p.lower(): p for p in physical}
    for logical, spec in contract["columns"].items():
        hit = next((a for a in spec["aliases"] if a in physical), None)
        if hit:
            mapping[logical] = {"physical": hit, "method": "alias_exact", "scale": 1}
            continue
        hit = next((lower[a.lower()] for a in spec["aliases"] if a.lower() in lower), None)
        if hit:
            mapping[logical] = {"physical": hit, "method": "alias_case_insensitive", "scale": 1}
        else:
            unresolved.append(logical)
    return mapping, unresolved


def castable(logical_type: str, pinfo: dict) -> tuple[bool, str]:
    fam = pinfo["family"]
    if logical_type == "timestamp":
        if fam == "timestamp":
            return True, "native"
        if fam == "string" and pinfo.get("timestamp_parse_rate", 0) == 1.0:
            return True, "cast string->timestamp (100% parse)"
    elif logical_type == "integer":
        if fam == "integer":
            return True, "native"
        if fam == "float" and pinfo.get("non_integral", 1) == 0:
            return True, "cast float->integer (all values integral)"
        if fam == "string" and pinfo.get("numeric_parse_rate", 0) == 1.0:
            return True, "cast string->integer (100% numeric parse)"
    elif logical_type == "money":
        if fam in ("float", "integer"):
            return True, "native"
        if fam == "string" and pinfo.get("numeric_parse_rate", 0) == 1.0:
            return True, "cast string->double (100% numeric parse)"
    return False, f"{pinfo['type']} cannot be safely read as {logical_type}"


def expr(contract: dict, mapping: dict, logical: str) -> str:
    """SQL expression for a logical column under a mapping. Missing optional -> 0."""
    typ = contract["columns"][logical]["type"]
    m = mapping.get(logical)
    if m is None:
        return "0.0::DOUBLE" if typ == "money" else "NULL"
    c = tools.q(m["physical"])
    if typ == "timestamp":
        return f"CAST({c} AS TIMESTAMP)"
    if typ == "integer":
        return f"CAST(CAST({c} AS DOUBLE) AS INTEGER)"
    scale = m.get("scale", 1)
    base = f"CAST({c} AS DOUBLE)"
    return base if scale == 1 else f"({base} * {scale})"


def revenue_sql(contract: dict, e: dict) -> tuple[str, str, str]:
    """(A, B, revenue) SQL expressions per the contract definition."""
    a = " + ".join(f"coalesce({e[k]},0)" for k in contract["revenue"]["components"])
    pt = " + ".join(f"coalesce({e[k]},0)" for k in contract["revenue"]["excluded_pass_through"])
    b = f"({e['total_amount']} - ({pt}))"
    rev = f"(CASE WHEN {e['total_amount']} IS NULL OR abs({a}) <= abs({b}) THEN ({a}) ELSE {b} END)"
    return f"({a})", b, rev


def measure(con, contract: dict, mapping: dict, month: str) -> dict:
    """Contract-level measurements under a mapping. Used for baseline and drift alike."""
    start, end = month_bounds(month)
    e = {k: expr(contract, mapping, k) for k in contract["columns"]}
    money = [k for k, v in contract["columns"].items() if v["type"] == "money"]
    a_sql, _, rev = revenue_sql(contract, e)
    comps = [k for k in money if k != "total_amount"]
    recon = " + ".join(f"coalesce({e[k]},0)" for k in comps)
    known = ",".join(str(k) for k in contract["payment_types"])
    sel = [
        "count(*) AS n",
        f"count(*) FILTER (WHERE {e['pickup_ts']} >= TIMESTAMP '{start}' AND {e['pickup_ts']} < TIMESTAMP '{end}') AS in_month",
        f"count(*) FILTER (WHERE {e['payment_type']} IS NOT NULL AND {e['payment_type']} NOT IN ({known})) AS unknown_payment",
        f"count(*) FILTER (WHERE {e['pickup_zone_id']} IS NOT NULL AND {e['pickup_zone_id']} NOT IN (SELECT LocationID FROM zones)) AS unknown_zone",
        f"count(*) FILTER (WHERE abs(coalesce({e['total_amount']},0) - ({recon})) > 0.011) AS recon_mismatch",
        f"count(*) FILTER (WHERE ({rev}) < 0) AS neg_revenue",
        f"avg({rev}) AS revenue_per_row",
        f"sum({a_sql} - {rev}) / nullif(sum({a_sql}), 0) AS revenue_adjustment_share",
    ]
    for k in money:
        sel += [f"avg({e[k]}) AS mean__{k}", f"count(*) - count({e[k]}) AS nulls__{k}"]
    for k in ("pickup_ts", "pickup_zone_id", "payment_type"):
        sel.append(f"count(*) - count({e[k]}) AS nulls__{k}")
    r = con.execute(f"SELECT {', '.join(sel)} FROM src").fetchone()
    names = [s.rsplit(" AS ", 1)[1] for s in sel]
    raw = dict(zip(names, r))
    n = raw["n"] or 1
    out = {"row_count": raw["n"], "in_month_share": raw["in_month"] / n,
           "unknown_payment_share": raw["unknown_payment"] / n, "unknown_zone_share": raw["unknown_zone"] / n,
           "recon_mismatch_share": raw["recon_mismatch"] / n, "neg_revenue_share": raw["neg_revenue"] / n,
           "revenue_per_row": raw["revenue_per_row"], "revenue_adjustment_share": raw["revenue_adjustment_share"],
           "means": {}, "null_rates": {}}
    for k in money:
        out["means"][k] = raw[f"mean__{k}"]
    for k in list(money) + ["pickup_ts", "pickup_zone_id", "payment_type"]:
        out["null_rates"][k] = raw[f"nulls__{k}"] / n
    pt = con.execute(f"SELECT {e['payment_type']} AS p, count(*) FROM src GROUP BY 1 ORDER BY 1").fetchall()
    out["payment_counts"] = {str(k): v for k, v in pt}
    return out


def recon_share_with(con, contract, mapping, extra_cols: list[str]) -> float:
    money = [k for k, v in contract["columns"].items() if v["type"] == "money" and k != "total_amount"]
    parts = [f"coalesce({expr(contract, mapping, k)},0)" for k in money]
    parts += [f"coalesce(TRY_CAST({tools.q(c)} AS DOUBLE),0)" for c in extra_cols]
    tot = f"coalesce({expr(contract, mapping, 'total_amount')},0)"
    n, bad = con.execute(f"SELECT count(*), count(*) FILTER (WHERE abs({tot} - ({' + '.join(parts)})) > 0.011) FROM src").fetchone()
    return bad / (n or 1)


# ---------------------------------------------------------------- rename evidence gate
def candidate_evidence(con, contract, baseline, logical, physical, pinfo, scale=1, month=None) -> dict:
    """Deterministic gate for any proposed mapping (heuristic or LLM). Fails closed."""
    spec = contract["columns"][logical]
    ok, how = castable(spec["type"], pinfo)
    ev = {"candidate": physical, "scale": scale, "cast": how, "pass": False}
    if not ok:
        return ev
    tol = contract["thresholds"]["rename_evidence_tolerance"]
    m = {logical: {"physical": physical, "scale": scale}}
    e = expr(contract, m, logical)
    if spec["type"] == "money":
        mean, nulls = con.execute(f"SELECT avg({e}), (count(*)-count({e}))/count(*) FROM src").fetchone()
        lo, hi = baseline["means"][logical]
        span = max(abs(lo), abs(hi), 0.01)
        ev.update(mean=mean, baseline_range=[lo, hi], null_rate=nulls)
        ev["pass"] = mean is not None and (lo - tol * span) <= mean <= (hi + tol * span) and nulls <= 0.01
    elif spec["type"] == "integer":
        if logical == "pickup_zone_id":
            share, distinct = con.execute(f"SELECT avg(CASE WHEN {e} IN (SELECT LocationID FROM zones) THEN 1 ELSE 0 END), count(DISTINCT {e}) FROM src").fetchone()
            ev.update(in_lookup_share=share, distinct=distinct)
            ev["pass"] = share is not None and share >= 0.99 and distinct >= 100
        else:
            known = ",".join(str(k) for k in contract["payment_types"])
            share, distinct = con.execute(f"SELECT avg(CASE WHEN {e} IN ({known}) THEN 1 ELSE 0 END), count(DISTINCT {e}) FROM src").fetchone()
            ev.update(known_code_share=share, distinct=distinct)
            ev["pass"] = share is not None and share >= 0.99 and 2 <= distinct <= len(contract["payment_types"])
    elif spec["type"] == "timestamp":
        start, end = month_bounds(month)
        share = con.execute(f"SELECT avg(CASE WHEN {e} >= TIMESTAMP '{start}' AND {e} < TIMESTAMP '{end}' THEN 1 ELSE 0 END) FROM src").fetchone()[0]
        ev.update(in_month_share=share)
        ev["pass"] = share is not None and share >= 0.9
    return ev


LLM_SYSTEM = """You are the drift-triage analyst in a finance data pipeline. A source column the
data contract requires is missing by name. Investigate the unmapped physical columns with SQL and
propose which one (if any) carries the same meaning, plus a numeric scale if units changed
(e.g. 0.01 for cents->dollars). Only propose with evidence from queries. If nothing fits, say so:
proposing a wrong column produces a wrong revenue number, which is the worst outcome.
Your proposal is checked by a deterministic gate; you do not decide acceptance."""

LLM_SCHEMA = {
    "type": "object",
    "properties": {
        "physical": {"type": ["string", "null"]},
        "scale": {"type": "number"},
        "evidence": {"type": "string"},
    },
    "required": ["physical", "scale", "evidence"],
    "additionalProperties": False,
}


def propose_mapping(state, con, contract, baseline, profile, logical, unmapped) -> tuple[dict | None, list]:
    """Heuristic proposer first; LLM proposer when the heuristic is empty or ambiguous."""
    run_dir = state["run_dir"]
    evidences = [candidate_evidence(con, contract, baseline, logical, p, profile["columns"][p], month=state["month"]) for p in unmapped]
    passing = [ev for ev in evidences if ev["pass"]]
    if len(passing) == 1:
        return {"physical": passing[0]["candidate"], "scale": 1, "method": "evidence_match"}, evidences
    if llm.available():
        spec = contract["columns"][logical]
        task = (f"Missing logical column: {logical} (type {spec['type']}, role {spec['role']}, "
                f"previous names {spec['aliases']}).\nBaseline expectation: "
                f"{json.dumps(baseline['means'].get(logical) if spec['type']=='money' else 'see contract')}\n"
                f"Unmapped physical columns and profiles:\n"
                f"{json.dumps({p: profile['columns'][p] for p in unmapped}, default=str)[:6000]}")
        try:
            ans = llm.run_agent(state, con, LLM_SYSTEM, task, LLM_SCHEMA, "drift", run_dir)
        except llm.LLMUnavailable:
            ans = None
        if ans and ans.get("physical") in unmapped:
            ev = candidate_evidence(con, contract, baseline, logical, ans["physical"],
                                    profile["columns"][ans["physical"]], ans.get("scale", 1) or 1, month=state["month"])
            ev["llm_rationale"] = ans.get("evidence", "")[:500]
            evidences.append(ev)
            if ev["pass"]:
                return {"physical": ans["physical"], "scale": ev["scale"], "method": "llm_proposal_gated"}, evidences
    return None, evidences


# ---------------------------------------------------------------- the agent
def run(state: dict) -> dict:
    run_dir, month = state["run_dir"], state["month"]
    contract, baseline = load_contract(), load_baseline()
    profile = json.loads(Path(state["profile_path"]).read_text())
    th = contract["thresholds"]
    con = tools.connect(state["source_path"], state["lookup_path"])
    physical = {k: v["type"] for k, v in profile["columns"].items()}
    findings: list[dict] = []

    def add(fid, severity, summary, **ev):
        findings.append({"id": fid, "severity": severity, "summary": summary, **ev})
        log(run_dir, "drift", f"finding:{severity}", id=fid, summary=summary)

    if baseline is None:
        add("no_baseline", "block", "no baseline.json; run `python -m squad baseline` on approved months")
        return _finish(state, contract, {}, findings)

    # 1. Names
    mapping, unresolved = resolve_aliases(contract, physical)
    for logical, m in mapping.items():
        if m["method"] != "alias_exact":
            add("column_renamed_case", "adapt", f"{logical} found as '{m['physical']}' (case differs)", column=logical)
    used = {m["physical"] for m in mapping.values()}
    ignored = {c.lower() for c in contract["known_ignored"]}
    unmapped = [p for p in physical if p not in used and p.lower() not in ignored]
    for logical in unresolved:
        spec = contract["columns"][logical]
        if not spec["required"]:
            sev = "info" if spec.get("expected_from", "0000") > month else "warn"
            add("optional_column_absent", sev, f"{logical} absent; treated as 0 (pass-through, not revenue)", column=logical)
            continue
        prop, evidence = propose_mapping(state, con, contract, baseline, profile, logical, unmapped)
        if prop:
            mapping[logical] = prop
            unmapped.remove(prop["physical"])
            add("column_renamed", "adapt", f"{logical} mapped to '{prop['physical']}' (scale {prop['scale']}) via {prop['method']}",
                column=logical, evidence=evidence)
        else:
            add("required_column_missing", "block", f"required column {logical} missing and no candidate passed the evidence gate",
                column=logical, evidence=evidence)

    # 2. Types. An optional column that is present but entirely null (typed NULL) carries no data:
    #    treat it as absent rather than guessing a type for it.
    for logical in [k for k, m in mapping.items() if not contract["columns"][k]["required"]
                    and profile["columns"][m["physical"]].get("null_rate", 0) >= 1.0]:
        add("optional_column_all_null", "warn",
            f"{logical} ('{mapping[logical]['physical']}') present but 100% null; treated as 0 (pass-through, not revenue)",
            column=logical)
        del mapping[logical]
    for logical, m in mapping.items():
        ok, how = castable(contract["columns"][logical]["type"], profile["columns"][m["physical"]])
        m["cast"] = how
        if not ok:
            add("type_incompatible", "block", f"{logical} ('{m['physical']}'): {how}", column=logical)
        elif how != "native":
            add("type_changed", "adapt", f"{logical} ('{m['physical']}'): {how}", column=logical)

    if any(f["severity"] == "block" for f in findings):
        return _finish(state, contract, mapping, findings)

    # 3. Values against baseline
    meas = measure(con, contract, mapping, month)
    (Path(run_dir) / "drift_measurements.json").write_text(json.dumps(meas, indent=2, default=str))
    if meas["row_count"] < th["min_rows"]:
        add("too_few_rows", "block", f"only {meas['row_count']} rows")
    lo, hi = baseline["row_count"]
    rlo, rhi = th["row_count_ratio_warn"]
    if not (lo * rlo <= meas["row_count"] <= hi * rhi):
        add("row_count_shift", "warn", f"{meas['row_count']:,} rows vs baseline {lo:,}-{hi:,}")
    if meas["in_month_share"] < th["in_month_share_block"]:
        add("out_of_month", "block", f"only {meas['in_month_share']:.1%} of pickups fall in {month}")
    elif meas["in_month_share"] < th["in_month_share_warn"]:
        add("out_of_month", "warn", f"{1-meas['in_month_share']:.2%} of pickups outside {month}; excluded and counted")
    for col, (blo, bhi) in th["mean_ratio_block"].items():
        if col not in mapping:
            continue
        b_lo, b_hi = baseline["means"][col]
        v = meas["means"][col]
        if v is None or not (b_lo * blo <= v <= b_hi * bhi):
            add("value_scale_shift", "block",
                f"mean {col} = {v:.2f} outside allowed band [{b_lo*blo:.2f}, {b_hi*bhi:.2f}] (units or meaning changed?)", column=col)
    for col, rate in meas["null_rates"].items():
        spec = contract["columns"].get(col, {})
        base = baseline["null_rates"].get(col, 0)
        if spec.get("required") and rate > base + th["null_rate_block_required"]:
            add("null_spike", "block", f"{col} null rate {rate:.2%} vs baseline {base:.2%}", column=col)
        elif not spec.get("required") and col in mapping and rate > base + 0.05:
            add("null_spike", "warn", f"pass-through {col} null rate {rate:.2%} vs baseline {base:.2%}", column=col)
    if meas["unknown_payment_share"] > 0:
        unknown = {k: v for k, v in meas["payment_counts"].items() if k != "None" and int(float(k)) not in contract["payment_types"]}
        sev = "block" if meas["unknown_payment_share"] > th["unknown_payment_share_block"] else "warn"
        add("unknown_payment_codes", sev, f"payment codes not in contract: {unknown} ({meas['unknown_payment_share']:.3%} of rows)")
    if meas["unknown_zone_share"] > th["unknown_zone_share_block"]:
        add("unknown_zones", "block", f"{meas['unknown_zone_share']:.2%} of pickup zones not in lookup")
    elif meas["unknown_zone_share"] > 0:
        add("unknown_zones", "warn", f"{meas['unknown_zone_share']:.3%} of pickup zones not in lookup")

    # 4. New columns and the total_amount identity
    tol = th["recon_mismatch_share_block"]
    base_recon = baseline["recon_mismatch_share"][1]
    for p in unmapped:
        add("new_column", "info", f"new column '{p}' ({physical[p]}) not in contract", column=p)
    new_numeric = [p for p in unmapped if profile["columns"][p]["family"] in ("integer", "float")]
    in_total = []
    for p in new_numeric:
        # Does this column take part in total_amount? (Adding it must reconcile rows where it is non-zero.)
        with_p = recon_share_with(con, contract, mapping, [p])
        if with_p < meas["recon_mismatch_share"] - 0.001:
            in_total.append(p)
    if in_total:
        shifts = {k: meas["means"][k] / ((baseline["means"][k][0] + baseline["means"][k][1]) / 2) - 1
                  for k in contract["revenue"]["components"] if meas["means"].get(k) is not None}
        moved = {k: round(v, 3) for k, v in shifts.items() if abs(v) > th["new_column_shift_block"]}
        if moved:
            add("revenue_split_suspected", "block",
                f"new column(s) {in_total} are part of total_amount AND revenue components moved {moved} vs baseline: "
                f"money may have moved out of revenue columns; a human must classify {in_total}", columns=in_total, shifts=moved)
        else:
            add("new_fee_component", "warn",
                f"new column(s) {in_total} are part of total_amount; revenue components unchanged vs baseline "
                f"(shifts { {k: round(v, 3) for k, v in shifts.items()} }), so treated as a new pass-through charge. "
                f"By the contract's A/B rule unitemized money never becomes revenue.", columns=in_total)
    elif meas["recon_mismatch_share"] > base_recon + tol:
        add("total_identity_broken", "block",
            f"total_amount no longer reconciles to its components for {meas['recon_mismatch_share']:.1%} of rows "
            f"(baseline <= {base_recon:.1%}); cannot tell what revenue means in this file")
    adj_base = baseline.get("revenue_adjustment_share", [0, 0])[1]
    adj = meas["revenue_adjustment_share"] or 0
    if adj > adj_base + th["revenue_adjustment_share_warn"]:
        add("reconciliation_adjustment_high", "warn",
            f"{adj:.2%} of component revenue removed by the A/B reconciliation (baseline <= {adj_base:.2%})")
    return _finish(state, contract, mapping, findings)


def _finish(state, contract, mapping, findings):
    blocked = [f for f in findings if f["severity"] == "block"]
    decision = "refuse" if blocked else "proceed"
    lineage = {"mapping": mapping, "findings": findings, "decision": decision,
               "contract_version": contract["version"]}
    path = Path(state["run_dir"]) / "lineage.json"
    path.write_text(json.dumps(lineage, indent=2, default=str))
    counts = {s: sum(f["severity"] == s for f in findings) for s in ("info", "adapt", "warn", "block")}
    log(state["run_dir"], "drift", "decision", decision=decision, counts=counts,
        blocking=[f["summary"] for f in blocked])
    upd = {"lineage_path": str(path), "drift_decision": decision, "mapping": mapping}
    if blocked:
        upd.update(status="refused", reason="; ".join(f["summary"] for f in blocked))
    return upd
