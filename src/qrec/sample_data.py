"""Synthetic data in the exact shape of the 9 input contracts, deliberately dirty, with PLANTED effects.

Why: real platform tables are not part of this repo. The sample lets the whole pipeline, the API and the tests run
end to end, and lets the tests check that the engine RECOVERS known truths:
  - which questions lift orders / add-to-cart (TRUTH["order_lift"], TRUTH["atc_lift"])
  - which segments ask which questions more (TRUTH["seg_ask"])
  - for which segments a question converts better (TRUTH["seg_lift"])
Nothing here is a real platform number.

Dirt injected on purpose (the cleaning step must handle it): system messages, host messages, emoji-only and chatter,
duplicate sends, copy-paste spam across many users, phone numbers (PII), "No.X" references to non-pinned items,
Tanya default text without a question, private chats with no product reference, cancelled / returned orders,
background ATC/orders unrelated to any question, users without a profile row.
"""
import json
import math
import random

import pandas as pd

from qengine.catalog import generate_products
from qengine.outcomes import LIFT, RED, BASE_RETURN
from qengine.simulate import phrase, CHATTER_LIVE
from qengine.taxonomy import INTENTS, RELATED, TRANSACTIONAL, eligible_intents

TANYA_DEFAULT = "Tolong tampilkan produk ini"
BASE_TS = 1_764_547_200          # 2025-12-01 00:00 UTC
DAY = 86400

# ---- planted truths -------------------------------------------------------------------------------------------------
LIFT_SCALE = 2.0   # planted effects are scaled up so a laptop-sized sample has enough power to recover them (real data has far more volume)
ORDER_LIFT = {q: LIFT_SCALE * LIFT.get(q, .02) for q in INTENTS}    # absolute order-rate lift when an asker gets an answer
ATC_LIFT = {q: min(.25, 1.8 * v) for q, v in ORDER_LIFT.items()}    # add-to-cart reacts more strongly than orders
SEG_ASK = {   # segment -> {question: multiplier on how often this segment asks it}
    "stage:new": {"cod": 3.0, "retur": 3.0, "original": 2.5, "garansi": 1.6},
    "price:budget": {"voucher": 3.0, "ongkir": 2.5, "cod": 1.5},
    "price:premium": {"original": 2.0, "garansi": 2.0},
    "stage:loyal": {"ukuran": 1.6, "fit": 1.6, "stok": 1.8},
}
SEG_LIFT = {  # segment -> {question: multiplier on the order/ATC lift of an answer for this segment}
    "stage:new": {"retur": 3.0, "original": 3.0, "cod": 2.5},
    "price:budget": {"voucher": 3.0, "ongkir": 2.0},
    "stage:loyal": {q: 0.5 for q in TRANSACTIONAL},
}
TRUTH = dict(order_lift=ORDER_LIFT, atc_lift=ATC_LIFT, seg_ask=SEG_ASK, seg_lift=SEG_LIFT)

BASE_ATC = 0.18
BASE_ORDER = dict(smartphone=.03, kitchen=.04, jam=.04, sneakers=.05, snack=.12, kopi=.11, hijab=.09, skincare=.08, makeup=.08)
SHOP_LEVEL = {"cod", "ongkir", "voucher", "original", "retur"}


def user_segments(prof):
    """Same bucketing as qrec.profiles (kept here so the generator does not import the code under test)."""
    if prof is None:
        return []
    o, aov = prof["orders_365d"], prof["avg_order_value"]
    seg = ["stage:" + ("new" if o == 0 else "loyal" if o >= 6 else "casual")]
    seg.append("price:" + ("budget" if aov < 75_000 else "premium" if aov > 250_000 else "mid"))
    return seg


def _mult(table, segs, q):
    m = 1.0
    for s in segs:
        m *= table.get(s, {}).get(q, 1.0)
    return m


def _desc(p, covered):
    parts = [p["name"] + "."]
    for q in covered:
        try:
            parts.append(INTENTS[q]["ans"](p) + ".")
        except Exception:
            pass
    return " ".join(parts)


