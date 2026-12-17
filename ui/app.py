"""Operator console for the revenue squad.

    streamlit run ui/app.py

Starts runs through the same CLI the evaluators use (`python -m squad run ...`), streams the
agents' trace live, and shows what was published or refused, the verifier's evidence and the
drift findings. The UI never computes a revenue number itself; it only reads the squad's files.

Settings (Streamlit secrets on the hosted app, environment variables locally):
  READ_ONLY=true        hide the run controls (reviewer view)
  ADMIN_PASSWORD=...    lets the owner unlock run controls for their session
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
REPO_URL = "https://github.com/govind123456789/Alphasygnal"
NODES = ["profiler", "drift", "builder", "verifier", "publish", "refuse"]
STATUS_STYLE = {"published": ("✅", "success"), "refused": ("⛔", "error"), "escalated": ("🟠", "warning"),
                "incomplete": ("⏸️", "info")}
CATEGORY_ORDER = ["Clean pass", "Drift handled", "Refusal", "Repair loop", "Escalation"]

st.set_page_config(page_title="Revenue squad", page_icon="🚕", layout="wide")


# ================================================================== data access (read-only)
def read_trace(run_dir: Path) -> list[dict]:
    p = run_dir / "trace.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def run_status(events: list[dict]) -> str:
    end = next((e for e in reversed(events) if e["event"] == "run_end"), None)
    return end["summary"].replace("status=", "") if end else "incomplete"


def label_of(run_id: str) -> str:
    return re.sub(r"-[0-9a-f]{10}$", "", run_id)


@st.cache_data(ttl=5)
def committed_index() -> dict[str, dict]:
    p = RUNS / "index.json"
    return {r["run_id"]: r for r in json.loads(p.read_text())["runs"]} if p.exists() else {}


def all_runs() -> list[Path]:
    return sorted([p for p in RUNS.iterdir() if p.is_dir() and (p / "trace.jsonl").exists()],
                  key=lambda p: (p / "trace.jsonl").stat().st_mtime, reverse=True) if RUNS.exists() else []


def node_states(events: list[dict]) -> dict[str, str]:
    started = [e["event"].split(":", 1)[1] for e in events if e["event"].startswith("start:")]
    finished = any(e["event"] == "run_end" for e in events)
    st_ = {n: ("skipped" if finished else "pending") for n in NODES}
    for n in started:
        st_[n] = "done"
    if started and not finished:
        st_[started[-1]] = "running"
    verdicts = [e.get("decision") for e in events if e["event"] == "verdict"]
    if "reject" in verdicts and "accept" not in verdicts:
        st_["verifier"] = "rejected"
    if st_["refuse"] == "done":
        st_["refuse"] = "refused"
    return st_


NODE_ICON = {"pending": "⚪", "skipped": "◻️", "running": "🔵", "done": "🟢", "rejected": "🟠", "refused": "🔴"}


def render_pipeline(events: list[dict]) -> None:
    states = node_states(events)
    builds = sum(1 for e in events if e["event"] == "start:builder")
    cols = st.columns(len(NODES))
    for c, n in zip(cols, NODES):
        extra = f" · {builds} attempts" if n == "builder" and builds > 1 else ""
        c.markdown(f"<div style='text-align:center;font-size:1.6rem'>{NODE_ICON[states[n]]}</div>"
                   f"<div style='text-align:center'><b>{n}</b><br><span style='opacity:.7'>{states[n]}{extra}</span></div>",
                   unsafe_allow_html=True)


def summary_numbers(out_dir: Path) -> dict | None:
    csv = out_dir / "revenue_by_zone_payment.csv"
    ev_path = out_dir / "verification_evidence.json"
    if not csv.exists() or not ev_path.exists():
        return None
    df = pd.read_csv(csv)
    ev = json.loads(ev_path.read_text())
    return {"df": df, "trips": int(df.trips.sum()), "revenue": float(df.revenue.sum()),
            "checks": f"{sum(c['pass'] for c in ev['checks'])}/{len(ev['checks'])}", "attempt": ev["attempt"]}


def money(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.2f}"


def compact(x: float, prefix: str = "") -> str:
    """Short form for metric cards (2.96M, $66.47M); exact values go in the caption."""
    sign, x = ("-" if x < 0 else ""), abs(x)
    for div, unit in [(1e9, "B"), (1e6, "M"), (1e3, "K")]:
        if x >= div:
            return f"{sign}{prefix}{x / div:,.2f}{unit}"
    return f"{sign}{prefix}{x:,.0f}"


# ================================================================== read-only mode
def _setting(name: str) -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.environ.get(name, "")


READ_ONLY = _setting("READ_ONLY").strip().lower() in ("1", "true", "yes")
ADMIN_PASSWORD = _setting("ADMIN_PASSWORD")
can_run = not READ_ONLY or st.session_state.get("unlocked", False)

# ================================================================== header
st.title("🚕 Monthly revenue squad")
st.caption("NYC yellow taxi · revenue by pickup zone × payment type · "
           "Profiler → Drift triage → Builder ⇄ Verifier → Publish | Refuse.  "
           "Nothing ships unless an independent verifier reproduces it.")

# ================================================================== sidebar
with st.sidebar:
    if can_run:
        st.header("Run the squad")
        month = st.text_input("Month (YYYY-MM)", "2025-01", help="Any month the TLC has published.")
        scenario = st.selectbox("Drift scenario", ["(none)"] + sorted(simulate.SCENARIOS),
                                help="Rewrites the real month to simulate an upstream change.")
        if scenario != "(none)":
            st.caption("↳ " + simulate.SCENARIOS[scenario][0])
        fault = st.selectbox("Builder fault", ["(none)", "builder-once", "builder-always"],
                             help="builder-once: verifier rejects, builder repairs. builder-always: escalates.")
        kill_at = st.selectbox("Kill process before", ["(never)", "profiler", "drift", "builder", "verifier"],
                               help="Simulates a crash. Run again with (never) to resume from the checkpoint.")
        fresh = st.checkbox("Fresh (discard checkpoint)", value=False)
        go = st.button("Run squad", type="primary", use_container_width=True)
        st.caption("LLM: " + ("on" if os.environ.get("ANTHROPIC_API_KEY") else "off · deterministic path"))
    else:
        go = False
        st.header("Reviewer view")
        st.caption("Read-only deployment: browse the committed runs. To run the squad yourself, see the README.")
        if ADMIN_PASSWORD:
            with st.expander("Owner unlock"):
                pw = st.text_input("Password", type="password")
                if pw and hmac.compare_digest(pw, ADMIN_PASSWORD):
                    st.session_state["unlocked"] = True
                    st.rerun()
                elif pw:
                    st.error("Wrong password")
    st.divider()
    st.markdown(f"[Code]({REPO_URL}) · [README]({REPO_URL}#readme) · [Design note]({REPO_URL}/blob/main/NOTE.md) · "
                f"[Contract]({REPO_URL}/blob/main/squad/contract.yaml)")

# ================================================================== live run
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
    env = {k: v for k, v in os.environ.items() if k != "SQUAD_KILL_AT"}
    if kill_at != "(never)":
        env["SQUAD_KILL_AT"] = kill_at
    with st.status("Running the squad…", expanded=True) as box:
        st.code("python " + " ".join(cmd[1:]) + (f"   # SQUAD_KILL_AT={kill_at}" if kill_at != "(never)" else ""),
                language="bash")
        log_slot = st.empty()
        lines: list[str] = []
        run_dir = None
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, bufsize=1)
        for line in proc.stdout:
            lines.append(line.rstrip())
            log_slot.code("\n".join(lines[-30:]))
            m = re.search(r"Run dir: (\S+)", line)
            if m:
                run_dir = Path(m.group(1))
        code = proc.wait()
        outcome = {0: ("complete", "PUBLISHED · verified output shipped"),
                   2: ("error", "REFUSED · no number shipped"),
                   3: ("error", "ESCALATED · verifier kept rejecting"),
                   4: ("error", "SOURCE UNAVAILABLE · the TLC file for this month could not be downloaded"),
                   5: ("error", "ALREADY RUNNING · this exact run is in progress elsewhere; try again shortly"),
                   137: ("error", "KILLED · run again with 'Kill process before = (never)' to resume")}
        state, text = outcome.get(code, ("error", f"exit code {code}"))
        box.update(label=text, state=state, expanded=code != 0)
    if run_dir and (run_dir / "trace.jsonl").exists():
        st.session_state["selected_run"] = run_dir.name
        st.session_state["page"] = "Inspect runs"

# ================================================================== navigation
page = st.radio("Page", ["Overview", "Inspect runs"], horizontal=True, key="page", label_visibility="collapsed")
index = committed_index()
runs = all_runs()


# ================================================================== overview
def overview() -> None:
    st.subheader("Verified output for the two build months")
    months = {}
    for c, m in zip(st.columns(2), ["2024-01", "2025-01"]):
        nums = summary_numbers(OUTPUTS / m)
        with c.container(border=True):
            st.markdown(f"#### {m}")
            if not nums:
                st.warning("no published output")
                continue
            months[m] = nums
            a, b, d = st.columns(3)
            a.metric("Trips", compact(nums["trips"]))
            b.metric("Operator revenue", compact(nums["revenue"], "$"))
            d.metric("Verifier checks", nums["checks"])
            st.caption(f"Exact: {nums['trips']:,} trips · {money(nums['revenue'])}  \n"
                       f"Revenue/trip {money(nums['revenue'] / nums['trips'])} · "
                       f"reconciliation adj. {money(nums['df'].reconciliation_adj.sum())}")

    st.subheader("Assignment scorecard")
    st.caption("Read from the committed run traces at page load, not hard-coded.")
    by_cat: dict[str, list[tuple[dict, list[dict]]]] = {}
    for rid, meta in index.items():
        by_cat.setdefault(meta["category"], []).append((meta, read_trace(RUNS / rid)))
    expect = {"Clean pass": "published", "Drift handled": "published", "Refusal": "refused",
              "Repair loop": "published", "Escalation": "escalated"}
    rows = []
    for req, cat in [("Clean pass on both months", "Clean pass"),
                     ("Drift caught and handled", "Drift handled"),
                     ("Refusal instead of a wrong number", "Refusal"),
                     ("Repair loop: verifier rejects, builder fixes", "Repair loop"),
                     ("Bounded retries, then escalate", "Escalation")]:
        items = by_cat.get(cat, [])
        ok = bool(items) and all(run_status(ev) == expect[cat] for _, ev in items)
        rows.append({"ok": "✅" if ok else "❌", "requirement": req,
                     "evidence": "; ".join(m["title"] for m, _ in items) or "-",
                     "observed": ", ".join(run_status(ev) for _, ev in items) or "missing"})
    resumed = any(e["event"] == "resumed" for _, ev in by_cat.get("Drift handled", []) for e in ev)
    rows.append({"ok": "✅" if resumed else "❌", "requirement": "Durable state: kill mid-run, resume without redoing work",
                 "evidence": "rename run: killed before the verifier", "observed": "resumed" if resumed else "no resume event"})
    full = bool(months) and all(n["checks"].split("/")[0] == n["checks"].split("/")[1] for n in months.values())
    rows.append({"ok": "✅" if full else "❌", "requirement": "Independent verifier accepts both months",
                 "evidence": "PyArrow recompute vs DuckDB output, every cell to the cent",
                 "observed": ", ".join(f"{m}: {n['checks']}" for m, n in months.items())})
    st.dataframe(pd.DataFrame(rows)[["ok", "requirement", "observed", "evidence"]], hide_index=True,
                 use_container_width=True,
                 column_config={"ok": st.column_config.TextColumn("", width="small"),
                                "requirement": st.column_config.TextColumn(width="medium"),
                                "observed": st.column_config.TextColumn(width="medium"),
                                "evidence": st.column_config.TextColumn(width="large")})

    if len(months) == 2:
        st.subheader("2024-01 vs 2025-01")
        pay = pd.concat([n["df"].groupby("payment_label").revenue.sum().rename(m) for m, n in months.items()], axis=1).fillna(0)
        boro = pd.concat([n["df"].groupby(n["df"].borough.fillna("(unknown)")).revenue.sum().rename(m)
                          for m, n in months.items()], axis=1).fillna(0)
        c1, c2 = st.columns(2)
        c1.caption("Revenue by payment type ($)")
        c1.bar_chart(pay.sort_values("2025-01", ascending=False), stack=False)
        c2.caption("Revenue by pickup borough ($)")
        c2.bar_chart(boro.sort_values("2025-01", ascending=False), stack=False)
        st.caption("Flex-fare (payment type 0) trips grew about 4x between the months. The CBD congestion fee "
                   "started in Jan 2025 and is excluded from revenue as a pass-through.")

    st.subheader("Who does what")
    st.dataframe(pd.DataFrame([
        {"agent": "Profiler", "sees": "the raw file only", "decides": "nothing: measures types, nulls, ranges, codes, dates"},
        {"agent": "Drift triage", "sees": "profile, contract, baseline, SQL", "decides": "column mapping; adapt / warn / refuse"},
        {"agent": "Builder", "sees": "contract, approved mapping; on retry, which checks failed and by how much",
         "decides": "the revenue query (DuckDB)"},
        {"agent": "Verifier", "sees": "output, contract, declared mapping, raw files; never the builder's SQL",
         "decides": "accept / reject, by recomputing with PyArrow"},
        {"agent": "Orchestrator", "sees": "state", "decides": "routing, budgets (12 steps, 2 repairs), checkpoints"},
    ]), hide_index=True, use_container_width=True)
    with st.expander("How revenue is defined"):
        st.markdown(
            "**Operator revenue** = fare + extra + tip, reconciled against `total_amount` minus pass-through charges. "
            "Per trip, the smaller-magnitude of the two readings counts: VendorID 1 double-reports "
            "congestion/airport/CBD fees inside `extra`, and flex-fare trips carry an unitemized congestion "
            "charge in the total. Taxes, tolls and surcharges are excluded; refunds are netted; cash tips are "
            "not recorded by TLC. Details in the design note.")


# ================================================================== inspect
def run_title(rid: str) -> str:
    meta = index.get(rid)
    icon = STATUS_STYLE.get(run_status(read_trace(RUNS / rid)), ("•", ""))[0]
    return f"{icon} {meta['category']} · {meta['title']}" if meta else f"{icon} Ad-hoc · {label_of(rid)}"


def inspect() -> None:
    if not runs:
        st.info("No runs yet.")
        return
    committed = sorted([p.name for p in runs if p.name in index],
                       key=lambda r: (CATEGORY_ORDER.index(index[r]["category"]) if index[r]["category"] in CATEGORY_ORDER else 99, r))
    names = committed + [p.name for p in runs if p.name not in index]
    # The widget owns its value through the key; a live run pre-sets the key before this renders.
    # (Passing a changing `index` instead makes Streamlit recreate the widget and drop the user's pick.)
    if st.session_state.get("selected_run") not in names:
        st.session_state["selected_run"] = names[0]
    choice = st.selectbox("Run", names, key="selected_run", format_func=run_title,
                          help="Committed reference runs first. Ad-hoc runs started from this app are lost when "
                               "the hosted app restarts.")
    run_dir = RUNS / choice
    events = read_trace(run_dir)
    status = run_status(events)
    meta = index.get(choice)
    icon, kind = STATUS_STYLE.get(status, ("•", "info"))
    getattr(st, kind)(f"{icon} **{status.upper()}**" + (f" - {meta['shows']}" if meta else f" - run `{choice}`"))
    render_pipeline(events)
    out_dir = OUTPUTS / label_of(choice)

    t_res, t_tab, t_ver, t_drift, t_trace = st.tabs(["Result", "Revenue table", "Verifier evidence", "Drift findings", "Trace"])
    with t_res:
        if status == "published" and (out_dir / "summary.md").exists():
            st.markdown((out_dir / "summary.md").read_text())
        elif (out_dir / "REFUSED.md").exists() and status in ("refused", "escalated"):
            st.markdown((out_dir / "REFUSED.md").read_text())
        else:
            st.info("This run has not finished (killed?). Run it again to resume from the checkpoint.")

    with t_tab:
        nums = summary_numbers(out_dir) if status == "published" else None
        if not nums:
            st.info("No table: nothing was shipped for this run.")
        else:
            df = nums["df"]
            a, b, c = st.columns(3)
            a.metric("Trips", f"{nums['trips']:,}")
            b.metric("Revenue", money(nums["revenue"]))
            c.metric("Reconciliation adj.", money(df.reconciliation_adj.sum()))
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
            g1.caption("Revenue by payment type ($)")
            g1.bar_chart(view.groupby("payment_label").revenue.sum().sort_values(ascending=False))
            g2.caption("Top 15 pickup zones by revenue ($)")
            g2.bar_chart(view.groupby("zone").revenue.sum().sort_values(ascending=False).head(15))
            st.dataframe(view, use_container_width=True, hide_index=True)
            st.download_button("Download CSV", (out_dir / "revenue_by_zone_payment.csv").read_bytes(),
                               file_name=f"{label_of(choice)}_revenue_by_zone_payment.csv")

    with t_ver:
        vfiles = sorted(run_dir.glob("verification_attempt_*.json"))
        if not vfiles:
            st.info("The verifier never ran: drift triage refused before anything was built, or the run was killed.")
        for vf in vfiles:
            v = json.loads(vf.read_text())
            fails = [c for c in v["checks"] if c["hard"] and not c["pass"]]
            head = (f"Attempt {v['attempt']}: {v['verdict'].upper()} · "
                    f"{sum(c['pass'] for c in v['checks'])}/{len(v['checks'])} checks passed")
            with st.expander(("✅ " if not fails else "❌ ") + head, expanded=vf == vfiles[-1] or bool(fails)):
                gt = next((c for c in v["checks"] if c["check"] == "grand_total_revenue"), None)
                if gt:
                    x, y, z = st.columns(3)
                    x.metric("Output revenue", money(gt["output"]))
                    y.metric("Independent recompute", money(gt["independent"]))
                    z.metric("Delta", money(gt["delta"]))
                ordered = fails + [c for c in v["checks"] if c not in fails]
                st.dataframe(pd.DataFrame([{"": "✅" if c["pass"] else ("❌" if c["hard"] else "⚠️"), "check": c["check"],
                                            "evidence": json.dumps({k: x for k, x in c.items() if k not in ("check", "pass", "hard")},
                                                                   default=str)[:300]} for c in ordered]),
                             use_container_width=True, hide_index=True)

    with t_drift:
        lp = run_dir / "lineage.json"
        if not lp.exists():
            st.info("Drift triage did not run.")
        else:
            lin = json.loads(lp.read_text())
            (st.success if lin["decision"] == "proceed" else st.error)(f"Drift decision: **{lin['decision'].upper()}**")
            sev_icon = {"info": "ℹ️", "adapt": "🔧", "warn": "⚠️", "block": "⛔"}
            if not lin["findings"]:
                st.write("No drift: the file matches the contract and the baseline.")
            for f in sorted(lin["findings"], key=lambda f: ["block", "adapt", "warn", "info"].index(f["severity"])):
                ev = f.get("evidence")
                if ev:
                    with st.expander(f"{sev_icon[f['severity']]} {f['severity']} · {f['summary']}"):
                        st.caption("Evidence for each candidate column (the gate needs exactly one to pass)")
                        st.dataframe(pd.DataFrame(ev).astype(str), use_container_width=True, hide_index=True)
                else:
                    st.markdown(f"{sev_icon[f['severity']]} **{f['severity']}** · {f['summary']}")
            st.caption("Column mapping used by the builder and re-proven by the verifier")
            st.dataframe(pd.DataFrame([{"logical": k, "physical": m["physical"], "how": m.get("method"),
                                        "cast": m.get("cast"), "scale": m.get("scale", 1)} for k, m in lin["mapping"].items()]),
                         use_container_width=True, hide_index=True)

    with t_trace:
        st.dataframe(pd.DataFrame([{"time": e["ts"], "agent": e["agent"], "event": e["event"],
                                    "detail": e.get("summary") or e.get("decision") or ""} for e in events]),
                     use_container_width=True, hide_index=True)
        st.download_button("Download trace (JSONL)", (run_dir / "trace.jsonl").read_bytes(),
                           file_name=f"{choice}_trace.jsonl")


overview() if page == "Overview" else inspect()
