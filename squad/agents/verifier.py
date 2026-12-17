"""Verifier: independent acceptance gate.

Sees ONLY: the staged output, the builder's claimed exclusion counts, the declared column
mapping (lineage), the contract, the baseline and the raw files. It never sees the builder's SQL
or any agent's reasoning, imports nothing from the other agents, and recomputes every number with
a different engine (PyArrow compute, not DuckDB SQL). It re-checks the evidence for any mapping
that is not a plain contract alias rather than trusting drift triage.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from .. import config
from ..trace import log


def _bounds(month: str):
    y, m = map(int, month.split("-"))
    return dt.datetime(y, m, 1), dt.datetime(y + (m == 12), m % 12 + 1, 1)


def _col(table, contract, mapping, logical, n):
    typ = contract["columns"][logical]["type"]
    m = mapping.get(logical)
    if m is None:
        return pa.array([0.0] * n, pa.float64()) if typ == "money" else pa.nulls(n)
    a = table[m["physical"]].combine_chunks()
    if typ == "timestamp":
        return pc.cast(a, pa.timestamp("us"))
    if typ == "integer":
        return pc.cast(pc.cast(a, pa.float64()), pa.int64(), safe=False)
    a = pc.cast(a, pa.float64())
    return pc.multiply(a, m.get("scale", 1)) if m.get("scale", 1) != 1 else a


def recompute(source: str, lookup: str, contract: dict, mapping: dict, month: str) -> dict:
    phys = sorted({m["physical"] for m in mapping.values()})
    t = pq.read_table(source, columns=phys)
    n = t.num_rows
    c = {k: _col(t, contract, mapping, k, n) for k in contract["columns"]}
    start, end = _bounds(month)
    ts = c["pickup_ts"]
    in_month = pc.and_(pc.greater_equal(ts, pa.scalar(start, pa.timestamp("us"))),
                       pc.less(ts, pa.scalar(end, pa.timestamp("us"))))
    in_month = pc.fill_null(in_month, False)
    key_ok = pc.and_(pc.is_valid(c["pickup_zone_id"]), pc.is_valid(c["payment_type"]))
    rev_ok = pc.and_(pc.and_(pc.is_valid(c["fare_amount"]), pc.is_valid(c["extra"])), pc.is_valid(c["tip_amount"]))
    excl = {"outside_month": int(pc.sum(pc.invert(in_month)).as_py() or 0)}
    excl["null_key"] = int(pc.sum(pc.and_(in_month, pc.invert(key_ok))).as_py() or 0)
    excl["null_revenue"] = int(pc.sum(pc.and_(pc.and_(in_month, key_ok), pc.invert(rev_ok))).as_py() or 0)
    inc = pc.and_(pc.and_(in_month, key_ok), rev_ok)
    # Contract revenue, implemented independently: A = components, B = total - pass-through,
    # revenue = A if |A| <= |B| (or total missing) else B.
    z0 = lambda k: pc.fill_null(c[k], 0.0)
    a = pc.add(pc.add(z0("fare_amount"), z0("extra")), z0("tip_amount"))
    pt = z0(contract["revenue"]["excluded_pass_through"][0])
    for k in contract["revenue"]["excluded_pass_through"][1:]:
        pt = pc.add(pt, z0(k))
    b = pc.subtract(c["total_amount"], pt)
    use_a = pc.fill_null(pc.less_equal(pc.abs(a), pc.abs(b)), True)
    rev = pc.if_else(use_a, a, b)
    tbl = pa.table({"z": c["pickup_zone_id"], "p": c["payment_type"], "rev": rev, "a": a,
                    "tot": pc.fill_null(c["total_amount"], 0.0)}).filter(inc)
    g = tbl.group_by(["z", "p"]).aggregate([("rev", "sum"), ("rev", "count"), ("tot", "sum")])
    cells = {(r["z"], r["p"]): (r["rev_sum"], r["rev_count"], r["tot_sum"]) for r in g.to_pylist()}
    zones = {}
    with open(lookup) as f:
        for r in csv.DictReader(f):
            zones.setdefault(int(r["LocationID"]), (r["Borough"], r["Zone"]))
    return {"rows": n, "included": tbl.num_rows, "exclusions": excl, "cells": cells, "zones": zones,
            "revenue": float(pc.sum(tbl["rev"]).as_py() or 0.0), "components": float(pc.sum(tbl["a"]).as_py() or 0.0),
            "total_amount": float(pc.sum(tbl["tot"]).as_py() or 0.0)}


def _mapping_evidence(source, contract, baseline, mapping, month) -> list[dict]:
    """Re-prove any mapping that is not a contract alias, independently of drift triage."""
    out = []
    for logical, m in mapping.items():
        aliases = [a.lower() for a in contract["columns"][logical]["aliases"]]
        if m["physical"].lower() in aliases and m.get("scale", 1) == 1:
            continue
        t = pq.read_table(source, columns=[m["physical"]])
        a = _col(t, contract, {logical: m}, logical, t.num_rows)
        typ = contract["columns"][logical]["type"]
        ok, detail = False, {}
        if typ == "money":
            mean = pc.mean(a).as_py()
            lo, hi = baseline["means"][logical]
            ok = mean is not None and lo * 0.9 <= mean <= hi * 1.1
            detail = {"mean": mean, "baseline": [lo, hi]}
        elif logical == "pickup_zone_id":
            vals = pc.unique(a).to_pylist()
            ok = len(vals) >= 100 and all(v is None or 1 <= v <= 265 for v in vals)
            detail = {"distinct": len(vals)}
        elif logical == "payment_type":
            vals = [v for v in pc.unique(a).to_pylist() if v is not None]
            ok = set(vals) <= set(contract["payment_types"]) | {None} and len(vals) >= 2
            detail = {"codes": vals}
        elif typ == "timestamp":
            start, end = _bounds(month)
            share = pc.mean(pc.cast(pc.and_(pc.greater_equal(a, pa.scalar(start, pa.timestamp("us"))),
                                            pc.less(a, pa.scalar(end, pa.timestamp("us")))), pa.float64())).as_py()
            ok, detail = share is not None and share >= 0.9, {"in_month_share": share}
        out.append({"logical": logical, "physical": m["physical"], "scale": m.get("scale", 1), "pass": ok, **detail})
    return out


def run(state: dict) -> dict:
    run_dir, month, attempt = state["run_dir"], state["month"], state["attempt"]
    contract = yaml.safe_load(config.CONTRACT_PATH.read_text())
    baseline = json.loads(config.BASELINE_PATH.read_text())
    lineage = json.loads(Path(state["lineage_path"]).read_text())
    mapping = lineage["mapping"]
    claimed_excl = json.loads(Path(state["exclusions_path"]).read_text())
    tol = contract["verification"]["money_abs_tolerance"]

    with open(state["staging_csv"]) as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        out_rows = list(reader)

    checks: list[dict] = []

    def check(name, ok, hard=True, **ev):
        checks.append({"check": name, "pass": bool(ok), "hard": hard, **ev})

    # 1. Shape against the contract
    check("output_columns_match_contract", header == contract["output"]["columns"], expected=contract["output"]["columns"], actual=header)
    if header != contract["output"]["columns"]:
        return _verdict(state, checks)
    nulls = sum(1 for r in out_rows for k in ("pickup_zone_id", "payment_type", "trips", "revenue") if r[k] in ("", None))
    check("no_null_keys_or_measures", nulls == 0, null_cells=nulls)
    keys = [(int(r["pickup_zone_id"]), int(r["payment_type"])) for r in out_rows]
    check("unique_grain", len(keys) == len(set(keys)), rows=len(keys), distinct=len(set(keys)))

    # 2. Independent recomputation from raw
    mev = _mapping_evidence(state["source_path"], contract, baseline, mapping, month)
    check("declared_mapping_reproven", all(m["pass"] for m in mev), evidence=mev)
    ind = recompute(state["source_path"], state["lookup_path"], contract, mapping, month)
    out_trips = sum(int(r["trips"]) for r in out_rows)
    excl_total = sum(ind["exclusions"].values())
    check("row_conservation", out_trips + excl_total == ind["rows"],
          raw_rows=ind["rows"], output_trips=out_trips, independent_exclusions=ind["exclusions"])
    claimed = {k: v for k, v in claimed_excl.items() if k != "included"}
    check("exclusions_match_builder_claim", all(claimed.get(k, 0) == v for k, v in ind["exclusions"].items()),
          builder_claim=claimed, independent=ind["exclusions"])

    out_rev = sum(float(r["revenue"]) for r in out_rows)
    gt_tol = tol * max(1, len(out_rows)) / 2 + tol
    check("grand_total_revenue", abs(out_rev - ind["revenue"]) <= gt_tol,
          output=round(out_rev, 2), independent=round(ind["revenue"], 2), delta=round(out_rev - ind["revenue"], 2), tolerance=round(gt_tol, 2))
    out_tot = sum(float(r["total_amount"]) for r in out_rows)
    check("grand_total_amount_reconciles", abs(out_tot - ind["total_amount"]) <= gt_tol,
          output=round(out_tot, 2), independent=round(ind["total_amount"], 2), delta=round(out_tot - ind["total_amount"], 2))

    bad_cells, missing, extra = [], [], []
    out_map = {k: r for k, r in zip(keys, out_rows)}
    for k, (rv, cnt, _) in ind["cells"].items():
        r = out_map.get(k)
        if r is None:
            missing.append(list(k))
        elif int(r["trips"]) != cnt or abs(float(r["revenue"]) - round(rv, 2)) > tol + 1e-9:
            bad_cells.append({"cell": list(k), "trips": [int(r["trips"]), cnt], "revenue": [float(r["revenue"]), round(rv, 2)]})
    extra = [list(k) for k in out_map if k not in ind["cells"]]
    check("every_cell_matches", not (bad_cells or missing or extra),
          mismatched=len(bad_cells), missing=len(missing), unexpected=len(extra), examples=(bad_cells or missing or extra)[:5])

    pt_out, pt_ind = {}, {}
    for (z, p), r in out_map.items():
        pt_out[p] = round(pt_out.get(p, 0) + float(r["revenue"]), 2)
    for (z, p), (rv, _, _) in ind["cells"].items():
        pt_ind[p] = round(pt_ind.get(p, 0) + rv, 2)
    check("payment_type_totals", all(abs(pt_out.get(p, 0) - v) <= gt_tol for p, v in pt_ind.items()),
          output=pt_out, independent=pt_ind)

    comp_bad = sum(1 for r in out_rows if abs(float(r["revenue"]) - (float(r["fare_amount"]) + float(r["extra"])
                                                + float(r["tip_amount"]) + float(r["reconciliation_adj"]))) > 0.03)
    check("revenue_decomposes_into_components", comp_bad == 0, definition=contract["revenue"]["definition"], violating_rows=comp_bad)
    adj = sum(float(r["reconciliation_adj"]) for r in out_rows)
    comp = sum(float(r["fare_amount"]) + float(r["extra"]) + float(r["tip_amount"]) for r in out_rows)
    adj_share = abs(adj) / comp if comp else 1
    check("reconciliation_adjustment_bounded", adj_share <= contract["verification"]["max_reconciliation_adj_share"] and adj <= 0.01,
          adj=round(adj, 2), share=round(adj_share, 4), max=contract["verification"]["max_reconciliation_adj_share"])
    check("components_match_raw", abs(comp - ind["components"]) <= gt_tol, delta=round(comp - ind["components"], 2))

    # 3. Domains
    lbl_bad = [k for k, r in out_map.items()
               if k[0] in ind["zones"] and (r["borough"], r["zone"]) != ind["zones"][k[0]]]
    unknown_z = sorted({k[0] for k in out_map if k[0] not in ind["zones"]})
    check("zone_labels_match_lookup", not lbl_bad, mislabelled=len(lbl_bad))
    check("zones_in_lookup", not unknown_z, hard=False, unknown=unknown_z[:10])
    codes = sorted({k[1] for k in out_map})
    unknown_codes = [c for c in codes if c not in contract["payment_types"]]
    drift_warned = any(f["id"] == "unknown_payment_codes" for f in lineage["findings"])
    check("payment_codes_known_or_declared", not unknown_codes or drift_warned, codes=codes, unknown=unknown_codes)

    # 4. Plausibility (would a finance reviewer raise an eyebrow?)
    rpt = out_rev / out_trips if out_trips else 0
    lo, hi = contract["verification"]["plausibility_revenue_per_trip"]
    check("revenue_per_trip_plausible", lo <= rpt <= hi, value=round(rpt, 2), band=[lo, hi])
    blo, bhi = baseline["row_count"]
    check("trip_volume_vs_baseline", 0.5 * blo <= out_trips <= 1.6 * bhi, hard=False, trips=out_trips, baseline=[blo, bhi])
    return _verdict(state, checks, ind)


def _verdict(state, checks, ind=None):
    failures = [c for c in checks if c["hard"] and not c["pass"]]
    verdict = "accept" if not failures else "reject"
    path = Path(state["run_dir"]) / f"verification_attempt_{state['attempt']}.json"
    path.write_text(json.dumps({"verdict": verdict, "attempt": state["attempt"], "checks": checks}, indent=2, default=str))
    log(state["run_dir"], "verifier", "verdict", decision=verdict, attempt=state["attempt"],
        passed=sum(c["pass"] for c in checks), total=len(checks), failed=[c["check"] for c in failures])
    # The builder gets what failed and by how much - never the verifier's expected values or method,
    # so it cannot fit the answer; it has to find the defect.
    feedback = [{k: v for k, v in c.items() if k in ("check", "delta", "mismatched", "missing", "unexpected",
                                                       "raw_rows", "output_trips", "builder_claim",
                                                       "expected", "actual", "violating_rows")} for c in failures]
    return {"verdict": verdict, "verification_path": str(path), "verifier_failures": feedback}
