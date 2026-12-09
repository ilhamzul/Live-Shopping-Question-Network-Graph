"""Export engine output for the static wireframe (file:// pages cannot fetch JSON, so we write a JS file).

Compact format (the page expands it): labels/questions live once in `intents`; each product stores only
[intent_id, score, evidence_n, value, uplift, gap] lists for the three ranking modes (p = popularity, g = hide answered, v = value), the suggested answers by intent, and the hidden intent ids.
"""
import json

from .catalog import CATS
from .recommend import FOLLOWUP_DELAY_S, FOLLOWUP_TTL_S, Engine
from .taxonomy import INTENTS, eligible_intents, hidden_intents


def export_wireframe(products, graph, path, listing=None, top_first=8, top_follow=5, follow_keys=3):
    engines = {m: Engine(products, graph, listing=listing, rank=m) for m in ("popularity", "gap", "value")}
    # item = [intent, rank score, evidence n, expected money per 1,000 viewers, order uplift %, listing gap (0 = listing already answers)]
    pack = lambda items: [[i["id"], round(i["score"], 3), round(i["evidence"].get("n", 0), 1), i["val"], i["upl"], round(i["gap"], 1)] for i in items]
    packf = lambda items: [[i["id"], round(i["score"], 3), round(i["evidence"].get("n", 0), 1), round(i["gap"], 1)] for i in items]   # follow-ups: no money fields
    out_products, recs = [], {}
    for pid, p in products.items():
        def lists(eng, mode):
            first = eng.first_tanya(pid, k=top_first)["items"]
            follow = {}
            if mode != "popularity":      # popularity mode reuses the "gap" follow-up lists in the page (saves size)
                follow = {"_": packf(eng.followup(pid, asked=[], k=top_follow)["items"])}
                for it in first[:follow_keys]:   # a viewer can only have tapped one of the first few chips
                    follow[it["id"]] = packf(eng.followup(pid, asked=[it["id"]], k=top_follow)["items"])
            return pack(first), follow, round(sum(i["val"] for i in first[:3]), 1)
        m, e = {}, {}
        for mode, eng in engines.items():
            f, u, ev_ = lists(eng, mode)
            m[mode[0]] = [f, u]      # p = popularity, g = hide what the listing already answers, v = value
            e[mode[0]] = ev_
        recs[pid] = dict(m=m, e=e, a={q: INTENTS[q]["ans"](p) for q in eligible_intents(p)}, h=[h["id"] for h in hidden_intents(p)])
        out_products.append([pid, p["name"], p["price"], p["old_price"], p["disc"], p["stock"], p["category"], p["emoji"], p["bg"], p["attrs"], CATS[p["category"]][0]])
    data = dict(delay=FOLLOWUP_DELAY_S, ttl=FOLLOWUP_TTL_S, intents={k: [d["label"], d["q"]] for k, d in INTENTS.items()},
                products=out_products, recs=recs)
    with open(path, "w") as f:
        f.write("window.QDATA=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
