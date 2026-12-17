"""Would the verifier catch a wrong number? Would drift triage catch a changed source?

Uses the real 2024-01 file (downloaded on first use). Run: python -m pytest -q
"""
import csv
import shutil

import pytest

from squad import simulate, tools
from squad.agents import builder, drift, profiler, verifier


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    run_dir = tmp_path_factory.mktemp("run")
    st = {"month": "2024-01", "source_path": str(tools.trip_file("2024-01")),
          "lookup_path": str(tools.zone_file()), "run_dir": str(run_dir), "fault": ""}
    st.update(profiler.run(st))
    st.update(drift.run(st))
    assert st["drift_decision"] == "proceed"
    st.update(builder.run(st))
    return st


def _verify_tampered(st, tmp_path, mutate):
    rows = list(csv.DictReader(open(st["staging_csv"])))
    rows = mutate(rows)
    path = tmp_path / "tampered.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    st2 = dict(st, staging_csv=str(path), attempt=99, run_dir=str(tmp_path))
    shutil.copy(st["lineage_path"], tmp_path / "lineage.json")
    st2["lineage_path"] = str(tmp_path / "lineage.json")
    return verifier.run(st2)


def test_clean_output_accepted(built, tmp_path):
    assert _verify_tampered(built, tmp_path, lambda r: r)["verdict"] == "accept"


@pytest.mark.parametrize("name,mutate", [
    ("one cell +$1", lambda r: [dict(x, revenue=f"{float(x['revenue']) + (1 if i == 0 else 0):.2f}") for i, x in enumerate(r)]),
    ("one cell -1 trip", lambda r: [dict(x, trips=str(int(x["trips"]) - (1 if i == 5 else 0))) for i, x in enumerate(r)]),
    ("row dropped", lambda r: r[1:]),
    ("revenue scaled 1.0001", lambda r: [dict(x, revenue=f"{float(x['revenue']) * 1.0001:.2f}") for x in r]),
    ("payment types swapped", lambda r: [dict(x, payment_type={"1": "2", "2": "1"}.get(x["payment_type"], x["payment_type"])) for x in r]),
    ("zone label wrong", lambda r: [dict(x, zone="Somewhere" if i == 3 else x["zone"]) for i, x in enumerate(r)]),
    ("duplicated row", lambda r: r + r[:1]),
    ("pass-through counted as revenue", lambda r: [dict(x, revenue=f"{float(x['revenue']) - float(x['reconciliation_adj']):.2f}", reconciliation_adj="0") for x in r]),
])
def test_tampered_output_rejected(built, tmp_path, name, mutate):
    assert _verify_tampered(built, tmp_path, mutate)["verdict"] == "reject", name


@pytest.mark.parametrize("scenario,expected", [
    ("rename", "proceed"), ("new-fee", "proceed"),
    ("cents", "refuse"), ("drop-tip", "refuse"), ("fare-split", "refuse"), ("new-payment-code", "refuse"),
])
def test_drift_scenarios(tmp_path, scenario, expected):
    src = simulate.make(tools.trip_file("2024-01"), "2024-01", scenario)
    st = {"month": "2024-01", "source_path": str(src), "lookup_path": str(tools.zone_file()), "run_dir": str(tmp_path)}
    st.update(profiler.run(st))
    assert drift.run(st)["drift_decision"] == expected
