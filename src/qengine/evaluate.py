"""Offline hold-out evaluation: train the graph on 80% of users, test on the other 20% (using ground-truth question sequences).
hit@k = the question the viewer actually asked is among the k chips shown."""
import json
from collections import defaultdict

from .economics import ASK_RATE
from .graph import build_graph
from .outcomes import true_value
from .recommend import Engine
from .taxonomy import eligible_intents


def _uid(u):
    return int(u[1:])


def _threads_gt(con):
    rows = con.execute("""SELECT m.thread_id, m.user_id, m.product_id, g.intents_json FROM raw_messages m JOIN gt_intents g USING(msg_id)
                          WHERE m.product_id IS NOT NULL ORDER BY m.ts, m.msg_id""").fetchall()
    th = defaultdict(lambda: dict(seq=[], user=None, pid=None))
    for r in rows:
        t = th[r["thread_id"]]
        t["user"], t["pid"] = r["user_id"], r["product_id"]
        t["seq"] += json.loads(r["intents_json"])
    for t in th.values():
        t["seq"] = [i for k, i in enumerate(t["seq"]) if k == 0 or i != t["seq"][k - 1]]
    return {k: v for k, v in th.items() if v["seq"]}


def evaluate(con, products, backend="rule", k=3, cold_below=10):
    users = {r["user_id"] for r in con.execute("SELECT DISTINCT user_id FROM raw_messages WHERE product_id IS NOT NULL")}
    test_users = {u for u in users if _uid(u) % 5 == 0}
    g = build_graph(con, products, backend, exclude_users=test_users)
    eng = Engine(products, g, rank="popularity")
    pop_only = Engine(products, g, lam=0.0, rank="popularity")
    ths = [t for t in _threads_gt(con).values() if t["user"] in test_users]

    def train_n(pid):
        return sum(sum(s.values()) for s in g.ask.get(("p", pid), {}).values())

    def cat_top(pid, scope):
        p = products[pid]
        el = eligible_intents(p)
        return sorted(el, key=lambda q: -sum(g.ask.get(scope, {}).get(q, {}).values()))[:k]

    res = defaultdict(lambda: [0, 0])  # name -> [hits, n]

    def add(name, hit):
        res[name][0] += hit
        res[name][1] += 1

    for t in ths:
        pid, seq = t["pid"], t["seq"]
        cold = train_n(pid) < cold_below
        tag = "cold" if cold else "warm"
        first = [i["id"] for i in eng.first_tanya(pid, k=k)["items"]]
        for nm, top in (("first/engine", first), ("first/category_pop", cat_top(pid, ("c", products[pid]["category"]))), ("first/global_pop", cat_top(pid, ("g",)))):
            add(nm, seq[0] in top)
            add(f"{nm}/{tag}", seq[0] in top)
        if len(seq) >= 2:
            fu = [i["id"] for i in eng.followup(pid, asked=[seq[0]], k=k)["items"]]
            fp = [i["id"] for i in pop_only.followup(pid, asked=[seq[0]], k=k)["items"]]
            E = [q for q in eligible_intents(products[pid]) if q != seq[0]]
            add("followup/engine(graph)", seq[1] in fu)
            add("followup/popularity_only", seq[1] in fp)
            add("followup/random", min(k, len(E)) / max(len(E), 1))
            add(f"followup/engine(graph)/{tag}", seq[1] in fu)
    return {name: dict(hit_at_k=round(h / n, 3), n=n) for name, (h, n) in sorted(res.items())}


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0] * len(xs)
    for pos, i in enumerate(order):
        r[i] = pos
    return r


def spearman(a, b):
    ra, rb, n = _ranks(a), _ranks(b), len(a)
    m = (n - 1) / 2
    return sum((x - m) * (y - m) for x, y in zip(ra, rb)) / max(sum((x - m) ** 2 for x in ra), 1e-9)


def evaluate_value(products, g, listing, k=3):
    """Compare chip sets by their TRUE expected value per 1,000 viewers under the planted simulation effects.
    Relevance (how often viewers ask) is the same for every strategy; only the ranking differs. This checks that the engine
    recovers the planted structure; it is not evidence about real platform behaviour."""
    ev, ep = Engine(products, g, listing=listing, rank="value"), Engine(products, g, listing=listing, rank="popularity")
    eg = Engine(products, g, listing=listing, rank="gap")
    tot = dict(popularity=0.0, popularity_hide_answered=0.0, value=0.0, random=0.0, oracle=0.0)
    cat = defaultdict(lambda: dict(popularity=0.0, value=0.0, n=0))
    est, tru = [], []
    for pid, p in products.items():
        el = eligible_intents(p)
        pop = ep._smoothed(p, el)[0]
        gap = lambda q: 1 - listing.get(pid, {}).get(q, 0)
        tv = {q: 1000 * ASK_RATE * pop[q] * gap(q) * true_value(p, q) for q in el}
        a = sum(tv[i["id"]] for i in ep.first_tanya(pid, k=k)["items"])
        b = sum(tv[i["id"]] for i in ev.first_tanya(pid, k=k)["items"])
        tot["popularity"] += a
        tot["popularity_hide_answered"] += sum(tv[i["id"]] for i in eg.first_tanya(pid, k=k)["items"])
        tot["value"] += b
        tot["oracle"] += sum(sorted(tv.values(), reverse=True)[:k])
        tot["random"] += k * sum(tv.values()) / len(tv)
        c = cat[p["category"]]
        c["popularity"] += a; c["value"] += b; c["n"] += 1
        for q in el:
            if gap(q):
                est.append(ev._value(p, q)["V"]); tru.append(true_value(p, q))
    n = len(products)
    res = {m: round(v / n, 1) for m, v in tot.items()}
    res["pct_of_best_possible"] = {m: round(100 * res[m] / res["oracle"], 1) for m in ("popularity", "popularity_hide_answered", "value", "random")}
    res["spearman_estimated_vs_true_value"] = round(spearman(est, tru), 3)
    res["biggest_gains_by_category"] = sorted(((round((c["value"] - c["popularity"]) / c["n"], 1), k_) for k_, c in cat.items()), reverse=True)[:4]
    return res
