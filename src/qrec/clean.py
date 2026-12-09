"""Step 1: clean the raw tables and turn chat into product-linked buyer messages.

Output `messages` (one row per buyer message that refers to a known product):
  msg_id, channel (live|private), conv_key, user_id, item_id, ts, text, link_method, answered, answer_latency_s
plus cleaned orders / atc_events / products, and a report of how many rows each rule removed (data-quality audit trail).

Rules (all counted in the report):
  live : keep role=viewer; drop system/host (host messages are only used to detect answers); mask PII; normalise slang;
         drop empty/emoji-only/too-short; drop the untouched Tanya default text (a "show me" request, not a question);
         drop copy-paste spam (same text from >= N users in one session); drop double sends (same user+text within 60 s);
         link to a product: product card (ref_item_id) > "No.X" reference to the bag > item pinned at that moment; else drop.
  private: keep buyer messages; product = shared product card or product link, carried to later messages of the
         conversation until another product is mentioned; conversations without any product reference are dropped.
  answered: live = host reply addressed to the user (@user_id) or the asked item gets pinned within the answer window;
         private = seller reply within the answer window.
  orders: drop cancelled; keep returned as a flag; dedupe order lines.
"""
import json
import re

import numpy as np
import pandas as pd

from .config import CFG

TANYA_DEFAULT = "tolong tampilkan produk ini"
PHONE = re.compile(r"(?:\+?62|0)8[\d\s\-]{7,14}\d")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
URL = re.compile(r"https?://\S+")
LINK = re.compile(r"https?://[^\s/]+/product/(\d+)/(\d+)")
NO_REF = re.compile(r"^\s*(?:no\.?|nomor|nmr|yg nomor|yang nomor|#)\s*(\d{1,3})\b[\s:,.-]*", re.I)
EMOJI_ONLY = re.compile(r"^[\W_]+$", re.U)
SLANG = {r"\bbrp\b": "berapa", r"\bgk\b": "nggak", r"\bga\b": "nggak", r"\bgak\b": "nggak", r"\btdk\b": "tidak", r"\byg\b": "yang",
         r"\budh\b": "sudah", r"\bblm\b": "belum", r"\bbs\b": "bisa", r"\bkk\b": "kak", r"\bsm\b": "sama", r"\bdgn\b": "dengan"}
_SLANG = [(re.compile(k), v) for k, v in SLANG.items()]


def normalise(text: str) -> str:
    t = (text or "").lower()
    t = PHONE.sub("<phone>", t)
    t = EMAIL.sub("<email>", t)
    t = URL.sub(" ", t)
    for k, v in _SLANG:
        t = k.sub(v, t)
    t = re.sub(r"(.)\1{2,}", r"\1\1", t)          # "bangeeeet" -> "bangeet"
    return re.sub(r"\s+", " ", t).strip()


def _drop(report, key, n):
    report[key] = report.get(key, 0) + int(n)