def generate(seed=7, n_users=20000, n_sessions=900, n_private=20000):
    r = random.Random(seed)
    prods = generate_products()
    P = {p["item_id"]: p for p in prods}

    # ---- products (+ which questions the listing already answers, via the description text)
    prod_rows, covered = [], {}
    TRUTH["covered"] = covered          # filled below; exposed so tests can compare detected vs true listing coverage
    for p in prods:
        el = eligible_intents(p)
        cov = [q for q in el if r.random() < (.8 if q in SHOP_LEVEL else .5 if q == "garansi" else .22)]
        covered[p["item_id"]] = set(cov)
        attrs = dict(p["attrs"], shop_cod=p["shop"]["cod"], shop_voucher=p["shop"]["voucher"])
        prod_rows.append(dict(item_id=p["item_id"], shop_id=p["shop_id"], name=p["name"], category=p["category"], price=p["price"], stock=p["stock"],
                              attributes_json=json.dumps(attrs, ensure_ascii=False), description=_desc(p, cov)))
    tilt = {p["item_id"]: {q: math.exp(r.gauss(0, .4)) for q in eligible_intents(p)} for p in prods}
    pop = {p["item_id"]: math.exp(r.gauss(0, .7)) for p in prods}

    # ---- users
    profiles, segs = {}, {}
    prof_rows = []
    for u in range(1, n_users + 1):
        uid = 10_000_000 + u
        o = 0 if r.random() < .3 else (r.randint(1, 5) if r.random() < .6 else r.randint(6, 60))
        aov = math.exp(r.gauss(math.log(120_000), .8))
        prof = dict(user_id=uid, gender=r.choices(["F", "M", ""], [.62, .35, .03])[0], age=(r.randint(17, 58) if r.random() > .05 else None),
                    orders_365d=o, avg_order_value=round(aov, -2) if o else None, city_tier=r.choice(["T1", "T2", "T3"]))
        if not o:
            prof["avg_order_value"] = round(math.exp(r.gauss(math.log(100_000), .8)), -2)   # browsing price level for new buyers
        if r.random() < .03:      # no profile row at all
            segs[uid] = []
            continue
        prof_rows.append(prof)
        profiles[uid] = prof
        segs[uid] = user_segments(prof)
    users = list(segs)

    atc, orders = [], []
    oid = [9_000_000]

    def outcome(uid, pid, q, answered, ts, session_id, channel):
        p = P[pid]
        s = segs[uid]
        gain = answered and q not in covered[pid]
        sl = _mult(SEG_LIFT, s, q) if gain else 0
        base_o = BASE_ORDER.get(p["category"], .06) * 1.6 * (1.3 if "stage:loyal" in s else 1.0)
        p_atc = min(.95, BASE_ATC + (ATC_LIFT[q] * sl if gain else 0))
        p_ord = min(.9, base_o + (ORDER_LIFT[q] * sl if gain else 0))
        if channel == "private":
            p_atc, p_ord = min(.95, p_atc * 1.1), min(.9, p_ord * 1.15)
        did_atc = r.random() < p_atc
        if did_atc:
            atc.append(dict(user_id=uid, item_id=pid, ts=ts + r.randint(20, 1800), session_id=session_id))
        if r.random() < p_ord:
            if not did_atc and r.random() < .7:
                atc.append(dict(user_id=uid, item_id=pid, ts=ts + r.randint(20, 900), session_id=session_id))
            oid[0] += 1
            red = RED.get(q, .01) * (1 if gain else 0)
            st = "cancelled" if r.random() < .04 else ("returned" if r.random() < max(0, BASE_RETURN.get(p["category"], .06) - red) else "completed")
            orders.append(dict(order_id=oid[0], user_id=uid, item_id=pid, ts=ts + r.randint(60, 30000), gmv=float(p["price"]), status=st,
                                session_id=session_id))

    def draw_q(pid, uid, prev=None, taken=()):
        w = []
        for q, t in tilt[pid].items():
            if q in taken:
                continue
            v = INTENTS[q]["base"] * t * _mult(SEG_ASK, segs[uid], q)
            if prev and any(prev in g and q in g for g in RELATED):
                v *= 4
            w.append((q, v))
        x = r.random() * sum(v for _, v in w)
        for q, v in w:
            x -= v
            if x <= 0:
                return q
        return w[-1][0]

    # ---- live sessions
    sessions, bag_rows, pins, chat = [], [], [], []
    mid = [0]

    def msg(**kw):
        mid[0] += 1
        chat.append(dict(msg_id=mid[0], ref_item_id=None, **kw))

    shops = sorted({p["shop_id"] for p in prods})
    for sid in range(1, n_sessions + 1):
        session_id = 70_000 + sid
        shop = r.choice(shops)
        items = [p["item_id"] for p in prods if p["shop_id"] == shop]
        r.shuffle(items)
        bag = items[:r.randint(8, min(14, len(items)))]
        start = BASE_TS + r.randrange(0, 28) * DAY + r.randrange(10, 22) * 3600
        no = {pid: k + 1 for k, pid in enumerate(bag)}
        for pid in bag:
            bag_rows.append(dict(session_id=session_id, item_id=pid, display_no=no[pid]))
        viewers = r.sample(users, r.randint(60, 220))
        t = start + 60
        spam_text = r.choice(["cek profil aku kak promo murah wa 0812-3456-7890", "follow balik ya kak 🙏🙏"]) if r.random() < .12 else None
        for pid in bag:
            dur = r.randint(150, 420)
            pins.append(dict(session_id=session_id, item_id=pid, pin_ts=t, unpin_ts=t + dur))
            msg(session_id=session_id, user_id=0, role="system", ts=t, text=f"Host menampilkan No.{no[pid]}")
            for _ in range(r.randint(4, 14)):   # chatter / noise
                u = r.choice(viewers)
                msg(session_id=session_id, user_id=u, role="viewer", ts=t + r.randint(0, dur), text=r.choice(CHATTER_LIVE + ["😍😍", "🔥", "wkwk", "halo kak"]))
            if spam_text:
                for u in r.sample(viewers, 10):
                    msg(session_id=session_id, user_id=u, role="viewer", ts=t + r.randint(0, dur), text=spam_text)
            for _ in range(r.randint(1, 4)):    # Tanya with the untouched default text: a "show me" request, not a question
                u = r.choice(viewers)
                msg(session_id=session_id, user_id=u, role="viewer", ts=t + r.randint(0, dur), text=TANYA_DEFAULT)
                chat[-1]["ref_item_id"] = r.choice(bag)
            n_q = max(0, int(r.gauss(4.5 * pop[pid], 2)))
            for _ in range(n_q):
                u = r.choice(viewers)
                ts = t + r.randint(5, dur - 5)
                target, prefix, ref = pid, "", None
                x = r.random()
                if x < .15 and len(bag) > 1:                        # asks about another bag item by number
                    target = r.choice([i for i in bag if i != pid])
                    prefix = r.choice([f"No.{no[target]} ", f"no {no[target]} ", f"yg nomor {no[target]} "])
                elif x < .25:                                        # Tanya card, user rewrote the default text
                    ref = pid
                prev, taken = None, []
                for k in range(1 if r.random() < .7 else 2):
                    q = draw_q(target, u, prev, taken)
                    text = prefix + phrase(q, r)
                    if r.random() < .03:
                        text += " wa aku 0813 9988 7766"
                    msg(session_id=session_id, user_id=u, role="viewer", ts=ts, text=text)
                    chat[-1]["ref_item_id"] = ref
                    if r.random() < .05:                             # double send
                        msg(session_id=session_id, user_id=u, role="viewer", ts=ts + r.randint(1, 20), text=text)
                    answered = r.random() < .55
                    if answered:
                        msg(session_id=session_id, user_id=900_000 + shop, role="host", ts=ts + r.randint(15, 170),
                            text=f"@{u} iya kak, {INTENTS[q]['ans'](P[target])}")
                    elif r.random() < .1:
                        msg(session_id=session_id, user_id=900_000 + shop, role="host", ts=ts + r.randint(400, 900), text=f"@{u} maaf kak baru kebaca 🙏")
                    outcome(u, target, q, answered, ts, session_id, "live")
                    prev, taken = q, taken + [q]
                    ts += r.randint(20, 80)
            t += dur + r.randint(10, 40)
        sessions.append(dict(session_id=session_id, shop_id=shop, start_ts=start, end_ts=t + 60))

    # ---- private chat
    pc = []
    pmid = [5_000_000]
    items_by_pop = [p["item_id"] for p in prods]
    weights = [pop[i] for i in items_by_pop]

    def pmsg(**kw):
        pmid[0] += 1
        pc.append(dict(msg_id=pmid[0], mentioned_item_id=None, **kw))

    for c in range(1, n_private + 1):
        conv = 600_000 + c
        u = r.choice(users)
        pid = r.choices(items_by_pop, weights)[0]
        shop = P[pid]["shop_id"]
        ts = BASE_TS + r.randrange(0, 28) * DAY + r.randrange(0, DAY)
        style = r.choices(["card", "link", "none"], [.7, .2, .1])[0]
        if style == "card":
            pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="buyer", ts=ts, text="")
            pc[-1]["mentioned_item_id"] = pid
        elif style == "link":
            pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="buyer", ts=ts, text=f"https://shop.example/product/{shop}/{pid}")
        else:
            pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="buyer", ts=ts, text=r.choice(["halo kak", "permisi kak"]))
        prev, taken = None, []
        ts += r.randint(5, 60)
        for k in range(1 if r.random() < .65 else 2):
            q = draw_q(pid, u, prev, taken)
            pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="buyer", ts=ts, text=phrase(q, r))
            answered = r.random() < .7
            if answered:
                pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="seller", ts=ts + r.randint(30, 3000), text=f"Halo kak, {INTENTS[q]['ans'](P[pid])}")
            elif r.random() < .3:
                pmsg(conversation_id=conv, shop_id=shop, user_id=u, sender="seller", ts=ts + r.randint(4 * 3600, 20 * 3600), text="maaf kak telat balas")
            if style != "none":
                outcome(u, pid, q, answered, ts, None, "private")
            prev, taken = q, taken + [q]
            ts += r.randint(60, 600)

    # ---- background behaviour unrelated to any question
    for _ in range(20000):
        u, pid = r.choice(users), r.choice(items_by_pop)
        atc.append(dict(user_id=u, item_id=pid, ts=BASE_TS + r.randrange(0, 30 * DAY), session_id=None))
    for _ in range(5000):
        u, pid = r.choice(users), r.choice(items_by_pop)
        oid[0] += 1
        orders.append(dict(order_id=oid[0], user_id=u, item_id=pid, ts=BASE_TS + r.randrange(0, 30 * DAY), gmv=float(P[pid]["price"]),
                           status="completed", session_id=None))

    df = lambda rows: pd.DataFrame(rows)
    return dict(products=df(prod_rows), live_sessions=df(sessions), live_session_items=df(bag_rows), live_pins=df(pins),
                live_chat=df(chat), private_chat=df(pc), atc_events=df(atc), orders=df(orders), user_profiles=df(prof_rows))
