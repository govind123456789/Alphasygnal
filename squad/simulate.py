"""Source-drift scenarios, made by rewriting a real month. Used to prove the squad's behaviour.

Each scenario is a plausible upstream change. The squad is not told which one it is facing.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from . import config

SCENARIOS = {
    # Expected: ADAPT. Key renamed and retyped, fee column renamed by case.
    "rename": ("PULocationID renamed to pickup_location_id and stored as text; Airport_fee upper-cased",
               "SELECT * EXCLUDE (PULocationID), CAST(PULocationID AS VARCHAR) AS pickup_location_id FROM src"),
    # Expected: ADAPT with caveat. New fee appears and is included in total_amount.
    "new-fee": ("new 'bridge_fee' column ($1.25 on ~30% of trips) added into total_amount",
                "SELECT * REPLACE (total_amount + CASE WHEN hash(tpep_pickup_datetime) % 10 < 3 THEN 1.25 ELSE 0 END AS total_amount), "
                "CASE WHEN hash(tpep_pickup_datetime) % 10 < 3 THEN 1.25 ELSE 0 END AS bridge_fee FROM src"),
    # Expected: REFUSE. Same name, new unit: fare_amount now in cents.
    "cents": ("fare_amount silently switched to cents (same column name)",
              "SELECT * REPLACE (fare_amount * 100 AS fare_amount) FROM src"),
    # Expected: REFUSE. A revenue component disappears.
    "drop-tip": ("tip_amount column removed", "SELECT * EXCLUDE (tip_amount) FROM src"),
    # Expected: REFUSE. Part of the fare moved to a new column - revenue meaning changed.
    "fare-split": ("20% of fare_amount moved into a new 'base_surcharge' column",
                   "SELECT * REPLACE (fare_amount * 0.8 AS fare_amount), fare_amount * 0.2 AS base_surcharge FROM src"),
    # Expected: REFUSE. 2% of trips carry an undocumented payment code.
    "new-payment-code": ("payment_type 9 appears on ~2% of trips",
                         "SELECT * REPLACE (CASE WHEN hash(tpep_pickup_datetime) % 50 = 0 THEN 9 ELSE payment_type END AS payment_type) FROM src"),
}


def make(source: Path, month: str, scenario: str) -> Path:
    desc, sql = SCENARIOS[scenario]
    dest = config.DATA_DIR / "simulated" / f"{scenario}_{month}.parquet"
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{source.as_posix()}')")
    cols = [r[0] for r in con.execute("DESCRIBE src").fetchall()]
    if scenario == "rename" and "Airport_fee" in cols:
        sql = sql.replace("FROM src", "FROM (SELECT * RENAME (Airport_fee AS AIRPORT_FEE) FROM src)")
    tmp = dest.with_suffix(".part")
    con.execute(f"COPY ({sql}) TO '{tmp.as_posix()}' (FORMAT PARQUET)")
    tmp.rename(dest)
    return dest