# ------------------------------------------------------------------------------------------------------------- live
def clean_live(d, report):
    chat = d["live_chat"].copy()
    report["live_raw"] = len(chat)
    host = chat[chat.role == "host"]
    _drop(report, "live_drop_system_or_host", (chat.role != "viewer").sum())
    v = chat[chat.role == "viewer"].copy()
    v["raw_text"] = v["text"]
    v["text"] = v["text"].map(normalise)

    bad = (v.text.str.len() < CFG.min_question_chars) | v.text.str.match(EMOJI_ONLY)
    _drop(report, "live_drop_empty_or_emoji", bad.sum())
    v = v[~bad]

    tanya = v.text == TANYA_DEFAULT
    report["live_tanya_default_show_requests"] = int(tanya.sum())
    v = v[~tanya]

    spam_keys = v.groupby(["session_id", "text"]).user_id.nunique()
    spam_keys = set(spam_keys[spam_keys >= CFG.spam_min_users].index)
    spam = [(s, t) in spam_keys for s, t in zip(v.session_id, v.text)]
    _drop(report, "live_drop_spam", sum(spam))
    v = v[~np.array(spam, dtype=bool)]

    v = v.sort_values(["session_id", "user_id", "text", "ts"])
    prev_ts = v.groupby(["session_id", "user_id", "text"]).ts.shift()
    dup = (v.ts - prev_ts) <= CFG.dup_window_s
    _drop(report, "live_drop_duplicate", dup.sum())
    v = v[~dup.fillna(False)]

    # --- link to a product
    bag = d["live_session_items"]
    bag_map = {(s, n): i for s, n, i in zip(bag.session_id, bag.display_no, bag.item_id)}
    m = v.text.str.extract(NO_REF)[0]
    v["no_ref"] = pd.to_numeric(m, errors="coerce")
    v["text"] = v.text.str.replace(NO_REF, "", regex=True).str.strip()
    v["item_from_no"] = [bag_map.get((s, int(n))) if pd.notna(n) else None for s, n in zip(v.session_id, v.no_ref)]

    pins = d["live_pins"].sort_values("pin_ts")
    v = v.sort_values("ts")
    pinned = pd.merge_asof(v[["msg_id", "session_id", "ts"]], pins.rename(columns={"item_id": "pinned_item"}), left_on="ts", right_on="pin_ts",
                           by="session_id", direction="backward")
    ok = pinned.ts <= pinned.unpin_ts + CFG.pin_grace_s
    pinned_item = dict(zip(pinned.msg_id[ok], pinned.pinned_item[ok]))
    item, how = [], []
    for mid, ref, frm_no in zip(v.msg_id, v.ref_item_id, v.item_from_no):
        if pd.notna(ref):
            item.append(int(ref)); how.append("product_card")
        elif pd.notna(frm_no):
            item.append(int(frm_no)); how.append("bag_number")
        elif mid in pinned_item:
            item.append(int(pinned_item[mid])); how.append("pinned_at_time")
        else:
            item.append(None); how.append(None)
    v["item_id"], v["link_method"] = item, how
    _drop(report, "live_drop_no_product", v.item_id.isna().sum())
    v = v[v.item_id.notna()].copy()
    v["item_id"] = v.item_id.astype("int64")
    report["live_link_methods"] = v.link_method.value_counts().to_dict()

    # --- answered: host reply addressed to this user, or the item gets pinned, within the window
    mention = host.text.str.extract(r"@(\d+)")[0]
    hm = pd.DataFrame({"session_id": host.session_id, "user_id": pd.to_numeric(mention, errors="coerce"), "rts": host.ts}).dropna()
    hm["user_id"] = hm.user_id.astype("int64")
    hm = hm.sort_values("rts")
    a = pd.merge_asof(v[["msg_id", "session_id", "user_id", "ts"]].sort_values("ts"), hm, left_on="ts", right_on="rts",
                      by=["session_id", "user_id"], direction="forward")
    lat_reply = (a.rts - a.ts).where(a.rts - a.ts <= CFG.live_answer_window_s)
    p2 = pins.rename(columns={"pin_ts": "pts"})[["session_id", "item_id", "pts"]].sort_values("pts")
    b = pd.merge_asof(v[["msg_id", "session_id", "item_id", "ts"]].sort_values("ts"), p2, left_on="ts", right_on="pts",
                      by=["session_id", "item_id"], direction="forward")
    lat_pin = (b.pts - b.ts).where((b.pts - b.ts <= CFG.live_answer_window_s) & (b.pts > b.ts))
    lat = pd.concat([pd.Series(lat_reply.values, index=a.msg_id), pd.Series(lat_pin.values, index=b.msg_id)], axis=1).min(axis=1)
    v["answer_latency_s"] = v.msg_id.map(lat)
    v["answered"] = v.answer_latency_s.notna().astype(int)
    v["channel"] = "live"
    v["conv_key"] = "L" + v.session_id.astype(str) + ":" + v.user_id.astype(str) + ":" + v.item_id.astype(str)
    report["live_clean"] = len(v)
    return v


