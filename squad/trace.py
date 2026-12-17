"""Append-only run trace: who did what, what was checked, why it was accepted."""
import json
import time
from pathlib import Path


def log(run_dir: str, agent: str, event: str, **data) -> None:
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "agent": agent, "event": event, **data}
    p = Path(run_dir) / "trace.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    detail = data.get("summary") or data.get("decision") or ""
    print(f"  [{agent:<10}] {event}{(' - ' + str(detail)) if detail else ''}", flush=True)


def render_markdown(run_dir: str) -> str:
    p = Path(run_dir) / "trace.jsonl"
    lines = ["# Run trace", "", "| time | agent | event | detail |", "|---|---|---|---|"]
    for raw in p.read_text().splitlines():
        r = json.loads(raw)
        extra = {k: v for k, v in r.items() if k not in ("ts", "agent", "event")}
        detail = extra.pop("summary", "") or extra.pop("decision", "")
        if extra:
            s = json.dumps(extra, default=str)
            detail = f"{detail} `{s[:400]}{'…' if len(s) > 400 else ''}`".strip()
        lines.append(f"| {r['ts']} | {r['agent']} | {r['event']} | {str(detail).replace('|', '/')} |")
    out = "\n".join(lines) + "\n"
    (Path(run_dir) / "trace.md").write_text(out)
    return out
