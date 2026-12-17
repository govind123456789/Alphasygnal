"""Real tools the agents use: download, SQL over the parquet (DuckDB), profiling.

Agents never answer from memory: every number in a decision comes from a query here.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import urllib.request
from pathlib import Path

import duckdb

from . import config

_READ_ONLY = re.compile(r"^\s*(with|select|describe|summarize|from)\b", re.I)
_FORBIDDEN = re.compile(r"\b(copy|attach|install|load|create|insert|update|delete|drop|alter|pragma|export|import|set)\b", re.I)


def fetch(url: str, dest: Path) -> Path:
    """Download once; atomic rename so a killed download never looks finished."""
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=300) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(tmp, dest)
    return dest


def trip_file(month: str) -> Path:
    return fetch(config.TRIP_URL.format(month=month), config.DATA_DIR / f"yellow_tripdata_{month}.parquet")


def zone_file() -> Path:
    return fetch(config.ZONE_URL, config.DATA_DIR / "taxi_zone_lookup.csv")


def file_fingerprint(path: Path) -> str:
    h = hashlib.sha256()
    st = path.stat()
    h.update(f"{path.name}:{st.st_size}".encode())
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
        f.seek(max(0, st.st_size - (1 << 20)))
        h.update(f.read())
    return h.hexdigest()[:10]


def connect(source: str | Path, lookup: str | Path | None = None) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with the month exposed as view `src` and zones as `zones`."""
    con = duckdb.connect()
    con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{Path(source).as_posix()}')")
    if lookup:
        con.execute(f"CREATE VIEW zones AS SELECT * FROM read_csv_auto('{Path(lookup).as_posix()}', header=true)")
    return con


def run_sql(con: duckdb.DuckDBPyConnection, sql: str, limit: int = 200) -> dict:
    """The SQL tool given to agents (and the LLM). Read-only by construction."""
    if not _READ_ONLY.match(sql) or _FORBIDDEN.search(sql) or ";" in sql.strip().rstrip(";"):
        raise ValueError("run_sql accepts a single read-only SELECT/WITH/DESCRIBE statement")
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchmany(limit)
    return {"columns": cols, "rows": [list(r) for r in rows], "truncated": len(rows) == limit}


def describe(con) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in con.execute("DESCRIBE src").fetchall()]


def type_family(duck_type: str) -> str:
    t = duck_type.upper()
    if any(k in t for k in ("TIMESTAMP", "DATE")):
        return "timestamp"
    if any(k in t for k in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UBIGINT", "UINTEGER", "USMALLINT", "UTINYINT")):
        return "integer"
    if any(k in t for k in ("DOUBLE", "FLOAT", "DECIMAL", "REAL")):
        return "float"
    if "VARCHAR" in t or "STRING" in t:
        return "string"
    if "BOOL" in t:
        return "bool"
    return "other"


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'
