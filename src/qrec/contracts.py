"""Input data contracts: the 9 datasets the engine needs, with column types and meaning.

A source (CSV export, Presto/Hive query, parquet) must deliver exactly these columns; `validate` enforces it before
anything else runs, so a broken upstream table fails loudly instead of producing a silently wrong graph.
Timestamps are unix seconds (UTC).
"""
import pandas as pd

CONTRACTS = {
    "products": {
        "doc": "Item master. One row per item.",
        "cols": {"item_id": "int", "shop_id": "int", "name": "str", "category": "str", "price": "float",
                 "stock": "Int64", "attributes_json": "str", "description": "str"},
    },
    "live_sessions": {
        "doc": "One row per livestream session.",
        "cols": {"session_id": "int", "shop_id": "int", "start_ts": "int", "end_ts": "int"},
    },
    "live_session_items": {
        "doc": "Products in the session's product bag with the number viewers see (\"No.13\").",
        "cols": {"session_id": "int", "item_id": "int", "display_no": "int"},
    },
    "live_pins": {
        "doc": "Host pinned / showed an item. One row per pin interval.",
        "cols": {"session_id": "int", "item_id": "int", "pin_ts": "int", "unpin_ts": "int"},
    },
    "live_chat": {
        "doc": "Every live chat message. role = viewer | host | system. ref_item_id is set when the message was sent from an item "
               "card (Tanya / product bag), else empty.",
        "cols": {"msg_id": "int", "session_id": "int", "user_id": "int", "role": "str", "ts": "int", "text": "str",
                 "ref_item_id": "Int64"},
    },
    "private_chat": {
        "doc": "Buyer <-> seller private chat. sender = buyer | seller. mentioned_item_id is set when a product card was shared.",
        "cols": {"msg_id": "int", "conversation_id": "int", "shop_id": "int", "user_id": "int", "sender": "str", "ts": "int",
                 "text": "str", "mentioned_item_id": "Int64"},
    },
    "atc_events": {
        "doc": "Add-to-cart events.",
        "cols": {"user_id": "int", "item_id": "int", "ts": "int", "session_id": "Int64"},
    },
    "orders": {
        "doc": "Order lines. status = completed | cancelled | returned | in_progress.",
        "cols": {"order_id": "int", "user_id": "int", "item_id": "int", "ts": "int", "gmv": "float", "status": "str",
                 "session_id": "Int64"},
    },
    "user_profiles": {
        "doc": "Buyer profile snapshot. Missing values allowed (become 'unknown').",
        "cols": {"user_id": "int", "gender": "str", "age": "Int64", "orders_365d": "Int64", "avg_order_value": "float",
                 "city_tier": "str"},
    },
}


class ContractError(ValueError):
    pass


def validate(name, df: pd.DataFrame) -> pd.DataFrame:
    """Check required columns exist and coerce types. Returns a new frame with exactly the contract columns."""
    spec = CONTRACTS[name]["cols"]
    missing = [c for c in spec if c not in df.columns]
    if missing:
        raise ContractError(f"{name}: missing columns {missing}; got {list(df.columns)}")
    out = df[list(spec)].copy()
    for c, t in spec.items():
        try:
            if t == "int":
                if out[c].isna().any():
                    raise ContractError(f"{name}.{c}: nulls in a non-nullable integer column ({int(out[c].isna().sum())} rows)")
                out[c] = pd.to_numeric(out[c]).astype("int64")
            elif t == "Int64":
                out[c] = pd.to_numeric(out[c], errors="coerce").astype("Int64")
            elif t == "float":
                out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
            else:
                out[c] = out[c].astype("string").fillna("")
        except (ValueError, TypeError) as e:
            raise ContractError(f"{name}.{c}: cannot convert to {t}: {e}") from e
    return out


def describe():
    """Markdown table of all contracts (used by README and the /v1/contracts endpoint)."""
    lines = []
    for n, s in CONTRACTS.items():
        lines.append(f"### {n}\n{s['doc']}\n\n| column | type |\n|---|---|")
        lines += [f"| {c} | {t} |" for c, t in s["cols"].items()]
        lines.append("")
    return "\n".join(lines)