# ---------------------------------------------------------------------------------------------------------- private
def clean_private(d, report):
    pc = d["private_chat"].sort_values(["conversation_id", "ts", "msg_id"]).copy()
    report["private_raw"] = len(pc)
    seller = pc[pc.sender == "seller"]
    b = pc[pc.sender == "buyer"].copy()
    _drop(report, "private_drop_seller", len(pc) - len(b))
    link_item = b.text.str.extract(LINK)
    b["item_link"] = pd.to_numeric(link_item[1], errors="coerce")
    b["item_ref"] = b.mentioned_item_id.astype("float").fillna(b.item_link.astype("float"))
    b["item_id"] = b.groupby("conversation_id").item_ref.ffill()          # product carries over until a new one is mentioned
    _drop(report, "private_drop_no_product", b.item_id.isna().sum())
    b = b[b.item_id.notna()].copy()
    b["item_id"] = b.item_id.astype("int64")
    b["link_method"] = np.where(b.mentioned_item_id.notna(), "product_card", np.where(b.item_link.notna(), "product_link", "carried_over"))
    b["text"] = b.text.map(normalise)
    bad = b.text.str.len() < CFG.min_question_chars
    _drop(report, "private_drop_empty", bad.sum())
    b = b[~bad]
    b = b.sort_values(["conversation_id", "text", "ts"])
    dup = (b.ts - b.groupby(["conversation_id", "text"]).ts.shift()) <= CFG.dup_window_s
    _drop(report, "private_drop_duplicate", dup.sum())
    b = b[~dup.fillna(False)]

    s = seller[["conversation_id", "ts"]].rename(columns={"ts": "rts"}).sort_values("rts")
    a = pd.merge_asof(b[["msg_id", "conversation_id", "ts"]].sort_values("ts"), s, left_on="ts", right_on="rts", by="conversation_id",
                      direction="forward", allow_exact_matches=False)
    lat = (a.rts - a.ts).where(a.rts - a.ts <= CFG.pc_answer_window_s)
    b["answer_latency_s"] = b.msg_id.map(pd.Series(lat.values, index=a.msg_id))
    b["answered"] = b.answer_latency_s.notna().astype(int)
    b["channel"] = "private"
    b["session_id"] = pd.NA
    b["conv_key"] = "P" + b.conversation_id.astype(str) + ":" + b.item_id.astype(str)
    report["private_clean"] = len(b)
    return b


# ------------------------------------------------------------------------------------------------------- the rest
def clean_orders(d, report):
    o = d["orders"].drop_duplicates(["order_id", "item_id"])
    _drop(report, "orders_drop_duplicate", len(d["orders"]) - len(o))
    canc = o.status.str.lower().eq("cancelled")
    _drop(report, "orders_drop_cancelled", canc.sum())
    o = o[~canc].copy()
    o["returned"] = o.status.str.lower().eq("returned").astype(int)
    return o


def clean_atc(d, report):
    a = d["atc_events"].drop_duplicates(["user_id", "item_id", "ts"])
    _drop(report, "atc_drop_duplicate", len(d["atc_events"]) - len(a))
    return a


def product_dicts(d):
    """Products in the shape the question taxonomy expects: attrs + shop flags."""
    out = {}
    for r in d["products"].itertuples():
        attrs = json.loads(r.attributes_json or "{}")
        shop = {"cod": bool(attrs.pop("shop_cod", True)), "voucher": bool(attrs.pop("shop_voucher", True))}
        out[int(r.item_id)] = dict(item_id=int(r.item_id), shop_id=int(r.shop_id), name=r.name, category=r.category, price=float(r.price or 0),
                                   stock=int(r.stock) if pd.notna(r.stock) else 999,
                                   attrs=attrs, shop=shop, description=r.description)
    return out


def clean_all(d):
    report = {}
    live, priv = clean_live(d, report), clean_private(d, report)
    cols = ["msg_id", "channel", "conv_key", "session_id", "user_id", "item_id", "ts", "text", "link_method", "answered", "answer_latency_s"]
    msgs = pd.concat([live[cols], priv[cols]], ignore_index=True)
    products = product_dicts(d)
    unknown = ~msgs.item_id.isin(products.keys())
    _drop(report, "messages_drop_unknown_item", unknown.sum())
    msgs = msgs[~unknown].reset_index(drop=True)
    return dict(messages=msgs, orders=clean_orders(d, report), atc=clean_atc(d, report), products=products,
                profiles=d["user_profiles"]), report
