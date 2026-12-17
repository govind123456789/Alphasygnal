"""Operator console for the revenue squad.

    streamlit run ui/app.py

Starts runs through the same CLI the evaluators use (`python -m squad run ...`), streams the
agents' trace live, and shows what was published or refused, the verifier's evidence and the
drift findings. The UI never computes a number itself.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from squad import simulate  # noqa: E402

RUNS, OUTPUTS = ROOT / "runs", ROOT / "outputs"
NODES = ["profiler", "drift", "builder", "verifier", "publish", "refuse"]

st.set_page_config(page_title="Revenue squad", layout="wide")
st.title("Monthly revenue squad")
st.caption("Profiler → Drift triage → Builder ⇄ Verifier → Publish | Refuse.  Nothing ships unless the verifier reproduces it.")


# ------------------------------------------------------------------ helpers
def read_trace(run_dir: Path) -> list[dict]:
    p = run_dir / "trace.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def pipeline_status(events: list[dict]) -> dict[str, str]:
    status = {n: "pending" for n in NODES}
    started = [e["event"].split(":", 1)[1] for e in events if e["event"].startswith("start:")]
    for n in started:
        status[n] = "done"
    if started and not any(e["event"] == "run_end" for e in events):
        status[started[-1]] = "running"
    for e in events:
        if e["event"] == "verdict" and e.get("decision") == "reject":
            status["verifier"] = "rejected"
    return status


ICON = {"pending": "⚪", "running": "🔵", "done": "🟢", "rejected": "🟠"}


def render_pipeline(slot, events):
    s = pipeline_status(events)
    end = next((e for e in reversed(events) if e["event"] == "run_end"), None)
    cols = slot.columns(len(NODES))
    for c, n in zip(cols, NODES):
        icon = ICON[s[n]]
        if n == "refuse" and s[n] == "done":
            icon = "🔴"
        attempts = sum(1 for e in events if e["event"] == "start:builder") if n == "builder" else 0
        c.metric(n, icon, f"{attempts} attempts" if attempts > 1 else None, delta_color="off")
    return end


def run_label(run_dir: Path) -> str:
    events = read_trace(run_dir)
    end = next((e for e in reversed(events) if e["event"] == "run_end"), None)
    status = end["summary"].replace("status=", "") if end else "incomplete"
    return f"{run_dir.name}  [{status}]"


def label_of(run_id: str) -> str:
    return re.sub(r"-[0-9a-f]{10}$", "", run_id)


# ------------------------------------------------------------------ read-only mode for reviewers
def _setting(name: str) -> str:
    """Streamlit secret first (hosted app), then environment variable (local)."""
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file locally
        pass
    return os.environ.get(name, "")


READ_ONLY = _setting("READ_ONLY").strip().lower() in ("1", "true", "yes")
ADMIN_PASSWORD = _setting("ADMIN_PASSWORD")
if READ_ONLY and ADMIN_PASSWORD and not st.session_state.get("unlocked"):
    with st.sidebar:
        st.header("Reviewer view")
        st.caption("This deployment is read-only: browse the committed runs below.")
        with st.expander("Owner unlock"):
            pw = st.text_input("Password", type="password")
            if pw and hmac.compare_digest(pw, ADMIN_PASSWORD):
                st.session_state["unlocked"] = True
                st.rerun()
            elif pw:
                st.error("Wrong password")
can_run = not READ_ONLY or st.session_state.get("unlocked", False)
if READ_ONLY and not ADMIN_PASSWORD:
    with st.sidebar:
        st.header("Reviewer view")
        st.caption("This deployment is read-only: browse the committed runs below.")
if not can_run:
    st.info("Read-only reviewer view. Pick a committed run under **Inspect a run**: clean passes, drift handled, "
            "refusals, a repair loop and an escalation. To run the squad yourself: `python -m squad run 2025-03` "
            "(see the README).")

# ------------------------------------------------------------------ sidebar: start a run
go = False
if can_run:
    with st.sidebar:
        st.header("Start a run")
        month = st.text_input("Month (YYYY-MM)", "2025-01")
        scenario = st.selectbox("Drift scenario", ["(none)"] + sorted(simulate.SCENARIOS),
                                help="Rewrites the real month to simulate an upstream change.")
        if scenario != "(none)":
            st.caption(simulate.SCENARIOS[scenario][0])
        fault = st.selectbox("Builder fault", ["(none)", "builder-once", "builder-always"],
                             help="builder-once: verifier rejects, builder repairs. builder-always: escalates.")
        kill_at = st.selectbox("Kill process before", ["(never)", "profiler", "drift", "builder", "verifier"],
                               help="Simulates a crash. Run again without it to resume from the checkpoint.")
        fresh = st.checkbox("Fresh (discard checkpoint)", value=False)
        go = st.button("Run squad", type="primary", use_container_width=True)
        st.divider()
        st.caption("LLM: " + ("on" if os.environ.get("ANTHROPIC_API_KEY") else "off (deterministic path)"))

# ------------------------------------------------------------------ run it
if go and can_run:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        st.error("Month must look like 2025-03")
        st.stop()
    cmd = [sys.executable, "-m", "squad", "run", month]
    if scenario != "(none)":
        cmd += ["--simulate", scenario]
    if fault != "(none)":
        cmd += ["--fault", fault]
    if fresh:
        cmd.append("--fresh")
    env = dict(os.environ)
    env.pop("SQUAD_KILL_AT", None)
    if kill_at != "(never)":
        env["SQUAD_KILL_AT"] = kill_at
    st.subheader("Live run")
    st.code("python " + " ".join(cmd[1:]) + (f"   (SQUAD_KILL_AT={kill_at})" if kill_at != "(never)" else ""), language="bash")
    pipe_slot, log_slot = st.container(), st.empty()
    lines: list[str] = []
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    run_dir = None
    for line in proc.stdout:
        lines.append(line.rstrip())
        log_slot.code("\n".join(lines[-40:]))
        m = re.search(r"Run dir: (\S+)", line)
        if m:
            run_dir = Path(m.group(1))
    code = proc.wait()
    if run_dir:
        render_pipeline(pipe_slot, read_trace(run_dir))
        st.session_state["selected_run"] = run_dir.name
    msg = {0: ("success", "PUBLISHED - verified output shipped"), 2: ("error", "REFUSED - no number shipped"),
           3: ("warning", "ESCALATED - verifier kept rejecting"), 137: ("warning", "KILLED - run again (untick Kill) to resume")}
    kind, text = msg.get(code, ("info", f"exit code {code}"))
    getattr(st, kind)(text)

# ------------------------------------------------------------------ inspect a run
st.divider()
st.subheader("Inspect a run")
runs = sorted([p for p in RUNS.glob("*") if (p / "trace.jsonl").exists()],
              key=lambda p: (p / "trace.jsonl").stat().st_mtime, reverse=True)
if not runs:
    st.info("No runs yet. Start one from the sidebar.")
    st.stop()
names = [p.name for p in runs]
default = names.index(st.session_state["selected_run"]) if st.session_state.get("selected_run") in names else 0
choice = st.selectbox("Run", names, index=default, format_func=lambda n: run_label(RUNS / n))
run_dir = RUNS / choice
events = read_trace(run_dir)
end = render_pipeline(st.container(), events)
out_dir = OUTPUTS / label_of(choice)

tabs = st.tabs(["Result", "Revenue table", "Verifier evidence", "Drift findings", "Trace"])

with tabs[0]:
    if (out_dir / "REFUSED.md").exists():
        st.error("No number shipped")
        st.markdown((out_dir / "REFUSED.md").read_text())
    elif (out_dir / "summary.md").exists():
        st.markdown((out_dir / "summary.md").read_text())
    else:
        st.info("Run not finished (killed?). Run the same settings again to resume.")

with tabs[1]:
    csv_path = out_dir / "revenue_by_zone_payment.csv"
    if csv_path.exists():
        df = pd.read_csv(csv_path)
        c1, c2, c3 = st.columns(3)
        c1.metric("Trips", f"{df.trips.sum():,}")
        c2.metric("Revenue", f"${df.revenue.sum():,.2f}")
        adj = df.reconciliation_adj.sum()
        c3.metric("Reconciliation adj.", f"{'-' if adj < 0 else ''}${abs(adj):,.2f}")
        f1, f2 = st.columns(2)
        boros = f1.multiselect("Borough", sorted(df.borough.dropna().unique()))
        pays = f2.multiselect("Payment type", sorted(df.payment_label.unique()))
        mask = pd.Series(True, index=df.index)
        if boros:
            mask &= df.borough.isin(boros)
        if pays:
            mask &= df.payment_label.isin(pays)
        view = df[mask]
        g1, g2 = st.columns(2)
        g1.caption("Revenue by payment type")
        g1.bar_chart(view.groupby("payment_label").revenue.sum().sort_values(ascending=False))
        g2.caption("Top 15 pickup zones by revenue")
        g2.bar_chart(view.groupby("zone").revenue.sum().sort_values(ascending=False).head(15))
        st.dataframe(view, use_container_width=True, hide_index=True)
        st.download_button("Download CSV", csv_path.read_bytes(), file_name=f"{label_of(choice)}_revenue.csv")
    else:
        st.info("No table: this run was refused or did not finish.")

with tabs[2]:
    vfiles = sorted(run_dir.glob("verification_attempt_*.json"))
    if not vfiles:
        st.info("The verifier did not run (refused before building, or killed).")
    for vf in vfiles:
        v = json.loads(vf.read_text())
        (st.success if v["verdict"] == "accept" else st.error)(f"Attempt {v['attempt']}: {v['verdict'].upper()}")
        rows = [{"check": c["check"], "pass": "✅" if c["pass"] else "❌", "hard": c["hard"],
                 "evidence": json.dumps({k: x for k, x in c.items() if k not in ("check", "pass", "hard")}, default=str)[:300]}
                for c in v["checks"]]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

with tabs[3]:
    lp = run_dir / "lineage.json"
    if lp.exists():
        lin = json.loads(lp.read_text())
        (st.success if lin["decision"] == "proceed" else st.error)(f"Drift decision: {lin['decision'].upper()}")
        sev_icon = {"info": "ℹ️", "adapt": "🔧", "warn": "⚠️", "block": "⛔"}
        if lin["findings"]:
            st.dataframe(pd.DataFrame([{"severity": sev_icon[f["severity"]] + " " + f["severity"], "finding": f["id"],
                                        "detail": f["summary"]} for f in lin["findings"]]),
                         use_container_width=True, hide_index=True)
        else:
            st.write("No drift: the file matches the contract and baseline.")
        st.caption("Column mapping used by builder and re-proven by verifier")
        st.dataframe(pd.DataFrame([{"logical": k, "physical": m["physical"], "how": m.get("method"),
                                    "cast": m.get("cast"), "scale": m.get("scale", 1)} for k, m in lin["mapping"].items()]),
                     use_container_width=True, hide_index=True)
    else:
        st.info("Drift triage did not run.")

with tabs[4]:
    st.dataframe(pd.DataFrame([{"time": e["ts"], "agent": e["agent"], "event": e["event"],
                                "detail": e.get("summary") or e.get("decision") or ""} for e in events]),
                 use_container_width=True, hide_index=True)
