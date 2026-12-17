"""Run-wide budgets and paths. Every loop in the squad is bounded by something here."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RUNS_DIR = ROOT / "runs"
OUTPUTS_DIR = ROOT / "outputs"
STATE_DIR = ROOT / "state"
CONTRACT_PATH = Path(__file__).parent / "contract.yaml"
BASELINE_PATH = Path(__file__).parent / "baseline.json"

TRIP_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{month}.parquet"
ZONE_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"

# Bounds
MAX_REPAIR_ATTEMPTS = 2        # builder retries after a verifier rejection, then escalate
MAX_STEPS = 12                 # graph node executions per run
RECURSION_LIMIT = 30           # LangGraph hard stop
MAX_LLM_CALLS = 10             # per run, across all agents
MAX_LLM_TOOL_TURNS = 5         # per agent invocation
MAX_LLM_USD = 1.00             # per run

# LLM (optional). Without a key the squad runs its deterministic path and
# refuses anything that would need judgement it cannot evidence.
LLM_MODEL = os.environ.get("SQUAD_MODEL", "claude-opus-5-5")
LLM_PRICE_IN, LLM_PRICE_OUT = 4.00 / 1e6, 20.00 / 1e6
