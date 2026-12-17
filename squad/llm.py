"""Thin Claude wrapper: a bounded tool loop where the only tool is read-only SQL.

The LLM is used where judgement helps (naming a renamed column, diagnosing a
rejected query). It never decides acceptance: every proposal it makes passes a
deterministic evidence gate, and the verifier never sees its reasoning.
"""
from __future__ import annotations

import json
import os

from . import config, tools


class LLMUnavailable(Exception):
    pass


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("SQUAD_NO_LLM") != "1"


SQL_TOOL = {
    "name": "run_sql",
    "description": ("Run one read-only DuckDB SELECT. The month's trips are view `src`; the zone "
                    "lookup is view `zones` (LocationID, Borough, Zone, service_zone). Returns up to 200 rows."),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"sql": {"type": "string"}},
        "required": ["sql"],
        "additionalProperties": False,
    },
}


def run_agent(state: dict, con, system: str, task: str, answer_schema: dict, agent: str, run_dir: str) -> dict | None:
    """Tool loop bounded by MAX_LLM_TOOL_TURNS, run-wide MAX_LLM_CALLS and MAX_LLM_USD.

    Returns the parsed final JSON answer, or None if the model could not produce one
    in budget (callers treat None as "no evidence" and fail closed).
    """
    if not available():
        raise LLMUnavailable("ANTHROPIC_API_KEY not set (or SQUAD_NO_LLM=1)")
    import anthropic
    from .trace import log

    client = anthropic.Anthropic()
    answer_tool = {
        "name": "final_answer",
        "description": "Submit your final answer. Call exactly once, when done investigating.",
        "strict": True,
        "input_schema": answer_schema,
    }
    messages = [{"role": "user", "content": task}]
    for turn in range(config.MAX_LLM_TOOL_TURNS):
        if state.get("llm_calls", 0) >= config.MAX_LLM_CALLS or state.get("llm_usd", 0.0) >= config.MAX_LLM_USD:
            log(run_dir, agent, "llm_budget_exhausted", calls=state.get("llm_calls"), usd=state.get("llm_usd"))
            return None
        try:
            resp = client.beta.messages.create(
                model=config.LLM_MODEL,
                max_tokens=8000,
                system=system,
                tools=[SQL_TOOL, answer_tool],
                tool_choice={"type": "auto"},
                output_config={"effort": "medium"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=messages,
            )
        except anthropic.APIStatusError as e:
            log(run_dir, agent, "llm_error", status=e.status_code, summary=str(e)[:200])
            return None
        except anthropic.APIConnectionError as e:
            log(run_dir, agent, "llm_error", summary=f"connection: {e}"[:200])
            return None
        state["llm_calls"] = state.get("llm_calls", 0) + 1
        u = resp.usage
        state["llm_usd"] = round(state.get("llm_usd", 0.0) + u.input_tokens * config.LLM_PRICE_IN
                                 + u.output_tokens * config.LLM_PRICE_OUT, 4)
        if resp.stop_reason == "refusal":
            log(run_dir, agent, "llm_refused")
            return None
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            if block.name == "final_answer":
                log(run_dir, agent, "llm_answer", turns=turn + 1, usd=state["llm_usd"])
                return dict(block.input)
            try:
                out = tools.run_sql(con, block.input["sql"])
                content, err = json.dumps(out, default=str)[:20000], False
            except Exception as e:  # surfaced to the model, which may correct itself
                content, err = f"error: {e}", True
            log(run_dir, agent, "llm_tool_call", sql=block.input.get("sql", "")[:300], error=err)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": err})
        if not results:
            messages.append({"role": "user", "content": "Call final_answer with your conclusion."})
        else:
            messages.append({"role": "user", "content": results})
    log(run_dir, agent, "llm_turns_exhausted")
    return None
