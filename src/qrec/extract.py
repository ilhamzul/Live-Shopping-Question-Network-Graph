"""Step 2: turn cleaned buyer messages into canonical questions ("intents"), and find what each listing already answers.

Backends (same interface, pick with --extractor):
  rule       : keyword/regex taxonomy (fast, free, deterministic; default for batch runs)
  claude-api : Claude via the Anthropic API, batched per product (needs ANTHROPIC_API_KEY); for higher recall on messy text
Only questions that the product can actually get are allowed (a lunch bag never gets "bisa air panas?").
Question-like messages that match no canonical question are kept in `unmapped` for taxonomy review.
"""
import re

import pandas as pd

from qengine import extract as _ex
from qengine.taxonomy import INTENTS, eligible_intents

QUESTION_HINT = re.compile(r"\?|\b(apa|apakah|berapa|bisa|ada|gimana|bagaimana|kapan|kenapa|mana|boleh|cocok|muat|tahan)\b")


def get_extractor(name="rule"):
    if name == "rule":
        return _ex.RuleExtractor()
    if name == "claude-api":
        return _ex.AnthropicAPIExtractor()
    raise ValueError(f"unknown extractor {name}")


def extract_questions(messages: pd.DataFrame, products: dict, extractor="rule"):
    """Returns (asks, unmapped). asks: one row per (message, question)."""
    ex = get_extractor(extractor)
    rows, unmapped = [], []
    for pid, g in messages.groupby("item_id"):
        p = products[pid]
        recs = [dict(msg_id=int(m), text=t) for m, t in zip(g.msg_id, g.text)]
        res = ex.extract(recs, p)
        for m in g.itertuples():
            hits = res.get(int(m.msg_id), {}).get("intents", [])
            if hits:
                for q in dict.fromkeys(hits):
                    rows.append((m.msg_id, q))
            elif QUESTION_HINT.search(m.text):
                unmapped.append(dict(msg_id=m.msg_id, item_id=pid, text=m.text))
    a = pd.DataFrame(rows, columns=["msg_id", "question_id"])
    asks = messages.merge(a, on="msg_id")
    return asks, pd.DataFrame(unmapped, columns=["msg_id", "item_id", "text"])


def listing_coverage(products: dict):
    """{item_id: set(question_id)} questions the product description already answers (so a chip would add nothing)."""
    ex = _ex.RuleExtractor()
    out = {}
    for pid, p in products.items():
        res = ex.extract([dict(msg_id=0, text=(p.get("description") or "").replace(p["name"], " "))], p)
        out[pid] = set(res[0]["intents"]) if res else set()
        # the rule extractor caps at 3 hits per message; scan sentence by sentence for full coverage
        for k, sent in enumerate(re.split(r"[.!\n]", p.get("description") or ""), 1):
            if sent.strip():
                out[pid].update(ex.extract([dict(msg_id=k, text=sent)], p)[k]["intents"])
    return out


def eligible_map(products: dict):
    return {pid: eligible_intents(p) for pid, p in products.items()}


def question_catalog():
    return {q: dict(label=d["label"], text=d["q"]) for q, d in INTENTS.items()}
