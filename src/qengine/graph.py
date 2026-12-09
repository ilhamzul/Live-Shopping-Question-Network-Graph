"""Question network graph.

Nodes : product -- category -- intent (canonical question)
Edges : product --asks--> intent        weight per source (live follow-up / seller private chat)
        category --asks--> intent       same, pooled over the category (backoff for cold products)
        intent  --next--> intent        "people who asked A next asked B" at product / category / global scope
Stored in SQLite (graph_edges) and exported as node-link JSON.
"""
import json
from collections import defaultdict

SRC = {"live_followup": "live", "private_chat": "pc"}


class QGraph:
    def __init__(self):
        self.ask = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))   # scope -> intent -> src -> n
        self.trans = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))  # scope -> a -> b -> n
        self.out = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))    # scope -> intent -> na/oa/ra (answered) nu/ou/ru (unanswered): askers, orders, returns

    def add_outcome(self, product, intent, answered, ordered, returned):
        k = "a" if answered else "u"
        for sc in [("p", product["item_id"]), ("c", product["category"]), ("g",)]:
            d = self.out[sc][intent]
            d["n" + k] += 1
            d["o" + k] += ordered
            d["r" + k] += returned

    # scope keys: ("p", pid), ("c", category), ("g",)
    def add_thread(self, product, source, seq):
        s = SRC[source]
        scopes = [("p", product["item_id"]), ("c", product["category"]), ("g",)]
        for i in seq:
            for sc in scopes:
                self.ask[sc][i][s] += 1
        for a, b in zip(seq, seq[1:]):
            if a != b:
                for sc in scopes:
                    self.trans[sc][a][b] += 1


def build_graph(con, products, backend, only_users=None, exclude_users=None, listing=None):
    rows = con.execute("""SELECT e.msg_id, e.intent_id, m.source, m.thread_id, m.user_id, m.ts, m.product_id
                          FROM extractions e JOIN raw_messages m USING(msg_id)
                          WHERE e.backend=? AND m.product_id IS NOT NULL ORDER BY m.ts, e.msg_id""", (backend,)).fetchall()
    threads = defaultdict(list)
    for r in rows:
        if only_users is not None and r["user_id"] not in only_users:
            continue
        if exclude_users is not None and r["user_id"] in exclude_users:
            continue
        threads[(r["thread_id"], r["source"], r["product_id"])].append(r["intent_id"])
    g = QGraph()
    outcomes = defaultdict(list)
    for r in con.execute("SELECT * FROM outcomes"):
        outcomes[r["thread_id"].split("#")[0]].append(r)
    for (tid, source, pid), seq in threads.items():
        dedup = [i for k, i in enumerate(seq) if k == 0 or i != seq[k - 1]]
        g.add_thread(products[pid], source, dedup)
        os_ = outcomes.get(tid, [])
        # Outcome attribution: only threads with ONE question (clean attribution) and only when the listing did not already answer it
        # (otherwise an answer cannot matter). Uplift = answered askers vs unanswered askers (answering is quasi-random).
        if os_ and len(set(dedup)) == 1:
            q = dedup[0]
            if listing is None or listing.get(pid, {}).get(q, 0) == 0:
                for o in os_:
                    g.add_outcome(products[pid], q, o["answered"], o["ordered"], o["returned"])
    return g


def save_edges(con, g):
    con.execute("DELETE FROM graph_edges")
    out = []
    for sc, d in g.ask.items():
        scope = ":".join(map(str, sc))
        for i, srcs in d.items():
            for s, n in srcs.items():
                out.append((f"asks_{s}", scope, "scope", i, n))
    for sc, d in g.trans.items():
        scope = ":".join(map(str, sc))
        for a, bs in d.items():
            for b, n in bs.items():
                out.append(("next", scope, a, b, n))
    for sc, d in g.out.items():
        scope = ":".join(map(str, sc))
        for i, cnt in d.items():
            for k, v in cnt.items():
                out.append((f"out_{k}", scope, "scope", i, v))
    con.executemany("INSERT INTO graph_edges VALUES(?,?,?,?,?)", out)
    con.commit()
    return len(out)


def load_graph(con):
    g = QGraph()
    for r in con.execute("SELECT * FROM graph_edges"):
        sc = tuple(int(x) if x.isdigit() else x for x in r["scope"].split(":"))
        if r["etype"].startswith("asks_"):
            g.ask[sc][r["dst"]][r["etype"][5:]] = r["weight"]
        elif r["etype"].startswith("out_"):
            g.out[sc][r["dst"]][r["etype"][4:]] = r["weight"]
        else:
            g.trans[sc][r["src"]][r["dst"]] = r["weight"]
    return g


def export_node_link(g, products, intents, path, min_next=3):
    nodes = [dict(id=f"i:{i}", type="intent", label=d["q"]) for i, d in intents.items()]
    cats = sorted({p["category"] for p in products.values()})
    nodes += [dict(id=f"c:{c}", type="category", label=c) for c in cats]
    nodes += [dict(id=f"p:{p['item_id']}", type="product", label=p["name"], category=p["category"]) for p in products.values()]
    links = []
    for sc, d in g.ask.items():
        if sc[0] in ("p", "c"):
            for i, srcs in d.items():
                links.append(dict(source=f"{sc[0]}:{sc[1]}", target=f"i:{i}", type="asks", live=srcs.get("live", 0), pc=srcs.get("pc", 0)))
    for sc, d in g.trans.items():
        if sc[0] in ("c", "g"):
            for a, bs in d.items():
                for b, n in bs.items():
                    if n >= min_next:
                        links.append(dict(source=f"i:{a}", target=f"i:{b}", type="next", scope=":".join(map(str, sc)), weight=n))
    json.dump(dict(nodes=nodes, links=links), open(path, "w"), ensure_ascii=False)
    return len(nodes), len(links)
