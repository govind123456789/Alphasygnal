r"""Orchestrator: a LangGraph state machine with a SQLite checkpointer.

  profiler -> drift --proceed--> builder -> verifier --accept--> publish
                    \--refuse--> refuse      ^   |--reject, attempts left--> builder
                                             |   \--reject, exhausted -----> refuse (escalate)

Every node is checkpointed when it finishes, so a killed run resumes at the next node
without redoing finished work. Steps, repairs and LLM spend are all bounded.
"""
from __future__ import annotations

import os
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from . import config
from .agents import builder, drift, profiler, reporter, verifier
from .trace import log


class SquadState(TypedDict, total=False):
    run_id: str
    label: str
    month: str
    source_path: str
    lookup_path: str
    run_dir: str
    fault: str
    # progress
    completed: list
    steps: int
    llm_calls: int
    llm_usd: float
    # agent outputs (paths and small dicts only; data lives in files)
    profile_path: str
    row_count: int
    physical_columns: dict
    lineage_path: str
    drift_decision: str
    mapping: dict
    attempt: int
    staging_csv: str
    exclusions_path: str
    verdict: str
    verification_path: str
    verifier_failures: list
    status: str
    reason: str
    output_dir: str


def _node(name: str, fn):
    def wrapped(state: SquadState) -> dict:
        if os.environ.get("SQUAD_KILL_AT") == name:
            log(state["run_dir"], "orchestrator", "simulated_kill", summary=f"process killed before {name}")
            os._exit(137)
        steps = state.get("steps", 0) + 1
        if steps > config.MAX_STEPS and name not in ("refuse", "publish"):
            log(state["run_dir"], "orchestrator", "budget_exceeded", summary=f"step budget {config.MAX_STEPS} hit at {name}")
            return {"steps": steps, "status": "refused", "reason": f"step budget exceeded at {name}"}
        log(state["run_dir"], "orchestrator", f"start:{name}", step=steps)
        work = dict(state)
        upd = fn(work) or {}
        upd.update(steps=steps, completed=state.get("completed", []) + [name],
                   llm_calls=work.get("llm_calls", 0), llm_usd=work.get("llm_usd", 0.0))
        return upd
    return wrapped


def _after_drift(state: SquadState) -> str:
    return "builder" if state.get("drift_decision") == "proceed" and state.get("status") != "refused" else "refuse"


def _after_build(state: SquadState) -> str:
    return "refuse" if state.get("status") == "refused" else "verifier"


def _after_verify(state: SquadState) -> str:
    if state.get("status") == "refused":
        return "refuse"
    if state.get("verdict") == "accept":
        return "publish"
    if state.get("attempt", 1) <= config.MAX_REPAIR_ATTEMPTS:
        log(state["run_dir"], "orchestrator", "repair_loop",
            summary=f"verifier rejected attempt {state['attempt']}; sending failures back to builder "
                    f"({config.MAX_REPAIR_ATTEMPTS + 1 - state['attempt']} retries left)")
        return "builder"
    log(state["run_dir"], "orchestrator", "repairs_exhausted", summary="escalating to a human")
    return "refuse"


def build_graph(checkpointer):
    g = StateGraph(SquadState)
    g.add_node("profiler", _node("profiler", profiler.run))
    g.add_node("drift", _node("drift", drift.run))
    g.add_node("builder", _node("builder", builder.run))
    g.add_node("verifier", _node("verifier", verifier.run))
    g.add_node("publish", _node("publish", reporter.publish))
    g.add_node("refuse", _node("refuse", reporter.refuse))
    g.add_edge(START, "profiler")
    g.add_conditional_edges("profiler", lambda s: "refuse" if s.get("status") == "refused" else "drift", ["drift", "refuse"])
    g.add_conditional_edges("drift", _after_drift, ["builder", "refuse"])
    g.add_conditional_edges("builder", _after_build, ["verifier", "refuse"])
    g.add_conditional_edges("verifier", _after_verify, ["publish", "builder", "refuse"])
    g.add_edge("publish", END)
    g.add_edge("refuse", END)
    return g.compile(checkpointer=checkpointer)


def checkpointer() -> SqliteSaver:
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(config.STATE_DIR / "checkpoints.sqlite", check_same_thread=False))
