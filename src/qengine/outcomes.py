"""Dummy outcomes with PLANTED effects, so value-aware ranking can be demonstrated end to end.

Everything here is a simulation assumption (not real platform data):
- listing_coverage: for each (product, question), does the product listing already answer it? Shop-level questions mostly yes, attribute questions mostly no.
- an asker's order probability is higher than average (selection: askers already want to buy), so raw "asked vs not asked" would overstate the effect;
- whether the question got answered is random (the quasi-experiment described in storybrand_framework.md: answered vs unanswered askers);
- an answer only changes the outcome when the listing did NOT already answer it;
- planted order lift and return reduction differ by question (fit/size/compatibility matter most, generic COD/ongkir least).
"""
import random

from .economics import MARGIN, RETURN_COST
from .taxonomy import INTENTS, eligible_intents

SHOP_LEVEL = {"cod", "ongkir", "voucher", "original", "retur"}
FASHION = {"dress", "kemeja", "jeans", "sneakers", "sandal", "hijab"}

LIFT = dict(ukuran=.06, fit=.07, kompatibel=.08, storage=.06, bpom=.05, halal=.04, jenis_kulit=.05, muat_laptop=.05, oven=.04, microwave=.04, panas=.035, bocor=.035,
            dingin=.03, tahan_air=.03, baterai=.03, ios=.04, muat_bekal=.03, retur=.03, original=.03, kapasitas_ml=.025, kapasitas_l=.025, tahan_lama=.04, uv=.025,
            cuci=.02, bahan=.02, garansi=.02, cod=.02, voucher=.02, anc=.02, anti_licin=.02, cup_holder=.02, warna=.015, ongkir=.015, stok=.01)
RED = dict(fit=.08, ukuran=.06, kompatibel=.07, muat_laptop=.05, jenis_kulit=.04, bahan=.03, tahan_air=.03, storage=.03, warna=.02, oven=.02, microwave=.02, ios=.04,
           tahan_lama=.03, cod=0, ongkir=0, voucher=0, stok=0)
BASE_ORDER = dict(smartphone=.03, kitchen=.04, jam=.04, sneakers=.05, snack=.12, kopi=.11, hijab=.09, skincare=.08, makeup=.08)
BASE_RETURN = dict(dress=.12, kemeja=.11, jeans=.11, sneakers=.10, sandal=.09, hijab=.08, smartphone=.05, snack=.01, kopi=.01, petfood=.02)
ASKER_BOOST = 1.6    # askers are more likely to buy anyway


def listing_prob(intent):
    return .85 if intent in SHOP_LEVEL else (.5 if intent == "garansi" else (.1 if intent == "stok" else .25))


_L = {q: LIFT.get(q, .02) for q in INTENTS}
_R = {q: RED.get(q, .01) for q in INTENTS}


def use_world(name):
    """"aligned": the questions that help most are also the most asked (planted default).
    "independent": which questions help is unrelated to how often they are asked (same effect sizes, randomly reassigned)."""
    global _L, _R
    ids = sorted(INTENTS)
    perm = list(range(len(ids)))
    if name == "independent":
        random.Random(5).shuffle(perm)
    _L = {q: LIFT.get(ids[perm[k]], .02) for k, q in enumerate(ids)}
    _R = {q: RED.get(ids[perm[k]], .01) for k, q in enumerate(ids)}


def lift(cat, q):
    return _L[q] * (1.3 if cat in FASHION and q in {"fit", "ukuran", "bahan"} else 1.0)


def reduction(cat, q):
    return _R[q] * (1.3 if cat in FASHION and q in {"fit", "ukuran", "bahan"} else 1.0)


def true_value(p, q):
    """Planted expected money per answered asker WHEN the listing does not already answer the question."""
    cat, price = p["category"], p["price"]
    order_p = min(.9, BASE_ORDER.get(cat, .06) * ASKER_BOOST + lift(cat, q))
    return lift(cat, q) * price * MARGIN + reduction(cat, q) * order_p * price * RETURN_COST


def simulate_outcomes(con, products, seed=21, scale=1):
    """scale = how many independent outcome draws per thread (a stand-in for real-world volume; the toy chat data is tiny)."""
    r = random.Random(seed)
    con.execute("DELETE FROM listing_coverage")
    con.execute("DELETE FROM outcomes")
    cov = []
    listing = {}
    for pid, p in products.items():
        for q in eligible_intents(p):
            a = int(r.random() < listing_prob(q))
            listing[(pid, q)] = a
            cov.append((pid, q, a))
    con.executemany("INSERT INTO listing_coverage VALUES(?,?,?)", cov)
    rows = con.execute("""SELECT m.thread_id, m.user_id, m.product_id, g.intents_json FROM raw_messages m JOIN gt_intents g USING(msg_id)
                          WHERE m.product_id IS NOT NULL ORDER BY m.ts, m.msg_id""").fetchall()
    import json
    th = {}
    for x in rows:
        t = th.setdefault(x["thread_id"], dict(user=x["user_id"], pid=x["product_id"], intents=set()))
        t["intents"].update(json.loads(x["intents_json"]))
    out = []
    for tid, t in th.items():
        if not t["intents"]:
            continue
        p = products[t["pid"]]
        cat = p["category"]
        for rep in range(scale):
            answered = r.random() < .6                  # independent of intent: the quasi-random "host answered it or not"
            gain = red = 0.0
            if answered:
                for q in t["intents"]:
                    if listing.get((t["pid"], q), 1) == 0:   # only a missing listing answer can be helped by an answer
                        gain += lift(cat, q)
                        red += reduction(cat, q)
            ordered = r.random() < min(.9, BASE_ORDER.get(cat, .06) * ASKER_BOOST + gain)
            returned = ordered and r.random() < max(0.0, BASE_RETURN.get(cat, .06) - red)
            out.append((tid if rep == 0 else f"{tid}#{rep}", t["user"], t["pid"], int(answered), int(ordered), int(returned), p["price"] if ordered else 0))
    con.executemany("INSERT INTO outcomes VALUES(?,?,?,?,?,?,?)", out)
    con.commit()
    return len(cov), len(out)
