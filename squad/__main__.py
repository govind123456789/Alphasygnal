"""CLI.

  python -m squad run 2025-03                      # the one command
  python -m squad run 2025-01 --simulate rename    # inject a drift scenario
  python -m squad run 2024-01 --fault builder-once # prove the verifier + repair loop
  python -m squad baseline 2024-01 2025-01         # (re)build the reference profile
Exit codes: 0 published, 2 refused, 3 escalated, 4 source unavailable, 5 already running.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import re
import shutil
import sys
import urllib.error

from . import config, simulate, tools
from .trace import log, render_markdown


def cmd_run(a) -> int:
    from .graph import build_graph, checkpointer

    print(f"Fetching data for {a.month} ...", flush=True)
    try:
        lookup = tools.zone_file()
        source = tools.trip_file(a.month)
    except (urllib.error.URLError, OSError) as e:
        return _source_unavailable(a.month, e)
    label = a.month
    if a.simulate:
        source = simulate.make(source, a.month, a.simulate)
        label += f"__{a.simulate}"
    if a.fault:
        label += f"__fault-{a.fault}"
    run_id = f"{label}-{tools.file_fingerprint(source)}"
    run_dir = config.RUNS_DIR / run_id
    print(f"Run dir: {run_dir}", flush=True)
    cfg = {"configurable": {"thread_id": run_id}, "recursion_limit": config.RECURSION_LIMIT}
    lock = _lock(run_id)
    if lock is None:
        print(f"Another process is already running {run_id}; not starting a second copy.")
        return 5
    saver = checkpointer()
    if a.fresh:
        saver.delete_thread(run_id)
        shutil.rmtree(run_dir, ignore_errors=True)
    graph = build_graph(saver)
    snap = graph.get_state(cfg)
    if snap.values and not snap.next:
        print(f"Run {run_id} already finished with status '{snap.values.get('status')}'. Use --fresh to re-run.")
        return _exit(snap.values)
    if snap.next:
        log(str(run_dir), "orchestrator", "resumed",
            summary=f"resuming from checkpoint; already done: {snap.values.get('completed')}; next: {list(snap.next)}")
        final = graph.invoke(None, cfg, durability="sync")
    else:
        run_dir.mkdir(parents=True, exist_ok=True)
        log(str(run_dir), "orchestrator", "run_start", summary=f"month={a.month} source={source.name}",
            simulate=a.simulate and simulate.SCENARIOS[a.simulate][0], fault=a.fault,
            budgets={"max_steps": config.MAX_STEPS, "max_repairs": config.MAX_REPAIR_ATTEMPTS,
                     "max_llm_calls": config.MAX_LLM_CALLS, "max_llm_usd": config.MAX_LLM_USD},
            llm="on" if __import__("squad.llm", fromlist=["available"]).available() else "off (deterministic path)")
        final = graph.invoke({"run_id": run_id, "label": label, "month": a.month, "source_path": str(source),
                              "lookup_path": str(lookup), "run_dir": str(run_dir), "fault": a.fault or "",
                              "steps": 0, "llm_calls": 0, "llm_usd": 0.0, "completed": []}, cfg, durability="sync")
    log(str(run_dir), "orchestrator", "run_end", summary=f"status={final.get('status')}",
        steps=final.get("steps"), llm_calls=final.get("llm_calls"), llm_usd=final.get("llm_usd"))
    render_markdown(str(run_dir))
    print(f"\nStatus: {final.get('status', '?').upper()}  ->  {final.get('output_dir')}\nTrace: {run_dir}/trace.md")
    return _exit(final)


def _lock(run_id: str):
    """One live process per run id (the hosted UI can get two clicks for the same month)."""
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(config.STATE_DIR / f"{run_id}.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    return fh  # held until the process exits


def _source_unavailable(month: str, err: Exception) -> int:
    """No file -> no number. Said plainly, in the same place a refusal would be."""
    d = config.OUTPUTS_DIR / month
    d.mkdir(parents=True, exist_ok=True)
    for f in ("revenue_by_zone_payment.csv", "summary.md", "verification_evidence.json"):
        (d / f).unlink(missing_ok=True)
    reason = (f"The TLC trip file for {month} could not be downloaded ({err}). "
              "It may not be published yet (TLC publishes with a ~2 month lag) or the network blocked it.")
    (d / "REFUSED.md").write_text(f"# REFUSED - no revenue number shipped for {month}\n\n**Reason:** {reason}\n\n"
                                  "## Decision needed from a human\n\n- Check the month and that "
                                  f"{config.TRIP_URL.format(month=month)} is reachable, then re-run.\n")
    print(f"\nStatus: SOURCE UNAVAILABLE  ->  {d}\n{reason}")
    return 4


def _month(value: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise argparse.ArgumentTypeError("month must look like 2025-03")
    return value


def _exit(state) -> int:
    return {"published": 0, "refused": 2, "escalated": 3}.get(state.get("status"), 1)


def cmd_baseline(a) -> int:
    """Reference profile from months a human has approved. Drift is measured against it."""
    from .agents import drift

    contract = drift.load_contract()
    lookup = tools.zone_file()
    ms = []
    for month in a.months:
        con = tools.connect(tools.trip_file(month), lookup)
        physical = dict(tools.describe(con))
        mapping, unresolved = drift.resolve_aliases(contract, physical)
        req = [u for u in unresolved if contract["columns"][u]["required"]]
        if req:
            print(f"{month}: required columns unresolved {req}; not a valid baseline month")
            return 1
        m = drift.measure(con, contract, mapping, month)
        m["month"], m["unresolved_optional"] = month, unresolved
        ms.append(m)
        print(f"{month}: rows={m['row_count']:,} recon_mismatch={m['recon_mismatch_share']:.3%} "
              f"means={ {k: round(v, 2) for k, v in m['means'].items() if v is not None} }")

    def rng(vals):
        vals = [v for v in vals if v is not None]
        return [min(vals), max(vals)]

    base = {"months": a.months,
            "row_count": rng(m["row_count"] for m in ms),
            "means": {k: rng(m["means"][k] for m in ms) for k in ms[0]["means"]
                      if any(m["means"][k] for m in ms)},
            "null_rates": {k: max(m["null_rates"][k] for m in ms) for k in ms[0]["null_rates"]},
            "recon_mismatch_share": rng(m["recon_mismatch_share"] for m in ms),
            "neg_revenue_share": rng(m["neg_revenue_share"] for m in ms),
            "revenue_adjustment_share": rng(m["revenue_adjustment_share"] for m in ms),
            "in_month_share": rng(m["in_month_share"] for m in ms),
            "per_month": ms}
    config.BASELINE_PATH.write_text(json.dumps(base, indent=2, default=str))
    print(f"wrote {config.BASELINE_PATH.relative_to(config.ROOT)}")
    return 0


def cmd_reset(a) -> int:
    shutil.rmtree(config.STATE_DIR, ignore_errors=True)
    print("checkpoints cleared")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="squad")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="produce the verified revenue summary for a month (YYYY-MM)")
    r.add_argument("month", type=_month)
    r.add_argument("--simulate", choices=sorted(simulate.SCENARIOS), help="inject a source-drift scenario")
    r.add_argument("--fault", choices=["builder-once", "builder-always"], help="inject a builder bug")
    r.add_argument("--fresh", action="store_true", help="discard this run's checkpoint and trace and start over")
    b = sub.add_parser("baseline", help="build baseline.json from approved months")
    b.add_argument("months", nargs="+", type=_month)
    sub.add_parser("reset", help="delete all checkpoints")
    a = p.parse_args(argv)
    return {"run": cmd_run, "baseline": cmd_baseline, "reset": cmd_reset}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
