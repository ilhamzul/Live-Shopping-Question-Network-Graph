"""Offline evaluation, run by the pipeline before a version is published.

1. Hold-out by time (train on the first 80% of days, test on the last 20%):
   - first question  : is the question a buyer actually asked among our top 3?  (hit@3)  vs category / global popularity
   - follow-up       : given the first question, is the second one among our top 3?     vs popularity
2. Truth recovery (sample data only, where the planted effects are known):
   - rank correlation between estimated and planted order uplift per question
   - share of the best possible value captured by the top-3 chips: impact ranking vs popularity ranking
   - do segments' top ask-lift questions match the planted segment preferences?
"""
from collections import Counter

import pandas as pd

from . import store
from .config import CFG
from .graph_build import build
from .ranker import Ranker


def _spearman(a, b):
    return float(pd.Series(list(a)).rank().corr(pd.Series(list(b)).rank()))   # list(): ignore any pandas index


def holdout(asks, products, eligible, covered, user_seg, k=3):
    cut = asks.ts.quantile(0.8)
    train, test = asks[asks.ts <= cut], asks[asks.ts > cut]
    G = build(train, products, eligible, covered, user_seg)
    con = store.connect(":memory:")
    store.publish(con, G, "holdout", {}, {})
    rk = Ranker(con)
    glob = [q for q, _ in Counter(train.question_id).most_common()]
    catpop = {c: [q for q, _ in Counter(g.question_id).most_common()] for c, g in train.groupby("category")}
    res = {"first_question": Counter(), "followup": Counter()}
    for conv, g in test.sort_values("ts").groupby("conv_key"):
        seq = list(dict.fromkeys(g.question_id))
        pid, uid = int(g.item_id.iloc[0]), int(g.user_id.iloc[0])
        el = set(eligible[pid])
        first = seq[0]
        top = [x["question_id"] for x in rk.recommend(pid, "first", user_id=uid, k=k, mode="popularity")["items"]]
        res["first_question"]["engine"] += first in top
        res["first_question"]["category_popularity"] += first in [q for q in catpop.get(products[pid]["category"], []) if q in el][:k]
        res["first_question"]["global_popularity"] += first in [q for q in glob if q in el][:k]
        res["first_question"]["n"] += 1
        if len(seq) >= 2:
            nxt = seq[1]
            top_f = [x["question_id"] for x in rk.recommend(pid, "followup", user_id=uid, asked=[first], k=k, mode="popularity")["items"]]
            pop_f = [x["question_id"] for x in rk.recommend(pid, "first", user_id=uid, exclude=[first], k=k, mode="popularity")["items"]]
            res["followup"]["engine"] += nxt in top_f
            res["followup"]["popularity_only"] += nxt in pop_f
            res["followup"]["n"] += 1
    return {stage: {m: round(v / max(1, c["n"]), 4) for m, v in c.items() if m != "n"} | {"n": c["n"]} for stage, c in res.items()}


def truth_recovery(G, products, user_seg, k=3):
    from .sample_data import TRUTH, _mult
    qn = G["question_nodes"]
    qn = qn[qn.n_asks >= 200]
    out = {"order_uplift_rank_corr": round(_spearman(qn.order_uplift, [TRUTH["order_lift"][q] for q in qn.question_id]), 3),
           "atc_uplift_rank_corr": round(_spearman(qn.atc_uplift, [TRUTH["atc_lift"][q] for q in qn.question_id]), 3),
           "questions_compared": int(len(qn))}
    # value captured by top-3 chips per product (planted truth: share x not-covered x true order lift)
    pq = G["product_question"]
    cap = {"impact": 0.0, "popularity": 0.0, "best_possible": 0.0}
    for pid, g in pq.groupby("item_id"):
        g = g.assign(true=[s * (q not in TRUTH["covered"][pid]) * TRUTH["order_lift"][q] for s, q in zip(g.share, g.question_id)])
        cap["impact"] += g[g.covered_by_listing == 0].sort_values("importance", ascending=False).head(k).true.sum()
        cap["popularity"] += g.sort_values("share", ascending=False).head(k).true.sum()
        cap["best_possible"] += g.sort_values("true", ascending=False).head(k).true.sum()
    out["value_captured_pct"] = {m: round(100 * v / cap["best_possible"], 1) for m, v in cap.items() if m != "best_possible"}
    sq = G["segment_question"]
    seg_ok = {}
    for s, planted in TRUTH["seg_ask"].items():
        top = list(sq[sq.segment == s].sort_values("ask_lift", ascending=False).question_id.head(len(planted)))
        seg_ok[s] = dict(planted=sorted(planted), recovered_in_top=sorted(set(top) & set(planted)))
    out["segment_ask_preferences"] = seg_ok
    return out
