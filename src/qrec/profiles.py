"""Step 3: buyer profile -> segments. A buyer belongs to one value of each segment family.

Families are kept coarse on purpose: every segment needs enough asks to learn from, and coarse buckets avoid using
sensitive attributes directly. Missing data -> "<family>:unknown" (never dropped).
  stage  : new (0 orders in 365d) | casual (1-5) | loyal (6+)
  price  : budget (avg order value < Rp75k) | mid | premium (> Rp250k)
  age    : 18-24 | 25-34 | 35-44 | 45+
  gender : f | m
  city   : t1 | t2 | t3
"""
import pandas as pd

FAMILIES = ["stage", "price", "age", "gender", "city"]
# families used for ranking (the others are stored and reported but not used to personalise until they prove useful)
RANKING_FAMILIES = ["stage", "price"]


def segments_of(p: dict) -> list:
    if not p:
        return [f"{f}:unknown" for f in FAMILIES]
    o, aov, age = p.get("orders_365d"), p.get("avg_order_value"), p.get("age")
    g, c = (p.get("gender") or "").strip().lower(), (p.get("city_tier") or "").strip().lower()
    isnum = lambda x: x is not None and not pd.isna(x)
    return [
        "stage:" + ("unknown" if not isnum(o) else "new" if o == 0 else "loyal" if o >= 6 else "casual"),
        "price:" + ("unknown" if not isnum(aov) else "budget" if aov < 75_000 else "premium" if aov > 250_000 else "mid"),
        "age:" + ("unknown" if not isnum(age) else "18-24" if age < 25 else "25-34" if age < 35 else "35-44" if age < 45 else "45+"),
        "gender:" + (g if g in ("f", "m") else "unknown"),
        "city:" + (c if c in ("t1", "t2", "t3") else "unknown"),
    ]


def user_segments(profiles: pd.DataFrame) -> pd.DataFrame:
    """user_id -> list of segments (long format: user_id, segment)."""
    rows = []
    for r in profiles.to_dict("records"):
        for s in segments_of(r):
            rows.append((int(r["user_id"]), s))
    return pd.DataFrame(rows, columns=["user_id", "segment"])
