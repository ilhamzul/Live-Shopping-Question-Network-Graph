"""SQLite storage. Tables: products, raw_messages, gt_intents (simulation ground truth only),
extractions, candidate_intents, graph_edges, feedback."""
import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "question_engine.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(item_id INTEGER PRIMARY KEY, name TEXT, category TEXT, shop_id INT, price INT, old_price INT, disc INT,
  stock INT, attrs_json TEXT, shop_json TEXT, emoji TEXT, bg TEXT);
CREATE TABLE IF NOT EXISTS raw_messages(msg_id INTEGER PRIMARY KEY, source TEXT, thread_id TEXT, user_id TEXT, ts REAL, text TEXT,
  product_id INT, product_ref TEXT);
CREATE TABLE IF NOT EXISTS gt_intents(msg_id INTEGER PRIMARY KEY, intents_json TEXT);
CREATE TABLE IF NOT EXISTS extractions(msg_id INT, intent_id TEXT, backend TEXT);
CREATE TABLE IF NOT EXISTS candidate_intents(backend TEXT, product_id INT, text TEXT);
CREATE TABLE IF NOT EXISTS graph_edges(etype TEXT, scope TEXT, src TEXT, dst TEXT, weight REAL);
CREATE TABLE IF NOT EXISTS listing_coverage(item_id INT, intent_id TEXT, answered INT);
CREATE TABLE IF NOT EXISTS outcomes(thread_id TEXT, user_id TEXT, product_id INT, answered INT, ordered INT, returned INT, order_value INT);
CREATE TABLE IF NOT EXISTS feedback(ts REAL, user_id TEXT, product_id INT, stage TEXT, intent_id TEXT, event TEXT);
CREATE INDEX IF NOT EXISTS ix_ext ON extractions(backend, msg_id);
CREATE INDEX IF NOT EXISTS ix_raw ON raw_messages(product_id, source);
"""


def connect(path=DB_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def reset(con):
    for t in ["products", "raw_messages", "gt_intents", "extractions", "candidate_intents", "graph_edges", "listing_coverage", "outcomes"]:
        con.execute(f"DELETE FROM {t}")
    con.commit()


def save_products(con, products):
    con.executemany("INSERT OR REPLACE INTO products VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(p["item_id"], p["name"], p["category"], p["shop_id"], p["price"], p["old_price"], p["disc"], p["stock"],
                      json.dumps(p["attrs"], ensure_ascii=False), json.dumps(p["shop"]), p["emoji"], p["bg"]) for p in products])
    con.commit()


def load_products(con):
    out = {}
    for r in con.execute("SELECT * FROM products"):
        d = dict(r)
        d["attrs"] = json.loads(d.pop("attrs_json"))
        d["shop"] = json.loads(d.pop("shop_json"))
        out[d["item_id"]] = d
    return out


def log_feedback(con, ts, user_id, product_id, stage, intent_id, event):
    """event: impression | tap | dismiss. Stored for later re-ranking (not yet used by the scorer)."""
    con.execute("INSERT INTO feedback VALUES(?,?,?,?,?,?)", (ts, user_id, product_id, stage, intent_id, event))
    con.commit()


def load_listing(con):
    """{item_id: {intent_id: 1 if the listing already answers it}}"""
    out = {}
    for r in con.execute("SELECT item_id, intent_id, answered FROM listing_coverage"):
        out.setdefault(r["item_id"], {})[r["intent_id"]] = r["answered"]
    return out
