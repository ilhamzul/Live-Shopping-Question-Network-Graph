"""Step 6: store the graph in the database, versioned.

Every pipeline run writes a complete new version (all node and edge tables carry a `version` column) inside one
transaction, then flips `model_versions.is_active`. The API always reads the active version, so a half-written build is
never served, and a bad build can be rolled back with `activate(con, old_version)`. Older versions are pruned (keep=3).

Tables
  model_versions     version, built_at, source, is_active, params_json, report_json
  question_nodes     question -> global add-to-cart / order uplift (+ CI, P(uplift>0)), value
  product_nodes      product summary incl. total question importance and top question
  segment_nodes      segment, family, users, asks
  product_question   edge product -> question: share, listing coverage, uplifts, importance, rank
  category_question  edge category -> question (backoff layer)
  segment_question   edge segment -> question: ask_lift, uplift vs all
  transitions        edge question -> next question (scope global / category:<c> / product:<id>)
  user_segments      user -> segment
  feedback           chip impressions / taps / dismissals logged by the API (input for the online A/B uplift)
SQLite by default (one file, zero ops); the SQL is plain ANSI so the same tables can live in Postgres/MySQL.
"""
import json
import sqlite3
import time
from pathlib import Path

import pandas as pd

from .config import CFG

GRAPH_TABLES = ["question_nodes", "product_nodes", "segment_nodes", "product_question", "category_question", "segment_question",
                "transitions", "user_segments"]
INDEXES = {"product_question": ["item_id"], "segment_question": ["segment"], "transitions": ["scope", "from_q"], "user_segments": ["user_id"],
           "category_question": ["category"]}

BASE_DDL = """
CREATE TABLE IF NOT EXISTS model_versions(version TEXT PRIMARY KEY, built_at REAL, source TEXT, is_active INTEGER DEFAULT 0,
  params_json TEXT, report_json TEXT);
CREATE TABLE IF NOT EXISTS feedback(ts REAL, request_id TEXT, model_version TEXT, user_id INTEGER, item_id INTEGER, stage TEXT,
  question_id TEXT, event TEXT, position INTEGER);
CREATE INDEX IF NOT EXISTS ix_feedback ON feedback(item_id, question_id, event);
"""


def connect(path=None):
    p = Path(path or CFG.db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, check_same_thread=False, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(BASE_DDL)
    return con


def _sqltype(dtype):
    k = getattr(dtype, "kind", "O")
    return "INTEGER" if k in "iub" else "REAL" if k == "f" else "TEXT"


def _ensure(con, name, df):
    cols = ", ".join(f"{c} {_sqltype(t)}" for c, t in df.dtypes.items())
    con.execute(f"CREATE TABLE IF NOT EXISTS {name}(version TEXT, {cols})")
    have = {r[1] for r in con.execute(f"PRAGMA table_info({name})")}
    for c, t in df.dtypes.items():
        if c not in have:
            con.execute(f"ALTER TABLE {name} ADD COLUMN {c} {_sqltype(t)}")
    idx = ["version"] + INDEXES.get(name, [])
    con.execute(f"CREATE INDEX IF NOT EXISTS ix_{name} ON {name}({', '.join(idx)})")


def publish(con, tables: dict, source: str, report: dict, params: dict, keep=3):
    version = time.strftime("v%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    with con:
        for name in GRAPH_TABLES:
            df = tables[name].copy()
            df = df.astype({c: "object" for c in df.columns if str(df[c].dtype) in ("string", "Int64")})
            _ensure(con, name, df)
            cols = ["version"] + list(df.columns)
            rows = [(version, *[None if (isinstance(v, float) and v != v) or v is pd.NA else v for v in r]) for r in df.itertuples(index=False)]
            con.executemany(f"INSERT INTO {name}({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", rows)
        con.execute("UPDATE model_versions SET is_active=0")
        con.execute("INSERT INTO model_versions VALUES(?,?,?,?,?,?)",
                    (version, time.time(), source, 1, json.dumps(params, default=str), json.dumps(report, default=str)))
        old = [r[0] for r in con.execute("SELECT version FROM model_versions ORDER BY built_at DESC").fetchall()[keep:]]
        for v in old:
            for name in GRAPH_TABLES:
                con.execute(f"DELETE FROM {name} WHERE version=?", (v,))
            con.execute("DELETE FROM model_versions WHERE version=?", (v,))
    return version


def active_version(con):
    r = con.execute("SELECT version FROM model_versions WHERE is_active=1").fetchone()
    return r[0] if r else None


def activate(con, version):
    with con:
        if not con.execute("SELECT 1 FROM model_versions WHERE version=?", (version,)).fetchone():
            raise KeyError(version)
        con.execute("UPDATE model_versions SET is_active = (version = ?)", (version,))


def read(con, name, version):
    return pd.read_sql(f"SELECT * FROM {name} WHERE version=?", con, params=(version,)).drop(columns=["version"])


def model_info(con, version):
    r = con.execute("SELECT * FROM model_versions WHERE version=?", (version,)).fetchone()
    return dict(version=r["version"], built_at=r["built_at"], source=r["source"], params=json.loads(r["params_json"]),
                report=json.loads(r["report_json"]))


def log_feedback(con, rows):
    with con:
        con.executemany("INSERT INTO feedback VALUES(?,?,?,?,?,?,?,?,?)", rows)
