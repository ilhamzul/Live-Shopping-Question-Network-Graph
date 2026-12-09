"""Dummy question data for the two sources the engine learns from.

 live_followup : free-text question a viewer typed after the host pinned the product (user -> sequence of questions)
 private_chat  : buyer -> seller private chat; product is mentioned by "[Produk #id] name" or by a product link, usually
                 only in the FIRST message of the thread (later messages inherit the product), ~10% have no usable reference.
Ground-truth intents are stored separately (gt_intents) only to evaluate the extractor and the recommender.
"""
import math
import random

from .taxonomy import INTENTS, RELATED, TRANSACTIONAL, eligible_intents

GREET = ["", "", "", "kak ", "min ", "permisi kak, ", "halo kak, ", "gan ", "kakak "]
TAIL = ["", "", "", " ya", " kak", " dong", "??", " yaa", " plis"]
CHATTER_LIVE = ["makasih kak", "ok kak", "gass", "cakep banget", "halo semua", "mau checkout dulu", "oke noted"]


def _typo(s, r):
    if len(s) < 6 or r.random() > .12:
        return s
    i = r.randrange(1, len(s) - 1)
    return s[:i] + (s[i] * 2 if r.random() < .5 else "") + s[i + 1:]


def phrase(intent_id, r):
    t = r.choice(INTENTS[intent_id]["para"])
    return _typo(r.choice(GREET) + t + r.choice(TAIL), r)


def _weights(product, source, tilt):
    w = {}
    for i in eligible_intents(product):
        trans = i in TRANSACTIONAL
        bias = (0.7 if trans else 1.5) if source == "live" else (1.6 if trans else 0.8)
        w[i] = INTENTS[i]["base"] * bias * tilt[i]
    return w


def _draw(w, r, prev=None, taken=()):
    items = [(i, v * (4.0 if prev and any(prev in g and i in g for g in RELATED) else 1.0)) for i, v in w.items() if i not in taken]
    tot = sum(v for _, v in items)
    x = r.random() * tot
    for i, v in items:
        x -= v
        if x <= 0:
            return i
    return items[-1][0]


def simulate(products, seed=11):
    r = random.Random(seed)
    msgs, uid, sess = [], 0, 0
    base_ts = 1_764_000_000
    for p in products:
        pid = p["item_id"]
        tilt = {i: math.exp(r.gauss(0, .45)) for i in eligible_intents(p)}
        pop = min(250, max(2, int(math.exp(r.gauss(math.log(28), 1.0)))))
        w_live, w_pc = _weights(p, "live", tilt), _weights(p, "pc", tilt)
        # ---- live follow-up episodes ----
        for _ in range(int(pop * .7)):
            uid += 1
            sess = r.randrange(1, 400)
            n = r.choices([1, 2, 3], [.5, .35, .15])[0]
            ts = base_ts + r.randrange(0, 20) * 86400 + r.randrange(0, 80000)
            prev, taken = None, []
            for _s in range(n):
                if r.random() < .08:
                    msgs.append(dict(source="live_followup", thread_id=f"L{sess}-{pid}-{uid}", user_id=f"u{uid}", ts=ts, text=r.choice(CHATTER_LIVE),
                                     product_id=pid, product_ref=None, gt=[]))
                    ts += r.randrange(5, 30)
                i = _draw(w_live, r, prev, taken)
                gt = [i]
                text = phrase(i, r)
                if r.random() < .10 and len(taken) + 1 < len(w_live):  # two questions in one message
                    j = _draw(w_live, r, i, taken + [i])
                    gt.append(j)
                    text += " dan " + r.choice(INTENTS[j]["para"])
                msgs.append(dict(source="live_followup", thread_id=f"L{sess}-{pid}-{uid}", user_id=f"u{uid}", ts=ts, text=text,
                                 product_id=pid, product_ref=None, gt=gt))
                taken += gt
                prev = gt[-1]
                ts += r.randrange(8, 45)
        # ---- seller private chat threads ----
        for _ in range(int(pop * .6)):
            uid += 1
            tid = f"P{uid}"
            ts = base_ts + r.randrange(0, 20) * 86400 + r.randrange(0, 80000)
            style = r.choices(["tag", "link", "none"], [.55, .35, .10])[0]
            ref = {"tag": f"[Produk #{pid}] {p['name']}", "link": f"https://shop.example/product/{p['shop_id']}/{pid}", "none": None}[style]
            n = r.choices([1, 2], [.65, .35])[0]
            first_inline = r.random() < .6
            prev, taken = None, []
            for k in range(n):
                i = _draw(w_pc, r, prev, taken)
                gt = [i]
                text = phrase(i, r)
                if k == 0 and ref and not first_inline:
                    msgs.append(dict(source="private_chat", thread_id=tid, user_id=f"u{uid}", ts=ts, text=r.choice(["halo kak", "permisi", "tanya dong kak"]),
                                     product_id=None, product_ref=ref, gt=[]))
                    ts += r.randrange(10, 60)
                    ref_here = None
                else:
                    ref_here = ref if k == 0 else None
                    if ref_here:
                        text = f"{ref_here} {text}"
                msgs.append(dict(source="private_chat", thread_id=tid, user_id=f"u{uid}", ts=ts, text=text, product_id=None,
                                 product_ref=ref_here if k == 0 else None, gt=gt))
                taken += gt
                prev = i
                ts += r.randrange(20, 300)
    msgs.sort(key=lambda m: m["ts"])
    for k, m in enumerate(msgs, 1):
        m["msg_id"] = k
    return msgs


def save(con, msgs):
    import json
    con.executemany("INSERT INTO raw_messages VALUES(?,?,?,?,?,?,?,?)",
                    [(m["msg_id"], m["source"], m["thread_id"], m["user_id"], m["ts"], m["text"], m["product_id"], m["product_ref"]) for m in msgs])
    con.executemany("INSERT INTO gt_intents VALUES(?,?)", [(m["msg_id"], json.dumps(m["gt"])) for m in msgs])
    con.commit()
