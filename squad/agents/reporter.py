"""Publisher and refuser. Only an accepted verdict reaches publish; everything else refuses.

A refusal is a first-class output: it says what was found, why no number was shipped,
and the exact decision a human has to make.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

from .. import config
from ..trace import log


def _out_dir(state) -> Path:
    d = config.OUTPUTS_DIR / state["label"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def publish(state: dict) -> dict:
    d = _out_dir(state)
    (d / "REFUSED.md").unlink(missing_ok=True)
    shutil.copy(state["staging_csv"], d / "revenue_by_zone_payment.csv")
    shutil.copy(state["verification_path"], d / "verification_evidence.json")
    shutil.copy(state["lineage_path"], d / "lineage.json")
    shutil.copy(state["exclusions_path"], d / "exclusions.json")
    rows = list(csv.DictReader(open(d / "revenue_by_zone_payment.csv")))
    lineage = json.loads(Path(state["lineage_path"]).read_text())
    ver = json.loads(Path(state["verification_path"]).read_text())
    excl = json.loads(Path(state["exclusions_path"]).read_text())
    trips = sum(int(r["trips"]) for r in rows)
    rev = sum(float(r["revenue"]) for r in rows)
    by_pt, by_boro = {}, {}
    for r in rows:
        by_pt.setdefault(r["payment_label"], [0, 0.0])
        by_pt[r["payment_label"]][0] += int(r["trips"]); by_pt[r["payment_label"]][1] += float(r["revenue"])
        by_boro.setdefault(r["borough"] or "(unknown)", 0.0)
        by_boro[r["borough"] or "(unknown)"] += float(r["revenue"])
    warns = [f for f in lineage["findings"] if f["severity"] in ("warn", "adapt")]
    md = [f"# Revenue summary - {state['month']}", "",
          f"**Status:** VERIFIED ({sum(c['pass'] for c in ver['checks'])}/{len(ver['checks'])} checks passed, attempt {state['attempt']})", "",
          "**Revenue definition:** operator revenue = fare + extra + tip, reconciled against total_amount minus "
          "pass-through charges (per trip, the smaller-magnitude reading wins, so double-reported or unitemized "
          "surcharges never count). Taxes, tolls and congestion/airport/CBD fees excluded; refunds netted; "
          "cash tips are not recorded by TLC.", "",
          f"- Reconciliation adjustment applied: ${sum(float(r['reconciliation_adj']) for r in rows):,.2f} "
          "(surcharges that vendors also report inside `extra`).",
          f"- Trips included: **{trips:,}**  |  Revenue: **${rev:,.2f}**  |  Revenue/trip: ${rev/max(trips,1):.2f}",
          f"- Rows excluded (counted, not dropped silently): {', '.join(f'{k}={v:,}' for k, v in excl.items() if k != 'included')}", "",
          "## By payment type", "", "| payment type | trips | revenue |", "|---|---:|---:|"]
    md += [f"| {k} | {v[0]:,} | ${v[1]:,.2f} |" for k, v in sorted(by_pt.items(), key=lambda x: -x[1][1])]
    md += ["", "## By pickup borough", "", "| borough | revenue |", "|---|---:|"]
    md += [f"| {k} | ${v:,.2f} |" for k, v in sorted(by_boro.items(), key=lambda x: -x[1])]
    md += ["", "## Caveats shipped with this number", ""]
    md += [f"- [{f['severity']}] {f['summary']}" for f in warns] or ["- none"]
    md += ["", "Full table: `revenue_by_zone_payment.csv`. Evidence: `verification_evidence.json`. "
           "Column mapping and drift findings: `lineage.json`."]
    (d / "summary.md").write_text("\n".join(md) + "\n")
    log(state["run_dir"], "publisher", "published", summary=f"{d.relative_to(config.ROOT)} trips={trips:,} revenue=${rev:,.2f}")
    return {"status": "published", "output_dir": str(d)}


def refuse(state: dict) -> dict:
    d = _out_dir(state)
    for f in ("revenue_by_zone_payment.csv", "summary.md", "verification_evidence.json"):
        (d / f).unlink(missing_ok=True)  # never leave a stale number next to a refusal
    escalated = state.get("verdict") == "reject"
    kind = "ESCALATED" if escalated else "REFUSED"
    reason = state.get("reason") or "verifier rejected the output after bounded repair attempts"
    md = [f"# {kind} - no revenue number shipped for {state['month']}", "", f"**Reason:** {reason}", ""]
    if state.get("lineage_path") and Path(state["lineage_path"]).exists():
        lineage = json.loads(Path(state["lineage_path"]).read_text())
        md += ["## Drift findings", ""] + [f"- [{f['severity']}] {f['summary']}" for f in lineage["findings"]] + [""]
    if escalated and state.get("verification_path"):
        ver = json.loads(Path(state["verification_path"]).read_text())
        md += ["## Verifier failures (last attempt)", ""]
        md += [f"- {c['check']}: {json.dumps({k: v for k, v in c.items() if k not in ('check', 'pass', 'hard')}, default=str)[:300]}"
               for c in ver["checks"] if c["hard"] and not c["pass"]] + [""]
    md += ["## Decision needed from a human", ""]
    if escalated:
        md.append(f"- The builder could not produce a table the verifier accepts in {state.get('attempt')} attempts. "
                  "Inspect the staged attempts and the verifier evidence in the run directory.")
    else:
        md.append("- Confirm what the changed column(s) mean, then update `squad/contract.yaml` "
                  "(aliases, payment codes or thresholds) and re-run. The squad will not guess.")
    md += ["", f"Run directory: `{Path(state['run_dir']).relative_to(config.ROOT)}`"]
    (d / "REFUSED.md").write_text("\n".join(md) + "\n")
    log(state["run_dir"], "orchestrator", kind.lower(), summary=reason[:300])
    return {"status": "escalated" if escalated else "refused", "output_dir": str(d), "reason": reason}
